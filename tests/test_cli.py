"""Тесты командного интерфейса."""

from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from devops_agent.cli import app

runner = CliRunner()


def test_demo_and_audit_verification(tmp_path: Path) -> None:
    audit_path = tmp_path / "audit.jsonl"
    demo = runner.invoke(app, ["demo", "--audit", str(audit_path)])
    assert demo.exit_code == 0, demo.output
    assert "Диагноз" in demo.output
    assert "Журнал аудита проверен" in demo.output
    assert audit_path.exists()

    verify = runner.invoke(app, ["verify-audit", str(audit_path)])
    assert verify.exit_code == 0, verify.output
    assert "корректен" in verify.output


def test_verify_audit_missing_file(tmp_path: Path) -> None:
    result = runner.invoke(app, ["verify-audit", str(tmp_path / "missing.jsonl")])
    assert result.exit_code == 1
    assert "ОШИБКА" in result.output
