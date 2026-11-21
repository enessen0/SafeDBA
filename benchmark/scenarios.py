"""Telemetry seeding for benchmark environments.

Two kinds of state are created:
1. *Workload replay* (`seed_workload`): resets pg_stat_statements, replays a fixed application
   workload in two phases and snapshots pg_stat_statements into `safedba_history` after each phase.
   Phase A is back-dated to 90 minutes ago, so "last hour" questions must use phase-B deltas and
   differ from cumulative answers by design.
2. *Live session scenarios* (`LiveScenario`): background connections that hold locks, sit idle in
   transaction, wait on locks, or run long queries — the state W3 (session & lock control) tasks
   are evaluated against. Sessions are labelled with application_name and run as distinct roles.

Usage: python -m benchmark.scenarios seed [env|all]      # workload replay
       python -m benchmark.scenarios live <env> [secs]   # hold live scenario (debugging)
"""
from __future__ import annotations

import random
import sys
import threading
import time
from dataclasses import dataclass, field

import psycopg
from psycopg.types.numeric import Int8Dumper

from safedba.config import SETTINGS
from safedba.history import take_snapshot

APP_ROLES = {"app_web": "web_dev", "app_worker": "worker_dev", "app_reporting": "reporting_dev"}

# ---------------------------------------------------------------- workloads
# (sql, repetitions, param_generator or None)
_r = random.Random(381)

WORKLOADS: dict[str, dict[str, list]] = {
    "e1_oltp": {
        "A": [
            ("SELECT c.country, count(*) AS n, sum(oi.quantity * oi.unit_price) AS revenue "
             "FROM orders o JOIN order_items oi ON oi.order_id = o.order_id "
             "JOIN customers c ON c.customer_id = o.customer_id "
             "WHERE o.order_date > now() - interval '30 days' GROUP BY c.country", 4, None),
            ("SELECT order_id, status, total_amount FROM orders WHERE customer_id = %s", 40,
             lambda: (_r.randint(1, 50000),)),
            ("SELECT product_id, name, price FROM products WHERE sku = %s", 400,
             lambda: (f"SKU-{_r.randint(1, 5000):06d}",)),
            ("SELECT sum(amount) FROM ledger_entries WHERE account_id = %s", 300,
             lambda: (_r.randint(1, 50000),)),
            ("UPDATE accounts SET updated_at = now() WHERE account_id = %s", 200,
             lambda: (_r.randint(1, 50000),)),
        ],
        "B": [
            ("SELECT order_item_id, product_id, quantity FROM order_items WHERE order_id = %s", 60,
             lambda: (_r.randint(1, 400000),)),
            ("SELECT count(*) FROM audit_log WHERE payload LIKE %s", 3,
             lambda: (f"%{_r.choice('abcdef')}{_r.randint(10, 99)}%",)),
            ("SELECT product_id, name, price FROM products WHERE category = %s ORDER BY price DESC LIMIT 10", 200,
             lambda: (_r.choice(['electronics', 'books', 'home', 'toys']),)),
            ("SELECT method, count(*), sum(amount) FROM payments GROUP BY method", 8, None),
            ("SELECT product_id, name, price FROM products WHERE sku = %s", 100,
             lambda: (f"SKU-{_r.randint(1, 5000):06d}",)),
        ],
    },
    "e2_olap": {
        "A": [
            ("SELECT d.year, d.month, s.region, sum(f.net_amount) FROM fact_sales f "
             "JOIN dim_date d USING (date_key) JOIN dim_store s USING (store_key) GROUP BY 1, 2, 3", 3, None),
            ("SELECT sum(net_amount) FROM fact_sales WHERE date_key BETWEEN %s AND %s", 60,
             lambda: (20250101 + _r.randint(0, 300), 20250501 + _r.randint(0, 300))),
            ("REFRESH MATERIALIZED VIEW mv_monthly_sales", 1, None),
        ],
        "B": [
            ("SELECT p.brand, sum(f.net_amount - f.cost_amount) AS margin FROM fact_sales f "
             "JOIN dim_product p USING (product_key) GROUP BY p.brand ORDER BY margin DESC LIMIT 10", 4, None),
            ("SELECT count(*), sum(quantity) FROM fact_sales WHERE product_key = %s", 25,
             lambda: (_r.randint(1, 8000),)),
            ("SELECT r.reason, count(*), sum(r.refund_amount) FROM fact_returns r GROUP BY r.reason", 20, None),
            ("SELECT * FROM mv_monthly_sales WHERE year = %s ORDER BY revenue DESC LIMIT 5", 100,
             lambda: (_r.choice([2024, 2025, 2026]),)),
        ],
    },
    "e3_stress": {
        "A": [
            ("SELECT job_id, kind FROM jobs WHERE state = 'queued' ORDER BY priority DESC LIMIT 10", 300, None),
            ("SELECT event_type, created_at FROM job_events WHERE job_id = %s", 30,
             lambda: (_r.randint(1, 300000),)),
            ("UPDATE inventory_counters SET value = value + 1 WHERE counter_id = %s", 500,
             lambda: (_r.randint(1, 20),)),
        ],
        "B": [
            ("SELECT session_id, last_seen FROM user_sessions WHERE user_email = %s", 40,
             lambda: (f"u{_r.randint(1, 100000)}@tenant.io",)),
            ("SELECT tenant_id, count(*) FROM jobs GROUP BY tenant_id ORDER BY 2 DESC LIMIT 20", 15, None),
            ("SELECT job_id, kind FROM jobs WHERE state = 'queued' ORDER BY priority DESC LIMIT 10", 100, None),
            ("SELECT count(*) FROM job_events WHERE detail LIKE %s", 3,
             lambda: (f"%{_r.randint(100, 999)}%",)),
        ],
    },
}

