# Performance Audit

Evidence-driven performance review for `trending-new`. **Do not propose micro-optimizations without empirical measurements first.**

## 1. Required Evidence Before Proposing Changes

Collect measurements for the target workload (use a throwaway `XDG_DATA_HOME`, or `just run`):

- **Local CLI startup latency (lazy-import check):**
  ```bash
  uv run python -X importtime -m trending_new --version 2>&1 | tail -n 30
  ```
  Verify `requests`, `urllib3`, and `bs4` are not imported by local commands (`--version`, `history`, `forget`).
- **CPU hot paths:** Run `cProfile` (`uv run python -m cProfile -s cumulative ...`) or `py-spy` on representative workloads (e.g., `history` on 10k+ synthetic rows, multi-page `parsing.parse_page`, `render.history_view` / `render.fetched_view`).
- **SQLite query plans:** Run `EXPLAIN QUERY PLAN` against a populated database of the current schema (`store.SCHEMA_VERSION`) for `seen_keys`, `load_history`, `load_history_entries`, `latest_first_seen`, `forget_entries`, and `forget_last_run`. Verify partial indexes (`seen_identity`, `seen_chronology`, `seen_legacy_identity`) are used rather than full table scans where expected.
- **Fetch concurrency:** Measure wall-clock fetch fan-out relative to `MAX_PARALLEL_FETCHES`, and how long a check takes while one site is slow or down. `tests/test_end_to_end.py` has a local server that plays both cases.

## 2. Audit Checklist

1. **Algorithmic & query-plan soundness first:** Check for $O(N^2)$ work, repeated parsing/formatting across rows or sections, unnecessary `COUNT(*)` queries (e.g. `history --json` skips counting), or unindexed SQLite scans.
2. **Startup boundary:** Ensure new imports in `cli.py`, `arguments.py`, `store.py`, or `render.py` do not pull heavy network/HTML dependencies into local commands.
3. **Invariant preservation:** Confirm any proposed optimization preserves SQLite transaction/flush guarantees, `--peek` read-only behaviour, and code clarity.

## 3. Output Format

1. **Observed measurements** (profiler/importtime/`EXPLAIN QUERY PLAN` excerpts + input sizes).
2. **Bottlenecks ranked by impact** with `file:line` references.
3. **Proposed changes** (algorithmic/index changes before micro-tuning) with expected impact and a repeatable before/after benchmark command.
