import asyncio
from types import SimpleNamespace

import pytest

from statquest.connectors import mqtt
from statquest.contracts import ConnectorSettings


@pytest.mark.parametrize(
    ("mapping", "payload", "expected"),
    [
        ("temperature", b"-12.5", ({"temperature": -12.5}, False)),
        ("co2", b"nan", ({}, True)),
        ("co2", b"-2", ({}, True)),
        ("humidity", b"101", ({}, True)),
        (
            "json",
            b'{"co2":812,"temperature":22.4,"humidity":41}',
            (
                {"co2": 812.0, "temperature": 22.4, "humidity": 41.0},
                False,
            ),
        ),
        ("json", b'{"co2":true,"temperature":500,"humidity":30}', ({"humidity": 30.0}, True)),
        ("json", b'{"co2": 1e500}', ({}, True)),
        ("json", b"[]", ({}, True)),
        ("json", b"\xff", ({}, True)),
        ("co2", b"1" * 4097, ({}, True)),
    ],
)
def test_payload_validation(mapping, payload, expected):
    assert mqtt.parse_samples(mapping, payload) == expected


def test_downsampling_groups_by_topic_kind_and_minute():
    sampler = mqtt.MinuteAverages()
    sampler.add("room/sensor", 123, {"co2": 800.0, "humidity": 20.0})
    sampler.add("room/sensor", 123, {"co2": 810.0, "humidity": 40.0})
    sampler.add("room/other", 123, {"co2": 601.0})
    sampler.add("room/sensor", 124, {"co2": 900.0})
    assert sampler.drain(before=123) == []
    completed = {event.source_event_id: event for event in sampler.drain(before=124)}
    assert {key: (event.value, event.unit) for key, event in completed.items()} == {
        "room/sensor:co2:123": (805, "ppm"),
        "room/sensor:humidity:123": (30, "percent"),
        "room/other:co2:123": (601, "ppm"),
    }
    assert completed["room/sensor:co2:123"].ts.isoformat() == "1970-01-01T02:03:00+00:00"
    assert sampler.drain(before=124) == []
    assert [event.source_event_id for event in sampler.drain()] == ["room/sensor:co2:124"]


def connector(**changes):
    return mqtt.CONNECTOR(
        ConnectorSettings(
            {
                "host": "mqtt.test",
                "username": "fake-user",
                "password": "fake-password",
                "topics": "room/sensor=json,room/co2=co2",
                **changes,
            }
        )
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"port": "65536"},
        {"tls": "typo"},
        {"topics": "room/+=co2"},
        {"topics": "room/sensor=steps"},
        {"topics": "room/sensor=co2,room/sensor=json"},
    ],
)
async def test_bad_config_reports_unhealthy(changes):
    health = await connector(**changes).check()
    assert not health.ok
    assert "fake-password" not in health.message


async def test_stream_reconnects_emits_finalized_minute_and_honors_stop(monkeypatch, caplog):
    stop = asyncio.Event()
    exhausted = asyncio.Event()
    queue = asyncio.Queue()
    seen = []
    subscribed = []
    connections = []
    closed = []
    next_minute = False

    class FakeClient:
        def __init__(self, host, port, **kwargs):
            connections.append((host, port, kwargs))
            self.connection = len(connections)
            self.messages = self.read_messages()

        async def __aenter__(self):
            if self.connection == 1:
                raise mqtt.aiomqtt.MqttError("private broker details")
            return self

        async def __aexit__(self, *exc):
            closed.append(self.connection)

        async def subscribe(self, topics):
            subscribed.extend(topics)
            return (0, 0)

        async def read_messages(self):
            while True:
                exhausted.set()
                message = await queue.get()
                exhausted.clear()
                yield message

    def current_minute():
        return 124 if next_minute else 123

    async def emit(batch):
        seen.extend(batch)
        stop.set()

    monkeypatch.setattr(mqtt.aiomqtt, "Client", FakeClient)
    monkeypatch.setattr(mqtt, "_minute", current_minute)
    monkeypatch.setattr(mqtt, "FLUSH_SECONDS", 0.01)
    monkeypatch.setattr(mqtt, "INITIAL_BACKOFF", 0.01)
    for payload, retain in [
        (b'{"co2":800}', False),
        (b'{"co2":820}', False),
        (b"bad-payload", False),
        (b'{"co2":400}', True),
    ]:
        queue.put_nowait(SimpleNamespace(topic="room/sensor", payload=payload, retain=retain))
    with caplog.at_level("DEBUG"):
        task = asyncio.create_task(connector().stream(emit, stop))
        try:
            async with asyncio.timeout(2):
                await exhausted.wait()
                assert queue.empty()
                next_minute = True
                await task
        finally:
            stop.set()
            await task
    assert len(connections) == 2
    assert connections[-1][:2] == ("mqtt.test", 1883)
    assert connections[-1][2]["username"] == "fake-user"
    assert subscribed == [("room/sensor", 0), ("room/co2", 0)]
    assert closed == [2]
    assert [(event.source_event_id, event.value) for event in seen] == [("room/sensor:co2:123", 810)]
    assert "invalid MQTT sensor payload" in caplog.text
    for private in ("fake-password", "private broker details", "bad-payload"):
        assert private not in caplog.text
