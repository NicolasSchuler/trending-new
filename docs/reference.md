# trending-new reference

[Install](install.md) · [Guide](guide.md) · [Automation](automation.md) · [Troubleshooting](troubleshooting.md) · **Reference**

[Commands](#commands-and-options) · [Output](#reading-the-output) · [Result lines](#result-lines) · [JSON](#json-output) · [Exit status](#exit-status) · [Environment](#environment-variables) · [Files](#files) · [How a run works](#how-a-run-works)

This page describes the code on this branch. For a released version, follow the documentation at its [release tag](https://github.com/NicolasSchuler/trending-new/releases). For 0.1.0, use the [original README](https://github.com/NicolasSchuler/trending-new/blob/v0.1.0/README.md).

## Commands and options

Use the help for your installed version.

- `trending-new --help` lists the commands and options for checking trending lists.
- `trending-new history --help` covers searches and saved entries.
- `trending-new forget --help` covers removing entries from history.

The command word can come before or after options. For example, `trending-new --developers history` and `trending-new history --developers` are equivalent.

**Combinations.** You can use `--peek` with either `--open` or `--json`. Opening pages needs an interactive terminal on standard input. Without one, the command exits with status 1 before fetching anything.

The following give a usage error (status 2) before a fetch.

- Combining `--json` with `--open`, or a language filter with `--developers`.
- Asking a source for a list it doesn’t publish and naming no other source: `--spoken-language` or `daily --developers` without GitHub Trending, or `--developers` with only the curated picks.
- Naming `all` together with another list.
- Using an option with the wrong command, such as `--search` on a fetch.
- An empty or blank language filter. An empty history search, `--search ""`, matches everything.
- A limit outside the integers from 1 to 9223372036854775807.
- An unknown command or an unexpected extra argument. After `forget`, names such as `daily` can be identifiers.

## Reading the output

A check groups new entries by list: daily first, then weekly, then monthly. Here’s one fictional repository on a narrow terminal.

```text
Daily · 1 new repository ━━━━━━━━━━━━━━━

GitHub Trending ────────────────────────
orbitlattice/lattice
● Rust   ★ 18.4k   ↑ 1.3k / day
A tiny, fast vector database you can
embed in any app.
also weekly

────────────────────────────────────────
1 new repository
★ total · ↑ gained
```

| Symbol | Meaning |
|---|---|
| `●` | Programming language, with a dot in GitHub’s colour when available |
| `★` | Total stars |
| `↑` | Stars gained over the list’s period. `/ day`, `/ wk`, or `/ mo` names the list. |
| `pick` | A curated pick from Best GitHub Repos, which has no gain |

**Lists and sources.** A heavy rule starts each list and counts its new entries. Below it, a lighter rule starts each source: *GitHub Trending*, *Best GitHub Repos trending*, or *Best GitHub Repos picks*. The lighter rule also names a language filter, and counts the entries when the list has more than one source or language.

**Other lists.** An entry appears once, under the first list and source that has it. A line starting with *also* names the other lists it is on. A list name alone means the same source, and a source name alone means the same list. So *also weekly · Best GitHub Repos picks* is on this source’s weekly list and among this list’s picks, while *also weekly Best GitHub Repos picks* is among the weekly picks. Being on several lists is a sign of wider interest.

**Summary.** The last lines count the new entries by list and by source, then explain the symbols. With `--limit`, they also say how many new entries weren’t shown.

**Repositories.** Counts of 1,000 or more are shortened, for example to 18.4k or 3.1m. Missing values leave a gap. A column with no values disappears.

**Developers.** Each entry shows the login, the display name if it differs from the login, the popular repository if available, and the list, followed by any other lists.

**History.** Entries appear under the day you first saw them, in local time, newest day first. Entries from one run keep their original order. History preserves the original star counts and gains, with the same `/ day`, `/ wk`, `/ mo`, and `pick` labels. Entries recorded before sources were stored have no `pick` label. The heading says *showing N of M* when more entries match than fit the limit.

**Width and links.** Listings and history use up to 100 columns. Descriptions wrap. On narrow screens the legend shortens, and a repository’s metrics move below its name when the name is too long to sit beside them. Developer details stack beside or below the login. Names are links in supported terminals.

### Standard output and standard error

- **Standard output** carries results, including the listing or JSON. Pipes and files normally get plain text without colour, bold, or links. See [environment variables](#environment-variables) for overrides.
- **Standard error** carries progress, retries, the numbered picker, the note about entries that `--limit` left out of JSON, and errors. The progress line ticks off lists, switches to a count above four pages, and counts down to a retry. It disappears before results appear.
- Progress needs an interactive standard error stream and is disabled for JSON. Without progress, each retry gets a plain line.

## Result lines

| Message | Meaning |
|---|---|
| **Nothing new** | Every entry on the requested lists is in your history. |
| **Nothing trending** | No repositories or developers were listed for those filters right now. |
| **No repository entries have been recorded yet.** | The repository history is empty. |
| **No repository entries match the filters.** | No saved entries match the language or non-empty search, even if the history is empty. |

Developer history uses *developer* in place of *repository*. All these empty results produce `[]` with `--json`.

> Nothing new · 47 repositories checked across 3 lists · last new entry 2 hours ago

The count covers distinct entries. The line includes the number of lists when there’s more than one, and any language filters. *Last new entry* refers to the most recent recording of that kind across all filters. It’s absent until the first recording. Narrow terminals omit the scope first, then the count. Unlike listings, this line can exceed 100 columns.

### Forgetting and opening entries

`forget` reports removals on standard output and missing names on standard error. Missing names produce status 1 even when other names were successfully removed. Surrounding spaces and slashes are trimmed. Case variants count once, with the first spelling used in the message. Everything after `--` is an identifier.

The picker prints `Opening https://github.com/owner/repo` on standard output before each attempt. If no browser can be started, the warning goes to standard error and the exit status stays 0.

## JSON output

Preview new repositories as JSON without adding them to history.

```bash
trending-new --peek --json
```

A successful run writes one array to standard output, in listing order for a fetch or newest first for history. An empty array (`[]`) means there are no results. Check the [exit status](#exit-status) before using the data.

With `--limit`, the array holds the first entries only. A line on standard error says how many new entries were left out, and there is none when the array is complete.

**A fetch with `--json` alone records what it prints.** For saved entries, use `trending-new history --json`. The history limit still applies. See [automation](automation.md) for examples.

### Shared fields

Every object has the same keys. Each array contains either repositories or developers.

| Field | Value |
|---|---|
| `kind` | The string `"repository"` or `"developer"`. |
| `identifier` | An `owner/repo` string or a developer login. |
| `url` | The GitHub page URL as a string. |
| `description` | A repository description or developer display name, as a string. `null` if missing or if the name repeats the login. |
| `first_seen_at` | The first recorded time as an ISO 8601 string with a UTC offset in history. `null` in a fetch or if the stored time is unreadable. |
| `source` | Where the entry was found, one of `"github"`, `"bestgithubrepos-trending"`, or `"bestgithubrepos-picks"`. `null` for entries recorded before sources were stored. |

### Repository details

These fields are `null` for developers. A missing, unreadable, or oversized star count is also `null`.

| Field | Value |
|---|---|
| `language` | Language name as a string, or `null` if missing. |
| `language_color` | A colour string such as `"#dea584"`, or `null` if unknown. |
| `trending_range` | The list as a string, one of `"daily"`, `"weekly"`, or `"monthly"`. May be `null` in older histories. |
| `stars` | Total stars as an integer, or `null`. |
| `gained_stars` | Stars gained over the list’s period as an integer, or `null`. |

<details>
<summary>Example of a daily repository preview</summary>

`trending-new daily --peek --json` with the fictional repository above produces the following array.

```json
[
  {
    "kind": "repository",
    "identifier": "orbitlattice/lattice",
    "url": "https://github.com/orbitlattice/lattice",
    "description": "A tiny, fast vector database you can embed in any app.",
    "language": "Rust",
    "stars": 18432,
    "gained_stars": 1264,
    "trending_range": "daily",
    "popular_repo": null,
    "language_color": "#dea584",
    "first_seen_at": null,
    "source": "github"
  }
]
```

</details>

### Developer details

`popular_repo` is the popular repository as an `owner/repo` string. It is `null` if none is listed, and for all repository entries.

<details>
<summary>Example of a saved developer</summary>

`trending-new history --developers --json` with one fictional developer produces the following array.

```json
[
  {
    "kind": "developer",
    "identifier": "hushmac",
    "url": "https://github.com/hushmac",
    "description": "Hush",
    "language": null,
    "stars": null,
    "gained_stars": null,
    "trending_range": null,
    "popular_repo": "hushmac/hush",
    "language_color": null,
    "first_seen_at": "2026-01-01T09:30:00+00:00",
    "source": "github"
  }
]
```

</details>

### Compatibility

Fields may be added. Renames and removals are announced in the [changelog](../CHANGELOG.md). Versions up to 0.2.2 lack `source`, and version 0.1.0 also lacks `language_color` and `first_seen_at` in its JSON. When opened in a newer version, its saved entries have a null `language_color` and its saved developers have their login as `description`.

## Exit status

| Status | Meaning |
|---|---|
| `0` | Success, including empty results and cancelling with Esc or Ctrl-C in fzf, or Enter at the numbered prompt. |
| `1` | A request, storage, output, or picker error, or a missing name in `forget`. |
| `2` | Invalid arguments. Usage and the reason go to standard error. |
| `130` | Ctrl-C outside fzf, including at the numbered prompt. |

Status 1 usually includes a one-line message on standard error starting with `trending-new:`. A broken pipe can end silently. Possible causes include the following.

- GitHub or Best GitHub Repos couldn’t be reached, returned an error, rejected a filter, or returned a page the tool couldn’t verify or read.
- The history couldn’t be opened, upgraded, or written. It may be busy or require a newer version.
- `forget` couldn’t find one or more names. Successful removals still apply.
- `--open` had no interactive input, fzf failed, or the numbered prompt couldn’t read the reply.
- Standard output was closed, couldn’t accept the data, or used an encoding that couldn’t represent the text.

For recovery steps, see [troubleshooting](troubleshooting.md).

## Environment variables

### Storage and network

- **`XDG_DATA_HOME`** selects the base folder for [history](#files). Use an absolute path.
- **`HTTPS_PROXY`** and **`NO_PROXY`** tell Requests which proxy to use and which hosts to exclude.
- **`REQUESTS_CA_BUNDLE`** points to a certificate bundle to trust in place of the built-in one.

### Terminal and picker

- **`TRENDING_NEW_MOTION`** accepts `off` to hide the progress line. With `reveal`, you see progress and short results appear line by line. Other values show progress alone. Case and surrounding spaces are ignored.
- **`NO_COLOR`** removes colour when non-empty. Bold, dim, and links stay.
- A non-empty **`FORCE_COLOR`** or **`TTY_COMPATIBLE=1`** keeps styling and links in a pipe or file. **`TTY_COMPATIBLE=0`** requests plain output, even in a terminal.
- **`TERM`** set to `dumb` or `unknown` gives plain output without progress.
- **`COLUMNS`** can specify a positive width. A zero or unmeasurable width falls back to 80 columns. Listings and history still stop at 100.
- The picker ignores **`FZF_DEFAULT_OPTS`** and **`FZF_DEFAULT_OPTS_FILE`** so extra output cannot be mistaken for a selection.
- **`LC_ALL`**, **`LC_CTYPE`**, and **`LANG`** influence the locale. Use an encoding that can represent the output, such as UTF-8. If encoding fails during a fetch, the run exits with status 1 and records no entries.

## Files

On macOS and Linux, history lives in one SQLite database. There’s no configuration file.

- With an absolute `XDG_DATA_HOME`, the file is `$XDG_DATA_HOME/trending-new/state.sqlite3`.
- Otherwise the file is `~/.local/share/trending-new/state.sqlite3`.

The database stores each entry’s details and the time it was first shown. A recording check, `history`, or `forget` can create the file and upgrade an older database. A preview with `--peek` does neither. A newer, unsupported database format requires an upgrade of trending-new.

Older databases may contain multiple spellings of a name. History shows the earliest entry. If timestamps tie, the first row recorded wins. Other spellings stay in the database until `forget` removes them together. A preview uses the same first-seen times before an upgrade.

To keep a backup when [starting over](install.md#start-with-an-empty-history), close running checks and move the folder containing the database.

## How a run works

### What counts as new

An entry is new when its name is absent from the local history for its kind. Repository and developer histories are separate. Names match regardless of ASCII case. A new star count, another language filter, or a return to a list doesn’t make an entry new again.

Within a run, the first requested page containing an entry wins. Lists are checked in daily, weekly, then monthly order. Within each list, sources follow GitHub Trending, Best GitHub Repos trending, then Best GitHub Repos picks order, or the order of your `--source` options, with languages in the order you requested. Network completion order doesn’t affect the result.

With `--limit`, the first entries in that order are shown and recorded. The others stay new and lead the next check, as long as they’re still listed.

### Fetching

Each source, list, and language combination needs one page—for repositories, Best GitHub Repos fetches both its trending list and its curated picks. Up to four pages are fetched at once. All requested pages must succeed before any results appear. The tool verifies selected language filters on pages with results so an ignored filter cannot record unrelated repositories. Best GitHub Repos does not support `--spoken-language` or a daily developers list; when both sources are active, those unsupported pages are skipped.

If a page fails after any retries, the run stops scheduling work and cancels retry waits. Requests already in flight may finish. No entries are shown or recorded.

### Recording

A normal check saves new entries once the entire output has been written and flushed. A reader such as `head` can accept more than it displays. Use `--peek` to read only part of a listing without recording it.

- Recording runs take turns. A run waits up to five seconds for the write lock. If the lock or the initial database write fails, no results are printed.
- If writing the output fails or is interrupted, the new entries aren’t saved.
- If the final commit fails after printing, the command warns that entries may reappear and exits with status 1.
- Picking pages happens after recording. A picker failure leaves the entries in history.
- A preview can briefly hold a read lock. It releases it before printing and never requests a write lock.

### Retries and timeouts

A connection failure, a timeout, HTTP 429, or an HTTP 5xx response can trigger a retry. There are up to three attempts, with waits of one and then two seconds. A numeric `Retry-After` value in whole seconds replaces the wait, up to 30 seconds. Other HTTP errors such as 404 fail immediately.

Each attempt allows five seconds to connect and 20 seconds without receiving data.

### What is sent

The tool requests public GitHub Trending and Best GitHub Repos (`bestgithubrepositories.com`) pages over HTTPS. The address includes the requested list and any filters. The user agent is `trending-new/<version>`. No account or token is required. Requests may use credentials for those hosts from your `~/.netrc` file.

History searches and removals run locally. With `--open`, the addresses you choose go to your browser.
