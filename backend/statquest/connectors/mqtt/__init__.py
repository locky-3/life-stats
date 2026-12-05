"""Subscribe to local MQTT sensors and emit one mean per minute and metric."""

import asyncio
import json
import logging
import ssl
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime

import aiomqtt

from statquest.contracts import (
    METRIC_KINDS,
    ConfigField,
    Connector,
    ConnectorConfigError,
    ConnectorMode,
    EmitFn,
    Event,
    HealthStatus,
)

logger = logging.getLogger(__name__)

RANGES = {"co2": (0, 50_000), "temperature": (-50, 100), "humidity": (0, 100)}
FLUSH_SECONDS = 5.0
INITIAL_BACKOFF = 1.0
MAX_BACKOFF = 60.0
MAX_BATCH_SIZE = 100
MAX_PAYLOAD_BYTES = 4096


def _reading(kind: str, raw: object) -> float | None:
    if isinstance(raw, bool) or not isinstance(raw, (bytes, int, float)):
        return None
    try:
        value = float(raw)
    except (ValueError, OverflowError):
        return None
    low, high = RANGES[kind]
    return value if low <= value <= high else None


def parse_samples(mapping: str, payload: bytes) -> tuple[dict[str, float], bool]:
    """Return valid sensor values and whether any recognized reading was invalid."""
    if len(payload) > MAX_PAYLOAD_BYTES:
        return {}, True
    if mapping != "json":
        reading = _reading(mapping, payload)
        return ({mapping: reading}, False) if reading is not None else ({}, True)

    try:
        decoded = json.loads(payload)
    except (ValueError, RecursionError):
        return {}, True
    if not isinstance(decoded, dict):
        return {}, True
    samples: dict[str, float] = {}
    invalid = False
    for kind in RANGES:
        if kind in decoded:
            raw = decoded[kind]
            value = _reading(kind, raw)
            if value is None:
                invalid = True
            else:
                samples[kind] = value
    return samples, invalid or not samples


