"""Discover connectors and resolve their configuration and public metadata."""

from __future__ import annotations

import logging
import pkgutil
import re
from collections.abc import Iterable
from dataclasses import dataclass
from importlib import import_module
from importlib.metadata import entry_points

import statquest.connectors
from statquest.api.schemas import ConfigFieldInfo, ConnectorInfo
from statquest.contracts import ConfigField, Connector, ConnectorMode, ConnectorSettings
from statquest.core.settings import Settings
from statquest.core.storage import ConnectorState

logger = logging.getLogger(__name__)
CONNECTOR_ID = re.compile(r"[a-z][a-z0-9_]{1,31}")
ACTIVE_MODES = {ConnectorMode.PULL, ConnectorMode.STREAM}


def validate_connector(candidate: object, expected_id: str | None = None) -> type[Connector]:
    if not isinstance(candidate, type) or not issubclass(candidate, Connector):
        raise ValueError("CONNECTOR must be a Connector subclass")
    connector_id = getattr(candidate, "id", None)
    if not isinstance(connector_id, str) or not CONNECTOR_ID.fullmatch(connector_id):
        raise ValueError("Invalid connector id")
    if expected_id is not None and connector_id != expected_id:
        raise ValueError("Connector id does not match package or entry point name")
    for attribute in ("display_name", "description"):
        if not isinstance(getattr(candidate, attribute, None), str):
            raise ValueError(f"Invalid {attribute}")
    modes = getattr(candidate, "modes", None)
    if not isinstance(modes, frozenset) or not modes or not all(isinstance(m, ConnectorMode) for m in modes):
        raise ValueError("Invalid connector modes")
    fields = candidate.config_fields
    if not isinstance(fields, tuple) or not all(isinstance(field, ConfigField) for field in fields):
        raise ValueError("Invalid connector config fields")
    if candidate.docs_url is not None and not isinstance(candidate.docs_url, str):
        raise ValueError("Invalid docs URL")
    interval = candidate.default_interval_minutes
    if interval is not None and (type(interval) is not int or interval < 1):
        raise ValueError("Invalid polling interval")
    return candidate


def discover_connectors() -> Iterable[type[Connector]]:
    package = statquest.connectors
    for module in pkgutil.iter_modules(package.__path__):
        if not module.ispkg:
            continue
        try:
            candidate = import_module(f"{package.__name__}.{module.name}").CONNECTOR
            yield validate_connector(candidate, module.name)
        except Exception:
            logger.error("Could not load connector package %s", module.name)
    for entry in entry_points(group=package.__name__):
        try:
            yield validate_connector(entry.load())
        except Exception:
            logger.error("Could not load connector entry point %s", entry.name)


@dataclass(slots=True)
class Registration:
    plugin: type[Connector]
    configured: bool
    settings: ConnectorSettings
    interval_minutes: int | None
    instance: Connector | None = None

    def info(self, state: ConnectorState) -> ConnectorInfo:
        plugin = self.plugin
        return ConnectorInfo(
            id=plugin.id,
            display_name=plugin.display_name,
            description=plugin.description,
            modes=sorted(plugin.modes),
            enabled=self.instance is not None,
            configured=self.configured,
            config_fields=[
                ConfigFieldInfo(
                    name=field.name,
                    env_var=field.env_var(plugin.id),
                    description=field.description,
                    secret=field.secret,
                    required=field.required,
                    is_set=bool(self.settings.get(field.name)),
                    example=None if field.secret else field.example,
                )
                for field in plugin.config_fields
            ],
            interval_minutes=self.interval_minutes,
            last_sync_at=state.last_sync_at,
            last_status=state.last_status,
            last_error=state.last_error,
            events_total=state.events_total,
            push_url=(f"/api/v1/connectors/{plugin.id}/push" if ConnectorMode.PUSH in plugin.modes else None),
            docs_url=plugin.docs_url,
        )


class Registry:
    def __init__(self, settings: Settings, connectors: Iterable[type[Connector]] | None = None) -> None:
        self.entries: dict[str, Registration] = {}
        env = settings.connector_environment
        secrets: set[str] = set()
        if settings.webhook_token:
            secrets.add(settings.webhook_token.get_secret_value())
        for candidate in discover_connectors() if connectors is None else connectors:
            try:
                plugin = validate_connector(candidate)
                if plugin.id in self.entries:
                    logger.error("Duplicate connector id %s", plugin.id)
                    continue
                values = {
                    field.name: value
                    for field in plugin.config_fields
                    if (value := env.get(field.env_var(plugin.id)) or field.default)
                }
                secrets.update(
                    values[field.name]
                    for field in plugin.config_fields
                    if field.secret and field.name in values
                )
                self.entries[plugin.id] = Registration(
                    plugin=plugin,
                    configured=plugin.is_configured(env),
                    settings=ConnectorSettings(values, settings.timezone, settings.data_dir),
                    interval_minutes=polling_interval(
                        plugin, env.get(f"STATQUEST_{plugin.id.upper()}_INTERVAL_MINUTES")
                    ),
                )
            except Exception:
                logger.error("Could not configure a connector")
        self._secret_pattern = (
            re.compile("|".join(re.escape(value) for value in sorted(secrets - {""}, key=len, reverse=True)))
            if secrets
            else None
        )
        allowlist = {item.strip() for item in settings.connectors.split(",") if item.strip()}
        push_configured = bool(settings.webhook_token and settings.webhook_token.get_secret_value())
        self.demo_enabled = settings.demo == "true" or (
            settings.demo == "auto"
            and not any(
                (entry.configured and bool(entry.plugin.modes & ACTIVE_MODES))
                or (
                    ConnectorMode.PUSH in entry.plugin.modes
                    and (
                        bool(entry.settings.values)
                        or connector_id in allowlist
                        or (connector_id == "webhook" and push_configured)
                    )
                )
                for connector_id, entry in self.entries.items()
                if connector_id not in {"manual", "mock"}
            )
        )
        for connector_id, entry in self.entries.items():
            if connector_id == "manual" or (
                self.demo_enabled
                if connector_id == "mock"
                else entry.configured and (not allowlist or connector_id in allowlist)
            ):
                try:
                    entry.instance = entry.plugin(entry.settings)
                except Exception as exc:
                    logger.error("Could not start connector %s: %s", connector_id, self.redact(str(exc)))
        mock = self.entries.get("mock")
        self.demo_mode = mock is not None and mock.instance is not None

    def redact(self, text: str) -> str:
        if self._secret_pattern:
            return self._secret_pattern.sub("[redacted]", text)
        return text


def polling_interval(plugin: type[Connector], override: str | None) -> int | None:
    if ConnectorMode.PULL not in plugin.modes:
        return None
    if override is not None:
        try:
            minutes = int(override)
            if minutes > 0:
                return minutes
        except ValueError:
            pass
        logger.warning("Ignoring invalid polling interval for %s", plugin.id)
    return plugin.default_interval_minutes or 15
