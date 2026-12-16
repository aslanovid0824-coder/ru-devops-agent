# Документация

| Документ | Содержание |
| --- | --- |
| [ARCHITECTURE.md](ARCHITECTURE.md) | слои, поток инцидента, состояния, контракты, ограничения |
| [SECURITY.md](SECURITY.md) | модель угроз, политики, approval-gate, аудит, секреты |
| [DEVELOPMENT.md](DEVELOPMENT.md) | локальная среда, команды, тесты, git-процесс |
| [ROADMAP.md](ROADMAP.md) | итерации развития и критерии готовности |
| [adr/](adr/) | архитектурные решения и их обоснование |

Основные команды:

```bash
devops-agent demo                 # демонстрация без инфраструктуры
devops-agent serve                # HTTP API
pytest                            # тесты
ruff check . && mypy src          # качество кода
```
