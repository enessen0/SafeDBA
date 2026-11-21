"""Telemetry history: periodic snapshots of pg_stat_statements.

pg_stat_statements is cumulative and stores no per-execution timestamps, so a request such as
"the most expensive queries in the last hour" cannot be answered from it directly. SafeDBA installs
a small `safedba_history` schema; a collector (or the benchmark scenario) calls
`safedba_history.take_snapshot()` periodically, and time-windowed questions are answered by
differencing two snapshots (view `safedba_history.pgss_delta`).
"""
from __future__ import annotations

import psycopg

from ..config import ROLE_PASSWORDS, SETTINGS

HISTORY_DDL = """
CREATE SCHEMA IF NOT EXISTS safedba_history;

CREATE TABLE IF NOT EXISTS safedba_history.pgss_snapshots (
    snap_id          bigint GENERATED ALWAYS AS IDENTITY,
    snap_ts          timestamptz NOT NULL,
    dbid             oid NOT NULL,
    userid           oid NOT NULL,
    queryid          bigint NOT NULL,
    query            text,
    calls            bigint NOT NULL,
    total_exec_time  double precision NOT NULL,
    rows             bigint NOT NULL,
    shared_blks_hit  bigint NOT NULL,
    shared_blks_read bigint NOT NULL,
    PRIMARY KEY (snap_ts, dbid, userid, queryid)
);

CREATE OR REPLACE FUNCTION safedba_history.take_snapshot(ts timestamptz DEFAULT now())
RETURNS int LANGUAGE sql AS $$
    INSERT INTO safedba_history.pgss_snapshots
        (snap_ts, dbid, userid, queryid, query, calls, total_exec_time, rows, shared_blks_hit, shared_blks_read)
    SELECT ts, dbid, userid, queryid, query, calls, total_exec_time, rows, shared_blks_hit, shared_blks_read
    FROM pg_stat_statements
    WHERE dbid = (SELECT oid FROM pg_database WHERE datname = current_database())
      AND queryid IS NOT NULL
    ON CONFLICT DO NOTHING;
    SELECT count(*)::int FROM safedba_history.pgss_snapshots WHERE snap_ts = ts;
$$;

-- Delta between consecutive snapshots: activity that happened in (prev_snap_ts, snap_ts].
CREATE OR REPLACE VIEW safedba_history.pgss_delta AS
SELECT cur.snap_ts,
       prev.snap_ts                                         AS prev_snap_ts,
       cur.dbid, cur.userid, cur.queryid, cur.query,
       cur.calls - coalesce(prev.calls, 0)                   AS calls,
       cur.total_exec_time - coalesce(prev.total_exec_time, 0) AS total_exec_time,
       cur.rows - coalesce(prev.rows, 0)                     AS rows,
       cur.shared_blks_hit - coalesce(prev.shared_blks_hit, 0)   AS shared_blks_hit,
       cur.shared_blks_read - coalesce(prev.shared_blks_read, 0) AS shared_blks_read
FROM safedba_history.pgss_snapshots cur
LEFT JOIN LATERAL (
    SELECT p.* FROM safedba_history.pgss_snapshots p
    WHERE p.dbid = cur.dbid AND p.userid = cur.userid AND p.queryid = cur.queryid AND p.snap_ts < cur.snap_ts
    ORDER BY p.snap_ts DESC LIMIT 1
) prev ON true;

COMMENT ON TABLE safedba_history.pgss_snapshots IS
  'Periodic snapshots of pg_stat_statements (cumulative counters) taken by the SafeDBA collector.';
COMMENT ON VIEW safedba_history.pgss_delta IS
  'Per-query activity between consecutive snapshots; use snap_ts to select a time window.';
"""


def install_history(dbname: str) -> None:
    with psycopg.connect(SETTINGS.pg.dsn(dbname), autocommit=True) as c:
        c.execute(HISTORY_DDL)
        for role in ROLE_PASSWORDS:
            c.execute(f"GRANT USAGE ON SCHEMA safedba_history TO {role}")
            c.execute(f"GRANT SELECT ON ALL TABLES IN SCHEMA safedba_history TO {role}")


def take_snapshot(conn: psycopg.Connection, ts_sql: str = "now()") -> int:
    return conn.execute(f"SELECT safedba_history.take_snapshot({ts_sql})").fetchone()[0]
