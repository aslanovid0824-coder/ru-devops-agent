# ru-devops-agent

Автономный специализированный DevOps/SRE-агент на российских больших языковых моделях
(GigaChat, YandexGPT) с поддержкой on-prem-развёртывания, детерминированными политиками
безопасности, обязательным подтверждением изменяющих действий и журналом аудита с
криптографической цепочкой SHA-256.

**Статус:** промежуточный инкремент (MVP, контрольная точка 2.1.2). Реализованы
диагностический цикл, слой политик, approval-gate, аудит, HTTP API, CLI и адаптеры
Kubernetes / Prometheus / GitLab. Production-функции (полноценный RAG на pgvector,
интеграция с мессенджерами, многошаговое планирование) вынесены в дорожную карту.

## Содержание

- [Задача](#задача)
- [Что уже реализовано](#что-уже-реализовано)
- [Архитектура](#архитектура)
- [Модель безопасности](#модель-безопасности)
- [Быстрый старт](#быстрый-старт)
- [Конфигурация](#конфигурация)
- [HTTP API](#http-api)
- [Структура репозитория](#структура-репозитория)
- [Тестирование и качество кода](#тестирование-и-качество-кода)
- [Docker](#docker)
- [Дорожная карта](#дорожная-карта)
- [Проект и авторство](#проект-и-авторство)
- [Лицензия](#лицензия)

## Задача

Дежурный инженер тратит значительную часть времени на первичную диагностику инцидентов:
сбор логов, событий Kubernetes, метрик Prometheus и статусов CI/CD. Существующие ассистенты
либо не имеют доступа к инфраструктуре, либо предлагают опасные команды без проверки и
подтверждения. Кроме того, зарубежные SaaS-решения неприменимы в контурах с требованиями
к локализации данных.

Цель проекта — исследовать и реализовать автономного агента, который:

1. собирает read-only контекст инцидента из инфраструктурных API;
2. формирует диагностику и план действий с помощью российской LLM;
3. проверяет каждое действие формальной политикой, а не доверием к модели;
4. выполняет изменения только после подтверждения человеком и успешного dry-run;
5. фиксирует все шаги в неизменяемом журнале аудита.

## Что уже реализовано

| Слой | Возможности |
| --- | --- |
| Доменные модели | `Incident`, `Diagnosis`, `Action`, `Approval`, `AuditEvent`, уровни риска и состояния жизненного цикла |
| Оркестратор | конечный автомат инцидента, сбор контекста, диагностика, планирование, approval-gate, выполнение |
| LLM-шлюз | единый интерфейс `LLMClient`; клиенты GigaChat и YandexGPT на `httpx`; детерминированный mock для demo и тестов |
| Политики | YAML-правила allow / deny / require_approval, проверка namespace, инструментов, риска и обратимости |
| Инструменты | Kubernetes API (pods, events, logs, rollout restart с server-side dry-run), Prometheus (instant/range/alerts), GitLab CI (pipeline, jobs, log, retry) |
| Аудит | append-only JSONL, цепочка SHA-256, команда и endpoint проверки целостности |
| RAG | локальный индекс runbook-ов (feature hashing), опциональное хранилище PostgreSQL + pgvector |
| Интерфейсы | CLI на Typer (`demo`, `diagnose`, `serve`, `verify-audit`), FastAPI (`/api/v1/incidents`, approve/reject, `/healthz`, `/api/v1/audit/verify`) |
| Качество | 65 модульных и интеграционных тестов, `ruff`, `mypy --strict`, CI для GitHub Actions и GitLab CI |

## Архитектура

```text
                 ┌──────────────────────────────────────────────┐
   инцидент ───▶ │                DevOpsAgent                   │
 (API / CLI)     │  state machine → context → LLM → plan        │
                 └───────┬──────────────┬───────────────┬───────┘
                         │              │               │
                 ┌───────▼──────┐ ┌─────▼───────┐ ┌─────▼───────┐
                 │ PolicyEngine │ │  Retriever  │ │  AuditLog   │
                 │ allow/deny/  │ │  runbooks   │ │ JSONL +     │
                 │ approval     │ │  (RAG)      │ │ SHA-256     │
                 └───────┬──────┘ └─────────────┘ └─────────────┘
                         │ решение по каждому действию
                 ┌───────▼──────────────────────────────────────┐
                 │              ActionExecutor                  │
                 │  запрет destroy → dry-run → выполнение       │
                 └───────┬──────────────────────────────────────┘
                         │
                 ┌───────▼──────────────────────────────────────┐
                 │                  ToolBox                     │
                 │  Kubernetes │ Prometheus │ GitLab │ Mock     │
                 └──────────────────────────────────────────────┘
```

Ключевой принцип: **модель предлагает — политика решает — человек подтверждает —
исполнитель выполняет**. LLM не имеет прямого доступа к инфраструктуре и не может
расширить свои полномочия через промпт.

Подробнее: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Модель безопасности

- **Запрет необратимых действий.** `destroy` и необратимые `mutate` блокируются
  исполнителем даже при наличии подтверждения.
- **Детерминированные политики.** Правила описаны в YAML и не зависят от ответа модели;
  первое совпавшее правило определяет решение, отсутствие правила — запрет.
- **Ограничение пространства.** Разрешены только namespace из
  `DEVOPS_AGENT_ALLOWED_NAMESPACES` (по умолчанию `staging,demo`); production-цели
  запрещены отдельным правилом.
- **Обязательный dry-run.** Изменяющие действия с поддержкой dry-run сначала проверяются
  Kubernetes-ом (`dryRun=All`), и только затем выполняются.
- **Approval-gate.** Любое изменение требует явного подтверждения оператора; API не
  позволяет обойти этот шаг.
- **Аудит.** Каждое событие содержит sequence, timestamp, actor, payload, previous_hash и
  hash; изменение любой строки обнаруживается при проверке цепочки.
- **Секреты.** Токены передаются только через переменные окружения, `.env` исключён из git.

Подробнее: [docs/SECURITY.md](docs/SECURITY.md).

## Быстрый старт

Требования: Python 3.11+ (проект проверен на 3.14), pip.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate

pip install -e ".[dev]"
```

Демонстрационный прогон не требует Kubernetes, Prometheus и ключей LLM:

```bash
devops-agent demo --audit audit-demo.jsonl
devops-agent verify-audit audit-demo.jsonl
```

Запуск HTTP API:

```bash
devops-agent serve --host 127.0.0.1 --port 8000
# документация: http://127.0.0.1:8000/docs
```

Диагностика через настроенные адаптеры:

```bash
export DEVOPS_AGENT_LLM_PROVIDER=gigachat   # или yandex / auto
export GIGACHAT_CLIENT_ID=...
export GIGACHAT_CLIENT_SECRET=...
export KUBERNETES_API_URL=https://k8s.example
export KUBERNETES_TOKEN=...
export PROMETHEUS_URL=https://prometheus.example

devops-agent diagnose --service payments-api --namespace staging \
  --title "Рост ошибок 5xx" --description "После rollout доля 5xx выросла до 18%"
```

## Конфигурация

Все параметры читаются из переменных окружения (см. [.env.example](.env.example)).

| Переменная | Назначение | По умолчанию |
| --- | --- | --- |
| `DEVOPS_AGENT_LLM_PROVIDER` | `demo`, `gigachat`, `yandex`, `auto` | `demo` |
| `DEVOPS_AGENT_POLICY_PATH` | путь к YAML-политике | `policies/default.yaml` |
| `DEVOPS_AGENT_AUDIT_PATH` | путь к JSONL-журналу | `audit.jsonl` |
| `DEVOPS_AGENT_ALLOWED_NAMESPACES` | разрешённые namespace через запятую | `staging,demo` |
| `DEVOPS_AGENT_MAX_STEPS` | максимум действий в плане | `12` |
| `KUBERNETES_API_URL`, `KUBERNETES_TOKEN` | доступ к Kubernetes API | — |
| `KUBERNETES_VERIFY` | проверка TLS-сертификата | `true` |
| `PROMETHEUS_URL` | базовый URL Prometheus | — |
| `GITLAB_URL`, `GITLAB_TOKEN`, `GITLAB_PROJECT_ID` | доступ к GitLab CI | `https://gitlab.com` |
| `GIGACHAT_CLIENT_ID`, `GIGACHAT_CLIENT_SECRET` | OAuth GigaChat | — |
| `GIGACHAT_SCOPE`, `GIGACHAT_MODEL` | параметры GigaChat | `GIGACHAT_API_PERS`, `GigaChat-2-Max` |
| `YANDEX_API_KEY`, `YANDEX_FOLDER_ID` | доступ к Yandex AI Studio | — |
| `YANDEX_MODEL` | модель YandexGPT | `yandexgpt-5-pro` |

Если адаптеры не настроены, приложение автоматически переходит в mock-режим: это позволяет
воспроизводить демонстрацию и тесты без инфраструктуры.

## HTTP API

| Метод | Путь | Назначение |
| --- | --- | --- |
| `GET` | `/healthz` | состояние, LLM и список адаптеров |
| `POST` | `/api/v1/incidents` | принять инцидент и выполнить диагностику |
| `GET` | `/api/v1/incidents/{id}` | получить результат |
| `POST` | `/api/v1/incidents/{id}/approve` | подтвердить и выполнить действия |
| `POST` | `/api/v1/incidents/{id}/reject` | отклонить план |
| `GET` | `/api/v1/audit/verify` | проверить целостность журнала |

Пример:

```bash
curl -s -X POST http://127.0.0.1:8000/api/v1/incidents \
  -H "Content-Type: application/json" \
  -d @examples/incident-payments.json
```

## Структура репозитория

```text
src/devops_agent/
  domain.py              доменные модели и инварианты
  config.py              настройки из окружения
  bootstrap.py           сборка приложения (LLM, политика, адаптеры, RAG)
  cli.py                 CLI на Typer
  api/app.py             FastAPI-слой
  audit/log.py           JSONL-аудит и проверка цепочки
  policy/engine.py       движок политик
  orchestrator/          state machine, агент, исполнитель
  adapters/              Kubernetes, Prometheus, GitLab, mock, ToolBox
  llm/                   GigaChat, YandexGPT, mock, промпты и парсинг
  rag/                   эмбеддинги, retriever, in-memory и pgvector
tests/                   pytest: unit + integration
policies/default.yaml    политика безопасности по умолчанию
docs/                    архитектура, безопасность, ADR, разработка
examples/                примеры запросов и конфигураций
```

## Тестирование и качество кода

```bash
pytest                       # 65 тестов
ruff check .                 # линтер
ruff format --check .        # форматирование
mypy src                     # строгая типизация
```

Покрытие:

```bash
pytest --cov=devops_agent --cov-report=term-missing
```

CI-конфигурации: [.github/workflows/ci.yml](.github/workflows/ci.yml) и
[.gitlab-ci.yml](.gitlab-ci.yml).

## Docker

```bash
docker build -t ru-devops-agent:0.1.0 .
docker run --rm -p 8000:8000 \
  -e DEVOPS_AGENT_LLM_PROVIDER=demo \
  -v "$PWD/data:/app/data" \
  ru-devops-agent:0.1.0
```

`docker compose up --build` поднимает агента в demo-режиме и PostgreSQL с pgvector для
будущего RAG-контура.

## Дорожная карта

- **MVP (текущий инкремент):** диагностика, политики, approval-gate, аудит, API, CLI,
  адаптеры, тесты.
- **Далее:** pgvector-индекс runbook-ов и инцидентов, уведомления в Telegram/Mattermost,
  многошаговый план с проверкой результата, метрики Prometheus для самого агента,
  ролевая модель доступа, интеграция с GitLab MR и Argo CD.
- **Исследовательская часть:** сравнение GigaChat и YandexGPT на наборе инцидентов,
  оценка качества диагностики и безопасности планов.

Подробнее: [docs/ROADMAP.md](docs/ROADMAP.md).

## Проект и авторство

- **Организация:** Предуниверситарий НИЯУ МИФИ (Лицей 1511)
- **Исполнитель:** Асланов Иван Дмитриевич, [@Ivprog](https://t.me/Ivprog)
- **Научный руководитель:** Плотников Андрей Дмитриевич, [@corginer](https://t.me/corginer)
- **Этап:** 2.1.2 — промежуточные материалы, контрольная точка 1
- **Учебный год:** 2026/2027

## Лицензия

MIT. См. [LICENSE](LICENSE).
