# Architecture Audit

Periodically review module boundaries, public interfaces, and core invariants without reading every implementation body.

## 1. Gather Structural Inputs First

Read `ARCHITECTURE.md` and `AGENTS.md`. `tests/test_architecture.py` keeps the module map there equal to the imports in the code, so start from the map and extract only the public module skeleton:

```bash
uv run python -c '
import ast, pathlib
for path in sorted(pathlib.Path("src/trending_new").glob("*.py")):
    public = [
        f"{type(node).__name__} {node.name}"
        for node in ast.parse(path.read_text()).body
        if isinstance(node, (ast.ClassDef, ast.FunctionDef)) and not node.name.startswith("_")
    ]
    print(f"{path.stem:12} {public}")
'
```

## 2. Audit Checklist

1. **Layering & dependency direction:** The tests rule out cycles, upward imports, and undocumented ones. Does every import in the map still make sense, and does anything bypass `cli.py`?
2. **Boundary containment:** Does `argparse.Namespace` stay inside `arguments.py`? Are `models`, `formatting`, `parsing`, `render` views, and `application` free of forbidden I/O, CLI, or browser imports?
3. **Core invariants:**
   - Network fetches and picker/browser calls happen outside SQLite transactions.
   - `application.show_new_entries` holds `BEGIN IMMEDIATE` across selection, `record_seen`, and `write(result)`; `write` flushes stdout before returning.
   - `--peek` opens `?mode=ro`, never creates or migrates the database, and closes its read snapshot before printing.
   - `render.json_text` enumerates public JSON fields explicitly.
   - All upstream-sourced text passes through `models.without_control_characters`.
4. **Architectural triggers & anti-bloat:**
   - Any 3+ `if`/`elif`/`match` dispatch chains switching on a mode, backend, or strategy that should become a `Protocol` or dispatch table?
   - Any 3+ recurring co-traveling parameters that should become a frozen domain type?
   - Any speculative abstractions introduced outside the axes of change declared in `ARCHITECTURE.md`?
5. **Doc alignment:** Does `ARCHITECTURE.md` still accurately reflect every module, axis of change, non-extension point, and invariant?

## 3. Output Format

Report findings ranked by severity (**Invariant risk** → **Boundary drift** → **Simplification**), with `file:line` references and a max-15-line interface-first proposal for each recommended change.
