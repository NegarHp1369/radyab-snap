.PHONY: setup install db migrate seed reset-demo api web test test-api test-web check format

setup: install db migrate

install:
	cd backend && uv sync --locked
	cd frontend && npm ci

db:
	docker compose up -d --wait db test-db

migrate:
	cd backend && uv run --locked alembic upgrade head

seed:
	cd backend && uv run --locked python -m app.seed

reset-demo:
	cd backend && uv run --locked python -m app.seed --reset

api:
	cd backend && uv run --locked uvicorn app.main:app --reload

web:
	cd frontend && npm run dev

test-api:
	cd backend && uv run --locked python check.py

test-web:
	cd frontend && npm test

test: test-api test-web
	python3 -m unittest discover -s deploy

check:
	cd backend && uv run --locked ruff check . && uv run --locked ruff format --check .
	cd backend && uv run --locked ruff check ../deploy && uv run --locked ruff format --check ../deploy
	cd frontend && npm run lint && npm run build
	$(MAKE) test

format:
	cd backend && uv run --locked ruff check --fix . && uv run --locked ruff format . ../deploy
	cd frontend && npm run format
