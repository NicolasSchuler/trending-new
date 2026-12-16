# Local verification and helper tasks for trending-new.

# Run the offline verification gate (tests, lint, format, types, lock).
check:
    uv run pytest
    uv run ruff check
    uv run ruff format --check
    uv run pyrefly check
    uv lock --check

# Run the verification gate with branch coverage (matches the Python 3.11 CI job).
check-cov:
    uv run coverage run -m pytest -v
    uv run coverage report --show-missing
    uv run ruff check
    uv run ruff format --check
    uv run pyrefly check
    uv lock --check

# Run opt-in live smoke tests against GitHub Trending and Best GitHub Repos (uses --peek and temp state).
live:
    NETRC=/dev/null TRENDING_NEW_LIVE=1 uv run pytest tests/test_live.py

# Redraw docs/demo.svg from docs/demo.py (verify invented owners first; see CONTRIBUTING.md).
demo:
    uv run python docs/demo.py docs/demo.svg
