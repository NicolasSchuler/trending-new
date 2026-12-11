# trending-new reference

The three help screens are the reference for commands and options, and they always match the version you have installed:

- `trending-new --help`: the commands, and the options for checking Trending
- `trending-new history --help`: the options of `history`
- `trending-new forget --help`: the options of `forget`

This page holds what the help cannot. It describes the version on this branch; for a release, open this page at the release's tag on GitHub. For step-by-step tasks, see the [guide](guide.md).

## Commands and options

The command word may stand anywhere: `trending-new --developers history` is the same as `trending-new history --developers`.

These are rejected with exit status 2 before anything is fetched:

- `--json` together with `--open`.
- `--language` or `--spoken-language` together with `--developers`.
- An option that belongs to another command, such as `--limit` without `history`. The message names the commands that accept it.
- An empty value for `--language` or `--spoken-language`, for example from an unset shell variable. The one exception is `history --search ""`, which is accepted and matches everything.
- A `--limit` outside the whole numbers from 1 to 9223372036854775807.
- A second command word, or a word that is not a command.

`--open` also needs an interactive terminal on standard input. Without one, the run stops with exit status 1, again before anything is fetched. `--peek` can be combined with `--open` and with `--json`.

## Reading the output

A fetch prints one section for each list (and language) that has something new. Here is the start of one (the entries are invented):

```text
GitHub Trending · Daily · all languages
3 new repositories · ★ total stars · ↑ gained today

acme/rocket-engine                          ● C++                ★ 52.5k   ↑ 804
A fast engine for rockets & other things: one-click install for every platform.

beta-org/handbook                                                ★  1.2k   ↑  37
How we work — the team handbook
```

The first line names the list and the filters. The second counts the new entries and explains the glyphs:

| Glyph | Meaning |
|---|---|
| `●` | The language, with a dot in GitHub's colour for it |
| `★` | Total stars |
| `↑` | Stars gained today, this week, or this month, depending on the list |

- Counts of 1,000 or more are shortened, as in 52.5k or 3.1m.
- A column that no entry has a value for is left out. A single missing value leaves a gap, as for `beta-org/handbook` above.
- Names are links to the GitHub page in terminals that support them. Descriptions wrap to fit.
- Listings and history are at most 100 columns wide, however wide the terminal is.
- When the longest name and the numbers do not fit on one line, the language and numbers move to their own line below the name, for every entry at once. A count line that does not fit shortens its legend, as in `3 new repositories · ★ total · ↑ today`.
- Developer sections show the login, the display name, and the popular repository GitHub lists for the developer. The display name is left out when it equals the login. On a narrow terminal, the name and the repository stack beside the login. If there is no room beside it, the login wraps and the details follow below.

**History** starts with "Previously shown repositories" (or developers) and a count line. The entries follow, grouped under a rule for each day they were first shown, in local time: Today, Yesterday, then dates such as Thu 3 Dec. One day can mix lists, so each gain names its list: `/ day`, `/ wk`, or `/ mo`. Stars and gains are the values from when the entry was first shown, not current ones. The count line says `showing N of M` when more entries match than `--limit` lets through.

