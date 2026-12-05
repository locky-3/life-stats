"""Load runtime settings and prepare local storage paths."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import (
    BaseSettings,
    DotEnvSettingsSource,
    EnvSettingsSource,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

logger = logging.getLogger(__name__)


class ConnectorEnvironment(EnvSettingsSource):
    def __init__(
        self, settings_cls: type[BaseSettings], env: EnvSettingsSource, dotenv: DotEnvSettingsSource
    ) -> None:
        super().__init__(settings_cls)
        self.env_vars = dict(dotenv.env_vars) | dict(env.env_vars)

    def __call__(self) -> dict[str, Any]:
        return {
            "connector_environment": {
                key.upper(): value
                for key, value in self.env_vars.items()
                if key.lower().startswith("statquest_") and isinstance(value, str)
            }
        }


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="STATQUEST_", env_file=".env", extra="ignore")

    data_dir: Path = Path("data")
    db_path: Path = Field(default_factory=lambda data: data["data_dir"] / "statquest.duckdb")
    rules_path: Path = Field(default_factory=lambda data: data["data_dir"] / "rules.yaml")
    default_rules_path: Path = Path(__file__).resolve().parents[3] / "config" / "rules.yaml"
    timezone: str = "UTC"
    demo: Literal["auto", "true", "false"] = "auto"
    connectors: str = ""
    webhook_token: SecretStr | None = None
    character_name: str | None = None
    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)
    static_dir: Path | None = None
    max_upload_mb: int = Field(default=2048, ge=1)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    connector_environment: dict[str, str] = Field(default_factory=dict, exclude=True, repr=False)

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        assert isinstance(env_settings, EnvSettingsSource)
        assert isinstance(dotenv_settings, DotEnvSettingsSource)
        return (
            init_settings,
            ConnectorEnvironment(settings_cls, env_settings, dotenv_settings),
            env_settings,
            dotenv_settings,
        )

    @field_validator("demo", mode="before")
    @classmethod
    def normalize_demo(cls, value: object) -> object:
        return value.lower() if isinstance(value, str) else value

    @field_validator("log_level", mode="before")
    @classmethod
    def normalize_log_level(cls, value: object) -> object:
        return value.upper() if isinstance(value, str) else value

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError) as exc:
            raise ValueError("timezone must be an IANA timezone") from exc
        return value

    def prepare_paths(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_dir = self.data_dir / "tmp"
        if not tmp_dir.is_symlink():
            for path in tmp_dir.glob("import-*"):
                try:
                    if path.is_file():
                        path.unlink(missing_ok=True)
                except OSError as exc:
                    logger.warning("Could not remove a leftover import file (%s)", type(exc).__name__)
        if self.rules_path.exists():
            return
        try:
            defaults = self.default_rules_path.read_bytes()
        except FileNotFoundError:
            logger.warning("Default rules file is missing at %s", self.default_rules_path)
            return
        self.rules_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with self.rules_path.open("xb") as target:
                target.write(defaults)
        except FileExistsError:
            pass
