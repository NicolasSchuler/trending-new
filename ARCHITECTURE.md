# Architecture

`trending-new` is a single-package Python CLI (`src/trending_new/`) that fetches public GitHub Trending and Best GitHub Repos (`bestgithubrepositories.com`) pages, filters out previously seen entries using a local SQLite database, and presents results in the terminal or as JSON.

## Module Map & Dependency Direction

Dependencies flow downward or stay within a layer, with no cycles. `cli.py` is the sole composition root. The last column is exact: `tests/test_architecture.py` compares it with the code, so change both together.

| Layer | Module | Role | Imports besides the standard library |
|---|---|---|---|
| 0 · Domain | `__init__`, `errors`, `models` | Version/URL metadata, `TrendingError` and its form for a single page (`PageError`), validated frozen value types (`Entry`, `Page`, `Retry`, `FetchedPages`), the names of the sources and their sites (`SOURCE_NAMES`), ASCII identity & control-char sanitisation. | none |
| 1 · Pure & leaf | `formatting` | Count formatting, glyphs, lists of words, developer display names. | `models` |
| 1 · Pure & leaf | `parsing` | Pure HTML → `list[Entry]` + filter verification dispatched by `Page.source`. No network I/O. | `__init__`, `errors`, `models`, `bs4` |
| 1 · Pure & leaf | `store` | Local SQLite schema upgrades (`SCHEMA_VERSION`), transactions, candidate lookup, history, forgetting, and undoing a check. | `errors`, `models` |
| 1 · Pure & leaf | `motion` | Terminal progress line (`FetchProgress`), `TRENDING_NEW_MOTION`, eased reveal. | `models`, `rich` |
| 2 · Adapters | `fetch` | Anonymous HTTP GETs, retries, a bounded worker pool per site, an overall deadline, source request dispatch. | `__init__`, `errors`, `models`, `parsing`, `requests` |
| 2 · Adapters | `application` | Plans `FetchRequest` (`FetchFilters`, list-first page order, optional limit), deduplicates candidates in page order while keeping every page an entry sits on, coordinates selection + writer callback + recording. Free of HTTP, HTML, Rich, picker, and CLI imports. | `errors`, `models`, `store` |
| 2 · Adapters | `render` | Shared column measurements, Rich views, empty-state and failure lines, explicit JSON serialisation. | `formatting`, `models`, `rich` |
| 2 · Adapters | `picker` | Multi-select `fzf` / numbered fallback, browser launch, PyInstaller `LD_LIBRARY_PATH` guard. | `errors`, `formatting`, `models`, `rich` |
| 2 · Adapters | `arguments` | Command grammar, help SSOT, suggestions for typos, validation → frozen command types. | `__init__`, `application`, `formatting`, `models`, `motion` |
| 2 · Adapters | `completion` | Completion scripts for bash, zsh, and fish, derived from the command grammar. | `arguments`, `models` |
| 3 · Root | `cli` | Wires commands to DB, progress, lazy `fetch`, stdout/stderr, picker, and exit status (`0`/`1`/`2`/`130`). | `application`, `arguments`, `completion`, `errors`, `fetch`, `formatting`, `models`, `motion`, `picker`, `render`, `store` |
| 3 · Root | `__main__` | Starts the tool for `python -m trending_new` and for the executables. | `cli` |
| Script | `trending-new` | Standalone Python 3.7-compatible checkout launcher that hands off to `.venv` via `os.execv`. | `cli` |

## Documentation and help

`arguments.py` owns the command grammar, option text, and defaults. The parsers, the help, the completion scripts, and [the options page](docs/options.md) all follow from `OPTIONS` and `COMMAND_HELP`; `docs/options.py` writes the page, and a test fails when it is stale. `_GUIDE_REF` links help to [the guide](docs/guide.md) on `main` during development and to the version tag for a dated release. Resolving the link needs no Git checkout, network access, or file reads at startup.

The [user pages](docs/guide.md) and [LLM guide](llms.txt) describe the CLI. Offline documentation tests parse examples with `arguments.parse_arguments`, compare JSON fields with `render.json_text`, and redraw the README picture. Production modules never import the documentation checks.

## Axes of Change (Intended Extension Points)

New variants along these axes should plug in without modifying core selection or storage logic:

