.PHONY: up down migrate test lint run check-setup install logs clean

# ── Infrastructure ──────────────────────────────────────────────────────────
up:
	docker compose up -d
	@echo "⏳ Waiting for postgres to be ready..."
	@until docker exec oracle_postgres pg_isready -U oracle -d oracle > /dev/null 2>&1; do sleep 1; done
	@echo "✅ PostgreSQL ready"
	@until docker exec oracle_redis redis-cli ping > /dev/null 2>&1; do sleep 1; done
	@echo "✅ Redis ready"

down:
	docker compose down

logs:
	docker compose logs -f

clean:
	docker compose down -v
	@echo "🗑️  Volumes removed"

# ── Dependencies ─────────────────────────────────────────────────────────────
install:
	uv sync --extra dev

# ── Database ─────────────────────────────────────────────────────────────────
migrate:
	uv run alembic upgrade head

migrate-new:
	@read -p "Migration name: " name; uv run alembic revision --autogenerate -m "$$name"

migrate-down:
	uv run alembic downgrade -1

# ── Run ──────────────────────────────────────────────────────────────────────
run:
	uv run python -m oracle

run-dev:
	uv run python -m oracle --log-level debug

# ── Quality ──────────────────────────────────────────────────────────────────
test:
	uv run pytest -v --cov=oracle --cov-report=term-missing

lint:
	uv run ruff check src/ tests/
	uv run ruff format --check src/ tests/

format:
	uv run ruff format src/ tests/
	uv run ruff check --fix src/ tests/

typecheck:
	uv run mypy src/

# ── Setup validation ─────────────────────────────────────────────────────────
check-setup:
	uv run python scripts/check_setup.py
