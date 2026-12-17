<p align="center">
  <img src="docs/icons/peek.svg" width="120" height="80" alt="Peek, a blue-winged magpie carrying a gold star">
</p>

<h1 align="center">trending-new</h1>

<p align="center"><strong>GitHub Trending, without the repeats.</strong></p>

<p align="center"><a href="#quick-start">Quick start</a> · <a href="docs/guide.md">Guide</a> · <a href="docs/reference.md">Reference</a> · <a href="CHANGELOG.md">Changelog</a></p>

Browse repositories and developers from GitHub Trending and [Best GitHub Repos](https://bestgithubrepositories.com/) in your terminal. Each run skips entries in your local history. You don’t need an account or token.

## Quick start

Install with [Homebrew](docs/install.md#with-homebrew), [uv](docs/install.md#with-uv), or a [macOS or Linux binary](docs/install.md#prebuilt-binary).

```bash
brew install NicolasSchuler/tap/trending-new
```

Or with uv:

```bash
uv tool install trending-new
```

Preview today’s repositories without adding them to your history.

```bash
trending-new daily --peek
```

Run `trending-new` to check the daily, weekly, and monthly lists across GitHub Trending and Best GitHub Repos and record each new repository once.

![Two runs of trending-new. The first shows three daily repositories and one weekly repository. The second reports “Nothing new” after checking 47 repositories.](docs/demo.svg)

*Four of 47 repositories are new. The next check says **Nothing new**. All names are fictional.*

## Everyday use

- [Choose your languages](docs/guide.md#only-some-languages) and [pick repositories to open](docs/guide.md#open-entries-in-your-browser).
- [Find a project you saw last week](docs/guide.md#find-something-you-saw-before).
- [Explore trending developers](docs/guide.md#trending-developers).
- [Use JSON in a script](docs/automation.md) without changing your personal history.

[Help](docs/troubleshooting.md) · [Contribute](CONTRIBUTING.md) · [For LLMs](llms.txt) · [Licence](LICENSE)
