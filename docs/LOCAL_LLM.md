# Подключение локальной нейросети (LLM)

Этот проект уже умеет работать с локальной моделью **без скачивания модели внутри кода**.
Код подключается к уже запущенному локальному серверу модели по OpenAI-совместимому API.

Это значит: вы скачиваете и запускаете модель отдельно (Ollama / vLLM / llama.cpp / LM Studio),
а `devops-agent` просто отправляет туда запросы.

## Что уже сделано в коде

- Добавлен клиент: `src/devops_agent/llm/local.py` (`LocalLLMClient`).
- Добавлены настройки в `src/devops_agent/config.py`:
  - `LOCAL_LLM_BASE_URL` (по умолчанию `http://localhost:11434/v1`)
  - `LOCAL_LLM_MODEL`
  - `LOCAL_LLM_API_KEY` (необязательно)
  - `LOCAL_LLM_TIMEOUT_SECONDS` (по умолчанию `120`)
- `DEVOPS_AGENT_LLM_PROVIDER=local` (или `ollama`/`vllm`/`llamacpp`/`lmstudio`/`openai-compatible`) включает локальный режим.
- В режиме `auto` локальная модель используется, если указана `LOCAL_LLM_MODEL` и не заданы облачные ключи.
- Формат запроса: OpenAI-compatible `POST /v1/chat/completions` с `messages` (`system/user`) и ответом `choices[0].message.content`.

Важно: агент использует **только текстовую генерацию**. Для него не нужна vision/аудио-модель.
Рекомендуется instruct/chat-модель с хорошим русским языком и следованием JSON-инструкциям.

## Быстрый старт (рекомендуется): Ollama

Ollama — самый простой вариант для Windows.

1. Установите Ollama: https://ollama.com/download
2. Скачайте модель (пример 7B, хороший баланс качества/скорости):

```powershell
ollama pull qwen2.5:7b-instruct
```

3. Проверьте, что сервер отвечает:

```powershell
ollama list
curl http://localhost:11434/v1/models
```

4. Создайте `.env` в папке `devops-agent` (можно скопировать из `.env.example`) и задайте:

```env
DEVOPS_AGENT_LLM_PROVIDER=local
LOCAL_LLM_BASE_URL=http://localhost:11434/v1
LOCAL_LLM_MODEL=qwen2.5:7b-instruct
LOCAL_LLM_TIMEOUT_SECONDS=180
```

5. Запустите диагностику (пример):

```powershell
$env:PYTHONIOENCODING="utf-8"
python -m pip install -e .
devops-agent diagnose --service payments-api --namespace staging --title "Рост 5xx" --description "После выката выросли ошибки 5xx" --audit audit-local.jsonl
devops-agent verify-audit audit-local.jsonl
```

> Если команда `devops-agent` не найдена, используйте `python -m devops_agent.cli ...` или активируйте venv.

## Вариант 2: vLLM (Linux/сервер, OpenAI API)

Подходит, если нужна производительность и серверный запуск.

```bash
pip install vllm
vllm serve Qwen/Qwen2.5-7B-Instruct --host 0.0.0.0 --port 8001
```

`.env`:

```env
DEVOPS_AGENT_LLM_PROVIDER=local
LOCAL_LLM_BASE_URL=http://localhost:8001/v1
LOCAL_LLM_MODEL=Qwen/Qwen2.5-7B-Instruct
```

## Вариант 3: llama.cpp server (GGUF, в т.ч. CPU)

```powershell
llama-server -m C:\models\Qwen2.5-7B-Instruct-Q4_K_M.gguf -c 8192 --host 127.0.0.1 --port 8080
```

`.env`:

```env
DEVOPS_AGENT_LLM_PROVIDER=local
LOCAL_LLM_BASE_URL=http://localhost:8080/v1
LOCAL_LLM_MODEL=local-model
```

(Имя модели для llama.cpp может быть любым; сервер обычно игнорирует его, но поле обязательно.)

## Вариант 4: LM Studio

1. Скачайте модель в LM Studio.
2. Включите **Local Server** (OpenAI compatible).
3. Скопируйте base URL и имя модели из LM Studio.

`.env` (пример):

```env
DEVOPS_AGENT_LLM_PROVIDER=local
LOCAL_LLM_BASE_URL=http://localhost:1234/v1
LOCAL_LLM_MODEL=<имя-модели-как-в-lm-studio>
```

## Как проверить подключение отдельно от агента

Проверка, что сервер модели жив:

```powershell
curl http://localhost:11434/v1/models
```

Проверка генерации (пример для Ollama):

```powershell
curl http://localhost:11434/v1/chat/completions `
  -H "Content-Type: application/json" `
  -d "{\"model\":\"qwen2.5:7b-instruct\",\"messages\":[{\"role\":\"user\",\"content\":\"Ответь одним словом: готово\"}],\"stream\":false}"
```

Если в ответе есть `choices[0].message.content` — агент сможет работать с этим endpoint.

## Как это связано с кодом (для разработки)

Поток такой:

1. `Settings.from_env()` читает `DEVOPS_AGENT_LLM_PROVIDER` и `LOCAL_LLM_*` (`src/devops_agent/config.py`).
2. `build_llm()` создаёт `LocalLLMClient` (`src/devops_agent/bootstrap.py`).
3. `LocalLLMClient.complete()` отправляет `POST {LOCAL_LLM_BASE_URL}/chat/completions` (`src/devops_agent/llm/local.py`).
4. Оркестратор (`DevOpsAgent`) получает текст ответа, парсит JSON-диагноз/план и передаёт действия в PolicyEngine.
5. Опасные действия всё равно блокируются правилами/подтверждением человека — локальная модель не получает прямой доступ к инфраструктуре.

## Важно про безопасность

- Локальная модель **не должна** выполнять команды сама. В этом проекте она только предлагает диагноз/план.
- Даже с локальной моделью сохраняются: PolicyEngine, approval-gate, dry-run, аудит.
- Не направляйте агент в production namespace. По умолчанию разрешены `staging,demo`.
- Не храните токены в коде; используйте `.env` (он в `.gitignore`).

## Типовые проблемы

- `Local LLM request failed ... connection refused` — сервер модели не запущен или другой порт/URL.
- `HTTP 404` — неверный `LOCAL_LLM_BASE_URL` (проверьте, нужен ли суффикс `/v1`).
- `unexpected local LLM response shape` — сервер вернул не OpenAI-compatible формат.
- Модель отвечает мусором/не JSON — выберите instruct-модель лучше по следованию инструкциям, уменьшите temperature (в коде уже 0.0), увеличьте timeout.
- Долго отвечает — уменьшите модель/квантование или увеличьте `LOCAL_LLM_TIMEOUT_SECONDS`.
