# Примеры

## Демонстрационный прогон

```bash
devops-agent demo --audit audit-demo.jsonl
devops-agent verify-audit audit-demo.jsonl
```

## HTTP API

Запустите сервер:

```bash
devops-agent serve --port 8000
```

Создайте инцидент:

```bash
curl -s -X POST http://127.0.0.1:8000/api/v1/incidents \
  -H "Content-Type: application/json" \
  -d @examples/incident-payments.json
```

В ответе будет `id`, диагноз, действия и признак `requires_approval`. Подтвердите
безопасные действия:

```bash
curl -s -X POST http://127.0.0.1:8000/api/v1/incidents/<id>/approve \
  -H "Content-Type: application/json" \
  -d '{"approver": "operator", "comment": "подтверждено в окне изменений"}'
```

Проверьте аудит:

```bash
curl -s http://127.0.0.1:8000/api/v1/audit/verify
```

## Инцидент из GitLab

```bash
curl -s -X POST http://127.0.0.1:8000/api/v1/incidents \
  -H "Content-Type: application/json" \
  -d @examples/incident-gitlab.json
```

Для реального GitLab задайте `GITLAB_URL`, `GITLAB_TOKEN`, `GITLAB_PROJECT_ID` и
`DEVOPS_AGENT_LLM_PROVIDER` (например, `gigachat` или `yandex`).
