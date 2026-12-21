# Agent Guidelines

`trending-new` is a Python `>=3.11.5` CLI managed with `uv`, tested with `pytest` + `coverage`, linted with `ruff`, and type-checked with `pyrefly`. Read `ARCHITECTURE.md` for module boundaries and invariants, and `CONTRIBUTING.md` for contributor/release details.

## Verification & Operational Safety

- **Verification gate (run before finishing):** `just check` (equivalent without `just`: `uv run pytest && uv run ruff check && uv run ruff format --check && uv run pyrefly check && uv lock --check`). Use `just check-cov` to match the Python 3.11 CI branch-coverage run.
- **Protect real user history:** Try the tool with `just run <arguments>`, which keeps its history in the git-ignored `.scratch` (`just reset` empties it). `uv run trending-new` and the root launcher use the real history unless `XDG_DATA_HOME` holds an absolute path; an empty value, as after a failed `mktemp -d`, means the real one.
- **Live smoke check:** After editing `fetch.py` or `parsing.py`, run `just live` (`TRENDING_NEW_LIVE=1 uv run pytest tests/test_live.py`) when network access is available.
- **Launcher compatibility:** Root `trending-new` must stay stdlib-only and Python 3.7-compatible.

## Interface-First Design Gate

Before editing code for changes touching multiple modules, public APIs, CLI/JSON contracts, or new capabilities, write a **max 15-line proposal** stating:
1. Affected modules and dependency direction (consistent with `ARCHITECTURE.md`).
2. Exact new or changed signatures and types.
3. How a second variant plugs in later (if on a declared axis of change).
4. Key behavioral tests covering contracts and failure modes.

## Architectural Triggers

- **Branching:** Extract a `Protocol` (or structured dispatch table) on the 3rd `if`/`elif`/`match` branch switching on a mode, backend, or strategy.
- **Boundaries:** Keep domain and pure modules (`models`, `formatting`, `parsing`, `render` views, `application` selection) free of CLI, browser, network, or terminal I/O imports; wire adapters at `cli.py` and keep `fetch` lazy-imported inside `cli._run_fetch`.
- **Data clumps:** Group 3+ recurring co-traveling parameters into an immutable domain type.
- **Visibility:** Default to internal (`_private` helpers; keep public module surfaces minimal).
- **Anti-bloat:** Do not add speculative abstractions outside the axes of change in `ARCHITECTURE.md`.

## Output & Errors

- **Say what happened to the history:** Output that lists new entries states whether they were recorded, and a command that changes the history names what changed.
- **Name the next step:** An error says what went wrong in the user's terms and what to do about it: an option, a setting, or where to look.
- **Fit 80 columns:** Help stays within 80 columns without breaking a name, and listings stay readable in narrower terminals. `just snapshots` saves the outputs that tests compare with; read the difference before keeping it.
- **One vocabulary:** "Lists" are daily, weekly, and monthly. Sources and their sites are named only by `models.SOURCE_NAMES`.

## Python Data-Type Conventions

- Prefer `Protocol` over deep `ABC` hierarchies.
- Use `@dataclass(frozen=True, slots=True)` for new immutable value types (validate invariants in `__post_init__`), plus `Literal`, `Enum`, `NewType`, or `TypedDict` where appropriate.
- Do not pass untyped nested `dict`s or opaque positional tuples across module boundaries (`argparse.Namespace` must never leave `arguments.py`).
- Pass `pyrefly check` and `ruff check` without unjustified `Any` or suppressions (`# noqa` and `# pyrefly: ignore` require an inline rationale).

## Behavioral Testing

- Test observable contracts, invariants, edge cases, and failure modes through public interfaces in `tests/test_<module>.py` rather than brittle mock-heavy internal tests.
- Inherit from `StateTestCase` (`tests/support.py`) for stateful tests; keep unit tests offline, and use invented entries when refreshing `tests/fixtures/*.html`.

## Performance

- Prioritize algorithmic clarity, SQLite index usage, and fast local CLI startup (lazy network imports) first.
- Require profiler or benchmark evidence (`cProfile`, `py-spy`, `python -X importtime`, SQLite `EXPLAIN QUERY PLAN`) before low-level micro-optimizations.

## Dependencies & Changelogs

- Prefer stdlib or the three existing runtime dependencies (`beautifulsoup4`, `requests`, `rich`).
- Update `THIRD_PARTY_NOTICES.md` (`uv tree --no-dev`) whenever a runtime dependency (direct or transitive) is added or removed.
- When upgrading core or major package versions, inspect changelogs for breaking changes, `lowest-direct` floor impact, and newly available idioms or optimizations.

## Documentation & Presentation

- Update Google-style docstrings, `ARCHITECTURE.md`, `CHANGELOG.md` (`## Unreleased`), and user docs (`README.md`, `docs/*.md`, `llms.txt`) in the same change whenever public interfaces, boundaries, output, or CLI/JSON behaviour change.
- Option text lives only in `src/trending_new/arguments.py` (`COMMAND_HELP`, `OPTIONS`, `OPERANDS`, `_DESCRIPTIONS`, `_EPILOGS`). Run `just options` after changing it, which writes `docs/options.md`; never restate defaults or paste `--help` anywhere else.
- In user-facing docs, use British spelling (`colour`, `licence` as a noun), the serial comma, and "lists" for daily/weekly/monthly (except JSON `trending_range`). Do not rename heading anchors listed in `CONTRIBUTING.md` without updating every caller.
- Redraw `docs/demo.svg` via `just demo` after changing terminal output or upgrading `rich` (first verify invented owners in `docs/demo.py` still do not exist on GitHub).

## On-Demand Deep Audits

Periodic human-triggered review prompts live in `.agents/reviews/` (`architecture-audit.md`, `dependency-upgrade.md`, `perf-audit.md`) and are loaded only when explicitly requested.
