# Using trending-new

This page covers tasks: installing, the first run, everyday use, scripts, and fixing problems. The three help screens, `trending-new --help`, `trending-new history --help`, and `trending-new forget --help`, describe every option; output formats and exact behaviour are in [the reference](reference.md).

## Install

### With uv

[uv](https://docs.astral.sh/uv/) installs trending-new into an environment of its own:

```bash
uv tool install git+https://github.com/NicolasSchuler/trending-new
```

- uv needs git to install from GitHub. See [Troubleshooting](#troubleshooting) if it says "Git executable not found".
- uv fetches Python 3.11 or newer if you do not have it.
- If uv warns that its tool directory "is not on your PATH", run `uv tool update-shell` and open a new terminal.
- This installs the newest code on main. To install a release instead, add its tag from the [releases page](https://github.com/NicolasSchuler/trending-new/releases): `uv tool install git+https://github.com/NicolasSchuler/trending-new@v<version>`. Release 0.1.0 cannot be installed this way.

### Prebuilt binary

Each release has standalone executables that need no Python:

| Target | Machines |
|---|---|
| `macos-arm64` | Macs with Apple silicon |
| `macos-x86_64` | Macs with an Intel processor |
| `linux-x86_64` | 64-bit Intel or AMD Linux |
| `linux-arm64` | 64-bit Arm Linux |

There is no Windows build, and trending-new is untested on Windows. There is no musl build either: on Alpine and similar systems, install with uv. The Linux builds are made on Ubuntu 22.04 (glibc 2.35), so older systems may not run them.

In bash or zsh, these lines pick the archive for your machine, unpack only the executable into `~/.local/bin`, and run it once:

```bash
target=$(uname -s | sed 's/Darwin/macos/;s/Linux/linux/')-$(uname -m | sed 's/aarch64/arm64/')
mkdir -p ~/.local/bin
curl -fsSL "https://github.com/NicolasSchuler/trending-new/releases/latest/download/trending-new-$target.tar.gz" \
  | tar -xz -C ~/.local/bin trending-new
~/.local/bin/trending-new --version
```

The last line works whether or not `~/.local/bin` is on your PATH. The archive also holds `LICENSE` and `THIRD_PARTY_NOTICES.md`, which the snippet leaves out. The executable is a little slower to start than a uv install, because it unpacks itself first.

On macOS, the executables are ad-hoc signed, not signed with an Apple Developer ID or notarised. Files downloaded with `curl` as above are not quarantined, so macOS runs them. If you downloaded the archive in a browser instead, clear the quarantine flag with `xattr -d com.apple.quarantine ~/.local/bin/trending-new`.

#### Put ~/.local/bin on your PATH

Run `command -v trending-new`. If it prints a path, you are done. If it prints nothing, add the folder for your shell:

| Shell | Command |
|---|---|
| zsh (the macOS default) | `echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.zshrc` |
| bash | `echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.bashrc` (on macOS, use `~/.bash_profile`, which macOS terminals read instead) |
| fish | `fish_add_path ~/.local/bin` |

Then open a new terminal. On Ubuntu, `~/.profile` adds `~/.local/bin` by itself, but only if the folder existed when you logged in: use the bash line above, or log out and back in.

#### Check the download (optional)

Each release has a `SHA256SUMS` file. To check the archive before unpacking it, use these lines instead of the ones above. Run them in an empty folder, after setting `target` as above:

```bash
curl -fLO "https://github.com/NicolasSchuler/trending-new/releases/latest/download/trending-new-$target.tar.gz"
curl -fLO "https://github.com/NicolasSchuler/trending-new/releases/latest/download/SHA256SUMS"
shasum -a 256 -c --ignore-missing SHA256SUMS
```

On Linux, use `sha256sum -c --ignore-missing SHA256SUMS` for the last line. The check prints `OK` after the archive's name. Only if it does, unpack the executable:

```bash
mkdir -p ~/.local/bin
tar -xzf "trending-new-$target.tar.gz" -C ~/.local/bin trending-new
```

### From a checkout

To run the code of a git checkout directly, follow the setup in [CONTRIBUTING.md](../CONTRIBUTING.md).

### Upgrade, uninstall, and start over

| Installed with | Upgrade | Uninstall |
|---|---|---|
| uv, following main | `uv tool upgrade trending-new` | `uv tool uninstall trending-new` |
| uv, pinned with `@v<version>` | `uv tool install --force git+https://github.com/NicolasSchuler/trending-new@v<new version>` | `uv tool uninstall trending-new` |
| Prebuilt binary | Run the install lines again | `rm ~/.local/bin/trending-new` |
| Checkout | `git pull && uv sync` in the checkout | Remove the link from `~/.local/bin`, then the checkout |

A pinned install stays on its tag, because `uv tool upgrade` does nothing for it. All three methods usually put `trending-new` in `~/.local/bin`, so uninstall the old one before you switch to another.

Upgrading and uninstalling keep your history. To start over, so that everything is new again, delete it with `rm -r ~/.local/share/trending-new` (or `$XDG_DATA_HOME/trending-new` if you set `XDG_DATA_HOME`). [Files](reference.md#files) has the details.

## Your first run

```bash
trending-new
```

The first run lists everything on the daily, weekly, and monthly lists, usually a few dozen repositories, because all of it is new to you. Each repository appears once, under the first list it is on: one that trends today and this week is listed under Daily only.

Run it again straight away and you get a single line, such as:

```text
Nothing new · 47 repositories checked across 3 lists · last new entry just now
```

- **47 repositories checked** is how many different repositories the lists held.
- **across 3 lists** means the daily, weekly, and monthly lists. It is left out when you check one list.
- **last new entry just now** is how long ago a run last recorded a new repository (or developer, with `--developers`), whatever the filters of that run or this one.

From then on, each run shows only what it has not shown you yet. For a smaller start:

- `trending-new daily` checks one list.
- `trending-new --language rust` checks only Rust repositories.
- `trending-new > /dev/null` records the whole backlog without showing it, so later runs show only what joins the lists after it.

Names are links. In a terminal that supports them, such as iTerm2, Ghostty, Kitty, or WezTerm, Cmd-click or Ctrl-click a name to open its page. [Reading the output](reference.md#reading-the-output) explains the ★, ↑, and coloured dots.

## Everyday tasks

### Check one list

```bash
trending-new daily        # or weekly, or monthly
trending-new all          # the daily, weekly, and monthly lists, as with no command
```

### Only some languages

```bash
trending-new --language rust
trending-new --language python --language go   # repeat to combine
trending-new daily --spoken-language en        # only descriptions in English
```

- Use the name from GitHub's Trending addresses: `github.com/trending/c++` means `--language c++`, and Jupyter Notebook is `jupyter-notebook`.
- A name GitHub does not know is reported as an error, not shown as an empty list.
- `--spoken-language` takes a code such as `en` or `zh`.
- Neither option works with `--developers`.
- What a filtered run shows counts as shown for every later run, filtered or not.

### Look without recording

```bash
trending-new --peek
```

`--peek` shows what is new without recording it, so those entries stay new for your next run, as long as they still trend. It leaves an older database unchanged and creates no files on a first run.

Use it when you pipe the output into `head` or a pager. A normal run records entries once they have been written, whether or not you get to read them.

### Open entries in your browser

```bash
trending-new --open             # pick from what is new
trending-new history --open     # pick from what history lists
```

After the listing, `--open` lets you pick entries to open in your browser. With [fzf](https://github.com/junegunn/fzf) installed, type to filter, press Tab to mark several, Enter to open, and Esc to cancel. Without fzf, the entries are numbered: type numbers separated by commas or spaces, `a` for all, or just press Enter to cancel.

After a check, the picker appears only when something new was listed. It works with `--peek`, needs an interactive terminal, and cannot be combined with `--json`. The picker uses its own fzf settings. If it fails to start after a recording run, try `trending-new history --open` once you have fixed fzf.

### Find something you saw before

```bash
trending-new history                                 # newest first, grouped by day
trending-new history --search agent                  # "agent" in the name or description
trending-new history --language "jupyter notebook"   # spaces match hyphens
```

- `--search` and `--language` ignore case.
- The filters apply before `--limit`. When more entries match than are shown, the heading says "showing N of M"; pass a larger `--limit` to see more.
- Stars and gains are the values from when the entry was first shown, not current ones.

### Show something again

```bash
trending-new forget owner/repo other/repo
trending-new forget --developers some-login
```

- Write `owner/repo` in any case. A URL is not accepted.
- Names that are not in the history are reported and the exit status is 1, but the names that were found are still removed.
- A forgotten entry is shown again the next time it is on a list you check.

### Trending developers

```bash
trending-new --developers
trending-new weekly --developers
trending-new history --developers
```

Each developer line shows the login, the display name, and the developer's popular repository when GitHub lists one. Developers have their own history, separate from repositories.

## Scripts and cron

### Decide what a script may record

A script that runs `trending-new --json` records what it prints, like any other run, so those entries no longer appear when you run trending-new yourself. Choose one:

- `--peek --json` records nothing, so the script and you see the same new entries.
- Give the script a history of its own with an absolute `XDG_DATA_HOME`, as in `XDG_DATA_HOME=$HOME/.trending-new-cron trending-new daily --json`. A relative path is ignored, and the script then uses your history.

### Read the output

Standard output carries only results: the listing, the JSON array (`[]` when nothing is new), or the one-line result. The progress line, retry notes, the numbered picker, and error messages go to standard error.

```bash
trending-new daily --peek --json | jq -r '.[].url'
```

[JSON output](reference.md#json-output) describes the fields.

### Check the exit status

0 means success, including when nothing is new. Anything else means the run did not finish as asked; [Exit status](reference.md#exit-status) lists the values.

### A crontab line

```text
0 9 * * * XDG_DATA_HOME=$HOME/.trending-new-cron $HOME/.local/bin/trending-new daily --json > $HOME/trending/$(date +\%F).json
```

- cron runs with a short PATH, so use the full path to `trending-new`. `command -v trending-new` shows it.
- `%` is special in a crontab, so write it as `\%`.
- Create the output folder first: `mkdir -p ~/trending`.
- If the job fails with "Use a UTF-8 locale", put a UTF-8 locale such as `LANG=en_US.UTF-8` or `LANG=C.UTF-8` in front of the command.

### Export your history

```bash
trending-new history --json --limit 1000000 > repositories.json
trending-new history --developers --json --limit 1000000 > developers.json
```

`--limit` applies to `--json` too, so pass a value larger than your history.

### When runs overlap

Runs that record take turns. If one cannot get the write lock within 5 seconds, it stops before printing. Try again once the other run finishes. If you see "Results were printed but could not be recorded", the final save failed. The next run may show the same entries again. `--peek` needs only read access. [How a run works](reference.md#how-a-run-works) has the details.

## Troubleshooting

Most messages say what went wrong and what to do. This section covers the rest, by the message or symptom you see.

### Installing

**`command not found: trending-new` or `trending-new: command not found`.** The folder it was installed in is not on your PATH. After a uv install, run `uv tool update-shell` and open a new terminal. For the binary, see [Put ~/.local/bin on your PATH](#put-localbin-on-your-path).

**uv says "Git executable not found", or macOS asks to install the Command Line Tools.** uv needs git to install from GitHub. Install git with your package manager, or on macOS accept the offer (the Command Line Tools include git), then run the install again.

**`curl: (22) The requested URL returned error: 404`**, followed by `Not found in archive` (macOS) or `gzip: stdin: unexpected end of file` (Linux). There is no build for your machine. Compare `uname -sm` with the four targets under [Prebuilt binary](#prebuilt-binary), and use uv if none fits.

**macOS refuses to open the file.** The archive was downloaded in a browser, so macOS quarantined it. Run `xattr -d com.apple.quarantine ~/.local/bin/trending-new`.

**uv says "Executable already exists: trending-new".** An older binary or a checkout link is already at `~/.local/bin/trending-new`. Remove it with `rm ~/.local/bin/trending-new` and install again. Your history is not affected.

**`unrecognized arguments: --version`, or a table with emoji column headings.** You are running release 0.1.0. Upgrade as shown in [Upgrade, uninstall, and start over](#upgrade-uninstall-and-start-over).

### Running

**"the proxy could not be reached" or "the secure connection could not be set up".** trending-new uses the proxy in `HTTPS_PROXY`, except for hosts listed in `NO_PROXY`. Check that it is right, or set it if your network needs a proxy, for example `HTTPS_PROXY=http://proxy.example.com:8080`. If your network inspects HTTPS with its own certificate, set `REQUESTS_CA_BUNDLE` to a file that contains that certificate. See [Environment variables](reference.md#environment-variables).

**"its page structure may have changed".** GitHub has probably changed its Trending page, so trending-new cannot read it. Nothing was shown or recorded. Check whether a newer release exists; if not, please report it as the message asks.

**Any other message.** Any other error is one line that starts with `trending-new:`. It says what went wrong, and usually what to do: for example, a language GitHub does not know, a state file that cannot be opened, another run using the history, or `--open` without a terminal.

- Temporary network failures are retried before you see a message.
- A command line it does not understand prints the usage and names the problem, for example which command an option belongs to.
- A failed request or an unverified filter leaves the history unchanged. If you received output followed by a save error, check [When runs overlap](#when-runs-overlap).

### Results

**It always says "Nothing new", or entries you never read are gone.** Something else recorded them: a script or cron job running `--json` on your history, or a run whose output went into `head`, a pager, or a file. `trending-new history` shows what was recorded, and `forget` makes entries new again. From now on, use `--peek` for those runs, or give scripts their own history (see [Scripts and cron](#scripts-and-cron)).

**Codes such as `[1m` and `[0m` in a file or pipe.** A non-empty `FORCE_COLOR`, or `TTY_COMPATIBLE=1`, is set in your environment and keeps the styling on. Put `TTY_COMPATIBLE=0` in front of the command for plain text.

**Names are not clickable.** Links need a terminal that supports them, such as iTerm2, Ghostty, Kitty, or WezTerm. They are also left out when the output goes to a pipe or a file.

### Reporting a problem

Please [open an issue](https://github.com/NicolasSchuler/trending-new/issues) and include:

- the output of `trending-new --version` (uv installs from main print the number of the last release)
- how you installed it: with uv, as a prebuilt binary, or from a checkout
- your system, from `uname -sm`
- the command you ran and its full output, including any error message
