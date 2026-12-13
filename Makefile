.PHONY: help lint format format-check typecheck test check

help:
	@echo "Available targets:"
	@echo "  lint          Run ruff linter"
	@echo "  format        Format code with ruff"
	@echo "  format-check  Check formatting with ruff"
	@echo "  typecheck     Run mypy type checker"
	@echo "  test          Run pytest on tests/test_gate.py"
	@echo "  check         Run lint, format-check, typecheck, and test"

lint:
	uv run ruff check src tests scripts

format:
	uv run ruff format src tests scripts

format-check:
	uv run ruff format --check src tests scripts

typecheck:
	uv run mypy src tests scripts

test:
	uv run pytest tests --ignore=tests/quality

check: lint format-check typecheck test
