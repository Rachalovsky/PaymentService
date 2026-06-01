.PHONY: help lint test test-e2e up up-build down down-v up-deps logs ps build migrate migrate-docker worker

.DEFAULT_GOAL := help

POETRY := poetry run
RUFF_PATHS := src tests alembic
COMPOSE := docker-compose

help:
	@echo "Payment Service — доступные команды:"
	@echo ""
	@echo "  Локальная разработка:"
	@echo "    make lint      ruff check + format"
	@echo "    make test      pytest без e2e (нужен postgres: make up-deps)"
	@echo "    make test-e2e  e2e smoke (нужен make up: api + worker + rabbitmq)"
	@echo "    make migrate   alembic upgrade head"
	@echo "    make worker    outbox publisher + RabbitMQ (нужны postgres, rabbitmq)"
	@echo ""
	@echo "  Docker Compose:"
	@echo "    make up-build  собрать образы и поднять весь стек (рекомендуется)"
	@echo "    make up        поднять стек (без пересборки)"
	@echo "    make up-deps   только postgres + rabbitmq (для тестов / локального API)"
	@echo "    make down      остановить контейнеры"
	@echo "    make down-v    остановить и удалить volumes"
	@echo "    make build     пересобрать образы api, worker, init_db"
	@echo "    make ps        статус контейнеров"
	@echo "    make logs      логи всех сервисов (follow)"
	@echo ""
	@echo "    make help      эта справка"

lint:
	$(POETRY) ruff check $(RUFF_PATHS) --fix
	$(POETRY) ruff format $(RUFF_PATHS)

test:
	$(POETRY) pytest -v

test-e2e:
	$(POETRY) pytest -m e2e -v

migrate:
	$(POETRY) alembic upgrade head

# --- Docker Compose ---

up-build:
	$(COMPOSE) up -d --build

up:
	$(COMPOSE) up -d

down:
	$(COMPOSE) down

down-v:
	$(COMPOSE) down -v

up-deps:
	$(COMPOSE) up -d postgres rabbitmq

build:
	$(COMPOSE) build api worker init_db

migrate-docker:
	$(COMPOSE) run --rm init_db

worker:
	$(POETRY) python -m src.worker.main

ps:
	$(COMPOSE) ps

logs:
	$(COMPOSE) logs -f
