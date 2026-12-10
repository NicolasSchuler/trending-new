# Changelog

User-visible changes in each release of trending-new, newest first.

## Unreleased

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
