# Troubleshooting

[Install](install.md) · [Guide](guide.md) · [Options](options.md) · [Automation](automation.md) · **Troubleshooting** · [Reference](reference.md)

[Unexpected results](#unexpected-results) · [Installation](#installation) · [Connection and storage](#connection-and-storage) · [Terminal and browser](#terminal-and-browser) · [Report a problem](#reporting-a-problem)

## Unexpected results

### Why does it say “Nothing new”?

You may already be caught up. Check what’s in your history.

```bash
trending-new history
```

If you expected a project, a script or an earlier command may have recorded it. A run can write more entries to a file, pager, or pipe than you read. Language filters and sources also share the same repository history.

- To look again, try `trending-new history --open`.
- To get back everything that the last check recorded, [undo it](guide.md#undo-a-check).
- To keep a project eligible for a future check, [forget the entry](guide.md#show-something-again).
- For previews, add `--peek`. For scheduled checks, [use a separate history](automation.md#schedule-a-daily-check).

### Why does it say “Nothing trending”?

The requested lists are empty for those filters right now. Try a broader check such as `trending-new daily --peek`. In JSON, both empty results appear as `[]`. See [result lines](reference.md#result-lines) for the distinction.

### A language filter doesn’t work

Check the spelling against the language in the GitHub Trending address. For example, try `--language jupyter-notebook`. For the language of descriptions, use a code such as `--spoken-language en`.

If the command says that a page *does not confirm the language*, [update trending-new](install.md#upgrade-uninstall-and-start-over) first. If the newest version says the same and the filter works on the website, please [report the problem](#reporting-a-problem). Nothing from that page was recorded, so its entries stay new.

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

Release 0.1.0 shows a table with emoji headings and has fewer options. Its [own README](https://github.com/NicolasSchuler/trending-new/blob/v0.1.0/README.md) describes them. It can also record entries before it writes JSON, so look in your history before you repeat a failed check.

For the layout and commands in these pages, upgrade with [Homebrew](install.md#with-homebrew), [uv](install.md#with-uv), or a [prebuilt binary](install.md#prebuilt-binary). Your history comes along. In JSON, repositories that 0.1.0 saved have no `language_color`, and its developers have their login as `description`. 0.1.0 recorded each list and language separately, so you need to run `trending-new forget --last-run` once for each to undo one of its checks.

## Connection and storage

### A site is slow, busy, or down

A check goes on without the pages it can’t get. It shows and records everything else, then names what is missing, as in *Could not check Best GitHub Repos: the server answered HTTP 503*. The missing entries stay new, so a later check brings them.

- **The connection failed or timed out**, or there was **no complete answer within 30 seconds.** Check your network connection, then try again. If the message names an HTTP error as well, go by that.
- **HTTP 429**, or another error that tells you to **wait**. The site wants fewer requests. Wait as long as the message says before the next check, and ask for fewer lists or languages at a time.
- **HTTP 500, 502, 503, or 504.** The site itself is in trouble. Try again later. For GitHub, see its [status page](https://www.githubstatus.com/).

While one site is down, you can check the other alone with `--source github` or `--source bestgithubrepos`.

### The proxy or secure connection failed

Check `HTTPS_PROXY` and any exceptions in `NO_PROXY`. If your organisation uses its own certificate authority, ask for its trusted certificate bundle and set `REQUESTS_CA_BUNDLE` to that file. See [environment variables](reference.md#environment-variables).

### The page structure may have changed

GitHub or Best GitHub Repos occasionally changes its pages, and an older version may no longer read them. [Update trending-new](install.md#upgrade-uninstall-and-start-over) first. If the newest version has the same problem, please [report it](#reporting-a-problem). The check goes on without such a page and records nothing from it.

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
