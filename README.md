<p align="center">
  <img src="docs/icons/peek.svg" width="120" height="80" alt="Peek, a blue-winged magpie carrying a gold star">
</p>

# trending-new

**GitHub Trending in your terminal, minus everything it has already shown you.**

![A dark terminal window running trending-new twice. The first run lists four new repositories, three from the daily list and one from the weekly list, each with a coloured language dot, its total stars, and the stars it gained. The second run prints "Nothing new · 47 repositories checked across 3 lists · last new entry just now".](docs/demo.svg)

*Run it twice in a row: the second run has nothing new to show. The repositories in the picture are made up.*

If you check GitHub Trending often, you keep scrolling past the same repositories, and the daily, weekly, and monthly lists repeat each other. trending-new remembers what it has shown you and lists only what it has not shown you before. It reads the public Trending pages, so you need no GitHub account or token.

- **Only what is new.** One run checks the daily, weekly, and monthly lists and shows each repository once.
- **Just your languages.** Only Rust and Go, only descriptions in English, or trending developers instead of repositories.
- **Straight to the browser.** Names are clickable in terminals that support links, and `--open` lets you pick several entries to open.
- **A history you can search.** Find the repository you saw last week, even if all you remember is a word from its description.
- **Safe to retry a failed fetch.** If GitHub cannot be reached, nothing is shown and nothing is recorded.
- **Ready for scripts.** `--json` prints a JSON array for `jq`, cron jobs, or a morning notification.

## Install

With [uv](https://docs.astral.sh/uv/), which also needs git:

```bash
uv tool install git+https://github.com/NicolasSchuler/trending-new
```

uv fetches Python 3.11 or newer if you do not have it. If it warns that its tool directory is not on your `PATH`, run `uv tool update-shell` and open a new terminal.

Rather have a single file and no Python? Download a [prebuilt binary for macOS or Linux](docs/guide.md#prebuilt-binary).

## Try it

```bash
trending-new                          # what is new on the daily, weekly, and monthly lists
trending-new --language rust --open   # only Rust, then pick entries to open in the browser
trending-new history --search agent   # find something you were shown before
trending-new --peek                   # look without recording anything
```

The first run lists everything on the three lists, usually a few dozen repositories, because all of it is new to you. Run it again and it says **Nothing new**. From then on, each run shows only what it has not shown you yet; once a day works well. For a smaller start, try `trending-new daily`.

`trending-new --help` shows every command and the options for checking Trending; `trending-new history --help` and `trending-new forget --help` cover those two commands.

## Documentation

- [Guide](docs/guide.md): installing, upgrading, and uninstalling; the first run; everyday tasks; scripts and cron; troubleshooting
- [Reference](docs/reference.md): reading the output, JSON fields, exit status, environment variables, files, and how a run works
- [Changelog](CHANGELOG.md): what changed in each release

## Feedback and contributing

Something looks wrong? GitHub may have changed its Trending page. Please [open an issue](https://github.com/NicolasSchuler/trending-new/issues) and include the output of `trending-new --version`. To work on the code, see [CONTRIBUTING.md](CONTRIBUTING.md).

## Licence

See [LICENSE](LICENSE).
