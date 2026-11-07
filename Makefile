.PHONY: install migrate test lint fmt check run
install:
	pip install -r requirements/dev.txt
migrate:
	python manage.py migrate
makemigrations:
	python manage.py makemigrations
test:
	pytest -q

# The same suite against PostgreSQL, with pgvector. This is the one that matters before a
# release: SQLite cannot express the vector column, the HNSW index, or a real constraint.
test-pg:
	SALAAR_PG=1 pytest -q --ds=config.settings.postgres_test

# Both, in order. CI should run exactly this.
test-all: test test-pg
lint:
	ruff check .
fmt:
	ruff format .
check: lint
	python manage.py check --settings=config.settings.test
	pytest -q
run:
	python manage.py runserver

# The number, with a date. Run this before any release.
evals:
	python3 evals/run.py

# Regenerate the labelled sets after editing build_sets.py.
evals-build:
	python3 evals/build_sets.py

# A demo account with documents, a conversation and check-in cards, so every screen has
# something in it. Sign in as demo@salaar.local / demo-password-123
demo:
	python3 manage.py seed_demo

# Fold yesterday's runs into the daily stat table. Runs nightly in production.
usage-rollup:
	python3 manage.py shell -c "from apps.ops.usage import rollup; print(rollup())"

# One real call per Sarvam capability. Needs SARVAM_API_KEY. Exits non-zero on failure,
# so it can gate a deploy.
verify-sarvam:
	python3 manage.py verify_sarvam

# Is it working right now? 503 when failing, so a monitor can treat it as down.
ops-health:
	curl -sS http://localhost:8000/v1/ops/health | python3 -m json.tool

# Run the alerting rules once, without waiting for the scheduler.
ops-alerts:
	python3 manage.py shell -c "from apps.ops.alerts import evaluate; print(evaluate())"

# Is this installation complete and current? Run this first when a screen is missing.
doctor:
	python3 manage.py doctor
