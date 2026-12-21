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

# Run the checkout with a history of its own in .scratch, as in `just run daily --peek`.
[no-exit-message]
[positional-arguments]
run *arguments:
    @XDG_DATA_HOME={{ quote(justfile_directory() / ".scratch") }} uv run trending-new "$@"

# Empty the history that `just run` uses.
reset:
    rm -rf .scratch

# Run opt-in live smoke tests against GitHub Trending and Best GitHub Repos (uses --peek and temp state).
live:
    TRENDING_NEW_LIVE=1 uv run pytest tests/test_live.py

# Save the outputs that tests/test_snapshots.py compares with; read the difference afterwards.
snapshots:
    TRENDING_NEW_UPDATE_SNAPSHOTS=1 uv run pytest tests/test_snapshots.py

# Write docs/options.md from the command grammar.
options:
    uv run python docs/options.py docs/options.md

# Redraw docs/demo.svg from docs/demo.py (verify invented owners first; see CONTRIBUTING.md).
demo:
    uv run python docs/demo.py docs/demo.svg