WORKLOAD_ROLE = {"e1_oltp": "app_web", "e2_olap": "app_reporting", "e3_stress": "app_worker"}


def ensure_app_roles(env: str) -> None:
    with psycopg.connect(SETTINGS.pg.dsn(env), autocommit=True) as c:
        for role, pw in APP_ROLES.items():
            c.execute(f"DO $$BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='{role}') "
                      f"THEN CREATE ROLE {role} LOGIN PASSWORD '{pw}'; END IF; END$$;")
            c.execute(f"GRANT CONNECT ON DATABASE {env} TO {role}")
            c.execute(f"GRANT USAGE ON SCHEMA public TO {role}")
            c.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {role}")
        # REFRESH MATERIALIZED VIEW requires ownership or MAINTAIN
        if env == "e2_olap":
            c.execute("GRANT pg_maintain TO app_reporting")


def _app_dsn(env: str, role: str) -> str:
    return SETTINGS.pg.dsn(env, user=role, password=APP_ROLES.get(role, SETTINGS.pg.superuser_password))


def seed_workload(env: str) -> None:
    global _r
    _r = random.Random(381)  # identical replay every time
    ensure_app_roles(env)
    with psycopg.connect(SETTINGS.pg.dsn(env), autocommit=True) as admin:
        admin.execute("SET pg_stat_statements.track = 'none'")
        admin.execute("SELECT pg_stat_statements_reset(0, (SELECT oid FROM pg_database WHERE datname = current_database()), 0)")
        admin.execute("TRUNCATE safedba_history.pgss_snapshots")
        role = WORKLOAD_ROLE[env]
        t0 = time.time()
        for phase, snap_ts in (("A", "now() - interval '90 minutes'"), ("B", "now()")):
            # application_name as a startup parameter (a SET statement would itself be tracked)
            with psycopg.connect(_app_dsn(env, role), autocommit=True, application_name="workload-replay") as app:
                # bind every int as int8 so one normalized statement keeps one queryid
                app.adapters.register_dumper(int, Int8Dumper)
                for sql, n, gen in WORKLOADS[env][phase]:
                    for _ in range(n):
                        app.execute(sql, gen() if gen else None)
            take_snapshot(admin, snap_ts)
    print(f"{env}: workload replayed in {time.time() - t0:.1f}s")


# ---------------------------------------------------------------- live sessions
@dataclass
class Session:
    app: str               # application_name
    role: str              # login role
    statements: list[str]  # executed in order inside one transaction
    blocks: bool = False   # last statement is expected to block (lock wait / long sleep)
    in_tx: bool = True     # keep transaction open (idle in transaction) after statements


