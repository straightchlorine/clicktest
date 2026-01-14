.PHONY: install dev test lint format typecheck clean help

help:
	@echo "Computer Use Backend - Available Commands"
	@echo ""
	@echo "Setup:"
	@echo "  make install        Install dependencies"
	@echo "  make dev            Run development server"
	@echo ""
	@echo "Quality:"
	@echo "  make lint           Run ruff linter"
	@echo "  make format         Format code with ruff"
	@echo "  make typecheck      Run pyright type checker"
	@echo "  make test           Run tests with pytest"
	@echo ""
	@echo "Cleanup:"
	@echo "  make clean          Remove Python cache and artifacts"

install:
	pip install -e ".[dev]"

dev:
	python run.py

test:
	pytest -v

lint:
	ruff check app/

format:
	ruff format app/

typecheck:
	pyright

clean:
	find . -type d -name __pycache__ -exec rm -rf {} +
	find . -type f -name "*.pyc" -delete
	find . -type f -name "*.pyo" -delete
	rm -rf .pytest_cache .ruff_cache .pyright
	rm -f computer_use.db
