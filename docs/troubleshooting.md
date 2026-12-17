# Troubleshooting

[Install](install.md) · [Guide](guide.md) · [Automation](automation.md) · **Troubleshooting** · [Reference](reference.md)

[Unexpected results](#unexpected-results) · [Installation](#installation) · [Connection and storage](#connection-and-storage) · [Terminal and browser](#terminal-and-browser) · [Report a problem](#reporting-a-problem)

## Unexpected results

### Why does it say “Nothing new”?

You may already be caught up. Check what’s in your history.

```bash
trending-new history
```

If you expected a project, a script or an earlier command may have recorded it. A run can write more entries to a file, pager, or pipe than you read. Language filters and sources also share the same repository history.

- To look again, try `trending-new history --open`.
- To keep a project eligible for a future check, [forget the entry](guide.md#show-something-again).
- For previews, add `--peek`. For scheduled checks, [use a separate history](automation.md#schedule-a-daily-check).

### Why does it say “Nothing trending”?

The requested lists are empty for those filters right now. Try a broader check such as `trending-new daily --peek`. In JSON, both empty results appear as `[]`. See [result lines](reference.md#result-lines) for the distinction.

### A language filter doesn’t work

Check the spelling against the language in the GitHub Trending address. For example, try `--language jupyter-notebook`. For the language of descriptions, use a code such as `--spoken-language en`.

If the command says it couldn’t verify the selected language, check the page on GitHub or Best GitHub Repos. If the filter is available there, please [report the problem](#reporting-a-problem). A failed check on the current version leaves entries available for your next run.

### Why are the star counts different on GitHub?

History keeps the values from the first time you saw each project. GitHub’s current counts can change. In history, each gain also names the list it came from.

## Installation

### Command not found

Run `command -v trending-new`. If it prints nothing, your shell may be missing the installation folder.

- **With uv**, run `uv tool update-shell` and open a new terminal.
- **With a binary**, try `~/.local/bin/trending-new --help`. If that works, [add the folder to your PATH](install.md#put-localbin-on-your-path).

### Git executable not found

Installing from GitHub (`git+https://...`) with uv requires Git. Install it with your package manager, or accept the Command Line Tools prompt on macOS, then [try the installation again](install.md#with-uv). Installing from PyPI (`uv tool install trending-new`), [Homebrew](install.md#with-homebrew), or a [prebuilt binary](install.md#prebuilt-binary) doesn’t require Git.

### Executable already exists

A previous installation or a link to a checkout may occupy the same path. Inspect it with `ls -l ~/.local/bin/trending-new`. Once you know which installation it belongs to, [switch installation methods](install.md#upgrade-uninstall-and-start-over). Your history is stored separately.

### Download problems

For a 404, compare the output of `uname -sm` with the [available targets](install.md#choose-a-download). If none fits, use uv.

If verification fails, stop before unpacking. Download the archive and `SHA256SUMS` from the same [release](https://github.com/NicolasSchuler/trending-new/releases) into a fresh folder. Check that the archive you chose is the one marked `OK`. If verification still fails, [report it](#reporting-a-problem).

### macOS blocks the download

The standalone binaries aren’t notarised by Apple. You can [install with uv](install.md#with-uv) or consult [Apple’s guidance for opening downloaded apps](https://support.apple.com/en-us/102445). If you’re unsure of the file’s origin or macOS reports malware, leave it blocked.

### The output looks different or --version is unrecognised

Release 0.1.0 uses a table with emoji headings. Check the available commands with `trending-new --help`. For the layout and commands shown in the README, upgrade to 0.2.0 or later with [Homebrew](install.md#with-homebrew), [uv](install.md#with-uv), or a [prebuilt binary](install.md#prebuilt-binary).

## Connection and storage

### The proxy or secure connection failed

Check `HTTPS_PROXY` and any exceptions in `NO_PROXY`. If your organisation uses its own certificate authority, ask for its trusted certificate bundle and set `REQUESTS_CA_BUNDLE` to that file. See [environment variables](reference.md#environment-variables).

### The page structure may have changed

GitHub or Best GitHub Repos occasionally changes its page layout. Check for an [update](install.md#upgrade-uninstall-and-start-over). If it still happens, please [report the problem](#reporting-a-problem). On the current version, a failed fetch records no entries.

### The history is busy or couldn’t be saved

- **In use.** Let the other check finish, then try again. A preview with `--peek` doesn’t need a write lock.
- **Could not open.** Check the path in the error, the available space, and the folder permissions.
- **Created by a newer version.** Upgrade trending-new before opening that history.
- **Results were printed but could not be recorded.** The next check may show the same entries again. [How a run works](reference.md#how-a-run-works) explains when results are saved.

## Terminal and browser

### Names aren’t clickable or the picker didn’t appear

Links need a terminal that supports them. Try `trending-new history --open` in an interactive terminal to choose from your saved results. A check with no new entries skips the picker. If the picker failed after a normal check, the entries are already in history.

### A file contains codes such as `[1m` or `[0m`

Check for `FORCE_COLOR` or `TTY_COMPATIBLE=1` in your environment. Use `TTY_COMPATIBLE=0 trending-new --peek` for plain output.

### trending-new reports an unknown command named “#”

Some interactive shells, including zsh, pass a pasted `#` comment to the command instead of ignoring it. Try just the command, leaving out the `#` and the words after it.

## Reporting a problem

Please [open an issue](https://github.com/NicolasSchuler/trending-new/issues) with the following details.

- The command, what you expected, and the relevant output or error.
- Your installation method and the output of `trending-new --version`, if supported. For a build from `main`, include the commit if you know it.
- Your operating system and processor from `uname -sm`.

Remove personal paths, credentials, proxy details, and any history you’d prefer to keep private.
