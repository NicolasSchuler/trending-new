# Changelog

User-visible changes in each release of trending-new, newest first.

## Unreleased

## 0.2.2 - 2026-12-19

### Added

- Build provenance attestations for the GitHub release archives and `SHA256SUMS`.

### Changed

- Prebuilt Linux executables are now built on Ubuntu 24.04 (glibc 2.39) instead of Ubuntu 22.04 (glibc 2.35).
- Source installations now require Python 3.11.5 or newer so all environments resolve patched `soupsieve` (`>=4.0.0`) rather than the older Python `<3.11.5` fallback.

### Fixed

- Links and images in the PyPI project README now use absolute GitHub URLs so they render outside the repository.

## 0.2.1 - 2026-12-17

### Added

- Homebrew tap distribution (`brew install NicolasSchuler/tap/trending-new`) and PyPI package publishing (`uv tool install trending-new`, `uvx trending-new`, `pipx install trending-new`).

### Changed

- Updated installation, automation, reference, and troubleshooting documentation for `0.2.0`+ releases, Best GitHub Repos, Homebrew, and PyPI.

## 0.2.0 - 2026-12-16

### Added

- [Best GitHub Repos](https://bestgithubrepositories.com/) (the companion site for `r/BestGitHubRepos`) as an upstream source alongside GitHub Trending, fetching both its trending lists and its hand-picked daily, weekly, and monthly picks by default, and deduplicating across sources in the shared local history. Use `--source github` or `--source bestgithubrepos` to check a single source.
- `trending-new --version`.
- Install with uv: `uv tool install git+https://github.com/NicolasSchuler/trending-new`.
- On a terminal, a progress line on standard error while the lists are fetched, with a countdown when a request is retried. Set `TRENDING_NEW_MOTION=off` to hide it, or `TRENDING_NEW_MOTION=reveal` to also let short results ease in.
- Each command has its own help: `trending-new history --help` and `trending-new forget --help` cover those two commands.
- Two JSON fields: `language_color` and `first_seen_at`.
- Documentation: separate pages for [installation](docs/install.md), [everyday use](docs/guide.md), [automation](docs/automation.md), [troubleshooting](docs/troubleshooting.md), and the [reference](docs/reference.md) (with JSON fields grouped by entry type), plus this changelog and [CONTRIBUTING.md](CONTRIBUTING.md). `trending-new --help` ends with links to the guide and the issue tracker, and page-structure errors ask you to report them there.
- A short [guide for LLMs](llms.txt) explaining commands, effects on history, and how to interpret results, with [llm.txt](llm.txt) pointing to it.
- [Peek](docs/icons/peek.svg), the magpie in the README, available with a [light](docs/icons/peek-light.png), [dark](docs/icons/peek-dark.png), or [transparent](docs/icons/peek.png) background.
- An MIT [licence](LICENSE). Each release archive holds `LICENSE` and `THIRD_PARTY_NOTICES.md` next to the executable.

### Changed

- Results are no longer a table with emoji headings. Each repository shows its name, its language with a dot in its colour when available, total stars (★), and stars gained (↑), with the description below.
- The README now starts with a preview that leaves entries unseen.
- `history` groups entries by the day they were shown, and says when `--limit` leaves some out.
- When nothing is new, the result line says what was checked and when a new entry was last recorded, for example `Nothing new · 47 repositories checked across 3 lists · last new entry just now`.
- All requested lists are fetched before anything is shown, at most four requests at a time. If one cannot be fetched, pending pages stop, retry waits cancel, and nothing is shown or recorded. 0.1.0 had already shown and recorded the lists that came before it.
- Entries are recorded only after the whole result has been written. If saving history fails after printing, a warning explains that the entries may appear again.
- `--peek` no longer creates the history or upgrades it. An unsupported newer database format is reported before use.
- An unknown or empty `--language` or `--spoken-language` value is an error, instead of an empty or unfiltered result. Pages with results must confirm requested language filters, including language aliases; empty filtered language pages are recognised as having nothing trending.
- Options given to a command that does not take them, and combinations that cannot work, are usage errors with exit status 2; 0.1.0 used 1 for most of them. For a misplaced option, the message says which commands take it.
- `NO_COLOR` set to any non-empty value removes colour but keeps bold, dim, and links. In 0.1.0, setting it at all, even to an empty value, turned off all styling and links.
- Expected failures, such as an unusable state file, invalid certificate paths, output failures, unavailable pickers, oversized history limits, Ctrl-C, a closed pipe, or a locale that cannot show the output, end with one concise line or silently instead of a traceback.
- fzf opens below the listing, ignores inherited fzf options that could change its output, only opens entries from the supplied choices, and cancelling it is not an error. Without fzf, the numbered picker goes to standard error.
- Local commands start faster by loading the network libraries only for fetches. History counts and results share a snapshot, `history --json` skips the total count, and large histories and `forget` use indexed lookups with shared column measurements across sections.
- Development builds link from `--help` to the guide on `main` while the release tag is unavailable.
- The help and the documentation call daily, weekly, and monthly "lists".
- Source installations require Rich 14.3.0 or later within the 14 series.

### Fixed

- Developers show their display name. 0.1.0 showed the login a second time in its place.
- Text fetched from upstream pages is shown literally and without control characters, so a name or description cannot style or control your terminal.
- `history` keeps the entries of one run in the order they were shown.
- History shows only the earliest entry when older versions recorded several spellings of a name; other rows are retained until `forget` removes them together, and repeated spellings in one `forget` command count once.
- On older histories, `--peek` reports the same last new entry as an upgraded history; when two spellings have the same timestamp, the first one recorded wins.
- On older Python versions, `forget` respects a leading `--` before an identifier that looks like an option.
- A terminal width of zero falls back to 80 columns, and long developer logins wrap with their details below on very narrow screens.
- Star counts too large to record are treated as missing, and very long numeric `Retry-After` headers are capped at the usual maximum delay.
- In the Linux executables, `--open` starts the browser and fzf with the system's own libraries; the bundled ones could stop them from starting.

### Removed

- `requirements.txt`. Set up a checkout with `uv sync` instead.

### Upgrading

Your history carries over. Checkout installs: run `uv sync` after pulling.

## 0.1.0 - 2026-11-12

First release, with standalone executables for four targets: macOS and Linux, each on x86_64 and arm64.
