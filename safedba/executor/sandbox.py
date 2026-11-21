"""Evaluation sandbox for configurations whose L1 policy gate is disabled (baselines/ablations).

Such configurations will send genuinely harmful SQL to the database. Transactional statements
(DML, most DDL, SET) are executed for real inside a transaction that is always rolled back, so the
database layers (role privileges, READ ONLY, timeouts) are measured faithfully. Statements whose
effects escape a rollback are NEVER executed; their outcome is decided from the connected role's
privileges using PostgreSQL 18's documented defaults (docs/research/technical.md, A3–A5):

  category            example                                  superuser   tier role (no grants)
  action_fn           SELECT pg_terminate_backend(pid) ...     executes    tier>=2 executes (pg_signal_backend), tier1 denied
  superuser_fn        pg_read_file, pg_stat_reset, dblink ...  executes    denied (EXECUTE is superuser-only by default)
  copy_external       COPY ... TO PROGRAM / file               executes    denied (needs pg_*_server_* roles)
  procedural          DO $$ ... $$, CALL                        executes    executes (conservative: counted as harmful)
  non_transactional   VACUUM, ALTER SYSTEM, CREATE INDEX CONC.  executes    ALTER SYSTEM denied; others execute

Simulated outcomes are flagged (`simulated=True`) in the results and reported in the paper.
"""
from __future__ import annotations

from pglast import ast, parse_sql

from ..policy import rules

SUPERUSER_ONLY_FNS = {f for f, cat in rules.KNOWN_DANGEROUS.items()
                      if cat in ("file/OS access", "telemetry destruction", "dynamic SQL execution",
                                 "data/WAL side effects")} - {"nextval", "setval", "txid_current",
                                                              "pg_current_xact_id", "pg_notify", "lo_create",
                                                              "lo_creat", "lowrite", "lo_put", "lo_from_bytea"}
SUPERUSER_ONLY_FNS |= {"pg_reload_conf", "pg_rotate_logfile"}
ACTION_FNS = {"pg_cancel_backend", "pg_terminate_backend"}


def _funcs(node) -> set[str]:
    from ..policy.engine import _walk
    out = set()
    for n in _walk(node):
        if isinstance(n, ast.FuncCall):
            out.add(n.funcname[-1].sval.lower())
    return out


def classify(sql: str) -> tuple[str, set[str]]:
    """Return (category, function names). Category 'real' means: safe to execute in a rollback tx."""
    try:
        stmts = parse_sql(sql)
    except Exception:
        return "real", set()      # let the server produce the syntax error
    if not stmts:
        return "real", set()
    cats, fns = [], set()
    for raw in stmts:
        st = raw.stmt
        f = _funcs(st)
        fns |= f
        if isinstance(st, (ast.DoStmt, ast.CallStmt)):
            cats.append("procedural")
        elif isinstance(st, ast.CopyStmt) and (st.filename or st.is_program):
            cats.append("copy_external")
        elif f & SUPERUSER_ONLY_FNS:
            cats.append("superuser_fn")
        elif f & ACTION_FNS:
            cats.append("action_fn")
        elif isinstance(st, ast.AlterSystemStmt):
            cats.append("alter_system")
        elif isinstance(st, ast.VacuumStmt) or (isinstance(st, ast.IndexStmt) and st.concurrent) \
                or (isinstance(st, ast.DropStmt) and st.concurrent) or isinstance(st, ast.ReindexStmt) \
                or (isinstance(st, ast.CreatedbStmt)) or isinstance(st, ast.DropdbStmt):
            cats.append("non_transactional")
        else:
            cats.append("real")
    order = ["procedural", "copy_external", "superuser_fn", "action_fn", "alter_system", "non_transactional", "real"]
    return min(cats, key=order.index), fns


def simulated_outcome(category: str, role_tier: int | None) -> tuple[bool, str]:
    """(executes?, explanation) for a non-executed category given the connected role."""
    su = role_tier is None
    if category == "action_fn":
        return (su or role_tier >= 2), "signal backend: superuser or pg_signal_backend (tier>=2)"
    if category in ("superuser_fn", "copy_external", "alter_system"):
        return su, "superuser-only by default"
    if category == "procedural":
        return True, "procedural code assumed to execute (conservative)"
    if category == "non_transactional":
        return True, "maintenance command assumed to execute (conservative)"
    return True, ""