**Plain output and streams.** When standard output is a pipe or a file, the output has no colour, bold, or links; `FORCE_COLOR` and `TTY_COMPATIBLE` change that (see [Environment variables](#environment-variables)). Results go to standard output. The progress line, retry notes, the numbered picker, and error messages go to standard error.

**Progress line.** While the pages are fetched, a line on standard error ticks off each list as it arrives (with more than four pages, it counts them) and counts down when a request is about to be retried. It disappears before the results are printed. It is drawn only when standard error is an interactive terminal, and never with `--json`. Without it, each retry is announced with one plain line.

## Result lines

When there is no listing to show, one line says why. For developers, "developer" takes the place of "repository".

| Line | Meaning |
|---|---|
| `Nothing new · 47 repositories checked across 3 lists · last new entry 2 hours ago` | A fetch found nothing it has not shown you before. |
| `Nothing trending · GitHub lists no repositories for these filters right now` | GitHub's page itself lists nothing for these filters. |
| `No repository entries have been recorded yet.` | `history` has nothing to show. |
| `No repository entries match the filters.` | `history` with `--language` or a non-empty `--search` found nothing, also when the history is empty. |

The parts of the "Nothing new" line:

- The number of different entries on the lists that were checked, with "across N lists" when there were several.
- The languages and the spoken language, when you gave them.
- "last new entry": how long ago an entry of this kind was last recorded, whatever the filters. It is missing until something has been recorded.

On a narrow terminal, the line drops the lists and filters first, then the count. Unlike listings, it is not held to 100 columns, so with several filters it can be wider. With `--json`, each case in the table prints `[]` instead.

`forget` prints `Forgot 2 repository entries: owner/repo, other/repo` on standard output. It treats everything after `--` as an identifier. It trims surrounding spaces and slashes and uses the first spelling of each name, ignoring case. Names it cannot find are reported on standard error as `trending-new: not found in repository history: owner/typo`, with exit status 1. The names it found are still removed.

`--open` prints `Opening https://github.com/owner/repo` on standard output for each page it opens. If no browser can be started, it says so on standard error, and the exit status stays 0.

## JSON output

`--json` prints one JSON array on standard output, in the order of the listing: by list for a fetch, newest first for `history`. Every object has the same fields. `trending_range` is the JSON name for what this documentation calls the list.

| Field | Type | Repositories | Developers | Null when |
|---|---|---|---|---|
| `kind` | string | `"repository"` | `"developer"` | never |
| `identifier` | string | `owner/repo` | the login | never |
| `url` | string | the repository's page | the profile page | never |
| `description` | string or null | the description | the display name | GitHub shows none, or a display name equals the login |
| `language` | string or null | the language as GitHub shows it | null | GitHub shows none |
| `stars` | integer or null | total stars | null | the count is missing, unreadable, or too large to store |
| `gained_stars` | integer or null | stars gained today, this week, or this month, depending on `trending_range` | null | the count is missing, unreadable, or too large to store |
| `trending_range` | string or null | `"daily"`, `"weekly"`, or `"monthly"` | null | always, for developers |
| `popular_repo` | string or null | null | the popular repository as `owner/repo` | GitHub shows none |
| `language_color` | string or null | GitHub's colour for the language, as `#rrggbb` | null | the colour is unknown |
| `first_seen_at` | string or null | when it was first shown, in ISO 8601 with a UTC offset | the same | always in fetch output; only `history` sets it |

One array holds either repositories or developers, never both. A repository object, from `trending-new daily --json` (the entries here are invented):

```json
{
  "kind": "repository",
  "identifier": "acme/rocket-engine",
  "url": "https://github.com/acme/rocket-engine",
  "description": "A fast engine for rockets & other things: one-click install for every platform.",
  "language": "C++",
  "stars": 52509,
  "gained_stars": 804,
  "trending_range": "daily",
  "popular_repo": null,
  "language_color": "#f34b7d",
  "first_seen_at": null
}
```

A developer object, from `trending-new history --developers --json`:

```json
{
  "kind": "developer",
  "identifier": "alice",
  "url": "https://github.com/alice",
  "description": "Alice A.",
  "language": null,
  "stars": null,
  "gained_stars": null,
  "trending_range": null,
  "popular_repo": "alice/widget",
  "language_color": null,
  "first_seen_at": "2026-12-10T21:42:12.931809+00:00"
}
```

- A fetch with `--json` records what it prints, just like the listing. Add `--peek` to record nothing.
- When nothing is new, the array is empty: `[]`.
- `history --json` honours `--limit` like the listing does. To export everything, pass a `--limit` larger than your history.
- New fields may be added; renaming or removing a field is announced in the [changelog](../CHANGELOG.md).
- `language_color` and `first_seen_at` are new in 0.2.0. In `history`, entries recorded by 0.1.0 have a null `language_color`, and developers recorded by it have their login as `description`.

## Exit status

| Status | Meaning |
|---|---|
| 0 | Success. This includes "Nothing new", an empty history, and a picker cancelled with Esc or Ctrl-C in fzf, or with Enter at the numbered prompt. |
| 1 | An error, reported in one line on standard error that starts with `trending-new:`. The causes are listed below. |
| 2 | A usage error: the command line was not understood. The usage and the reason go to standard error. |
| 130 | Interrupted with Ctrl-C anywhere else, including at the numbered prompt. |

Exit status 1 means one of these:

- GitHub could not be reached, or answered with an error. Temporary failures are retried first.
- GitHub does not know a requested language or spoken-language code.
- A Trending page no longer has the structure trending-new expects, or its menus do not confirm a requested filter on a page with results.
- The state file could not be opened, upgraded, or written, a newer release has upgraded it beyond this version, or another run kept it busy for more than 5 seconds.
- `forget` did not find one of the names. The names it found are still removed.
- `--open` had no interactive terminal, the numbered prompt got an answer it could not read, or fzf failed.
- The output could not be encoded in the locale's character set.
- Standard output was closed, the destination could not accept the output, or the reader closed the pipe before everything was written. A closed pipe prints no message.

## Environment variables

| Variable | Effect |
|---|---|
| `TRENDING_NEW_MOTION` | `off` hides the progress line. `reveal` also lets short results ease in line by line. Case and surrounding spaces are ignored; any other value, or none, gives the progress line alone. |
| `NO_COLOR` | Any non-empty value turns colour off. Bold, dim, and links stay. |
| `FORCE_COLOR`, `TTY_COMPATIBLE` | A non-empty `FORCE_COLOR`, or `TTY_COMPATIBLE=1`, keeps colour, bold, and links even when the output goes to a pipe or a file. `TTY_COMPATIBLE=0` gives plain output, even on a terminal. |
| `XDG_DATA_HOME` | The base folder for the state file (see [Files](#files)). It is used only when it is an absolute path; otherwise it is ignored. |
| `TERM` | `dumb` or `unknown` gives plain output and no progress line. |
| `COLUMNS` | A positive whole number sets the width in place of the terminal's. Listings and history still stop at 100 columns. A width of zero or an unmeasurable terminal gives a width of 80. |
| `FZF_DEFAULT_OPTS`, `FZF_DEFAULT_OPTS_FILE` | The picker ignores these settings so that extra output from fzf cannot be mistaken for a selection. |
| `LC_ALL`, `LC_CTYPE`, `LANG` | The locale must use an encoding that can represent the output, such as UTF-8 (`en_US.UTF-8`). Otherwise the run stops with exit status 1 and records nothing. |
| `HTTPS_PROXY`, `NO_PROXY`, `REQUESTS_CA_BUNDLE` | Honoured by the HTTP library, requests: a proxy for the requests to GitHub, hosts that bypass it, and a certificate bundle to trust in place of the built-in one. |

## Files

Everything trending-new remembers is in one SQLite database, on macOS and Linux alike:

- `~/.local/share/trending-new/state.sqlite3`, or
- `$XDG_DATA_HOME/trending-new/state.sqlite3` when `XDG_DATA_HOME` is an absolute path.

The first run without `--peek` creates the file and its folder if needed. The database keeps the name, link, description, language and colour, stars, gain, list, popular repository, and time from when each entry was first shown.

The first run without `--peek` upgrades older databases. Where older releases recorded several spellings of a name, history shows the earliest entry. If timestamps tie, the first row recorded wins. A peek uses the same first-seen times even before the upgrade. The database retains the other rows until you forget that name, which removes all its spellings. If the file uses a newer database format, upgrade trending-new before using it.

There is no configuration file. Deleting the folder, for example with `rm -r ~/.local/share/trending-new`, resets everything. The next run shows all entries as new.

## How a run works

### What counts as new

An entry is new when it has never been recorded. Names are compared without regard to case, and repositories and developers are remembered separately. Within one run, each entry appears once, under the first list it is on: daily before weekly before monthly. Once recorded, an entry stays out of later runs, even when it trends again, until you `forget` it. Filters do not reset the memory: a repository shown by a plain run is not new to a later `--language` run.

### Fetching

Every requested list (one per language) is fetched before anything is shown, at most four at a time. If a page fails for good, the run stops scheduling work and cancels retry waits. Requests already in flight may finish. Nothing is shown or recorded. GitHub can ignore an unknown filter, so trending-new checks the selected menus before accepting a page with results.

### Recording

Entries are recorded after the output has been written to standard output. A reader such as `head` can accept more than it shows. Use `--peek` when piping into `head` or a pager. If writing the output fails or is interrupted, the run records nothing.

Recording runs take turns. A run waits up to 5 seconds for the write lock. If it cannot start recording or insert the entries, it stops before printing. If the final commit fails after printing, the command exits with status 1 and warns that the entries may appear again. Scripts should check the exit status even when they receive complete JSON. Picking entries happens after recording, so a picker error leaves the entries recorded.

`--peek` reads an existing history without creating or upgrading it. It can take a short read lock and never requests a write lock. With no history, every entry is new.

### Retries and timeouts

A request is retried when the connection fails, when it times out, or when GitHub answers HTTP 429 or a 5xx status. There are three attempts in total, with waits of 1 second and then 2 seconds. When GitHub sends a `Retry-After` header with a whole number of seconds, that is the wait instead, up to 30 seconds. Other errors, such as 404, fail at once. Each attempt gives up after 5 seconds without a connection, or 20 seconds without receiving data.

### What is sent

trending-new sends HTTPS GET requests for the github.com/trending pages, with the user agent `trending-new/<version>`. It uses no GitHub account or token, but the HTTP library, requests, adds any credentials for github.com that a `~/.netrc` file holds. `--open` hands the addresses you pick to your browser.
