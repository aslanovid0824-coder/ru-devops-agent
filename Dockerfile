# syntax=docker/dockerfile:1.7

FROM python:3.12-slim AS builder

WORKDIR /build
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip wheel --no-cache-dir --no-deps --wheel-dir /dist .

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN useradd --create-home --uid 10001 agent

WORKDIR /app
COPY --from=builder /dist/*.whl /tmp/
RUN pip install /tmp/*.whl && rm -f /tmp/*.whl

COPY policies ./policies
RUN mkdir -p /app/data && chown -R agent:agent /app

USER agent

ENV DEVOPS_AGENT_LLM_PROVIDER=demo \
    DEVOPS_AGENT_POLICY_PATH=/app/policies/default.yaml \
    DEVOPS_AGENT_AUDIT_PATH=/app/data/audit.jsonl \
    DEVOPS_AGENT_ALLOWED_NAMESPACES=staging,demo

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3)"]

CMD ["devops-agent", "serve", "--host", "0.0.0.0", "--port", "8000"]
