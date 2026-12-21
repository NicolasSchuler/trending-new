# Install trending-new

**Install** · [Guide](guide.md) · [Options](options.md) · [Automation](automation.md) · [Troubleshooting](troubleshooting.md) · [Reference](reference.md)

- **[With Homebrew](#with-homebrew)** you get the latest release for macOS or Linux via `NicolasSchuler/tap`, with no Python setup.
- **[With uv](#with-uv)** you get the released package from PyPI (or the code on `main` with Git).
- **[With a prebuilt binary](#prebuilt-binary)** you get the latest release for macOS or Linux directly from GitHub.
- **[From a checkout](../CONTRIBUTING.md#set-up)** you can run and change the source code.

Already installed? [Complete commands with Tab](#complete-commands-with-tab), or see [upgrading, switching, and uninstalling](#upgrade-uninstall-and-start-over).

## With Homebrew

Install from the tap on macOS or Linux with [Homebrew](https://brew.sh/):

```bash
brew install NicolasSchuler/tap/trending-new
```

Check the installation.

```bash
trending-new --help
```

If you see the list of commands, you’re ready for [your first run](guide.md#your-first-run).

## With uv

You’ll need [uv](https://docs.astral.sh/uv/getting-started/installation/). The tool runs in its own environment. If you don’t have Python 3.11.5 or newer, [uv can download it](https://docs.astral.sh/uv/guides/install-python/).

```bash
uv tool install trending-new
```

You can also try a single preview without installing using `uvx trending-new daily --peek`, or install with `pipx install trending-new`.

If uv reports that its tool directory is missing from your `PATH`, run `uv tool update-shell` and open a new terminal.

Check the installation.

```bash
trending-new --help
```

If you see the list of commands, you’re ready for [your first run](guide.md#your-first-run).

To install the development branch (`main`) or pin a Git tag, install from GitHub (requires Git):

```bash
uv tool install git+https://github.com/NicolasSchuler/trending-new
```

To pin a release from Git, append `@` and its full tag from the [releases page](https://github.com/NicolasSchuler/trending-new/releases) to the URL.

## Prebuilt binary

The [latest release](https://github.com/NicolasSchuler/trending-new/releases/latest) includes prebuilt executables for macOS and Linux.

### Choose a download

Run `uname -sm` to identify your machine.

| System | Archive target |
|---|---|
| Mac with Apple silicon | `macos-arm64` |
| Mac with an Intel processor | `macos-x86_64` |
| Linux on 64-bit Intel or AMD | `linux-x86_64` |
| Linux on 64-bit Arm | `linux-arm64` |

The Linux builds use Ubuntu 24.04 with glibc 2.39. Older systems may need [uv](#with-uv). Use uv on musl systems such as Alpine. Windows is untested and has no prebuilt binary.

### Download and check the archive

Run these commands in **an empty folder** in Bash or zsh. They choose the archive for your machine and download the release checksums. Keep the same terminal open for the next steps.

```bash
os=$(uname -s | sed -e 's/Darwin/macos/' -e 's/Linux/linux/')
arch=$(uname -m | sed 's/aarch64/arm64/')
archive="trending-new-$os-$arch.tar.gz"
release=https://github.com/NicolasSchuler/trending-new/releases/latest/download
curl -fLO "$release/$archive"
curl -fLO "$release/SHA256SUMS"
```

On **macOS**, use `shasum` to check the archive.

```bash
shasum -a 256 -c --ignore-missing SHA256SUMS
```

On **Linux**, use `sha256sum`.

```bash
sha256sum -c --ignore-missing SHA256SUMS
```

Continue only if you see your archive’s name followed by `OK`. If either download failed or the checksum doesn’t match, [check the download](troubleshooting.md#download-problems) before going further.

### Install the executable

These commands unpack only the executable and stop if a file or link already occupies its path. If you have another installation, [switch methods](#upgrade-uninstall-and-start-over) first.

```bash
bin="$HOME/.local/bin"
if [ -e "$bin/trending-new" ] || [ -L "$bin/trending-new" ]; then
  echo "Already installed at $bin/trending-new"
else
  mkdir -p "$bin" && tar -xzf "$archive" -C "$bin" trending-new
fi
```

Check the installed command using its full path.

```bash
~/.local/bin/trending-new --help
```

The binary unpacks itself when it starts, so it can take a little longer to open than a uv installation. On macOS, the binaries have no Apple Developer ID signature or notarisation. If macOS blocks a download, see [opening the app on macOS](troubleshooting.md#macos-blocks-the-download).

### Put ~/.local/bin on your PATH

Run `command -v trending-new`. If it shows the path you just installed, try `trending-new daily --peek` to preview today’s list. See [your first run](guide.md#your-first-run) for what happens next.

If the command prints nothing, add the folder to your shell’s search path.

- In **zsh**, add `export PATH="$HOME/.local/bin:$PATH"` to `~/.zshrc`.
- In **Bash**, add the same line to `~/.bashrc`, or to `~/.bash_profile` for a macOS login shell.
- In **fish**, run `fish_add_path ~/.local/bin`.

Open a new terminal and try `trending-new --help` again.

## Complete commands with Tab

Your shell can complete commands, options, and sources when you press Tab. Homebrew installs the scripts for this; if nothing happens, [let your shell load them](https://docs.brew.sh/Shell-Completion). With any other installation, set up your shell once.

- In **Bash**, add `eval "$(trending-new completion bash)"` to `~/.bashrc`, or to `~/.bash_profile` for a macOS login shell.
- In **zsh**, add `eval "$(trending-new completion zsh)"` to `~/.zshrc`, below the line that runs `compinit`. If there is none, add `autoload -Uz compinit && compinit` first.
- In **fish**, run `trending-new completion fish > ~/.config/fish/completions/trending-new.fish`. Repeat it after an upgrade to get new options.

Open a new terminal, type `trending-new` and a space, and press Tab.

## Upgrade, uninstall, and start over

**Upgrading or uninstalling keeps your history.** Check `command -v trending-new` before switching methods. A Homebrew installation, a uv installation, a binary, and a link to a checkout can all put `trending-new` on your `PATH`.

### Update or remove a Homebrew installation

- To update, run `brew upgrade trending-new`.
- To uninstall, run `brew uninstall trending-new`.

### Update or remove a uv installation

- To update, run `uv tool upgrade trending-new`.
- A Git-pinned installation stays on its tag. To switch tags, run the install command again with `--force` and the new tag.
- To uninstall or switch to another method, run `uv tool uninstall trending-new`.

### With a binary or checkout

- **Binary.** To upgrade, download and verify the new archive first. Move the old executable aside, install the new one, and check that it starts. To uninstall, remove only the executable you installed.
- **Checkout.** To update, run `git pull` and `uv sync` in the checkout. To stop using the launcher, remove the link from `~/.local/bin`. Your working files stay in the checkout.

### Start with an empty history

To try a fresh history for a single command, use a temporary data folder.

```bash
XDG_DATA_HOME=$(mktemp -d) trending-new daily --peek
```

To start over permanently, close any running checks and move the [history folder](reference.md#files) to a backup location. You can restore it later. To revisit just one project, [forget that entry](guide.md#show-something-again) instead.
