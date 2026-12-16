.PHONY: install demo test lint format typecheck check api docker-build docker-run clean

install:
	python -m pip install -e ".[dev]"

demo:
	devops-agent demo --audit audit-demo.jsonl

test:
	pytest

lint:
	ruff check .

format:
	ruff format .

typecheck:
	mypy src

check: lint
	ruff format --check .
	mypy src
	pytest

api:
	devops-agent serve --host 127.0.0.1 --port 8000

docker-build:
	docker build -t ru-devops-agent:0.1.0 .

docker-run:
	docker run --rm -p 8000:8000 -v "$(CURDIR)/data:/app/data" ru-devops-agent:0.1.0

clean:
	rm -rf .pytest_cache .mypy_cache .ruff_cache htmlcov .coverage dist build
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
