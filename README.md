<p align="center">
  <img src="https://raw.githubusercontent.com/NicolasSchuler/trending-new/main/docs/icons/peek.svg" width="120" height="80" alt="Peek, a blue-winged magpie carrying a gold star">
</p>

<h1 align="center">trending-new</h1>

<p align="center"><strong>GitHub Trending, without the repeats.</strong></p>

<p align="center"><a href="#quick-start">Quick start</a> · <a href="https://github.com/NicolasSchuler/trending-new/blob/main/docs/guide.md">Guide</a> · <a href="https://github.com/NicolasSchuler/trending-new/blob/main/docs/options.md">Options</a> · <a href="https://github.com/NicolasSchuler/trending-new/blob/main/docs/reference.md">Reference</a> · <a href="https://github.com/NicolasSchuler/trending-new/blob/main/CHANGELOG.md">Changelog</a></p>

Browse repositories and developers from GitHub Trending and [Best GitHub Repos](https://bestgithubrepositories.com/) in your terminal. Each run skips entries in your local history. You don’t need an account or token.

## Quick start

Install with [Homebrew](https://github.com/NicolasSchuler/trending-new/blob/main/docs/install.md#with-homebrew), [uv](https://github.com/NicolasSchuler/trending-new/blob/main/docs/install.md#with-uv), or a [macOS or Linux binary](https://github.com/NicolasSchuler/trending-new/blob/main/docs/install.md#prebuilt-binary).

```bash
brew install NicolasSchuler/tap/trending-new
```

Or with uv:

```bash
uv tool install trending-new
```

Want to look first? [uv](https://docs.astral.sh/uv/) can also run a preview without installing anything.

```bash
uvx trending-new daily --peek
```

Once installed, preview today’s repositories without adding them to your history.

```bash
trending-new daily --peek
```

Run `trending-new` to check the daily, weekly, and monthly lists across GitHub Trending and Best GitHub Repos and record each new repository once. If you only want GitHub Trending, add `--source github`.

![Two runs of trending-new. The first lists three daily repositories, two from GitHub Trending and one curated pick from Best GitHub Repos, and one weekly repository. It ends with a count for each list and source and the note “recorded in your history”. The second reports “Nothing new” after checking 158 repositories.](https://raw.githubusercontent.com/NicolasSchuler/trending-new/main/docs/demo.svg)

*Four of 158 repositories are new. The next check says **Nothing new**. All names are fictional.*

## Everyday use

- [Read a few at a time](https://github.com/NicolasSchuler/trending-new/blob/main/docs/guide.md#read-a-few-at-a-time), or [undo a check](https://github.com/NicolasSchuler/trending-new/blob/main/docs/guide.md#undo-a-check) that was too long.
- [Choose your languages](https://github.com/NicolasSchuler/trending-new/blob/main/docs/guide.md#only-some-languages) and [pick repositories to open](https://github.com/NicolasSchuler/trending-new/blob/main/docs/guide.md#open-entries-in-your-browser).
- [Find a project you saw last week](https://github.com/NicolasSchuler/trending-new/blob/main/docs/guide.md#find-something-you-saw-before).
- [Explore trending developers](https://github.com/NicolasSchuler/trending-new/blob/main/docs/guide.md#trending-developers).
- [Use JSON in a script](https://github.com/NicolasSchuler/trending-new/blob/main/docs/automation.md) without changing your personal history.
- [Look up a command or option](https://github.com/NicolasSchuler/trending-new/blob/main/docs/options.md), or [complete them with Tab](https://github.com/NicolasSchuler/trending-new/blob/main/docs/install.md#complete-commands-with-tab).

[Help](https://github.com/NicolasSchuler/trending-new/blob/main/docs/troubleshooting.md) · [Contribute](https://github.com/NicolasSchuler/trending-new/blob/main/CONTRIBUTING.md) · [For LLMs](https://github.com/NicolasSchuler/trending-new/blob/main/llms.txt) · [Licence](https://github.com/NicolasSchuler/trending-new/blob/main/LICENSE)
