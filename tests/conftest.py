"""Общие фикстуры тестов."""

from __future__ import annotations

from pathlib import Path

import pytest

from devops_agent.adapters.mock import MockToolBox
from devops_agent.audit.log import AuditLog
from devops_agent.llm.mock import MockLLMClient
from devops_agent.orchestrator.agent import DevOpsAgent
from devops_agent.policy.engine import PolicyEngine
from devops_agent.rag.embedding import HashingEmbedding
from devops_agent.rag.retriever import Retriever
from devops_agent.rag.store import InMemoryVectorStore

REPO_ROOT = Path(__file__).resolve().parents[1]
POLICY_PATH = REPO_ROOT / "policies" / "default.yaml"


@pytest.fixture
def policy() -> PolicyEngine:
    return PolicyEngine.from_file(POLICY_PATH, allowed_namespaces=("staging", "demo"))


@pytest.fixture
def audit(tmp_path: Path) -> AuditLog:
    return AuditLog(tmp_path / "audit.jsonl")


@pytest.fixture
def toolbox() -> MockToolBox:
    return MockToolBox()


@pytest.fixture
def retriever() -> Retriever:
    store = InMemoryVectorStore(HashingEmbedding(dimensions=128))
    retriever = Retriever(store, top_k=3)
    retriever.add_texts(
        [
            "rollout restart deployment when readiness probe fails",
            "database backup and restore procedure",
        ],
        source="runbook",
    )
    return retriever


@pytest.fixture
def agent(policy: PolicyEngine, audit: AuditLog, toolbox: MockToolBox) -> DevOpsAgent:
    return DevOpsAgent(
        llm=MockLLMClient(),
        policy=policy,
        audit=audit,
        toolbox=toolbox,
        retriever=None,
    )
