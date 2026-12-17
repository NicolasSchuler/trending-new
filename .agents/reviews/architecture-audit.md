# Architecture Audit

Periodically review module boundaries, public interfaces, and core invariants without reading every implementation body.

## 1. Gather Structural Inputs First

Read `ARCHITECTURE.md` and `AGENTS.md`, then extract the live import graph and public module skeleton:

```bash
uv run python -c '
import ast, pathlib
root = pathlib.Path("src/trending_new")
modules = {p.stem for p in root.glob("*.py")}
for p in sorted(root.glob("*.py")):
    tree = ast.parse(p.read_text())
    imports = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            if node.module == "trending_new":
                for a in node.names:
                    imports.add(f"trending_new.{a.name}" if a.name in modules else "trending_new")
            else:
                imports.add(node.module)
    public = [
        f"{type(n).__name__} {n.name}"
        for n in tree.body
        if isinstance(n, (ast.ClassDef, ast.FunctionDef)) and not n.name.startswith("_")
    ]
    internal = sorted(i for i in imports if i.startswith("trending_new"))
    external = sorted(i.split(".")[0] for i in imports if not i.startswith("trending_new"))
    print(f"{p.stem:12} | internal={internal} | external={external}\n  public={public}")
'
```

## 2. Audit Checklist

1. **Layering & dependency direction:** Any cycles, upward imports, or `cli.py` bypasses? Is `fetch` still lazily imported only inside `cli._run_fetch`?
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
