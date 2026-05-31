.PHONY: help lint test

.DEFAULT_GOAL := help

POETRY := poetry run
RUFF_PATHS := src tests alembic

help:
	@echo "Payment Service — доступные команды:"
	@echo ""
	@echo "  make lint   Линтер + форматтер (ruff check --fix, ruff format)"
	@echo "              Пути: $(RUFF_PATHS)"
	@echo ""
	@echo "  make test   Интеграционные тесты API (нужен postgres: docker compose up -d postgres)"
	@echo ""
	@echo "  make help   Показать эту справку"

# Линтер и форматтер: импорты, стиль, автоисправление
lint:
	$(POETRY) ruff check $(RUFF_PATHS) --fix
	$(POETRY) ruff format $(RUFF_PATHS)

test:
	$(POETRY) pytest -v
