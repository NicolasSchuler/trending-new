# Commands and options

[Install](install.md) · [Guide](guide.md) · **Options** · [Automation](automation.md) · [Troubleshooting](troubleshooting.md) · [Reference](reference.md)

<!-- docs/options.py writes this page from the command grammar. Run `just options` to update it. -->

This page describes the code on this branch. For the version you have installed, run `trending-new --help`, or `trending-new help history` for a single command.

The command word can come before or after options. `--help` goes with every command, and `trending-new --version` shows the version. The [guide](guide.md) shows the options at work, and the [reference](reference.md#combining-options) says which ones exclude each other.

## Commands

| Command | What it does |
|---|---|
| `all` | Check the daily, weekly, and monthly lists (the default). |
| `daily` | Check the daily list. |
| `weekly` | Check the weekly list. |
| `monthly` | Check the monthly list. |
| `history` | List what was shown before. |
| `forget` | Make entries new again. |
| `completion` | Print a script that completes commands with Tab. |
| `help` | Explain a command, such as history. |

## Checking lists

These go with `all`, `daily`, `weekly`, and `monthly`. Several lists can be checked together, as in `trending-new daily weekly`.

| Option | What it does |
|---|---|
| `-l NAME`, `--language NAME` | Only repositories in this language, e.g. python or rust; repeat to combine. |
| `--spoken-language CODE` | Only repositories described in this spoken language, e.g. en or zh. |
| `--source NAME` | Only check this source: github, bestgithubrepos (both of the next), bestgithubrepos-trending, or bestgithubrepos-picks; repeat to combine. |
| `-d`, `--developers` | Check trending developers instead of repositories. |
| `-p`, `--peek` | Show new entries without recording them, so they stay new. |
| `-o`, `--open` | Afterwards, pick entries to open in the browser. |
| `--json` | Print a JSON array instead of the listing; entries are still recorded unless `--peek`. |
| `-n N`, `--limit N` | Show and record at most N new entries, taking turns between the lists and sources; the rest stay new. |

## Reading your history

These go with `history`.

| Option | What it does |
|---|---|
| `-l NAME`, `--language NAME` | Only entries in this language, however it is spelled; repeat to combine. |
| `-d`, `--developers` | List developers instead of repositories. |
| `-o`, `--open` | Afterwards, pick entries to open in the browser. |
| `--json` | Print a JSON array instead of the listing; `--limit` applies too. |
| `--search TEXT` | Only entries whose name or description contains TEXT, ignoring case. |
| `-n N`, `--limit N` | Show at most N entries (default: 50). |

## Forgetting entries

These go with `forget`.

| Option | What it does |
|---|---|
| `IDENTIFIER` | A repository as owner/repo, or its address on GitHub; with `--developers`, a login. |
| `-d`, `--developers` | Forget developers instead of repositories. |
| `--last-run` | Undo the last check that recorded entries; run it again to undo the one before it. |

## Completing commands with Tab

This goes with `completion`. You need it once, to [set up your shell](install.md#complete-commands-with-tab).

| Option | What it does |
|---|---|
| `SHELL` | The shell: bash, zsh, or fish. |
