from __future__ import annotations

from pathlib import Path

from devops_agent.bootstrap import build_llm
from devops_agent.config import Settings


def test_build_llm_local_provider() -> None:
    settings = Settings(
        llm_provider="local",
        local_llm_base_url="http://localhost:11434/v1",
        local_llm_model="qwen2.5:7b-instruct",
    )
    client = build_llm(settings)
    assert client.name == "local"
    assert client.model == "qwen2.5:7b-instruct"


def test_build_llm_auto_uses_local_when_model_configured() -> None:
    settings = Settings(
        llm_provider="auto",
        local_llm_base_url="http://localhost:11434/v1",
        local_llm_model="local-model",
    )
    client = build_llm(settings)
    assert client.name == "local"


def test_build_llm_auto_falls_back_to_mock(tmp_path: Path) -> None:
    # no creds, no local model -> mock
    settings = Settings(llm_provider="auto", policy_path=tmp_path / "p.yaml")
    client = build_llm(settings)
    assert client.name == "mock"
