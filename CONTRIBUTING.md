# Contributing to trending-new

This page is for reporting problems and working on the code. To use the tool, start with the [guide](docs/guide.md).

## Reporting a problem

Please [open an issue](https://github.com/NicolasSchuler/trending-new/issues) and include:

- the output of `trending-new --version` (uv installs from main print the number of the last release)
- how you installed it: with uv, as a prebuilt binary, or from a checkout
- your system, from `uname -sm`
- the command you ran and its full output, including any error message

## Set up

You need git and [uv](https://docs.astral.sh/uv/):

```bash
git clone https://github.com/NicolasSchuler/trending-new
cd trending-new
uv sync
```

`uv sync` creates `.venv` with the dependencies and the development tools. Run the checkout with `uv run trending-new`.

To use the checkout as your everyday `trending-new`, link its launcher into `~/.local/bin`:

```bash
mkdir -p ~/.local/bin
ln -s "$PWD/trending-new" ~/.local/bin/trending-new
```

The launcher hands over to the checkout's `.venv`, so it works whichever `python3` your shell finds.

**Test with a throwaway history.** Every run of the checkout, through the link or through `uv run`, uses your real history. With the link in place, your everyday `trending-new` also runs whatever the checkout holds, unfinished changes included. Before you try out a change, point the history somewhere else for that shell:

```bash
export XDG_DATA_HOME=$(mktemp -d)
```

**Keep other installs away from the link.** Never run the [prebuilt binary](docs/guide.md#prebuilt-binary) install snippet while the link is in place: tar replaces the link with the binary. `uv tool install` uses the same path and stops with "Executable already exists". Remove the link first with `rm ~/.local/bin/trending-new`.

## Checks

The [checks workflow](.github/workflows/checks.yml) runs the offline tests on Python 3.11 and 3.15 for branch pushes and pull requests. The Python 3.11 job also reports branch coverage and checks lint, formatting, types, and the lowest available versions of the direct dependencies. Run these checks locally before each commit.

```bash
uv run python -m unittest      # tests; nothing touches the network or your history
uv run ruff check              # lint, including Google-style docstrings
uv run ruff format --check     # formatting
uv run pyright                 # types, including docs/demo.py
uv lock --check                # uv.lock still matches pyproject.toml
```

For the same coverage report as the Python 3.11 job, use these commands in place of the ordinary test run.

```bash
uv run coverage run -m unittest -v
uv run coverage report --show-missing
```

The report includes the package in `src/trending_new` and the CLI subprocesses started by the tests. The checkout launcher has separate subprocess tests outside the measured package. Use the ordinary test command for timing because instrumentation adds overhead.

The parsers can break when GitHub changes its Trending page. This test runs them against github.com. It needs the network, and it uses `--peek` and a throwaway history:

```bash
TRENDING_NEW_LIVE=1 uv run python -m unittest tests.test_live
```

Run it after changing `fetch.py` or `parsing.py`, and when someone reports a page-structure error. To keep requests from using your local GitHub credentials, set `NETRC=/dev/null` for the live check.

## Tests and fixtures

- Each `tests/test_<module>.py` covers one module of the package, `test_launcher.py` covers the checkout launcher, and `test_live.py` is the live check above.
- Fetching is replaced by stubs and saved pages. Tests that use state inherit from `StateTestCase` in `tests/support.py`, which points `XDG_DATA_HOME` at a temporary folder. New tests should do the same.
- The saved pages in `tests/fixtures` are trimmed copies of the real page markup with invented entries. The comment at the top of each file says which page it comes from and which cases its rows cover. If GitHub changes its markup, refresh a fixture the same way: a few rows of the new markup, under invented names.

## Code layout

The package lives in `src/trending_new`:

| Module | What it does |
|---|---|
| `arguments` | Command discovery, validation, help, and typed commands |
| `cli` | Connects the commands to the terminal, browser, and process exit status |
| `application` | Plans pages, selects new entries in display order, and coordinates output and recording |
| `fetch` | Sends HTTP requests, schedules bounded workers, and handles retries |
| `parsing` | Checks the selected GitHub filters and converts HTML into entries |
| `store` | SQLite schema upgrades, transactions, candidate lookup, history, and forgetting |
| `formatting` | Count formatting, symbols, and display names shared by the picker and listing |
| `render` | Shared column measurements, terminal layout, and explicit JSON fields |
| `motion` | The progress line and the optional reveal |
| `picker` | Choosing entries with `fzf` or by number, and opening them |
| `models`, `errors` | Entry identity, validated entries and pages, retry events, and user-facing failures |

Keep network requests and browser interaction outside the recording transaction. The writer passed to `application.show_new_entries` must flush before returning. An exception while writing rolls back the insert. A failed commit after delivery must warn that entries may reappear. A peek closes its read transaction before printing.

Use the shared identity rules for GitHub names. A migration must preserve the earliest recorded spelling and values and retain any later case variants until the user forgets the name.

`__init__.py` holds `__version__` and `PROJECT_URL`, and `__main__.py` starts the tool for `python -m trending_new` and for the executables. Outside the package, `trending-new` is the launcher for checkouts, and `docs/demo.py` draws the README picture.

## Documentation

| Where | What it holds |
|---|---|
| `--help` | Commands, options, and their defaults, on three screens: `trending-new --help`, `trending-new history --help`, and `trending-new forget --help` |
| `README.md` | The front page: what the tool does, the uv install, and four commands to try |
| `docs/guide.md` | Tasks: installing, the first run, everyday use, scripts and cron, and troubleshooting |
| `docs/reference.md` | What help cannot hold: the output, JSON, exit status, environment variables, files, and how a run works |
| `CHANGELOG.md` | User-visible changes in each release |

Rules:

- Option text lives only in `src/trending_new/arguments.py`, in `_OPTIONS`, `_DESCRIPTIONS`, and `_EPILOGS`. The docs use options inside tasks and name the help screens. They never restate a default and never paste help output.
- Change the docs in the same commit as the behaviour they describe. Nothing compares the docs with the code, so this rule is the only guard.
- Add a line under "Unreleased" in `CHANGELOG.md` for every change a user can notice.
- In user-facing text, call daily, weekly, and monthly "lists". The JSON field `trending_range` is the exception, and the reference explains it once.
- Use British spelling ("colour", and "licence" as a noun) and the serial comma ("daily, weekly, and monthly").

### Headings that other pages link to

Nothing checks links, so renaming one of these headings breaks a link silently. Keep them, or update every link in the same commit:

| Link target | Linked from |
|---|---|
| `docs/guide.md#prebuilt-binary` | `README.md`, `CONTRIBUTING.md` |
| `docs/guide.md` | `trending-new --help` |
| `CHANGELOG.md` | the release notes, from `.github/workflows/release.yml` |
| `docs/reference.md#reading-the-output` | `docs/guide.md` |
| `docs/reference.md#json-output` | `docs/guide.md` |
| `docs/reference.md#exit-status` | `docs/guide.md` |
| `docs/reference.md#environment-variables` | `docs/guide.md` |
| `docs/reference.md#files` | `docs/guide.md` |
| `docs/reference.md#how-a-run-works` | `docs/guide.md` |

The `--help` link and the release notes point at `docs/guide.md` and `CHANGELOG.md` as they are at the release tag. If you move either file, change the link in `_EPILOGS` or in `release.yml` too. Link to whole files where you can, and add a row here for every new link to a heading on another page. Links within a page break the same way, so search the page for links to a heading before you rename it.

### The README picture

`docs/demo.py` draws `docs/demo.svg` from the real render functions, with invented repositories. Redraw it after changing how the output looks or after upgrading rich:

1. Check that the invented owners still do not exist: `gh api users/<owner>` must fail for each owner in `docs/demo.py`. The picture must never show a real account.
2. Draw the image: `uv run python docs/demo.py docs/demo.svg`.
3. Look at the image, for example in a browser, before you commit it.

### Third-party notices

Each release archive carries `THIRD_PARTY_NOTICES.md` next to the executable. The file lists every runtime dependency with its licence and reproduces the licence text. Update it whenever a runtime dependency is added or removed, including one that another package pulls in. `uv tree --no-dev` shows the current set.

## Releasing (maintainers)

The version is `__version__` in `src/trending_new/__init__.py`. `--version` prints it, and requests to GitHub send it in the user agent. Pushing a tag `v<version>` starts `.github/workflows/release.yml`. The workflow checks that the tag matches `__version__` and runs the tests. It then builds the four executables from `uv.lock` and publishes them, with a `SHA256SUMS` file, as a GitHub release whose notes start with a link to `CHANGELOG.md`.

1. Set `__version__` to the new version.
2. In `CHANGELOG.md`, give the new version's section the heading `## <version> - YYYY-MM-DD` with today's date. If its changes are still under `## Unreleased`, rename that heading and add a new, empty `## Unreleased` above it.
3. Run the [checks](#checks), then commit.
4. Build an executable in a scratch clone, the way the workflow does. The clone builds exactly what you committed and keeps PyInstaller out of your checkout's `.venv`:

   ```bash
   T=$(mktemp -d)
   git clone . "$T/clone"
   cd "$T/clone"
   uv sync --locked --no-dev --group build
   uv run --no-sync pyinstaller --onefile --name trending-new src/trending_new/__main__.py
   XDG_DATA_HOME=$(mktemp -d) ./dist/trending-new --version
   XDG_DATA_HOME=$(mktemp -d) ./dist/trending-new history
   cd -
   ```

   `--version` must print the new version, and `history` must say that nothing has been recorded yet.
5. Push only the tag, not main, and watch the run:

   ```bash
   git tag v<version>
   git push origin v<version>
   gh run watch
   ```

6. Check that the new release is the latest one, because the guide's binary install downloads from `releases/latest`. `gh release view` without a tag shows the latest release: it must be `v<version>`, with four archives and `SHA256SUMS`. To try the install, open a new shell, run `export HOME=$(mktemp -d)`, and then the guide's snippet. Never run the snippet with your real home folder: it would replace a linked launcher.
7. Push main:

   ```bash
   git push origin main
   ```

   Tag first, main second: the README and the docs on main describe the new release, so they go live only once its executables exist.
8. If the run fails, delete the tag locally and on GitHub, fix the problem, and repeat from step 3:

   ```bash
   git tag -d v<version>
   git push --delete origin v<version>
   ```

   The release job runs only after the tests and all four builds have passed, so a failed test or build publishes nothing.
