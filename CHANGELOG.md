# Changelog

User-visible changes in each release of trending-new, newest first.

## Unreleased

## 0.4.0 - 2026-12-22

### Added

- `trending-new forget --last-run`, which undoes the last check that recorded entries. Run it again to undo the one before it.
- A last line in every listing that says whether its entries were *recorded in your history* or the check was a *preview*. After a long first check, two more lines explain how to undo it and start with fewer.
- `trending-new completion`, which prints a script for bash, zsh, or fish that [completes commands, options, and sources with Tab](docs/install.md#complete-commands-with-tab). Homebrew installs the scripts.
- `trending-new help`, and suggestions for mistyped commands, options, and sources, such as *did you mean weekly?*
- An `also_listed` field in JSON, which names the other lists and sources that have an entry.
- Ranges such as `3-5` in the numbered picker, and a question before more than ten pages open at once.
- A page that lists [every command and option](docs/options.md).

### Changed

- **A check goes on when a page or a whole site can’t be fetched or read.** It shows and records everything else, names what is missing on standard error, and exits with status 0. What is missing stays new. Before, one failing page meant that nothing was shown. The status is still 1 if no page arrives or GitHub doesn’t know a language.
- A check waits 30 seconds for its pages at most, and a slow site no longer holds up the other. Each attempt allows ten seconds without receiving data instead of 20. If a site asks for a pause of up to ten seconds, the check waits and tries again, whatever the HTTP error. After a request for a longer one, it goes on without that site.
- `--limit` takes turns between the lists and their sources, so a small limit covers the top of every list. Before, it could hold entries from the daily lists only.
- The line that starts with *also* names the other lists and then the other sources, as in *also weekly · monthly · Best GitHub Repos picks*. It no longer says which source has the entry on which list; `also_listed` in JSON does.
- *Nothing new* counts lists instead of pages, so a full check says *across 3 lists* rather than *across 9 lists*. Progress, retry notes, and errors call the sources what the listing calls them.
- The numbered picker explains an answer it can’t use and asks again. Before, it ended with an error or ignored a number that wasn’t listed.
- Errors about an unreadable page suggest an update before a bug report.
- `--help` and `--version` are answered even if something else on the line is wrong.

### Fixed

- `history --language` knows the other spellings that a check accepts: `cpp`, `csharp`, `fsharp`, and `bash`.
- `--language` finds curated picks on Best GitHub Repos for every language that GitHub’s addresses spell with a hyphen, such as `common-lisp`. Before, that worked for `jupyter-notebook` only.
- A login for `github.com` in your `~/.netrc` file is no longer sent along with requests.
- `forget` accepts the address of a repository or developer, which is what the tool prints when it opens a page.
- Messages no longer end up in the results when standard error is closed, as in `trending-new --json 2>&-`.
- Ctrl-C at an unlucky moment of a check no longer ends in a Python traceback or leaves the terminal without a cursor.
- A lone `--` at the end isn’t an error, as in `trending-new history --`. In `forget`, `-1` is an unknown option like any other word that starts with a hyphen; names after `--` can start with one.
- On terminals narrower than 45 columns, `/ day` stays beside its gain.
- `--help` fits a terminal of 80 columns and no longer breaks names such as `bestgithubrepos-trending` at a hyphen.

## 0.3.0 - 2026-12-20

### Added

- Several lists in one check, as in `trending-new daily weekly`.
- `--limit N` for checks: the first N new entries are shown and recorded, and the others stay new for the next check. With `--json`, a line on standard error says how many were left out.
- `--source bestgithubrepos-trending` and `--source bestgithubrepos-picks`, to check one part of Best GitHub Repos. `--source bestgithubrepos` still means both.
- One-letter forms of common options: `-l` (`--language`), `-p` (`--peek`), `-o` (`--open`), `-d` (`--developers`), and `-n` (`--limit`).
- A `source` field in JSON, which says where an entry was found. History stores it for new entries; older ones have `null`.
- A line under an entry that names the other lists and sources it is on, such as *also weekly · Best GitHub Repos picks*.
- A summary at the end of a check that counts the new entries by list and by source.

### Changed

- Results are grouped by list first: daily, then weekly, then monthly, each with a part for every source. A heavy rule names the list and a lighter one the source, in place of headings such as *GitHub Trending · Daily · all languages*.
- An entry on several lists now appears under the earliest list, whichever source has it there. Before, every GitHub Trending list came ahead of Best GitHub Repos, so a repository on GitHub’s weekly list and on a daily list of Best GitHub Repos appeared under weekly.
- Every row names its list: a gain as in `↑ 1.2k / day`, a curated pick with `pick` where its gain would be, and a developer after its details. The symbols are explained once, at the end.
- On a narrow terminal, a repository’s metrics move below its name only when that name is too long. Before, one long name moved the metrics of every repository.
- Usage errors name both forms of an option, as in `argument -n/--limit: must be at least 1`.
- `--spoken-language` with only Best GitHub Repos sources now says that it is only available with `--source github`.
- The history is upgraded to store sources. Releases up to 0.2.2 report an upgraded history as created by a newer version and don’t open it.

### Removed

- `llm.txt`. It only summarised [llms.txt](llms.txt), which remains the guide for LLMs.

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
- A short [guide for LLMs](llms.txt) explaining commands, effects on history, and how to interpret results, with `llm.txt` pointing to it.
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
