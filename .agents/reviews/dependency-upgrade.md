# Dependency Upgrade Audit

Periodically check outdated packages, inspect changelogs of core/major upgrades for breaking changes and adoptable idioms, and verify packaging and licence hygiene.

## 1. Gather Current State

```bash
uv tree --no-dev
uv tree --group dev
uv pip list --outdated
```

Inspect `[project].dependencies` and `[dependency-groups]` in `pyproject.toml`, plus `THIRD_PARTY_NOTICES.md` and `.github/workflows/{checks,release}.yml`.

## 2. Audit Checklist

1. **Runtime dependencies (`beautifulsoup4`, `requests`, `rich`):**
   - Compare locked versions against latest releases and inspect upstream changelogs for breaking changes, security fixes, deprecations, and newly available idioms or optimizations.
   - Verify whether lower version bounds in `pyproject.toml` still match all APIs used in `src/trending_new/` (CI tests `--resolution lowest-direct`).
2. **Dev & build toolchain (`pytest`, `coverage`, `ruff`, `pyrefly`, `pyinstaller`, GitHub Actions):**
   - Inspect changelogs for new Ruff rules, stricter Pyrefly checks, Python 3.11–3.15 compatibility, or PyInstaller binary issues.
   - Flag any upgrade that introduces new lint/type findings separately before enabling it.
3. **Licences & notices (`THIRD_PARTY_NOTICES.md`):**
   - Diff `uv tree --no-dev` before and after any runtime dependency change; update `THIRD_PARTY_NOTICES.md` for every added or removed direct or transitive runtime package.
4. **Visual & live checks:**
   - After upgrading `rich`, redraw `docs/demo.svg` via `just demo` (first confirm invented owners in `docs/demo.py` still do not exist on GitHub) and inspect the rendered SVG.
   - After upgrading `requests` or `beautifulsoup4`, run `just live` when network access is available.

## 3. Output Format

Provide a table of upgradable packages (`package`, `locked -> latest`, `risk`, `notable changelog items / adoptable improvements`) followed by concrete verification steps (`uv lock`, `just check-cov`, `THIRD_PARTY_NOTICES.md`, `docs/demo.svg`, lowest-direct check).
