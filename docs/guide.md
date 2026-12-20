# Using trending-new

[Install](install.md) · **Guide** · [Automation](automation.md) · [Troubleshooting](troubleshooting.md) · [Reference](reference.md)

## Your first run

Using the 0.1.0 binary? It shows a table and different messages. See the [examples for that release](https://github.com/NicolasSchuler/trending-new/blob/v0.1.0/README.md).

**1. Preview today’s list**

```bash
trending-new daily --peek
```

You’ll see the repositories on today’s list that aren’t in your history. With an empty history, that’s the whole list. This preview doesn’t mark anything as seen.

**2. Save today’s results to your history**

```bash
trending-new daily
```

Run the same command a second time. If the list hasn’t changed, you’ll see **Nothing new**. You’re caught up.

**3. Revisit the results**

```bash
trending-new history
```

You can find a project here even after it leaves the trending lists. The star counts are from when you first saw it.

## Everyday tasks

[Lists](#check-one-list) · [A few at a time](#read-a-few-at-a-time) · [Languages](#only-some-languages) · [Previews](#look-without-recording) · [Browser](#open-entries-in-your-browser) · [History](#find-something-you-saw-before) · [Forget an entry](#show-something-again) · [Developers](#trending-developers)

### Check one list

Check this week’s repositories in one command.

```bash
trending-new weekly
```

You can also use `trending-new daily` or `trending-new monthly`, or name two lists, as in `trending-new daily weekly`. To check all three lists together, run `trending-new` or `trending-new all`.

The output starts with the daily list, then weekly, then monthly. Each list has a part for every source with something new, and the last lines count what was found where.

**What counts as new?** If you recorded a repository on Monday’s daily list, it stays out of Friday’s weekly results. Changing the language filter or source also keeps your history. When a project appears on several lists in one run, it appears under the first match: daily before weekly before monthly, and within a list GitHub Trending before Best GitHub Repos (trending, then curated picks). A line starting with *also* names the other lists it is on.

To check only one source, pass `--source`:

```bash
trending-new daily --source github --peek
trending-new daily --source bestgithubrepos --peek
```

Best GitHub Repos has two parts, its trending lists and its curated picks. To check only one of them, use its own name.

```bash
trending-new daily --source bestgithubrepos-trending --peek
trending-new weekly --source bestgithubrepos-picks --peek
```

### Read a few at a time

A first run can list more than a hundred repositories. To take them in smaller portions, set a limit.

```bash
trending-new --limit 20
```

You’ll see the first twenty, starting with the daily list. Only those are recorded. The summary says how many weren’t shown, and they lead your next check if they’re still trending.

### Only some languages

Try a Rust preview.

```bash
trending-new --language rust --peek
```

To follow Python and Go together, include both names in one check.

```bash
trending-new --language python --language go
```

Use the language from GitHub’s Trending address. For example, use `c++` for C++ and `jupyter-notebook` for Jupyter Notebook. GitHub’s language names can differ from the ones you use locally.

You can also choose the language of the descriptions. This example checks today’s list for Python projects with English descriptions.

```bash
trending-new daily --language python --spoken-language en
```

Use a code such as `en` or `zh`. Spoken-language filtering applies to GitHub Trending repositories only. Both kinds of language filter apply to repositories only.

### Look without recording

```bash
trending-new --peek
```

The preview checks your existing history. New entries remain available for your next check as long as they’re still trending. This is useful with a pager or `head`, where you might read only part of the output.

If you’d prefer to skip the initial backlog, `trending-new > /dev/null` records the current repositories without displaying them. You can still find them in history.

### Open entries in your browser

In terminals that support links, such as iTerm2, Ghostty, Kitty, and WezTerm, try Cmd-click or Ctrl-click on a name. To choose several pages together, use the picker.

```bash
trending-new --peek --open
```

- **With [fzf](https://github.com/junegunn/fzf)**, type to filter, press Tab to mark entries, then press Enter to open them. Esc cancels.
- **With numbered choices**, enter numbers such as `1,3`, or type `a` for all. Press Enter with an empty answer to cancel.

The picker needs an interactive terminal and appears only when there are results. Without `--peek`, a check records every entry it lists before you choose any pages. Cancelling leaves those entries in history. To reopen the picker later, run `trending-new history --open`.

### Find something you saw before

Remember a word from a project’s name or description? Search your local history, even when you’re offline.

```bash
trending-new history --search database
```

You can narrow the results by language and open a match directly.

```bash
trending-new history --language rust --search database --open
```

Searches ignore case. In history, `--language "jupyter notebook"` also matches `jupyter-notebook`. If you see *showing N of M*, try a larger limit, such as `trending-new history --limit 100`. The filters apply before the limit.

### Show something again

To remove a specific entry from your history, replace `owner/repo` with its GitHub name. You can pass several names together. Use names instead of URLs.

```bash
trending-new forget owner/repo
```

The project can appear again the next time it trends on a list you check. If some names are missing, the command reports them and still removes the matches.

### Trending developers

Discover people on this week’s list.

```bash
trending-new weekly --developers
```

You’ll see each developer’s login, their display name, and a popular repository when one is listed. Developers have their own history.

```bash
trending-new history --developers
```

To forget a developer, use their login in place of `some-login` in `trending-new forget --developers some-login`.

## More help

### Prebuilt binary

[Choose a download for macOS or Linux](install.md#prebuilt-binary). The release you install may look different from the version on `main`.

### Scripts and cron

[Automate a check](automation.md), keep a separate history for a scheduled job, or export the entries you’ve already seen.

### Troubleshooting

[Find a message or symptom](troubleshooting.md), or [read the output reference](reference.md#reading-the-output) for the symbols, counts, and result lines.

For commands and options in your installation, start with `trending-new --help`. It also lists the one-letter forms of common options, such as `-l rust -p` for `--language rust --peek`. Recent versions also provide `trending-new history --help` and `trending-new forget --help`.
