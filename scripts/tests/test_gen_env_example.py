"""Tests for scripts/gen_env_example.py. Run with `make test-scripts` (see Makefile)."""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path
from types import ModuleType
from typing import ClassVar

import pytest

from statquest.contracts import ConfigField, Connector, ConnectorMode

ROOT = Path(__file__).resolve().parents[2]


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("gen_env_example", ROOT / "scripts" / "gen_env_example.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


gen = _load_script()


class FakePull(Connector):
    id = "fakepull"
    display_name = "Fake Pull"
    description = "A fake\n   connector   for tests."
    modes = frozenset({ConnectorMode.PULL})
    default_interval_minutes = 42
    docs_url = "docs/connectors/fakepull.md"
    config_fields: ClassVar[tuple[ConfigField, ...]] = (
        ConfigField("token", "API token", secret=True, example="tok_FAKE_EXAMPLE_SHOULD_NOT_APPEAR"),
        ConfigField("user", "User name", example="octocat"),
        ConfigField("base_url", "API URL", required=False, default="https://example.invalid/api"),
        ConfigField("password", "Optional password", required=False, secret=True, default="FAKE_DEFAULT"),
    )


class FakePush(Connector):
    id = "fakepush"
    display_name = "Fake Push"
    description = "Receives things."
    modes = frozenset({ConnectorMode.PUSH})


def _lines(text: str) -> list[str]:
    return text.splitlines()


def test_secrets_are_blank_and_never_show_examples_or_defaults() -> None:
    text = gen.render([FakePull])
    lines = _lines(text)
    assert "STATQUEST_FAKEPULL_TOKEN=" in lines
    assert "STATQUEST_FAKEPULL_PASSWORD=" in lines
    assert "tok_FAKE_EXAMPLE_SHOULD_NOT_APPEAR" not in text
    assert "FAKE_DEFAULT" not in text


def test_required_fields_are_blank_and_examples_are_comments() -> None:
    lines = _lines(gen.render([FakePull]))
    assert "STATQUEST_FAKEPULL_USER=" in lines
    assert "#   example: octocat" in lines
    assert not any(line.startswith("STATQUEST_") and "octocat" in line for line in lines)


def test_optional_fields_are_commented_with_their_default() -> None:
    lines = _lines(gen.render([FakePull]))
    assert "# STATQUEST_FAKEPULL_BASE_URL=https://example.invalid/api" in lines
    assert "STATQUEST_FAKEPULL_BASE_URL=https://example.invalid/api" not in lines


def test_pull_connectors_get_an_interval_override_line() -> None:
    text = gen.render([FakePull, FakePush])
    assert "# STATQUEST_FAKEPULL_INTERVAL_MINUTES=42" in _lines(text)
    assert "FAKEPUSH_INTERVAL" not in text


def test_connector_header_mentions_modes_docs_and_flattened_description() -> None:
    text = gen.render([FakePull, FakePush])
    assert "# Fake Pull (`fakepull`, pull)" in text
    assert "# A fake connector for tests." in text
    assert "# Setup: docs/connectors/fakepull.md" in text
    assert "# Fake Push (`fakepush`, push)\n" in text
    assert "# No configuration needed." in text


def test_core_vars_are_commented_except_the_blank_webhook_token() -> None:
    lines = _lines(gen.render([]))
    for var in gen.CORE_VARS:
        if var.name == "STATQUEST_WEBHOOK_TOKEN":
            assert f"{var.name}=" in lines
        else:
            assert f"# {var.name}={var.default}" in lines
            assert not any(line.startswith(f"{var.name}=") for line in lines)
    assert "# (no connector packages found)" in lines


def test_core_vars_match_the_contract_table() -> None:
    contracts = (ROOT / "CONTRACTS.md").read_text(encoding="utf-8")
    section = contracts.split("## 5. Settings", 1)[1].split("\n## ", 1)[0]
    documented = set(re.findall(r"`(STATQUEST_[A-Z_]+)`", section))
    documented.discard("STATQUEST_")  # the `STATQUEST_<CONNECTOR>_<FIELD>` pattern row
    assert documented == {v.name for v in gen.CORE_VARS}


def test_core_vars_match_core_settings_when_core_is_installed() -> None:
    settings_mod = pytest.importorskip("statquest.core.settings")
    fields = {
        f"STATQUEST_{name.upper()}"
        for name in settings_mod.Settings.model_fields
        if name != "connector_environment"
    }
    assert fields == {v.name for v in gen.CORE_VARS}


def test_every_assignment_is_blank() -> None:
    """Nothing in the generated file assigns a value; values only appear in comments."""
    text = gen.render()
    for line in _lines(text):
        if line and not line.startswith("#"):
            assert re.fullmatch(r"STATQUEST_[A-Z0-9_]+=", line), line


def test_discovery_matches_connector_folders() -> None:
    import statquest.connectors

    folders = sorted(
        p.name
        for p in Path(statquest.connectors.__path__[0]).iterdir()
        if p.is_dir() and (p / "__init__.py").exists()
    )
    assert [c.id for c in gen.discover_connectors()] == folders


def test_field_notes_only_name_real_connector_fields() -> None:
    """A note for a renamed or removed field would silently stop appearing; fail instead."""
    connectors = gen.discover_connectors()
    known = {field.env_var(c.id) for c in connectors for field in c.config_fields}
    for env_var in gen.FIELD_NOTES:
        # Only check notes for connectors that exist on this branch.
        if any(env_var.startswith(f"STATQUEST_{c.id.upper()}_") for c in connectors):
            assert env_var in known, env_var


def test_field_notes_are_rendered_under_their_field() -> None:
    gen.FIELD_NOTES["STATQUEST_FAKEPULL_USER"] = ("Your login name.",)
    try:
        lines = _lines(gen.render([FakePull]))
    finally:
        del gen.FIELD_NOTES["STATQUEST_FAKEPULL_USER"]
    note = lines.index("# Your login name.")
    assert lines[note - 1] == "# User name (required)"
    assert "STATQUEST_FAKEPULL_USER=" in lines[note + 1 : note + 3]


def test_check_mode_detects_stale_and_fresh_files(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    target = tmp_path / ".env.example"
    assert gen.main(["--check", "--output", str(target)]) == 1  # missing file is stale
    assert gen.main(["--output", str(target)]) == 0
    assert gen.main(["--check", "--output", str(target)]) == 0
    target.write_text(target.read_text() + "EXTRA=1\n")
    capsys.readouterr()
    assert gen.main(["--check", "--output", str(target)]) == 1
    out = capsys.readouterr().out
    assert "-EXTRA=1" in out  # the diff shows the stale committed line as removed
    assert target.read_text().endswith("EXTRA=1\n")  # --check never writes


def test_committed_env_example_is_up_to_date() -> None:
    assert gen.main(["--check"]) == 0
