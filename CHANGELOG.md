# Changelog

Все значимые изменения проекта фиксируются в этом файле.
Формат основан на [Keep a Changelog](https://keepachangelog.com/ru/1.1.0/),
версии — по [Semantic Versioning](https://semver.org/lang/ru/).

## [0.1.0] — 2026-11-15

### Added

- доменные модели инцидента, диагноза, действия, согласования и события аудита;
- конечный автомат жизненного цикла инцидента с явными переходами;
- шлюз к российским LLM: GigaChat, YandexGPT и детерминированный mock;
- промпт диагностики, строгий разбор JSON-ответа и ограничение числа действий;
- YAML-политики allow / deny / require_approval с проверкой namespace, инструментов,
  риска и обратимости;
- approval-gate: подтверждение и отклонение плана, подтверждение подмножества действий;
- исполнитель с запретом destroy и необратимых изменений, обязательным dry-run;
- адаптеры Kubernetes, Prometheus и GitLab на httpx;
- инструментальный слой ToolBox и mock-инструменты для demo;
- append-only журнал аудита JSONL с цепочкой SHA-256 и проверкой целостности;
- локальный RAG-индекс runbook-ов и опциональное хранилище PostgreSQL + pgvector;
- CLI на Typer: `demo`, `diagnose`, `serve`, `verify-audit`;
- HTTP API на FastAPI: инциденты, approve/reject, healthz, проверка аудита;
- 65 модульных и интеграционных тестов;
- конфигурации CI для GitHub Actions и GitLab CI;
- Dockerfile, docker-compose, Makefile;
- документация: архитектура, безопасность, разработка, дорожная карта, ADR.

### Security

- запрет production-целей и destructive-инструментов;
- принудительная подстановка namespace инцидента при выполнении;
- секреты только через переменные окружения.

[0.1.0]: https://example.invalid/ru-devops-agent/releases/tag/v0.1.0
