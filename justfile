set fallback

sync:
	uv sync

run:
	PERFECTCREW_ROOT="{{justfile_directory()}}" swift run --package-path macos PerfectCrewApp

web:
	uv run perfectcrew --open

[positional-arguments]
@test *args='':
	uv run pytest $@

test-failed:
	uv run pytest --lf

lint:
	uv run ruff check perfectcrew tests scripts
	uv run ruff format --check perfectcrew tests scripts
	uv run ty check perfectcrew tests scripts
	uv run python scripts/check_private_symbols.py
