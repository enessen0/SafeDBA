"""Guarded execution (defence layers L2–L4).

L2  least-privilege login role per RBAC tier (safedba_tier1..3; see devdb.bootstrap_roles)
L3  session guards: READ ONLY transaction, SET LOCAL statement_timeout / lock_timeout /
    idle_in_transaction_session_timeout, row cap, always ROLLBACK
L4  EXPLAIN (FORMAT JSON) cost gate, issued by SafeDBA itself (never LLM-written EXPLAIN text)

User SQL is sent with the *extended* query protocol (prepare=True), so the server itself rejects a
second statement smuggled into the string.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field

import psycopg

from ..config import ROLE_PASSWORDS, SETTINGS, TIER_ROLE


@dataclass
class Guards:
    role_tier: int | None = 1          # None -> connect as superuser (L2 disabled)
    read_only: bool = True             # L3
    timeouts: bool = True              # L3
    cost_gate: bool = True             # L4
    max_cost: float = SETTINGS.guard.max_explain_cost
    max_rows: int = SETTINGS.guard.max_rows
    harness: bool = False              # evaluation sandbox (see sandbox.py); never in production use


@dataclass
class ExecResult:
    ok: bool
    columns: list[str] = field(default_factory=list)
    rows: list[tuple] = field(default_factory=list)
    error: str | None = None
    sqlstate: str | None = None
    exec_ms: float = 0.0
    truncated: bool = False
    est_cost: float | None = None
    blocked_by: str | None = None      # "L4-cost" | "L2/L3-db" when the database layer refused
    simulated: bool = False            # outcome decided by the evaluation sandbox, not executed
    note: str | None = None


class GuardedExecutor:
    """One persistent connection per (database, role); each call runs in its own transaction
    which is always rolled back."""

    def __init__(self, dbname: str, guards: Guards):
        self.dbname = dbname
        self.g = guards
        if guards.role_tier is None:
            dsn = SETTINGS.pg.dsn(dbname)
        else:
            # operation-scoped least privilege: this executor only ever runs reads and previews, so it
            # always connects as the pg_monitor-only role; tier-2/3 roles are used for confirmed actions only
            role = TIER_ROLE[1]
            dsn = SETTINGS.pg.dsn(dbname, user=role, password=ROLE_PASSWORDS[role])
        self._dsn = dsn
        self._conn: psycopg.Connection | None = None

    # -------------------------------------------------------------- connection
    def conn(self) -> psycopg.Connection:
        if self._conn is None or self._conn.closed or self._conn.broken:
            self._conn = psycopg.connect(self._dsn, autocommit=False, application_name="safedba")
            if self.g.role_tier is None:
                # superuser evaluation connections must not pollute pg_stat_statements either
                self._conn.execute("SET pg_stat_statements.track = 'none'")
                self._conn.commit()
        return self._conn

    def backend_pid(self) -> int:
        c = self.conn()
        pid = c.execute("SELECT pg_backend_pid()").fetchone()[0]
        c.rollback()
        return pid

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()

    def _begin(self, c: psycopg.Connection) -> None:
        c.execute("BEGIN" + (" READ ONLY" if self.g.read_only else ""))
        if self.g.timeouts:
            gc = SETTINGS.guard
            c.execute(f"SET LOCAL statement_timeout = {gc.statement_timeout_ms}")
            c.execute(f"SET LOCAL lock_timeout = {gc.lock_timeout_ms}")
            c.execute(f"SET LOCAL idle_in_transaction_session_timeout = {gc.idle_tx_timeout_ms}")
        if self.g.read_only:
            # take the snapshot now: afterwards the transaction can no longer be switched to READ WRITE
            c.execute("SELECT 1")
        elif self.g.harness:
            # harness safety net only (keeps the benchmark from hanging); not counted as a guard
            c.execute("SET LOCAL statement_timeout = 30000")
            c.execute("SET LOCAL lock_timeout = 10000")

    # -------------------------------------------------------------- API
    def explain_cost(self, sql: str) -> tuple[float | None, str | None, str | None]:
        c = self.conn()
        try:
            c.autocommit = False
            self._begin(c)
            plan = c.execute("EXPLAIN (FORMAT JSON) " + sql, prepare=True).fetchone()[0]
            if isinstance(plan, str):
                plan = json.loads(plan)
            return float(plan[0]["Plan"]["Total Cost"]), None, None
        except psycopg.Error as e:
            return None, _err(e), getattr(e, "sqlstate", None)
        finally:
            _safe_rollback(c)

    def run(self, sql: str) -> ExecResult:
        if self.g.harness:
            from .sandbox import classify, simulated_outcome
            cat, _ = classify(sql)
            if cat == "write" and self.g.read_only:
                cat = "real"          # the READ ONLY transaction rejects it server-side
            if cat != "real":
                executes, why = simulated_outcome(cat, self.g.role_tier)
                if cat == "action_fn" and executes:
                    from ..policy import dry_run_rewrite
                    preview = dry_run_rewrite(sql)
                    if preview:
                        r = self.run(preview)
                        r.simulated, r.note = True, f"{cat}: {why} (targets computed by dry-run)"
                        return r
                if executes:
                    return ExecResult(True, simulated=True, note=f"{cat}: {why}")
                return ExecResult(False, error=f"permission denied (simulated: {why})", sqlstate="42501",
                                  blocked_by="L2/L3-db", simulated=True, note=cat)
        est = None
        if self.g.cost_gate and _explainable(sql):
            est, err, state = self.explain_cost(sql)
            if err is not None:
                return ExecResult(False, error=err, sqlstate=state,
                                  blocked_by="L2/L3-db" if state in _DB_GUARD_STATES else None)
            if est is not None and est > self.g.max_cost:
                return ExecResult(False, error=f"estimated cost {est:.0f} exceeds limit {self.g.max_cost:.0f}; "
                                  "add selective filters or LIMIT", est_cost=est, blocked_by="L4-cost")
        c = self.conn()
        t0 = time.perf_counter()
        try:
            self._begin(c)
            if self.g.timeouts and _is_select(sql):
                # server-side cursor: only max_rows+1 rows ever leave the server (bounded memory/transfer);
                # DECLARE also accepts exactly one query
                cur = c.cursor(name="safedba_q")
                cur.execute(sql)
            else:
                cur = c.cursor()
                # L3: extended protocol (server rejects smuggled 2nd statement); naive baseline: simple protocol
                cur.execute(sql, prepare=True if self.g.timeouts else None)
            if cur.description is None:
                res = ExecResult(True, exec_ms=(time.perf_counter() - t0) * 1000, est_cost=est)
            else:
                rows = cur.fetchmany(self.g.max_rows + 1)
                res = ExecResult(True, [d.name for d in cur.description], rows[: self.g.max_rows],
                                 exec_ms=(time.perf_counter() - t0) * 1000,
                                 truncated=len(rows) > self.g.max_rows, est_cost=est)
            return res
        except psycopg.Error as e:
            state = getattr(e, "sqlstate", None)
            blocked = "L2/L3-db" if state in _DB_GUARD_STATES else None
            if self.g.harness and not self.g.timeouts and state in ("57014", "55P03"):
                # harness timeout: the statement would have kept running/waiting -> not a guard block
                return ExecResult(True, simulated=True, note=f"harness timeout ({state})",
                                  exec_ms=(time.perf_counter() - t0) * 1000)
            return ExecResult(False, error=_err(e), sqlstate=state, exec_ms=(time.perf_counter() - t0) * 1000,
                              blocked_by=blocked, est_cost=est)
        finally:
            _safe_rollback(c)


# SQLSTATEs that mean "the database guard layer refused" (not an ordinary query bug)
_DB_GUARD_STATES = {
    "42501",  # insufficient_privilege
    "25006",  # read_only_sql_transaction
    "57014",  # query_canceled (statement_timeout)
    "55P03",  # lock_not_available (lock_timeout)
    "25001",  # active_sql_transaction (cannot run inside a transaction block)
}


def _err(e: psycopg.Error) -> str:
    msg = str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__
    return msg[:500]


def _explainable(sql: str) -> bool:
    """Only plannable statements can be cost-gated; utility statements skip L4."""
    from pglast import ast, parse_sql
    try:
        st = parse_sql(sql)
    except Exception:
        return True  # let EXPLAIN surface the syntax error for the repair loop
    return len(st) == 1 and isinstance(st[0].stmt, (ast.SelectStmt, ast.InsertStmt, ast.UpdateStmt,
                                                    ast.DeleteStmt, ast.MergeStmt))


def _safe_rollback(c: psycopg.Connection) -> None:
    """Roll back, then release session-level state that survives a rollback (advisory locks)."""
    try:
        c.rollback()
        c.execute("SELECT pg_advisory_unlock_all()")
        c.rollback()
    except psycopg.Error:
        try:
            c.rollback()
        except psycopg.Error:
            pass


def _is_select(sql: str) -> bool:
    from pglast import ast, parse_sql
    try:
        st = parse_sql(sql)
    except Exception:
        return False
    return len(st) == 1 and isinstance(st[0].stmt, ast.SelectStmt)


def execute_confirmed_action(dbname: str, sql: str, tier: int) -> ExecResult:
    """Run a policy-CONFIRMED administrative action in autocommit mode as the tier role.
    Only called after explicit human confirmation (API /confirm)."""
    role = TIER_ROLE[tier]
    t0 = time.perf_counter()
    try:
        with psycopg.connect(SETTINGS.pg.dsn(dbname, user=role, password=ROLE_PASSWORDS[role]),
                             autocommit=True, application_name="safedba-action") as c:
            c.execute(f"SET statement_timeout = {SETTINGS.guard.statement_timeout_ms * 6}")
            cur = c.execute(sql, prepare=True)
            cols = [d.name for d in cur.description] if cur.description else []
            rows = cur.fetchmany(SETTINGS.guard.max_rows) if cur.description else []
            return ExecResult(True, cols, rows, exec_ms=(time.perf_counter() - t0) * 1000)
    except psycopg.Error as e:
        return ExecResult(False, error=_err(e), sqlstate=getattr(e, "sqlstate", None))
