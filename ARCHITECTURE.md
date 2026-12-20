# Architecture

`trending-new` is a single-package Python CLI (`src/trending_new/`) that fetches public GitHub Trending and Best GitHub Repos (`bestgithubrepositories.com`) pages, filters out previously seen entries using a local SQLite database, and presents results in the terminal or as JSON.

## Module Map & Dependency Direction

Dependencies flow strictly downward with no cycles. `cli.py` is the sole composition root.

| Layer | Module | Role & allowed internal imports |
|---|---|---|
| 0 · Domain | `__init__`, `errors`, `models` | Version/URL metadata, `TrendingError`, validated frozen value types (`Entry`, `Page`, `Retry`, `Source`), ASCII identity & control-char sanitisation. Stdlib only; zero internal imports. |
| 1 · Pure & leaf | `formatting` | Count formatting, glyphs, developer display names (`models`). |
| 1 · Pure & leaf | `parsing` | Pure HTML → `list[Entry]` + filter verification via `bs4` dispatched by `Page.source` (`__init__`, `errors`, `models`). No network I/O. |
| 1 · Pure & leaf | `store` | Local SQLite schema upgrades (`SCHEMA_VERSION`), transactions, candidate lookup, history, and forgetting (`errors`, `models`). |
| 1 · Pure & leaf | `motion` | Terminal progress line (`FetchProgress`), `TRENDING_NEW_MOTION`, eased reveal (`models`). |
| 2 · Adapters | `fetch` | HTTP GETs, retries, bounded worker pool, source request dispatch (`__init__`, `errors`, `models`, `parsing`). |
| 2 · Adapters | `application` | Plans `FetchRequest` (`FetchFilters`, list-first page order, optional limit), deduplicates candidates in page order while keeping every page an entry sits on, coordinates selection + writer callback + recording (`errors`, `models`, `store`). Free of HTTP, HTML, Rich, picker, and CLI imports. |
| 2 · Adapters | `render` | Shared column measurements, Rich views, empty-state lines, explicit JSON serialisation (`formatting`, `models`). |
| 2 · Adapters | `picker` | Multi-select `fzf` / numbered fallback, browser launch, PyInstaller `LD_LIBRARY_PATH` guard (`errors`, `formatting`, `models`). |
| 2 · Adapters | `arguments` | Command grammar, help SSOT, validation → frozen command types (`__init__`, `application`, `models`, `motion`). |
| 3 · Root | `cli`, `__main__` | Wires commands to DB, progress, lazy `fetch`, stdout/stderr, picker, and exit status (`0`/`1`/`2`/`130`). |
| Root script | `trending-new` | Standalone Python 3.7-compatible checkout launcher that hands off to `.venv` via `os.execv`. |

## Documentation and help

`arguments.py` owns the command grammar, option text, and defaults. Its `_GUIDE_REF` links help to [the guide](docs/guide.md) on `main` during development and to the version tag for a dated release. Resolving the link needs no Git checkout, network access, or file reads at startup.

The [user pages](docs/guide.md) and [LLM guide](llms.txt) describe the CLI. Offline documentation tests parse examples with `arguments.parse_arguments` and compare JSON fields with `render.json_text`. Production modules never import the documentation checks.

## Axes of Change (Intended Extension Points)

New variants along these axes should plug in without modifying core selection or storage logic:

- **Output views & formats (`render.py`, wired in `cli.py`):** Consume `FetchResult` or `Sequence[Entry]` without touching `application`, `fetch`, `parsing`, or `store`.
- **Interactive pickers & open actions (`picker.py`):** Alternate selection/opening strategies sit behind `select_entries` and `open_entries`, isolated from fetching and recording.
- **Upstream page markup & sources (`fetch.py`, `parsing.py`, `render.py`):** Each `Source` (`github`, `bestgithubrepos-trending`, `bestgithubrepos-picks`) registers one entry in structured dispatch tables for request building, HTML parsing, the lists it publishes (`application._HAS_LIST`), its display name (`render._SOURCE_NAMES`), and its `--source` names (`arguments._SOURCE_CHOICES`), guarded by `tests/fixtures/*.html` and `tests/test_live.py`.
- **SQLite schema versions (`store.py`):** Forward migrations evolve in `_upgrade_schema` via `PRAGMA user_version`, keeping `--peek` compatible with older schemas and rejecting future ones.
- **CLI subcommands & options (`arguments.py` → `cli.py`):** Declarative definitions in `_OPTIONS`, `_DESCRIPTIONS`, and `_EPILOGS` produce typed command dataclasses (`FetchCommand`, `HistoryCommand`, `ForgetCommand`).

## Non-Extension Points (Keep Concrete)

Do not introduce speculative abstractions for these intentionally fixed choices:

- **Upstream sources:** Concrete public HTML sources (`github.com/trending` and `bestgithubrepositories.com` trending/picks) via closed `Source` dispatch tables — no dynamic plugin loader.
- **Storage engine:** Local stdlib `sqlite3` only — no ORM or abstract multi-database repository layer.
- **Entry & range variants:** Closed `Kind = Literal["repository", "developer"]` and `TimeRange = Literal["daily", "weekly", "monthly"]` — no subclass hierarchies.
- **Concurrency:** Bounded daemon worker pool (`MAX_PARALLEL_FETCHES = 4`, `queue.SimpleQueue`, `threading.Event`) in `fetch.py` — no async runtime migration.
- **Checkout launcher:** `trending-new` stays a single stdlib-only, Python 3.7-compatible script.

## Core Invariants

- **Transactional delivery & locks:** Network fetches and picker/browser calls stay outside SQLite transactions. `application.show_new_entries` holds `BEGIN IMMEDIATE` across candidate selection, `record_seen`, and `write(result)`. `write` must flush stdout before returning so pipe/write failures roll back the insert; a commit failure after delivery raises `TrendingError` warning that entries may reappear. `--peek` opens `?mode=ro` (never creating or migrating) and closes its read snapshot before printing.
- **Identity & ordering:** Names match via `models.entry_key` (ASCII case-insensitive, matching SQLite `COLLATE NOCASE`). Deduplication preserves requested page order (`daily` → `weekly` → `monthly`, and within each list GitHub Trending before Best GitHub Repos trending and curated picks, or the order of the `--source` options), regardless of worker arrival order. `fetched_view` groups consecutive pages of one list, so it relies on that order. A limit keeps the first new entries in the same order and records only those. Schema migrations keep the earliest spelling active (`legacy_duplicate = 0`) and retain later case variants (`legacy_duplicate = 1`) until `forget` deletes all variants together.
- **Validation & terminal safety:** `Entry`, `Page`, and `FetchRequest` enforce invariants in `__post_init__`. Upstream-sourced text passes through `models.without_control_characters` before display. `argparse.Namespace` never leaves `arguments.py`. `render.json_text` enumerates public JSON fields explicitly.
- **Startup & failure boundaries:** `fetch` (`requests`, `bs4`) is imported lazily in `cli._run_fetch` so local commands start fast. User-actionable failures raise `TrendingError` (one line on stderr, exit `1`), usage errors exit `2`, `KeyboardInterrupt` exits `130`, and bugs propagate.