def _minute() -> int:
    return int(time.time() // 60)


class MinuteAverages:
    def __init__(self) -> None:
        self._totals: dict[tuple[str, str, int], tuple[float, int]] = {}

    def add(self, topic: str, minute: int, samples: dict[str, float]) -> None:
        for kind, value in samples.items():
            key = (topic, kind, minute)
            total, count = self._totals.get(key, (0.0, 0))
            self._totals[key] = (total + value, count + 1)

    def drain(self, *, before: int | None = None) -> list[Event]:
        events: list[Event] = []
        for topic, kind, minute in list(self._totals):
            if before is not None and minute >= before:
                continue
            total, count = self._totals.pop((topic, kind, minute))
            events.append(
                Event(
                    source="mqtt",
                    source_event_id=f"{topic}:{kind}:{minute}",
                    kind=kind,
                    ts=datetime.fromtimestamp(minute * 60, UTC),
                    value=total / count,
                    unit=METRIC_KINDS[kind].unit,
                )
            )
        return events


@dataclass(frozen=True, slots=True)
class BrokerConfig:
    host: str
    port: int
    username: str | None
    password: str | None = field(repr=False)
    tls: bool
    topics: dict[str, str]


class MQTTConnector(Connector):
    id = "mqtt"
    display_name = "MQTT"
    description = "Read CO₂, temperature and humidity from an MQTT broker."
    modes = frozenset({ConnectorMode.STREAM})
    docs_url = "docs/connectors/mqtt.md"
    config_fields = (
        ConfigField("host", "MQTT broker hostname or IP address"),
        ConfigField("port", "MQTT broker port", required=False, default="1883"),
        ConfigField("username", "MQTT username", required=False),
        ConfigField("password", "MQTT password", required=False, secret=True),
        ConfigField("tls", "Use TLS with certificate verification", required=False, default="false"),
        ConfigField("topics", "Comma-separated topic=kind mappings", example="home/office/scd40=json"),
    )

    def _config(self) -> BrokerConfig:
        host = self.settings.require("host").strip()
        if not host or any(char.isspace() for char in host) or any(char in host for char in "/\x00"):
            raise ConnectorConfigError("MQTT host must be a hostname or IP address")
        try:
            port = int(self.settings.get("port") or "1883")
        except ValueError:
            raise ConnectorConfigError("MQTT port must be between 1 and 65535") from None
        if not 1 <= port <= 65535:
            raise ConnectorConfigError("MQTT port must be between 1 and 65535")
        tls = (self.settings.get("tls") or "false").strip().lower()
        if tls not in {"true", "false"}:
            raise ConnectorConfigError("MQTT tls must be true or false")

        topics: dict[str, str] = {}
        for entry in self.settings.require("topics").split(","):
            topic, _, mapping = entry.strip().rpartition("=")
            topic, mapping = topic.strip(), mapping.strip()
            if not topic or len(topic) > 220 or any(char in topic for char in "+#\x00"):
                raise ConnectorConfigError("MQTT topics must be literal names of at most 220 characters")
            if mapping != "json" and mapping not in RANGES:
                raise ConnectorConfigError("MQTT topic mappings require co2, temperature, humidity or json")
            if topic in topics:
                raise ConnectorConfigError("MQTT topic mappings must have unique topics")
            topics[topic] = mapping
        return BrokerConfig(
            host, port, self.settings.get("username"), self.settings.get("password"), tls == "true", topics
        )

    async def check(self) -> HealthStatus:
        try:
            config = self._config()
        except ConnectorConfigError as exc:
            return HealthStatus(False, str(exc))
        try:
            tls = await asyncio.to_thread(ssl.create_default_context) if config.tls else None
            async with self._client(config, tls) as client:
                await self._subscribe(client, config)
        except (aiomqtt.MqttError, OSError):
            return HealthStatus(False, "MQTT broker connection or subscription failed")
        return HealthStatus(True, "MQTT broker accepted the sensor subscriptions")

    async def stream(self, emit: EmitFn, stop: asyncio.Event) -> None:
        if stop.is_set():
            return
        config = self._config()
        tls = await asyncio.to_thread(ssl.create_default_context) if config.tls else None
        sampler = MinuteAverages()
        receive = asyncio.create_task(self._receive(config, tls, sampler, stop))
        flush = asyncio.create_task(self._flush_on_timer(sampler, emit, stop))
        try:
            done, _ = await asyncio.wait((receive, flush), return_when=asyncio.FIRST_COMPLETED)
            if receive in done:
                receive.result()
            await flush
        finally:
            for task in (receive, flush):
                if not task.done():
                    task.cancel()
            await asyncio.gather(receive, flush, return_exceptions=True)
        await self._emit_batches(sampler.drain(), emit)

    @staticmethod
    def _client(config: BrokerConfig, tls: ssl.SSLContext | None) -> aiomqtt.Client:
        return aiomqtt.Client(
            config.host,
            config.port,
            username=config.username,
            password=config.password,
            tls_context=tls,
            timeout=5,
            max_queued_incoming_messages=1000,
        )

    @staticmethod
    async def _subscribe(client: aiomqtt.Client, config: BrokerConfig) -> None:
        codes = await client.subscribe([(topic, 0) for topic in config.topics])
        if any((code >= 128 if isinstance(code, int) else code.is_failure) for code in codes):
            raise aiomqtt.MqttError("MQTT broker refused a sensor subscription")

    async def _receive(
        self,
        config: BrokerConfig,
        tls: ssl.SSLContext | None,
        sampler: MinuteAverages,
        stop: asyncio.Event,
    ) -> None:
        delay = INITIAL_BACKOFF
        while not stop.is_set():
            started_at = time.monotonic()
            try:
                async with self._client(config, tls) as client:
                    await self._subscribe(client, config)
                    async for message in client.messages:
                        if stop.is_set():
                            return
                        topic = str(message.topic)
                        mapping = config.topics.get(topic)
                        if message.retain or mapping is None:
                            continue
                        samples, invalid = parse_samples(mapping, message.payload)
                        if invalid:
                            logger.debug("Discarded invalid MQTT sensor payload or reading")
                        sampler.add(topic, _minute(), samples)
            except (aiomqtt.MqttError, OSError):
                logger.debug("MQTT broker disconnected or refused a connection; retrying")
            if time.monotonic() - started_at >= MAX_BACKOFF:
                delay = INITIAL_BACKOFF
            try:
                await asyncio.wait_for(stop.wait(), delay)
            except TimeoutError:
                delay = min(delay * 2, MAX_BACKOFF)

    async def _flush_on_timer(self, sampler: MinuteAverages, emit: EmitFn, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                await asyncio.wait_for(stop.wait(), FLUSH_SECONDS)
            except TimeoutError:
                await self._emit_batches(sampler.drain(before=_minute()), emit)

    @staticmethod
    async def _emit_batches(events: list[Event], emit: EmitFn) -> None:
        for offset in range(0, len(events), MAX_BATCH_SIZE):
            await emit(events[offset : offset + MAX_BATCH_SIZE])


CONNECTOR = MQTTConnector
