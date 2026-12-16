"""Командный интерфейс DevOps-агента."""

from __future__ import annotations

from pathlib import Path

import typer

from devops_agent.audit.log import AuditIntegrityError, AuditLog
from devops_agent.bootstrap import build_agent
from devops_agent.config import Settings
from devops_agent.domain import Incident
from devops_agent.orchestrator.agent import AgentResult

app = typer.Typer(
    no_args_is_help=True,
    add_completion=False,
    help="Автономный DevOps/SRE-агент на российских LLM (прототип).",
)


def _print_result(result: AgentResult) -> None:
    typer.echo(f"Инцидент: {result.incident.id}")
    typer.echo(f"Состояние: {result.state.value}")
    if result.error:
        typer.echo(f"Ошибка: {result.error}", err=True)
        return
    if result.diagnosis:
        typer.echo(f"Диагноз: {result.diagnosis.summary}")
        typer.echo(f"Причина: {result.diagnosis.root_cause}")
        typer.echo(f"Уверенность: {result.diagnosis.confidence:.2f}")
        if result.diagnosis.hypotheses:
            typer.echo("Гипотезы:")
            for hypothesis in result.diagnosis.hypotheses:
                typer.echo(f"  - {hypothesis}")
    if result.planned:
        typer.echo("Действия:")
        for item in result.planned:
            typer.echo(
                f"  [{item.decision.effect.value}] {item.action.kind.value} "
                f"{item.action.tool} -> {item.action.target}: "
                f"{item.action.description} ({item.decision.reason})"
            )
    if result.executed:
        typer.echo("Выполнено:")
        for item, tool_result in result.executed:
            mark = "OK" if tool_result.ok else "FAIL"
            typer.echo(f"  {mark} {item.action.tool}: {tool_result.output or tool_result.error}")


@app.command()
def demo(
    audit_path: Path = typer.Option(
        Path("audit-demo.jsonl"),
        "--audit",
        help="Путь к журналу аудита демонстрационного запуска.",
    ),
) -> None:
    """Демонстрационный прогон без Kubernetes, Prometheus и внешних LLM."""

    settings = Settings.from_env()
    settings.llm_provider = "demo"
    settings.audit_path = audit_path
    agent = build_agent(settings)

    incident = Incident.create(
        title="Рост ошибок 5xx после выката payments-api",
        service="payments-api",
        namespace="staging",
        severity="critical",
        description=(
            "После rollout доля ответов 5xx выросла до 18%, p95 latency — 2,4 с. "
            "Часть pod'ов не проходит readiness probe."
        ),
        labels={"pipeline_id": "1042"},
    )
    result = agent.diagnose(incident)
    _print_result(result)

    if result.needs_approval:
        action_ids = [str(item.action.id) for item in result.allowed_actions]
        typer.echo(
            "Требуется подтверждение оператора; подтверждаем read-only и безопасные действия."
        )
        agent.approve(
            result,
            action_ids,
            approver="demo-operator",
            comment="демонстрационное подтверждение",
        )
        _print_result(result)

    agent.audit.verify()
    typer.echo(f"Журнал аудита проверен: {audit_path}")


@app.command()
def diagnose(
    service: str = typer.Option(..., "--service", help="Имя сервиса."),
    namespace: str = typer.Option("staging", "--namespace", help="Namespace инцидента."),
    title: str = typer.Option("Деградация сервиса", "--title", help="Заголовок инцидента."),
    description: str = typer.Option(
        "Рост ошибок и задержек",
        "--description",
        help="Описание инцидента.",
    ),
    audit_path: Path = typer.Option(Path("audit.jsonl"), "--audit"),
) -> None:
    """Диагностика инцидента через настроенные адаптеры и LLM."""

    settings = Settings.from_env()
    settings.audit_path = audit_path
    agent = build_agent(settings)
    incident = Incident.create(
        title=title,
        service=service,
        namespace=namespace,
        severity="warning",
        description=description,
    )
    result = agent.diagnose(incident)
    _print_result(result)


@app.command("verify-audit")
def verify_audit(
    path: Path = typer.Argument(Path("audit.jsonl"), help="Путь к JSONL-журналу."),
) -> None:
    """Проверяет целостность цепочки хешей журнала аудита."""

    if not path.is_file():
        typer.echo(f"ОШИБКА: журнал аудита не найден: {path}", err=True)
        raise typer.Exit(code=1)

    try:
        AuditLog(path).verify()
    except (AuditIntegrityError, FileNotFoundError) as exc:
        typer.echo(f"ОШИБКА: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo("Журнал аудита корректен")


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", "--host"),
    port: int = typer.Option(8000, "--port"),
) -> None:
    """Запускает HTTP API (uvicorn)."""

    import uvicorn

    from devops_agent.api.app import create_app

    uvicorn.run(create_app(), host=host, port=port)


if __name__ == "__main__":  # pragma: no cover
    app()
