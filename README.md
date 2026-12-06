# trending-new

Shows the GitHub Trending repositories (or developers) that it has not shown you before. By default it checks the daily, weekly, and monthly lists in one run and shows each repository once, under the first list it appears in. What was shown is remembered in a local SQLite file at `~/.local/share/trending-new/state.sqlite3` (or `$XDG_DATA_HOME/trending-new/state.sqlite3`).

```text
GitHub Trending · Daily · all languages
2 new repositories · ★ total stars · ↑ gained today

Infisical/infisical                               ● TypeScript   ★ 32.3k   ↑ 702
Infisical is the open-source platform for securing secrets, certificates,
access, and AI Agents.

jundot/omlx                                       ● Python       ★ 24.6k   ↑ 307
LLM inference server with continuous batching & SSD caching for Apple Silicon —
managed from the macOS menu bar
```

## Usage

```bash
# Everything new across the daily, weekly, and monthly lists
trending-new

# The explicit equivalent, and a single list
trending-new all
trending-new daily

# Only some languages (repeat --language to combine), then pick entries to open
trending-new --language python --language rust --open

# Only repositories described in a spoken language (e.g. en, zh)
trending-new daily --spoken-language en

# Look without recording: the same entries show up again next time
trending-new --peek

# Machine-readable output: a JSON array on stdout (`[]` when nothing is new)
trending-new daily --json

# Trending developers instead of repositories
trending-new --developers

# What was shown before, newest first; filter by language and by text
trending-new history
trending-new history --language python --search agent --limit 20

# Re-open something from the history
trending-new history --open

# Show these entries again on the next run (add --developers for developer logins)
trending-new forget owner/repo other/repo
```

`trending-new --help` lists the commands and the options for fetching; `trending-new history --help` and `trending-new forget --help` describe those two commands. An option used with a command it does not belong to is rejected with a message that says where it belongs.

## Output

- **Listing.** Each repository has its name, its language with GitHub's colour for it, its total stars (★), and the stars it gained in the list's range (↑), followed by its description. On a terminal too narrow for one line, the numbers move below the name. Output is at most 100 columns wide.
- **Links.** Repository and developer names are terminal hyperlinks: Cmd-click (or Ctrl-click) a name in iTerm2, Ghostty, Kitty, WezTerm, and other terminals that support them.
- **Nothing new.** A run that finds nothing says what it checked and when something new last appeared, e.g. `Nothing new · 46 repositories checked across 3 ranges · last new entry 2 days ago`. On a narrow terminal it leaves out details instead of wrapping.
- **History.** `history` groups entries by the day they were shown and adds the range to each gain (`/ day`, `/ wk`, `/ mo`). Stars and gains are the values recorded when the entry was first shown, not current ones. `--language` ignores case and treats spaces as hyphens (`jupyter-notebook` matches `Jupyter Notebook`); filters apply before `--limit`.
- **Developers.** `--developers` lists the login, the display name, and the "Popular repo" from the Trending page when GitHub shows one.
- **Pipes and colour.** Output that is not a terminal is plain text without colour or links. Setting `NO_COLOR` to any non-empty value removes colour and keeps bold, dim, and links.
- **JSON.** `--json` works with fetches and with `history`. Each object has `kind`, `identifier`, `url`, `description`, `language`, `stars`, `gained_stars`, `trending_range`, `popular_repo`, `language_color`, and `first_seen_at` (set in `history`, null for a fetch). Fields that do not apply are null.

## Picking entries to open