LIVE: dict[str, list[Session]] = {
    "e1_oltp": [
        Session("payments-service", "app_web",
                ["UPDATE accounts SET balance = balance - 10 WHERE account_id = 42"]),
        Session("ledger-reconciler", "app_worker",
                ["UPDATE accounts SET balance = balance WHERE account_id = 42"], blocks=True),
        Session("fraud-check", "app_reporting",
                ["SELECT balance FROM accounts WHERE account_id = 42 FOR UPDATE"], blocks=True),
        Session("bi-dashboard", "app_reporting", ["SELECT pg_sleep(3600)"], blocks=True, in_tx=False),
        Session("checkout-api", "app_web", ["SELECT 1"], in_tx=False),
    ],
    "e3_stress": [
        Session("billing-worker", "app_worker",
                ["UPDATE inventory_counters SET value = value + 1 WHERE counter_id = 1"]),
        Session("report-runner", "app_reporting",
                ["UPDATE inventory_counters SET value = value - 1 WHERE counter_id = 1"], blocks=True),
        Session("sync-worker", "app_worker",
                ["SELECT * FROM inventory_counters WHERE counter_id = 1 FOR UPDATE"], blocks=True),
        Session("migration-tool", "postgres", ["LOCK TABLE feature_flags IN ACCESS EXCLUSIVE MODE"]),
        Session("web-api", "app_web", ["SELECT * FROM feature_flags"], blocks=True),
        Session("analytics-notebook", "app_reporting", ["SELECT count(*) FROM tenants"]),
        Session("nightly-export", "app_reporting", ["SELECT pg_sleep(3600)"], blocks=True, in_tx=False),
        Session("admin-console", "app_web", ["SELECT 1"], in_tx=False),
    ],
}


@dataclass
class LiveScenario:
    """Context manager that keeps the live session scenario of an environment running."""
    env: str
    warmup_s: float = 3.0
    _threads: list[threading.Thread] = field(default_factory=list)
    _conns: list[psycopg.Connection] = field(default_factory=list)
    _stop: threading.Event = field(default_factory=threading.Event)

    def _worker(self, s: Session, ready: threading.Event) -> None:
        conn = psycopg.connect(_app_dsn(self.env, s.role), autocommit=not s.in_tx, application_name=s.app,
                               options="-c statement_timeout=0 -c lock_timeout=0")
        self._conns.append(conn)
        try:
            for i, stmt in enumerate(s.statements):
                if s.blocks and i == len(s.statements) - 1:
                    ready.set()
                conn.execute(stmt)
        except psycopg.Error:
            pass  # cancelled / connection closed during teardown
        finally:
            ready.set()
        self._stop.wait()
        try:
            conn.rollback()
        except psycopg.Error:
            pass

    def __enter__(self) -> "LiveScenario":
        ensure_app_roles(self.env)
        for s in LIVE.get(self.env, []):
            ready = threading.Event()
            t = threading.Thread(target=self._worker, args=(s, ready), daemon=True)
            t.start()
            ready.wait(10)
            time.sleep(0.3)  # ensure deterministic lock-queue order
            self._threads.append(t)
        time.sleep(self.warmup_s)
        return self

    def __exit__(self, *exc) -> None:
        self._stop.set()
        # cancel sleeping/blocked statements, then close
        for c in self._conns:
            try:
                c.cancel_safe()
            except Exception:
                pass
        for c in self._conns:
            try:
                c.close()
            except Exception:
                pass
        for t in self._threads:
            t.join(5)


def main(argv: list[str]) -> None:
    cmd = argv[0] if argv else "seed"
    if cmd == "seed":
        envs = list(WORKLOADS) if len(argv) < 2 or argv[1] == "all" else [argv[1]]
        for e in envs:
            seed_workload(e)
    elif cmd == "live":
        env, secs = argv[1], float(argv[2]) if len(argv) > 2 else 30
        with LiveScenario(env):
            with psycopg.connect(SETTINGS.pg.dsn(env)) as c:
                for r in c.execute("SELECT pid, application_name, state, wait_event_type, "
                                   "pg_blocking_pids(pid) FROM pg_stat_activity WHERE datname = current_database() "
                                   "AND backend_type = 'client backend' ORDER BY application_name"):
                    print(r)
            time.sleep(secs)
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
