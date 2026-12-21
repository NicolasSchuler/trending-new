# Contributing to trending-new

This page is for reporting problems and working on the code. To use the tool, start with the [guide](docs/guide.md).

## Reporting a problem

Please [open an issue](https://github.com/NicolasSchuler/trending-new/issues) with the [details that help us reproduce the problem](docs/troubleshooting.md#reporting-a-problem). Remove credentials and private information from any output you include.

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

**Test with a history of its own.** With the link in place, your everyday `trending-new` runs whatever the checkout holds, unfinished changes included, and uses your real history. So does `uv run trending-new`. To try out a change, use this instead:

```bash
just run daily --limit 5
```

It takes the same arguments and keeps its history in `.scratch`, which Git ignores; `just reset` empties it. Without [just](https://just.systems/), point the history somewhere else for that shell:

```bash
export XDG_DATA_HOME=$(mktemp -d)
```

**Check the destination before switching installations.** The checkout launcher, [prebuilt binary](docs/install.md#prebuilt-binary), and uv tool can all use the same path. The binary instructions check for an existing link before unpacking. Inspect the path with `ls -l ~/.local/bin/trending-new` and remove only the link you created before switching.

## Checks

The [checks workflow](.github/workflows/checks.yml) runs the offline tests for pushes to `main` and pull requests, on Linux with Python 3.11 to 3.15 and on macOS with the newest of them. The Python 3.11 job also audits locked dependencies, checks lint, formatting, and types, tests the lowest available versions of the direct dependencies, and fails if branch coverage drops below 99%. A separate security job checks workflows and scans for leaked secrets. Run the offline checks locally before each commit with `just check`, or individually:

```bash
uv run pytest
uv run ruff check
uv run ruff format --check
uv run pyrefly check
uv lock --check
```

For the same coverage report as the Python 3.11 job, run `just check-cov`, or use these commands in place of the ordinary test run.

```bash
uv run coverage run -m pytest -v
uv run coverage report --show-missing
```

The report includes the package in `src/trending_new` and the CLI subprocesses started by the tests. The checkout launcher has separate subprocess tests outside the measured package. Use the ordinary test command for timing because instrumentation adds overhead.

The parsers can break when GitHub or Best GitHub Repos changes its page markup. This test runs them against `github.com` and `bestgithubrepositories.com`. It needs the network, and it uses `--peek` and a throwaway history:

```bash
just live
```

Without `just`, use `TRENDING_NEW_LIVE=1 uv run pytest tests/test_live.py`. Run the check after changing `fetch.py` or `parsing.py`, and when someone reports a page-structure error. The [live check workflow](.github/workflows/live.yml) runs it every day. If it fails, look at the page first, then refresh the [fixture](#tests-and-fixtures) and the parser. GitHub pauses scheduled workflows after 60 days without activity in the repository; start it again from the Actions tab.

## Tests and fixtures

- Each `tests/test_<module>.py` covers a package module. Others cover what spans several:

  | Test module | What it checks |
  |---|---|
  | `test_end_to_end.py` | The whole tool in a process of its own, against a local server that can fail, hang, or redirect |
  | `test_snapshots.py` | Complete outputs, compared with the files in `tests/snapshots` |
  | `test_architecture.py` | The imports in `ARCHITECTURE.md`, fast startup, and a reason beside every silenced check |
  | `test_documentation.py` | Links and examples, and that the options page and the README picture are current |
  | `test_launcher.py` | The checkout launcher |
  | `test_live.py` | The live check above |

- Unit tests replace fetching with stubs and saved pages. Tests that use state inherit from `StateTestCase` in `tests/support.py`, which points `XDG_DATA_HOME` at a temporary folder. New tests should do the same.
- After an intended change of the output, save it with `just snapshots`, and read the difference in Git before you keep it.
- The saved pages in `tests/fixtures` are trimmed copies of the real page markup with invented entries. The comment at the top of each file says which page it comes from and which cases its rows cover. If GitHub or Best GitHub Repos changes its markup, refresh the matching fixture the same way: a few rows of the new markup, under invented names.

## Code layout

See [ARCHITECTURE.md](ARCHITECTURE.md) for the dependency layers, extension axes, and invariants. The package lives in `src/trending_new`:

| Module | What it does |
|---|---|
| `arguments` | Command discovery, validation, help, and typed commands |
| `cli` | Connects the commands to the terminal, browser, and process exit status |
| `application` | Plans pages, selects new entries in display order, and coordinates output and recording |
| `completion` | Writes the Tab completion scripts for bash, zsh, and fish |
| `fetch` | Sends HTTP requests, schedules bounded workers for each site, handles retries, and stops at a deadline |
| `parsing` | Checks selected upstream filters and converts HTML into entries |
| `store` | SQLite schema upgrades, transactions, candidate lookup, history, forgetting, and undoing a check |
| `formatting` | Count formatting, symbols, and display names shared by the picker and listing |
| `render` | Shared column measurements, terminal layout, and explicit JSON fields |
| `motion` | The progress line and the optional reveal |
| `picker` | Choosing entries with `fzf` or by number, and opening them |
| `models`, `errors` | Entry identity, validated entries and pages, retry events, and user-facing failures |

Keep network requests and browser interaction outside the recording transaction. The writer passed to `application.show_new_entries` must flush before returning. An exception while writing rolls back the insert. A failed commit after delivery must warn that entries may reappear. A peek closes its read transaction before printing.

Use the shared identity rules for GitHub names. A migration must preserve the earliest recorded spelling and values and retain any later case variants until the user forgets the name.

`__init__.py` holds `__version__` and `PROJECT_URL`, and `__main__.py` starts the tool for `python -m trending_new` and for the executables. Outside the package, `trending-new` is the launcher for checkouts, `docs/options.py` writes the options page, `docs/demo.py` draws the README picture, and `.github/smoke-test.sh` checks an installed copy for the release workflow.

## Documentation

| Where | What it holds |
|---|---|
| `--help` | Commands, options, and defaults for checking the lists and for each other command |
| [Options](docs/options.md) | The same commands, options, and defaults on one page, written by `just options` |
| [README](README.md) | The quick start, a non-recording preview, the terminal demo, and links to tasks |
| [Installation](docs/install.md) | Source and binary installs, upgrades, switching methods, and removal |
| [Guide](docs/guide.md) | First run, filters, opening pages, history, and developers |
| [Automation](docs/automation.md) | JSON, scripting, scheduled checks, and exports |
| [Troubleshooting](docs/troubleshooting.md) | Messages, symptoms, fixes, and reporting problems |
| [Reference](docs/reference.md) | Output, JSON fields, exit status, environment, storage, and run behaviour |
| [LLM guidance](llms.txt) | Purpose, examples, side effects, and links |
| [Changelog](CHANGELOG.md) | User-visible changes in each release |

- Option text lives only in `src/trending_new/arguments.py`, in `COMMAND_HELP`, `OPTIONS`, `OPERANDS`, `_DESCRIPTIONS`, and `_EPILOGS`. After changing it, run `just options` to write `docs/options.md`. On the other pages, use options inside tasks and point to that page. Never restate a default or paste help output there.
- Change the docs in the same commit as the behaviour they describe. Add a line under “Unreleased” in `CHANGELOG.md` for every change a user can notice.
- Keep explanations outside shell blocks so that commands paste cleanly into interactive zsh. Show the effect on history before asking readers to record or forget entries.
- Use British spelling, the serial comma, and “lists” for daily, weekly, and monthly. The JSON name `trending_range` is the exception.

Run `uv run pytest tests/test_documentation.py` for a quick offline check of local links, heading anchors, examples, the options page, and the README picture. The tests parse CLI arguments and check the fields in JSON samples. They don’t run shell commands, visit external URLs, or check the appearance of a page. Inspect the result on a narrow screen as well as a desktop.

### Headings that other pages link to

Keep these targets or update every caller in the same commit. Add new cross-page headings here. The old `docs/guide.md#prebuilt-binary` link still leads readers to the installation page.

| Link target | Linked from |
|---|---|
| `CONTRIBUTING.md#set-up` | Installation |
| `docs/automation.md#schedule-a-daily-check` | Troubleshooting |
| `docs/guide.md` | CLI help |
| `docs/guide.md#your-first-run` | Installation |
| `docs/guide.md#read-a-few-at-a-time` | README |
| `docs/guide.md#only-some-languages` | README |
| `docs/guide.md#open-entries-in-your-browser` | README |
| `docs/guide.md#find-something-you-saw-before` | README |
| `docs/guide.md#trending-developers` | README |
| `docs/guide.md#show-something-again` | Installation, troubleshooting |
| `docs/guide.md#undo-a-check` | README, troubleshooting |
| `docs/install.md#with-homebrew` | README, troubleshooting |
| `docs/install.md#with-uv` | README, troubleshooting |
| `docs/install.md#prebuilt-binary` | README, guide, troubleshooting, contributing |
| `docs/install.md#choose-a-download` | Troubleshooting |
| `docs/install.md#put-localbin-on-your-path` | Troubleshooting |
| `docs/install.md#complete-commands-with-tab` | README, guide, options |
| `docs/install.md#upgrade-uninstall-and-start-over` | Troubleshooting |
| `docs/install.md#start-with-an-empty-history` | Reference |
| `docs/reference.md#combining-options` | Options |
| `docs/reference.md#reading-the-output` | Guide |
| `docs/reference.md#result-lines` | Troubleshooting |
| `docs/reference.md#json-output` | Automation |
| `docs/reference.md#exit-status` | Automation |
| `docs/reference.md#environment-variables` | Troubleshooting |
| `docs/reference.md#files` | Automation, installation |
| `docs/reference.md#how-a-run-works` | Automation, troubleshooting |
| `docs/reference.md#when-a-page-fails` | Automation |
| `docs/troubleshooting.md#download-problems` | Installation |
| `docs/troubleshooting.md#macos-blocks-the-download` | Installation |
| `docs/troubleshooting.md#reporting-a-problem` | Contributing |
| `CHANGELOG.md` | Release notes |

CLI help links to `docs/guide.md` on `main` for an unreleased version and at the release tag for a dated version. If you move the guide, update `_EPILOGS` in `arguments.py`. If you move the changelog, update `.github/workflows/release.yml`.

### The README picture

`docs/demo.py` draws `docs/demo.svg` from the real render functions, with invented repositories. A test fails while it differs from what the code prints, for example after a change of the output or an upgrade of rich. Then redraw it:

1. Check that the invented owners still do not exist: `gh api users/<owner>` must fail for each owner in `docs/demo.py`. The picture must never show a real account.
2. Draw the image: `just demo`, or `uv run python docs/demo.py docs/demo.svg`.
3. Look at the image, for example in a browser, before you commit it.

### Third-party notices

Each release archive carries `THIRD_PARTY_NOTICES.md` next to the executable. The file lists every runtime dependency with its licence and reproduces the licence text. Update it whenever a runtime dependency is added or removed, including one that another package pulls in. `uv tree --no-dev` shows the current set.

## Releasing (maintainers)

The version is `__version__` in `src/trending_new/__init__.py`. `--version` prints it, and requests to upstream sites send it in the user agent. Pushing a tag `v<version>` starts `.github/workflows/release.yml`. The workflow checks that the tag matches `__version__` and runs the tests. It then builds the four executables from `uv.lock` and the source distribution and wheel. With each executable and the installed wheel, it checks that a live page can be fetched, recorded, and listed. It publishes the executables with `SHA256SUMS` and build provenance attestations as a GitHub release whose notes start with a link to `CHANGELOG.md`, publishes the source distribution and wheel to PyPI via Trusted Publishing, and opens a pull request updating `Formula/trending-new.rb` in `NicolasSchuler/homebrew-tap` (when `HOMEBREW_TAP_TOKEN` is configured).

1. Set `__version__` to the new version. In `src/trending_new/arguments.py`, set `_GUIDE_REF = f"v{__version__}"` so users of that release get its guide. Use `_GUIDE_REF = "main"` when starting the next unreleased version.
2. In `CHANGELOG.md`, give the new version's section the heading `## <version> - YYYY-MM-DD` with today's date. Move the changes for this release into that section, leaving an empty `## Unreleased` above it. The CLI tests check the help link against the dated heading.
3. Run the [checks](#checks), then commit.
4. Build an executable in a scratch clone, the way the workflow does. The clone builds exactly what you committed and keeps PyInstaller out of your checkout's `.venv`:

   ```bash
   T=$(mktemp -d)
   git clone . "$T/clone"
   cd "$T/clone"
   uv sync --locked --no-dev --group build
   uv run --no-sync pyinstaller --onefile --name trending-new src/trending_new/__main__.py
   sh .github/smoke-test.sh ./dist/trending-new
   cd -
   ```

   The smoke test uses a history of its own. It prints the version, which must be the new one, then fetches a few live entries, records them, and lists them again.
5. Push only the tag, not main, and watch the run:

   ```bash
   git tag v<version>
   git push origin v<version>
   gh run watch
   ```

6. Check that `gh release view` shows `v<version>` as the latest release, with four archives and `SHA256SUMS`. In a new shell, set `export HOME=$(mktemp -d)` and `export XDG_DATA_HOME=$(mktemp -d)`. Follow the [binary instructions](docs/install.md#prebuilt-binary) in an empty folder and check that the guide URL in `--help` opens at the release tag.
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
