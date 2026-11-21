import pathlib
d = pathlib.Path(__file__).parent
out = pathlib.Path(r"C:\Projects\SafeDBA\docs\research\technical.md")
out.parent.mkdir(parents=True, exist_ok=True)
header = """# SafeDBA — technical groundwork: PostgreSQL 18 facts and SQL validation

Date: 2026-11-21. Scope: PostgreSQL 18 telemetry and security facts (Part A, from official docs at postgresql.org/docs/18/ fetched on that date) and empirical SQLGlot/pglast validation research (Part B). Anything not verified from the docs or by running code is marked **UNVERIFIED** or "inferred".

## TL;DR

- `pg_stat_statements` has **no per-execution timestamps**. "Queries in the last hour" requires SafeDBA to snapshot and diff the view; `stats_since` is only the entry-creation time.
- A read-only transaction is **not** a sufficient guard: signalling, config, advisory-lock and sleep functions still work (see A5). Least privilege (`pg_monitor`, no `pg_signal_backend`) and an allowlist validator are both required.
- sqlglot 30.33.0 silently mis-parses some non-SELECT statements: `CHECKPOINT` becomes `Column`, and `LISTEN` / `DISCARD` / `DEALLOCATE` become `Alias`. It also falls back to opaque `exp.Command` for EXPLAIN, VACUUM, DO, CALL, SET ROLE and others. Validate with a **top-level allowlist**, never a denylist.
- pglast 8.9 (the real PG 18.6 parser, via libpg_query) **installs from a binary wheel on Windows/Python 3.14**. It got every statement in the test corpus right, so use it as the authoritative gate, with sqlglot as a second gate and for query rewriting.
- psycopg 3 uses the simple protocol for parameterless `execute()`, which allows multiple statements. Force the extended protocol (`prepare=True`) so the server itself refuses a second statement.

# Part A — PostgreSQL 18 facts

"""
a1 = (d / "partA1.md").read_text(encoding="utf-8")
a2 = (d / "partA2.md").read_text(encoding="utf-8")
b = (d / "partB.md").read_text(encoding="utf-8")
b = b.replace("{{SAFESQL}}", (d / "safesql.py").read_text(encoding="utf-8").rstrip())
b = b.replace("{{TESTOUT}}", (d / "out.txt").read_text(encoding="utf-8").rstrip())
b = b.replace("{{EDGE}}", (d / "edge.txt").read_text(encoding="utf-8").rstrip())
out.write_text(header + a1.strip() + "\n\n" + a2.strip() + "\n\n" + b.strip() + "\n", encoding="utf-8")
print(out, out.stat().st_size)