- **Output views & formats (`render.py`, wired in `cli.py`):** Consume `FetchResult` or `Sequence[Entry]` without touching `application`, `fetch`, `parsing`, or `store`.
- **Interactive pickers & open actions (`picker.py`):** Alternate selection/opening strategies sit behind `select_entries` and `open_entries`, isolated from fetching and recording.
- **Upstream page markup & sources (`fetch.py`, `parsing.py`, `render.py`):** Each `Source` (`github`, `bestgithubrepos-trending`, `bestgithubrepos-picks`) registers one entry in structured dispatch tables for request building, HTML parsing, the lists it publishes (`application._HAS_LIST`), what it and its site are called (`models.SOURCE_NAMES`), and its `--source` names (`arguments.SOURCE_CHOICES`), guarded by `tests/fixtures/*.html`, `tests/test_end_to_end.py`, and `tests/test_live.py`. Sources of one site share its workers and are given up together when it is down.
- **SQLite schema versions (`store.py`):** Forward migrations evolve in `_upgrade_schema` via `PRAGMA user_version`, keeping `--peek` compatible with older schemas and rejecting future ones.
- **CLI subcommands & options (`arguments.py` → `cli.py`):** Declarative definitions in `COMMAND_HELP`, `OPTIONS`, `_DESCRIPTIONS`, and `_EPILOGS`, with one builder per command group, produce typed command dataclasses (such as `FetchCommand` and `HistoryCommand`). `cli._run` dispatches on that type, so a new command registers one runner.
- **Shells (`completion.py`):** Each shell is a function from the grammar to a script, registered in one table.

## Non-Extension Points (Keep Concrete)

Do not introduce speculative abstractions for these intentionally fixed choices:

- **Upstream sources:** Concrete public HTML sources (`github.com/trending` and `bestgithubrepositories.com` trending/picks) via closed `Source` dispatch tables — no dynamic plugin loader.
- **Storage engine:** Local stdlib `sqlite3` only — no ORM or abstract multi-database repository layer.
- **Entry & range variants:** Closed `Kind = Literal["repository", "developer"]` and `TimeRange = Literal["daily", "weekly", "monthly"]` — no subclass hierarchies.
- **Concurrency:** One bounded pool of daemon workers per site (`MAX_PARALLEL_FETCHES = 4` each, `queue.SimpleQueue`, `threading.Event`) in `fetch.py` — no async runtime migration.
- **Checkout launcher:** `trending-new` stays a single stdlib-only, Python 3.7-compatible script.

## Core Invariants

- **Transactional delivery & locks:** Network fetches and picker/browser calls stay outside SQLite transactions. `application.show_new_entries` holds `BEGIN IMMEDIATE` across candidate selection, `record_seen`, and `write(result)`. `write` must flush stdout before returning so pipe/write failures roll back the insert; a commit failure after delivery raises `TrendingError` warning that entries may reappear. `--peek` opens `?mode=ro` (never creating or migrating) and closes its read snapshot before printing.
- **Identity & ordering:** Names match via `models.entry_key` (ASCII case-insensitive, matching SQLite `COLLATE NOCASE`). Deduplication preserves requested page order (`daily` → `weekly` → `monthly`, and within each list GitHub Trending before Best GitHub Repos trending and curated picks, or the order of the `--source` options), regardless of worker arrival order. `fetched_view` groups consecutive pages of one list, so it relies on that order. A limit is filled in turns, first between the lists and then between the pages of each list, so that a small one reaches every list; what it keeps stays in the same order, and only that is recorded. Schema migrations keep the earliest spelling active (`legacy_duplicate = 0`) and retain later case variants (`legacy_duplicate = 1`) until `forget` deletes all variants together. They also keep the order of the rows (`rowid`), from which `forget --last-run` tells which check was the last, as the clock may have been set back.
- **Validation & terminal safety:** `Entry`, `Page`, and `FetchRequest` enforce invariants in `__post_init__`. Upstream-sourced text passes through `models.without_control_characters` before display. `argparse.Namespace` never leaves `arguments.py`. `render.json_text` enumerates public JSON fields explicitly.
- **Partial results:** A page that fails raises `PageError` and becomes a `FailedPage`; the check goes on with the pages that arrived, names the others on stderr, and exits `0`, because its results are complete in themselves and already recorded. Nothing from a failed page is shown or recorded, so its entries stay new. A mistaken request, such as an unknown language, is a plain `TrendingError` and ends the check before any output; so does a check in which no page arrived.
- **Bounded waiting:** `fetch_pages` returns within `FETCH_DEADLINE_SECONDS` whatever the servers do. Workers are daemon threads, so a request that hangs keeps neither the check nor the process waiting.
- **Privacy of requests:** Requests carry no credentials. `fetch._AnonymousSession` keeps `~/.netrc` out, at first and after a redirect.
- **Startup & failure boundaries:** `fetch` (`requests`, `bs4`) is imported lazily in `cli._run_fetch` so local commands start fast. User-actionable failures raise `TrendingError` (one line on stderr, exit `1`), usage errors exit `2`, a `KeyboardInterrupt` or an error that stems from one exits `130`, and bugs propagate.
