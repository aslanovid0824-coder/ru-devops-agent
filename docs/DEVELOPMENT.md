# Разработка

## 1. Требования

- Python 3.11+;
- pip и venv;
- Docker (опционально, для контейнерной проверки);
- доступ к Kubernetes, Prometheus, GitLab и LLM — только для интеграционных прогонов,
  для demo и тестов не требуется.

## 2. Первичная настройка

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# Linux/macOS
source .venv/bin/activate

pip install -e ".[dev]"
cp .env.example .env
```

Заполните `.env` только при работе с реальной инфраструктурой. Файл исключён из git.

## 3. Команды

| Команда | Назначение |
| --- | --- |
| `devops-agent demo` | демонстрационный прогон без внешних сервисов |
| `devops-agent diagnose ...` | диагностика через настроенные адаптеры |
| `devops-agent serve` | HTTP API на 127.0.0.1:8000 |
| `devops-agent verify-audit <path>` | проверка цепочки аудита |
| `pytest` | все тесты |
| `pytest tests/test_agent.py -q` | отдельный модуль |
| `pytest --cov=devops_agent --cov-report=term-missing` | покрытие |
| `ruff check .` | линтер |
| `ruff format .` | форматирование |
| `mypy src` | строгая типизация |
| `make check` | lint + format check + mypy + pytest |

На Windows `make` доступен через WSL/Git Bash; те же команды можно выполнять напрямую.

## 4. Структура пакета

```text
src/devops_agent/
  adapters/       инфраструктурные клиенты и ToolBox
  api/            FastAPI-приложение
  audit/          журнал аудита
  llm/            клиенты LLM, промпты, парсинг
  orchestrator/   state machine, агент, исполнитель
  policy/         движок политик
  rag/            эмбеддинги, retriever, хранилища
tests/            pytest
```

Правила:

- доменный слой не импортирует FastAPI, httpx и клиентов LLM;
- адаптеры не содержат бизнес-логики политик;
- оркестратор не вызывает инфраструктуру напрямую — только через `ToolBox`;
- секреты не попадают в код, тесты и аудит;
- новые публичные функции и классы аннотируются типами.

## 5. Добавление инструмента

1. Добавьте метод в соответствующий адаптер (без произвольных команд).
2. Зарегистрируйте имя инструмента в `ToolBox._execute`.
3. Добавьте правило в `policies/default.yaml` (allow/deny/approval).
4. Напишите тест с `httpx.MockTransport` или fake-адаптером.
5. Обновите `docs/ARCHITECTURE.md` и CHANGELOG.

## 6. Тесты

- `tests/test_domain.py` — инварианты моделей;
- `tests/test_policy.py` — правила и повышение риска;
- `tests/test_audit.py` — цепочка хешей и обнаружение подмены;
- `tests/test_state_machine.py` — допустимые и недопустимые переходы;
- `tests/test_llm_clients.py` — OAuth и HTTP-ошибки на MockTransport;
- `tests/test_prompts.py` — разбор ответа модели и ограничения;
- `tests/test_adapters.py` — Kubernetes, Prometheus, GitLab, ToolBox;
- `tests/test_agent.py` — сценарии диагностики, approve, reject, deny;
- `tests/test_api.py` — жизненный цикл инцидента через HTTP;
- `tests/test_cli.py` — demo и проверка аудита;
- `tests/test_rag.py` — поиск по runbook-ам.

Тесты не должны обращаться к сети и реальным кластерам. Для HTTP используется
`httpx.MockTransport`, для инфраструктуры — fake-классы.

## 7. Git-процесс

Проект индивидуальный, но история ведётся по feature-веткам с merge-коммитами и
ревью научного руководителя:

```text
main
 ├── feature/domain-models
 ├── feature/policy-engine
 ├── feature/llm-gateway
 ├── feature/k8s-adapter
 ├── feature/orchestrator
 ├── feature/api-cli
 ├── feature/audit
 └── feature/tests-ci
```

Правила:

- сообщение коммита: `тип(область): краткое описание` (`feat`, `fix`, `test`, `docs`,
  `chore`, `refactor`);
- один коммит — одно логическое изменение;
- merge в `main` только после прохождения `make check`;
- изменения политик и безопасности сопровождаются записью в CHANGELOG.

## 8. Релизы

1. Обновите версию в `pyproject.toml` и `src/devops_agent/__init__.py`.
2. Обновите CHANGELOG.
3. Прогоните `make check`.
4. Соберите Docker-образ и проверьте `/healthz`.
5. Поставьте тег `vX.Y.Z`.