`--open` lets you choose entries after they were listed and opens them in the browser. It uses [`fzf`](https://github.com/junegunn/fzf) when installed (`brew install fzf`): type to filter, Tab to mark several, Enter to open, Esc to cancel. Without `fzf` it lists the names with numbers and asks which ones to open. `--open` needs an interactive terminal and cannot be combined with `--json`.

## How a run works

- **All or nothing.** The pages are fetched in parallel (at most four at a time) before anything is shown. If one of them cannot be fetched, nothing is shown and nothing is recorded, so no entry is lost. Entries are recorded exactly when they were printed: an interrupted run or a closed pipe records nothing, and a state file that cannot be written is reported before anything is shown.
- **Progress.** On a terminal, a line on stderr shows which lists have arrived and counts down to the next attempt when a request is being retried. It disappears before the results print and is never drawn with `--json` or when stderr is not a terminal. Set `TRENDING_NEW_MOTION=off` to turn it off, or `TRENDING_NEW_MOTION=reveal` to also let new results ease in line by line (about 0.15 s, for results of up to 40 lines).
- **Retries.** Connection errors, timeouts, HTTP 429, and 5xx responses are retried, up to three attempts in total, waiting 1 s and then 2 s (or a numeric `Retry-After`, capped at 30 s). Where no progress line is drawn, each retry is announced with one line on stderr. Other errors such as 404 fail immediately.
- **Unknown filters.** A language or spoken-language code that GitHub does not know is reported as an error instead of looking like an empty result. An empty value, for example from an unset shell variable, is rejected as well.
- **Exit status.** 0 on success, also when nothing is new; 1 when a page or the state file cannot be used, or when `forget` does not find an entry; 2 for a command line it does not understand; 130 after Ctrl-C.

## Install

### Prebuilt binary

Each [release](https://github.com/NicolasSchuler/trending-new/releases) ships standalone executables that need no Python: `linux-x86_64`, `linux-arm64`, `macos-x86_64`, and `macos-arm64` (Apple Silicon). Pick the archive for your machine:

```bash
target=macos-arm64   # or macos-x86_64, linux-x86_64, linux-arm64
curl -fsSL "https://github.com/NicolasSchuler/trending-new/releases/latest/download/trending-new-$target.tar.gz" \
  | tar -xz -C ~/.local/bin trending-new
trending-new --help
```

The macOS binaries are not signed. Downloading with `curl` as above avoids Gatekeeper; if you downloaded the archive in a browser instead, clear the quarantine flag with `xattr -d com.apple.quarantine ~/.local/bin/trending-new`. Each release also includes a `SHA256SUMS` file. Every start takes a few tenths of a second longer than the other install methods, because the bundled interpreter unpacks first.

### With uv

[uv](https://docs.astral.sh/uv/) installs the tool with its dependencies into its own environment and puts `trending-new` on your `PATH`. It needs Python 3.11 or newer and downloads one if necessary:

```bash
uv tool install git+https://github.com/NicolasSchuler/trending-new
```

### From a checkout

To run the code of a checkout directly, create its environment and link the launcher. The launcher hands over to the checkout's `.venv`, so it works whichever `python3` your shell finds:

```bash
cd /path/to/trending-new
uv sync
ln -s "$PWD/trending-new" ~/.local/bin/trending-new
trending-new --help
```

## Development

The package lives in `src/trending_new`:

| Module | What it does |
|---|---|
| `cli` | Parses the command line and runs the commands |
| `fetch` | Requests and parses the Trending pages, with retries, several pages at once |
| `store` | The SQLite state: what was shown, history, forgetting |
| `render` | The listing, the headings, the empty state, and the JSON output |
| `motion` | The progress line and the optional reveal |
| `picker` | Choosing entries with `fzf` or by number, and opening them |
| `models`, `errors` | The entry and page types, and the error that is reported without a traceback |

```bash
uv sync                             # environment with the dependencies and the tools below
uv run python -m unittest           # tests; nothing touches the network or your state
uv run ruff check                   # lint, including docstrings in the Google style
uv run ruff format --check          # formatting
uv run pyright                      # types

# Also query github.com to check that the page parsers still match (needs network)
TRENDING_NEW_LIVE=1 uv run python -m unittest tests.test_live
```

The parser tests read trimmed copies of the real pages in `tests/fixtures`.

### Releasing

The version is `__version__` in `src/trending_new/__init__.py`; it is what `--version` prints and what the tool sends as its user agent. To publish a release, set it, commit, and push a matching tag (`git tag v0.2.0 && git push origin v0.2.0`). `.github/workflows/release.yml` checks that the tag matches the version, runs the tests, builds the four executables from the locked dependencies in `uv.lock`, and attaches them to the release.
