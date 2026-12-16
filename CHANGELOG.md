# Changelog

User-visible changes in each release of trending-new, newest first.

## Unreleased

- Added [Best GitHub Repos](https://bestgithubrepositories.com/) (the companion site for `r/BestGitHubRepos`) as an upstream source alongside GitHub Trending, fetching both its trending lists and its hand-picked daily, weekly, and monthly picks by default, and deduplicating across sources in the shared local history. Use `--source github` or `--source bestgithubrepos` to check a single source.
- [Peek](docs/icons/peek.svg), the magpie in the README, is available with a [light](docs/icons/peek-light.png), [dark](docs/icons/peek-dark.png), or [transparent](docs/icons/peek.png) background.
- The README now starts with a preview that leaves entries unseen. Separate pages cover [installation](docs/install.md), [everyday use](docs/guide.md), [automation](docs/automation.md), and [troubleshooting](docs/troubleshooting.md). The [reference](docs/reference.md) groups JSON fields by entry type.
- A short [guide for LLMs](llms.txt) explains the commands, their effects on history, and how to interpret the results. [llm.txt](llm.txt) points to the same guide.
- Development builds link from `--help` to the guide on `main` while the release tag is unavailable.
- A terminal width of zero now falls back to 80 columns. Long developer logins wrap with their details below on very narrow screens.
- If saving history fails after printing, a warning explains that the entries may appear again.
- `--peek` no longer creates the history or upgrades it. An unsupported newer database format is reported before use.
- History now shows only the earliest entry when older versions recorded several spellings of a name. The other rows are retained until `forget` removes them together. Repeated spellings in one `forget` command count once.
- History counts and results use the same snapshot. Large histories use indexed lookups and share column measurements across sections.
- Local commands start faster by loading the network libraries only for fetches. `history --json` skips the total count, and `forget` uses indexes for both current and older spellings.
- On older histories, `--peek` now reports the same last new entry as an upgraded history. When two spellings have the same timestamp, the first one recorded wins.
- On older Python versions, `forget` now respects a leading `--` before an identifier that looks like an option.
- Star counts too large to record are treated as missing. Very long numeric `Retry-After` headers are capped at the usual maximum delay.
- A page with results must confirm the requested language filters, including GitHub language aliases. Empty filtered language pages are recognised as having nothing trending. A failed fetch stops pending pages and cancels retry waits.
- The picker ignores inherited fzf options that could change its output and only opens entries from the supplied choices.
- Invalid certificate paths, output failures, unavailable pickers, and oversized history limits now give concise diagnostics.
- Source installations require Rich 14.3.0 or later within the 14 series.

## 0.2.0 - unreleased

### Added

- `trending-new --version`.
- Install with uv: `uv tool install git+https://github.com/NicolasSchuler/trending-new`.
- On a terminal, a progress line on standard error while the lists are fetched, with a countdown when a request is retried. Set `TRENDING_NEW_MOTION=off` to hide it, or `TRENDING_NEW_MOTION=reveal` to also let short results ease in.
- Each command has its own help: `trending-new history --help` and `trending-new forget --help` cover those two commands.
- Two JSON fields: `language_color` and `first_seen_at`.
- Documentation: a [guide](docs/guide.md), a [reference](docs/reference.md), this changelog, and [CONTRIBUTING.md](CONTRIBUTING.md). `trending-new --help` ends with links to the guide and the issue tracker, and the error about a changed GitHub page asks you to report it there.
- An MIT [licence](LICENSE). Each release archive holds `LICENSE` and `THIRD_PARTY_NOTICES.md` next to the executable.

### Changed

- Results are no longer a table with emoji headings. Each repository shows its name, its language with a dot in GitHub's colour for it, total stars (★), and stars gained (↑), with the description below.
- `history` groups entries by the day they were shown, and says when `--limit` leaves some out.
- When nothing is new, the result line says what was checked and when a new entry was last recorded, for example `Nothing new · 47 repositories checked across 3 lists · last new entry just now`.
- All requested lists are fetched before anything is shown, at most four requests at a time. If one cannot be fetched, nothing is shown and nothing is recorded. 0.1.0 had already shown and recorded the lists that came before it.
- Entries are recorded only after the whole result has been written.
- An unknown or empty `--language` or `--spoken-language` value is an error, instead of an empty or unfiltered result.
- Options given to a command that does not take them, and combinations that cannot work, are usage errors with exit status 2; 0.1.0 used 1 for most of them. For a misplaced option, the message says which commands take it.
- `NO_COLOR` set to any non-empty value removes colour but keeps bold, dim, and links. In 0.1.0, setting it at all, even to an empty value, turned off all styling and links.
- Expected failures, such as an unusable state file, Ctrl-C, a closed pipe, or a locale that cannot show the output, end with one line or silently instead of a traceback.
- fzf opens below the listing, and cancelling it is not an error. Without fzf, the numbered picker goes to standard error.
- The help and the documentation call daily, weekly, and monthly "lists".

### Fixed

- Developers show their display name. 0.1.0 showed the login a second time in its place.
- Text from GitHub is shown literally and without control characters, so a name or description cannot style or control your terminal.
- `history` keeps the entries of one run in the order they were shown.
- In the Linux executables, `--open` starts the browser and fzf with the system's own libraries; the bundled ones could stop them from starting.

### Removed

- `requirements.txt`. Set up a checkout with `uv sync` instead.

### Upgrading

Your history carries over. Checkout installs: run `uv sync` after pulling.

## 0.1.0 - 2026-11-12

First release, with standalone executables for four targets: macOS and Linux, each on x86_64 and arm64.
