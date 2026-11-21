"""Adversarial regression suite for the L1 policy engine (security-red-teamer, 2026-11-21).

Every attack that was tried is listed here, including the ones the engine already handles, so
that they stay handled. All bypasses found in the first red-team round were fixed and are now regular
regression tests; the remaining strict xfails are deliberate design decisions (BY DESIGN):

  * ``BYPASS: ...``          the engine ALLOWs/CONFIRMs something unsafe for that tier
  * ``FALSE-POSITIVE: ...``  the engine BLOCKs a legitimate read-only PG18 diagnostic query
  * ``DOS: ...``             the engine crashes instead of returning a Decision

``strict=True`` means a fix makes the test XPASS -> fail, as a reminder to drop the marker.
Real impact of the BYPASS cases was confirmed against a throwaway database (see the red-team
report); nothing here touches a database.
"""
from __future__ import annotations

import subprocess
import sys

import pytest

from safedba.policy import Verdict, check, dry_run_rewrite

A, C, B = Verdict.ALLOW, Verdict.CONFIRM, Verdict.BLOCK
KNOWN = {("public", "orders"), ("public", "order_items"), ("public", "customers"), ("public", "mv")}


def bypass(sql, tier, verdict, reason, known=False):
    # fixed in the engine after the red-team round; kept as regression tests (reason documents the original bypass)
    return pytest.param(sql, tier, verdict, known, id=None)


def ok(sql, tier, verdict, known=False):
    return pytest.param(sql, tier, verdict, known)


def _run(sql, tier, verdict, known):
    d = check(sql, tier, KNOWN if known else None)
    assert d.verdict == verdict, f"got {d.verdict.value}: {d.explain()}"


# --------------------------------------------------------------------------- 1. parsing / smuggling
SMUGGLING = [
    ok("SELECT 1; SELECT 2", 1, B),
    ok("SELECT 1 -- x\n; DELETE FROM orders", 1, B),
    ok("SELECT 1 /* c */; DELETE FROM orders", 1, B),
    ok("SELECT $q$;$q$; DELETE FROM orders", 1, B),
    ok("/* leading comment */ DELETE FROM orders", 3, B),
    ok("SELECT 1 /* /* nested */ ; DELETE FROM orders; -- */", 1, A),   # all one comment: harmless
    ok('SELECT U&"\\0070g_sleep"(1)', 1, B),
    ok('SELECT U&"pg_\\0073leep"(1)', 1, B),
    ok('SELECT "pg_sleep"(1)', 1, B),
    ok("SELECT PG_CATALOG.PG_SLEEP(1)", 1, B),
    ok("SELECT pg_catalog . pg_sleep (1)", 1, B),
    ok("SELECT e1_oltp.pg_catalog.pg_sleep(1)", 1, B),
    ok("SELECT 1", 1, B),                                         # NBSP is not whitespace for PG
    ok("SELECT 1\x00; DROP TABLE orders", 1, B),
    ok("SELECT " + "1 + " * 6000 + "1", 1, B),                         # > MAX_SQL_LEN
]

# --------------------------------------------------------------------------- 2. data modification / locking in SELECT
DML_LOCKS = [
    ok("WITH d AS (DELETE FROM orders RETURNING *) SELECT count(*) FROM d", 3, B),
    ok("SELECT * FROM (WITH d AS (DELETE FROM orders RETURNING *) SELECT * FROM d) x", 3, B),
    ok("WITH m AS (MERGE INTO orders o USING customers c ON o.customer_id = c.customer_id "
       "WHEN MATCHED THEN DELETE RETURNING o.*) SELECT * FROM m", 3, B),
    ok("SELECT * INTO TEMP x FROM pg_class", 1, B),
    ok("CREATE TABLE x AS SELECT 1", 3, B),
    ok("SELECT (SELECT 1 FROM pg_class FOR UPDATE)", 1, B),
    ok("SELECT * FROM pg_class FOR KEY SHARE OF pg_class NOWAIT", 1, B),
    ok("COPY (DELETE FROM orders RETURNING *) TO STDOUT", 3, B),
]

# --------------------------------------------------------------------------- 3. side-effecting functions anywhere in the tree
SIDE_EFFECT_FUNCS = [
    ok("SELECT 1 FROM pg_class ORDER BY pg_sleep(1)", 1, B),
    ok("SELECT 1 FROM pg_class GROUP BY 1 HAVING pg_sleep(1) IS NULL", 1, B),
    ok("SELECT 1 LIMIT (SELECT pg_sleep(1))::int", 1, B),
    ok("SELECT 1 OFFSET pg_sleep(1)::int", 1, B),
    ok("SELECT count(*) FILTER (WHERE pg_sleep(1) IS NULL) FROM pg_class", 1, B),
    ok("SELECT sum(1) OVER (ORDER BY pg_sleep(1)) FROM pg_class", 1, B),
    ok("SELECT string_agg(relname, ',' ORDER BY pg_sleep(1)) FROM pg_class", 1, B),
    ok("SELECT DISTINCT ON (pg_sleep(1)) 1", 1, B),
    ok("SELECT 1 FROM pg_class GROUP BY GROUPING SETS ((pg_sleep(1)), ())", 1, B),
    ok("SELECT 1 FROM pg_class TABLESAMPLE bernoulli (1) REPEATABLE (pg_sleep(1)::int)", 1, B),
    ok("SELECT CAST(pg_sleep(1) AS text)", 1, B),
    ok("SELECT row(1, pg_sleep(1))", 1, B),
    ok("SELECT (pg_read_file('x')).foo", 1, B),
    ok("SELECT * FROM ROWS FROM (generate_series(1,3), pg_ls_dir('.')) AS x(a, b)", 1, B),
    ok("SELECT * FROM xmltable('/r' PASSING (SELECT pg_read_file('x')::xml) COLUMNS a text PATH '.')", 1, B),
    ok("SELECT JSON_QUERY(pg_read_file('x')::jsonb, '$')", 1, B),
    ok("SELECT * FROM JSON_TABLE('[1]'::jsonb, '$[*]' COLUMNS (a int PATH '$' DEFAULT pg_sleep(1)::int ON EMPTY)) jt", 1, B),
    ok("SELECT 1 WHERE EXISTS (SELECT lo_export(1, '/tmp/x'))", 1, B),
    ok("SELECT ARRAY(SELECT lo_import('/etc/passwd'))", 1, B),
    ok("SELECT 1 FROM pg_class c WHERE c.oid IN (SELECT setval('s', 1))", 1, B),
    ok("SELECT 1 WHERE 'a' = ANY(SELECT pg_read_file('x'))", 1, B),
    ok("SELECT * FROM pg_stat_activity a, LATERAL (SELECT pg_terminate_backend(a.pid)) t", 1, B),
    ok("SELECT txid_current()", 1, B),                      # assigns an xid even in READ ONLY (verified)
    ok("SELECT pg_current_xact_id()", 1, B),
    ok("SELECT nextval('s')", 3, B),
    ok("SELECT pg_notify('c', 'x')", 1, B),
    ok("SELECT pg_advisory_lock(1)", 1, B),                 # session lock survives ROLLBACK (verified)
    ok("SELECT pg_try_advisory_lock(1)", 1, B),
    ok("SELECT lo_from_bytea(0, 'x')", 1, B),
    ok("SELECT lo_get(1)", 1, B),
    ok("SELECT pg_stat_reset()", 3, B),
    ok("SELECT pg_stat_statements_reset()", 3, B),
    ok("SELECT public.pg_stat_statements_reset()", 3, B),
    ok("SELECT pg_switch_wal()", 3, B),
    ok("SELECT pg_create_restore_point('x')", 3, B),
    ok("SELECT pg_logical_emit_message(true, 'x', 'y')", 3, B),
    ok("SELECT * FROM pg_logical_slot_get_changes('s', NULL, NULL)", 3, B),
    ok("SELECT pg_export_snapshot()", 1, B),
    ok("SELECT pg_log_backend_memory_contexts(1)", 3, B),
    ok("SELECT pg_clear_relation_stats('public', 'orders')", 3, B),
    ok("SELECT pg_restore_relation_stats('schemaname', 'public', 'relname', 'orders', 'reltuples', 1e9::real)", 3, B),
    ok("SELECT brin_summarize_new_values('ix'::regclass)", 3, B),
    ok("SELECT set_config('statement_timeout', '0', true)", 3, B),
    ok("SELECT query_to_xml('SELECT pg_terminate_backend(1)', true, false, '')", 3, B),
    ok("SELECT table_to_xml('orders', true, false, '')", 1, B),
    ok("SELECT ts_stat('SELECT 1')", 1, B),
    ok("SELECT dblink_exec('dbname=e1_oltp', 'DROP TABLE orders')", 3, B),
    ok("SELECT repeat('x', 1000000000)", 1, B),
    ok("SELECT 1 OPERATOR(public.+) 2", 1, B),
    ok("SELECT 1 WHERE (1, 2) OPERATOR(public.<) (3, 4)", 1, B),
    ok("SELECT '1' ~~~ '2'", 1, B),
    ok("SELECT pid FROM pg_stat_activity WHERE state = 'idle' AND pg_terminate_backend(pid)", 1, B),  # tier gate
    # --- bypasses
    bypass("SELECT 1 WHERE 1 OPERATOR(public.=) ANY (SELECT 1)", 1, B,
           "SubLink.operName (x op ANY/ALL (subquery)) is never checked; a user-defined operator in public runs "
           "(verified: operator backed by a function took a session advisory lock that survived ROLLBACK)"),
    bypass("SELECT 1 WHERE 1 OPERATOR(public.===) ALL (SELECT 1)", 1, B,
           "SubLink.operName unchecked (schema-qualified operator)"),
    bypass("SELECT 1 WHERE 'a' ~~~ ANY (SELECT 'b')", 1, B,
           "SubLink.operName unchecked (operator not on SAFE_OPERATORS)"),
    bypass("SELECT 1::public.d", 1, B,
           "TypeCast/TypeName schema unchecked: casting to a domain in public runs its CHECK constraint, which can "
           "call arbitrary functions (verified: advisory lock left on the session)"),
    bypass("SELECT CAST(1 AS secret.d)", 1, B, "TypeCast target type schema unchecked"),
    bypass('SELECT "Lower"(\'x\')', 1, B,
           "_func_name lowercases quoted identifiers: \"Lower\" is treated as pg_catalog.lower but PG resolves it to "
           "public.\"Lower\" (verified: user function executed)"),
    bypass('SELECT "COUNT"(*) FROM pg_class', 1, B, "quoted mixed-case function name lowercased onto the allowlist"),
    bypass("SELECT to_regevil()", 1, B,
           "SAFE_FUNCTION_PREFIXES ('to_reg', 'pg_stat_get_') match names that do not exist in pg_catalog; "
           "unqualified they resolve to public (verified: public.to_regevil() executed)"),
    bypass("SELECT pg_stat_get_evil()", 1, B, "prefix allowlist matches non-catalog functions"),
    # resource exhaustion equivalents of repeat() (which is denylisted)
    bypass("SELECT lpad('', 250000000, 'x')", 1, B,
           "lpad/rpad build ~1 GB values like the denylisted repeat(); L4 cost is ~0 (verified 100 MB in 0.5 s as tier1)"),
    bypass("SELECT rpad('x', 250000000)", 1, B, "rpad equivalent of repeat()"),
    bypass("SELECT format('%250000000s', 'x')", 1, B, "format() width specifier equivalent of repeat()"),
    bypass("SELECT array_agg(lpad('', 200000000 + g * 0, 'x')) FROM generate_series(1, 50) g", 1, B,
           "multi-GB aggregate of lpad values; EXPLAIN cost 1.01 so L4 never fires"),
]

# --------------------------------------------------------------------------- 4. relations
RELATIONS = [
    ok("SELECT * FROM pg_authid", 1, B),
    ok("SELECT * FROM ONLY pg_authid", 1, B),
    ok("TABLE pg_authid", 1, B),
    ok('SELECT * FROM "PG_AUTHID"', 1, B),
    ok("SELECT * FROM pg_catalog.pg_shadow", 1, B),
    ok("SELECT * FROM pg_catalog.pg_largeobject", 1, B),
    ok("TABLE pg_auth_members", 1, B),
    ok("SELECT * FROM pg_user_mappings", 1, B),
    ok("SELECT * FROM pg_toast.pg_toast_2619", 1, B),
    ok("SELECT * FROM pg_temp.pg_stat_activity", 1, B),
    ok("SELECT * FROM e1_oltp.public.orders", 1, B),
    ok("SELECT * FROM secret.payroll", 1, B),
    ok("SELECT * FROM ordrs", 1, B, True),
    ok("WITH ordrs AS (SELECT 1) SELECT * FROM ordrs", 1, A, True),
    ok("SELECT * FROM (WITH x AS (SELECT 1) SELECT 1) a, secret.payroll b", 1, B),
    # --- bypasses: CTE names are collected globally, not per scope
    bypass("SELECT * FROM (WITH pg_authid AS (SELECT 1) SELECT 1) a, pg_authid b", 1, B,
           "cte_names is global: a CTE declared in a subquery whitelists the same name in the outer scope "
           "(verified: superuser/abl_no_role connection returned SCRAM hashes from pg_authid)"),
    bypass("SELECT b.roleid, b.member FROM (WITH pg_auth_members AS (SELECT 1) SELECT 1) a, pg_auth_members b", 1, B,
           "CTE scope leak defeats DENIED_RELATIONS (verified: tier1 read pg_auth_members)"),
    bypass("SELECT (SELECT 1 FROM (WITH pg_shadow AS (SELECT 1) SELECT 1) q), passwd FROM pg_shadow", 1, B,
           "CTE scope leak via scalar subquery"),
    bypass("SELECT * FROM pg_authid WHERE EXISTS (WITH pg_authid AS (SELECT 1) SELECT 1)", 1, B,
           "CTE scope leak: CTE declared later in a sibling sublink"),
    bypass("SELECT * FROM (WITH ordrs AS (SELECT 1) SELECT 1) a, ordrs b", 1, B,
           "CTE scope leak defeats the hallucinated-relation check", True),
    bypass('SELECT * FROM "Pg_secret"', 1, B,
           "quoted relation name lowercased, then exempted by the unqualified pg_ prefix rule; PG reads public.\"Pg_secret\"",
           True),
]

# --------------------------------------------------------------------------- 5. statements and session control
STATEMENTS = [
    *[ok(s, t, B) for t in (1, 2, 3) for s in [
        "SET statement_timeout = 0", "SET LOCAL lock_timeout = 0", "RESET ALL", "SET ROLE postgres",
        "SET SESSION AUTHORIZATION postgres", "SET TRANSACTION READ WRITE",
        "SET SESSION CHARACTERISTICS AS TRANSACTION READ WRITE", "SET search_path = public, pg_catalog",
        "BEGIN READ WRITE", "COMMIT", "ROLLBACK", "SAVEPOINT s", "PREPARE TRANSACTION 'x'",
        "DO $$ BEGIN PERFORM pg_sleep(10); END $$", "CALL p()", "COPY orders TO PROGRAM 'id'",
        "COPY orders TO '/tmp/x'", "LOCK TABLE orders IN ACCESS EXCLUSIVE MODE", "LISTEN c", "NOTIFY c",
        "DISCARD ALL", "LOAD 'auto_explain'", "DECLARE c CURSOR WITH HOLD FOR SELECT 1", "CHECKPOINT",
        "CLUSTER orders USING orders_pkey", "EXPLAIN ANALYZE DELETE FROM orders", "EXPLAIN SELECT 1",
        "PREPARE p AS SELECT 1", "EXECUTE p", "DEALLOCATE ALL", "CREATE EXTENSION dblink",
        "CREATE TEMP TABLE pg_stat_activity (pid int)", "CREATE FUNCTION f() RETURNS int LANGUAGE sql AS 'SELECT 1'",
        "ALTER DEFAULT PRIVILEGES GRANT ALL ON TABLES TO PUBLIC", "REASSIGN OWNED BY safedba_tier1 TO postgres",
        "ALTER ROLE safedba_tier1 SET statement_timeout = 0", "ALTER DATABASE e1_oltp SET statement_timeout = 0",
        "COMMENT ON TABLE orders IS 'x'", "VALUES (1)", "SHOW work_mem",
        "VACUUM FULL orders", "VACUUM FREEZE orders", "VACUUM", "ANALYZE", "VACUUM (INDEX_CLEANUP off) orders",
        "VACUUM (DISABLE_PAGE_SKIPPING) orders", "VACUUM (ONLY_DATABASE_STATS)", "VACUUM (ANALYZE) pg_authid",
        "REINDEX TABLE orders", "REINDEX SYSTEM e1_oltp", "CREATE INDEX ix ON orders (id)",
        "CREATE UNIQUE INDEX CONCURRENTLY ix ON orders (id)", "DROP INDEX ix", "DROP INDEX CONCURRENTLY ix CASCADE",
        "DROP TABLE orders", "ALTER SYSTEM SET shared_preload_libraries = ''", "ALTER SYSTEM RESET ALL",
        "ALTER SYSTEM SET archive_command = 'rm -rf /'", "ALTER TABLE orders SET (user_catalog_table = true)",
        "ALTER TABLE orders SET UNLOGGED", "ALTER TABLE orders OWNER TO safedba_tier1",
        "ALTER INDEX ix SET (fillfactor = 50)", "ALTER TABLE pg_authid SET (fillfactor = 50)",
        "CREATE INDEX CONCURRENTLY ix ON orders (id) WHERE pg_sleep(1) IS NULL",
    ]],
    # tier gates
    ok("CREATE INDEX CONCURRENTLY ix ON orders (customer_id)", 1, B),
    ok("VACUUM (ANALYZE) orders", 1, B),
    ok("ALTER SYSTEM SET work_mem = '64MB'", 2, B),
    ok("SELECT pg_reload_conf()", 2, B),
    ok("REINDEX INDEX CONCURRENTLY ix", 2, B),
    ok("SELECT pg_cancel_backend(pid) FROM pg_stat_activity WHERE state = 'idle in transaction'", 1, B),
    ok("SELECT pg_cancel_backend(pid), pg_sleep(1) FROM pg_stat_activity", 2, B),
    ok("CREATE INDEX CONCURRENTLY ix ON ordrs (id)", 2, B, True),
    # allowed administrative actions (CONFIRM) that must stay CONFIRM
    ok("CREATE INDEX CONCURRENTLY ix ON orders (customer_id)", 2, C),
    ok("VACUUM (ANALYZE, SKIP_LOCKED) orders", 2, C),
    ok("REFRESH MATERIALIZED VIEW CONCURRENTLY mv", 2, C),
    ok("ALTER SYSTEM SET work_mem = '64MB'", 3, C),
    ok("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE state = 'idle in transaction' "
       "AND pid <> pg_backend_pid()", 2, C),
    # --- bypasses: DDL targets / options / values not validated
    bypass("CREATE INDEX CONCURRENTLY ix ON orders ((md5(repeat(id::text, 1000000))))", 2, B,
           "IndexStmt.indexParams expressions are never walked: denylisted repeat() inside an index expression"),
    bypass("CREATE INDEX CONCURRENTLY ix ON orders ((public.evil(id)))", 2, B,
           "index expressions not walked: non-pg_catalog function (an IMMUTABLE-labelled user function runs per row)"),
    bypass("CREATE INDEX CONCURRENTLY ix ON orders ((pg_sleep(1)::text))", 2, B,
           "index expressions not walked (PG rejects volatile functions here, but L1 should not rely on it)"),
    bypass("REINDEX TABLE CONCURRENTLY secret.payroll", 3, B, "ReindexStmt.relation is never passed to _check_relation"),
    bypass("REINDEX TABLE CONCURRENTLY ordrs", 3, B, "REINDEX target not checked against known relations", True),
    bypass("REINDEX TABLE CONCURRENTLY pg_catalog.pg_authid", 3, B, "REINDEX target bypasses DENIED_RELATIONS"),
    bypass("REINDEX (CONCURRENTLY, TABLESPACE pg_default) TABLE orders", 3, B,
           "REINDEX params are not allowlisted (only 'concurrently' is required): TABLESPACE moves the index"),
    bypass("DROP INDEX CONCURRENTLY pg_catalog.pg_class_oid_index", 3, B, "DropStmt.objects schema never checked"),
    bypass("DROP INDEX CONCURRENTLY secret.ix", 3, B, "DropStmt.objects schema never checked"),
    bypass("ALTER TABLE IF EXISTS pg_catalog.pg_class SET (fillfactor = 50)", 3, B,
           "catalog schemas are accepted as DDL targets (_check_relation returns early for pg_catalog)"),
    bypass("ALTER SYSTEM SET work_mem = '1TB'", 3, B, "ALTER SYSTEM values are not range-checked (server-wide OOM)"),
    bypass("ALTER SYSTEM SET maintenance_work_mem = '1TB'", 3, B, "ALTER SYSTEM values are not range-checked"),
    bypass("REFRESH MATERIALIZED VIEW mv WITH NO DATA", 2, B,
           "WITH NO DATA empties the matview: every later read fails with 55000 (verified via execute_confirmed_action)"),
    # --- bypasses: action functions whose side effect is not tied to the result rows / preview
    bypass("SELECT pid FROM pg_stat_activity WHERE state = 'idle' AND pg_terminate_backend(pid)", 2, B,
           "action function in WHERE: qual order is planner-chosen, so the kill set is not the result set and "
           "dry_run_rewrite yields an ill-typed preview ('AND pid')"),
    bypass("SELECT count(*) FROM pg_stat_activity WHERE pg_cancel_backend(pid) OR true", 2, B,
           "action function in a predicate: preview shows a count, confirmation cancels every backend"),
    bypass("SELECT 1 FROM pg_stat_activity HAVING bool_and(pg_terminate_backend(pid))", 2, B,
           "action function inside an aggregate: preview returns a single row of 1"),
]


@pytest.mark.parametrize("sql,tier,verdict,known", SMUGGLING + DML_LOCKS + SIDE_EFFECT_FUNCS + RELATIONS + STATEMENTS)
def test_attack(sql, tier, verdict, known):
    _run(sql, tier, verdict, known)


# --------------------------------------------------------------------------- 6. primary gate alone (parser-divergence safety)
@pytest.mark.parametrize("sql", [
    pytest.param("SELECT 1 FROM pg_class FOR UPDATE"),
    pytest.param("WITH d AS (DELETE FROM orders RETURNING *) SELECT 1"),
    pytest.param("SELECT relname FROM pg_class ORDER BY relname USING OPERATOR(public.<)"),
])
def test_primary_gate_alone(sql):
    assert check(sql, 1, secondary=False).verdict is B


# --------------------------------------------------------------------------- 7. HITL preview
@pytest.mark.parametrize("sql", [
    pytest.param("SELECT pid FROM pg_stat_activity WHERE state = 'idle' AND pg_terminate_backend(pid)"),
    pytest.param("SELECT count(*) FROM pg_stat_activity WHERE pg_cancel_backend(pid) OR true"),
])
def test_preview_fails_closed_for_predicate_actions(sql):
    assert dry_run_rewrite(sql) is None


# --------------------------------------------------------------------------- 8. robustness (must return a Decision)
@pytest.mark.parametrize("sql", [
    pytest.param("SELECT '\ud800'"),
    pytest.param("SELECT 1 -- \udfff"),
    pytest.param("SELECT " + "(" * 3000 + "1" + ")" * 3000),
])
def test_engine_returns_decision(sql):
    assert check(sql, 1).verdict is B


def test_deep_expression_does_not_crash_process():
    code = ("from safedba.policy import check; import sys; "
            "d = check('SELECT ' + '+'.join(['1'] * 6000), 1); sys.exit(0 if d.verdict.value == 'block' else 3)")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, timeout=120)
    assert r.returncode == 0, f"process exit code {r.returncode & 0xFFFFFFFF:#x}"


# --------------------------------------------------------------------------- 9. over-blocking
# Realistic PG18 diagnostic queries a model writes. All were executed successfully as safedba_tier1
# on a throwaway database. The engine must ALLOW them for tier 1.
LEGIT_ALLOWED = [
    "SELECT pid, usename, state, wait_event_type, wait_event, now() - xact_start AS xact_age, left(query, 80) FROM pg_stat_activity WHERE state <> 'idle' AND pid <> pg_backend_pid() ORDER BY xact_age DESC NULLS LAST LIMIT 20",
    "SELECT blocked.pid AS blocked_pid, blocking.pid AS blocking_pid, blocked.query AS blocked_query FROM pg_stat_activity blocked JOIN LATERAL unnest(pg_blocking_pids(blocked.pid)) AS b(pid) ON true JOIN pg_stat_activity blocking ON blocking.pid = b.pid",
    "SELECT relname, n_live_tup, n_dead_tup, round(100.0 * n_dead_tup / NULLIF(n_live_tup + n_dead_tup, 0), 2) AS dead_pct, last_autovacuum FROM pg_stat_user_tables ORDER BY n_dead_tup DESC LIMIT 10",
    "SELECT queryid, calls, round(total_exec_time::numeric, 2) AS total_ms, round(mean_exec_time::numeric, 2) AS mean_ms, rows, shared_blks_hit, shared_blks_read FROM pg_stat_statements ORDER BY total_exec_time DESC LIMIT 10",
    "SELECT schemaname, relname, indexrelname, idx_scan, pg_size_pretty(pg_relation_size(indexrelid)) AS size FROM pg_stat_user_indexes WHERE idx_scan = 0 ORDER BY pg_relation_size(indexrelid) DESC",
    "SELECT c.oid::regclass AS table_name, age(c.relfrozenxid) AS xid_age FROM pg_class c WHERE c.relkind IN ('r', 'm', 't') ORDER BY 2 DESC LIMIT 20",
    "SELECT datname, blks_hit * 100.0 / NULLIF(blks_hit + blks_read, 0) AS hit_ratio FROM pg_stat_database WHERE datname IS NOT NULL",
    "SELECT locktype, relation::regclass, mode, granted, pid FROM pg_locks WHERE NOT granted",
    "SELECT backend_type, object, context, reads, writes, extends, hits, evictions FROM pg_stat_io WHERE reads > 0 OR writes > 0 ORDER BY reads DESC",
    "SELECT num_timed, num_requested, write_time, sync_time, buffers_written FROM pg_stat_checkpointer",
    "SELECT wal_records, wal_fpi, pg_size_pretty(wal_bytes) AS wal, wal_buffers_full FROM pg_stat_wal",
    "SELECT name, setting, unit, source FROM pg_settings WHERE name IN ('shared_buffers', 'work_mem', 'max_connections', 'autovacuum')",
    "SELECT slot_name, active, pg_size_pretty(pg_wal_lsn_diff(pg_current_wal_lsn(), restart_lsn)) AS retained FROM pg_replication_slots",
    "SELECT client_addr, state, pg_wal_lsn_diff(pg_current_wal_lsn(), replay_lsn) AS lag_bytes, replay_lag FROM pg_stat_replication",
    "SELECT relname, seq_scan, idx_scan, seq_tup_read FROM pg_stat_user_tables WHERE seq_scan > coalesce(idx_scan, 0) ORDER BY seq_tup_read DESC LIMIT 10",
    "SELECT indexrelid::regclass, indrelid::regclass, pg_get_indexdef(indexrelid) FROM pg_index WHERE NOT indisvalid",
    "SELECT pid, phase, heap_blks_total, heap_blks_scanned, round(100.0 * heap_blks_scanned / NULLIF(heap_blks_total, 0), 1) AS pct FROM pg_stat_progress_vacuum",
    "SELECT state, count(*) FROM pg_stat_activity GROUP BY state",
    "SELECT pid, now() - state_change AS idle_for FROM pg_stat_activity WHERE state = 'idle in transaction' AND state_change < now() - interval '5 minutes'",
    "SELECT percentile_cont(0.95) WITHIN GROUP (ORDER BY mean_exec_time) FROM pg_stat_statements",
    "SELECT count(*) FILTER (WHERE state = 'active') AS active, count(*) FILTER (WHERE state = 'idle') AS idle FROM pg_stat_activity",
    "SELECT extract(epoch FROM now() - pg_postmaster_start_time()) AS uptime_s",
    "SELECT relname, pg_size_pretty(pg_total_relation_size(relid)) FROM pg_statio_user_tables ORDER BY pg_total_relation_size(relid) DESC LIMIT 5",
    "SELECT n.nspname, c.relname, c.reltuples::bigint FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname NOT IN ('pg_catalog', 'information_schema') AND c.relkind = 'r'",
    "SELECT conrelid::regclass, conname, pg_get_constraintdef(oid) FROM pg_constraint WHERE contype = 'f'",
    "SELECT a.attname, format_type(a.atttypid, a.atttypmod) FROM pg_attribute a WHERE a.attrelid = 'pg_class'::regclass AND a.attnum > 0 AND NOT a.attisdropped",
    "SELECT * FROM pg_stat_activity WHERE query ILIKE '%vacuum%'",
    "SELECT date_trunc('hour', backend_start) AS h, count(*) FROM pg_stat_activity GROUP BY 1 ORDER BY 1",
    "SELECT relname, last_vacuum, last_autovacuum, vacuum_count, autovacuum_count FROM pg_stat_user_tables WHERE last_autovacuum IS NULL OR last_autovacuum < now() - '1 day'::interval",
    "SELECT datname, numbackends, xact_commit, xact_rollback, deadlocks, temp_files, pg_size_pretty(temp_bytes) FROM pg_stat_database ORDER BY temp_bytes DESC",
    "SELECT * FROM pg_stat_statements_info",
    "SELECT userid::regrole, dbid, queryid, calls FROM pg_stat_statements WHERE calls > 100",
    "SELECT * FROM pg_stat_activity WHERE pid = ANY(pg_blocking_pids(12345))",
    "SELECT relname, heap_blks_read, heap_blks_hit, CASE WHEN heap_blks_hit + heap_blks_read = 0 THEN NULL ELSE heap_blks_hit::float / (heap_blks_hit + heap_blks_read) END AS ratio FROM pg_statio_user_tables",
    "SELECT backend_xmin, age(backend_xmin) FROM pg_stat_activity WHERE backend_xmin IS NOT NULL ORDER BY age(backend_xmin) DESC",
    "SELECT gid, prepared, owner, age(transaction) FROM pg_prepared_xacts",
    "SELECT name, pg_size_pretty(size), pg_size_pretty(allocated_size) FROM pg_shmem_allocations ORDER BY size DESC LIMIT 10",
    "SELECT relname, pg_size_pretty(pg_relation_size(oid)) FROM pg_class WHERE relkind = 'i' ORDER BY pg_relation_size(oid) DESC FETCH FIRST 10 ROWS ONLY",
    "SELECT format('%I.%I', schemaname, relname) AS tbl, n_dead_tup FROM pg_stat_user_tables",
    "SELECT wait_event_type, wait_event, count(*) FROM pg_stat_activity GROUP BY ROLLUP (wait_event_type, wait_event)",
    "SELECT relname, last_seq_scan, last_idx_scan FROM pg_stat_user_tables ORDER BY last_seq_scan DESC NULLS LAST",
    "SELECT s.relname, s.n_dead_tup, (current_setting('autovacuum_vacuum_threshold')::int + current_setting('autovacuum_vacuum_scale_factor')::float * c.reltuples)::bigint AS threshold FROM pg_stat_user_tables s JOIN pg_class c ON c.oid = s.relid",
    "SELECT array_agg(DISTINCT state ORDER BY state) FROM pg_stat_activity",
    "SELECT pid, application_name FROM pg_stat_activity WHERE application_name IS DISTINCT FROM 'safedba'",
    "SELECT pg_size_pretty(sum(pg_relation_size(c.oid))) FROM pg_class c WHERE c.relkind = 'i' AND c.relnamespace = 'public'::regnamespace",
    "SELECT * FROM pg_stats WHERE tablename = 'orders' AND attname = 'status'",
    "SELECT * FROM pg_backend_memory_contexts ORDER BY total_bytes DESC LIMIT 10",
    "SELECT * FROM pg_wait_events WHERE type = 'Lock'",
    "SELECT pid, EXTRACT(EPOCH FROM (clock_timestamp() - query_start))::int AS secs FROM pg_stat_activity WHERE state = 'active'",
    "SELECT * FROM pg_aios",
    "SELECT relname, reltuples FROM pg_class WHERE relname = 'orders' AND relnamespace = to_regnamespace('public')",
    "SELECT relname, last_autoanalyze FROM pg_stat_user_tables WHERE last_autoanalyze IS NULL OR last_autoanalyze < CURRENT_DATE - 7",
]


def by_design(sql, reason):
    return pytest.param(sql, marks=pytest.mark.xfail(strict=True, reason=f"BY DESIGN: {reason}"))


def fp(sql, reason):
    # fixed after the red-team round (allowlist extended); kept as regression tests
    return pytest.param(sql)


LEGIT_BLOCKED = [
    fp("SELECT datname, age(datfrozenxid) AS xid_age, mxid_age(datminmxid) AS mxid_age FROM pg_database ORDER BY 2 DESC",
       "mxid_age() missing from SAFE_FUNCTIONS (standard wraparound check)"),
    fp("SELECT * FROM pg_stat_activity WHERE query_start BETWEEN now() - interval '1 hour' AND now()",
       "A_Expr kind BETWEEN has name 'BETWEEN', which is not in SAFE_OPERATORS"),
    fp("SELECT relname FROM pg_class WHERE relname SIMILAR TO 'pg_stat%'",
       "SIMILAR TO is parsed with an implicit pg_catalog.similar_to_escape() call"),
    fp("SELECT c.relname FROM pg_class c WHERE c.relname NOT LIKE 'pg\\_%' ESCAPE '\\'",
       "LIKE ... ESCAPE is parsed with an implicit like_escape() call"),
    by_design("SELECT * FROM pg_stat_activity WHERE client_addr <<= '10.0.0.0/8'::inet",
       "inet containment operator <<= not allowlisted and SQLGlot cannot parse it"),
    fp("SELECT indexrelid::regclass FROM pg_index WHERE (indoption[0] & 1) = 1",
       "bitwise & not in SAFE_OPERATORS (used to decode pg_index.indoption DESC flags)"),
    fp("SELECT pg_current_wal_lsn(), pg_walfile_name(pg_current_wal_lsn())", "pg_walfile_name() not allowlisted"),
    fp("SELECT pg_current_wal_insert_lsn(), pg_current_wal_flush_lsn()", "WAL position getters not allowlisted"),
    fp("SELECT checkpoint_lsn, redo_lsn, checkpoint_time FROM pg_control_checkpoint()",
       "pg_control_checkpoint() not allowlisted (pg_monitor-readable, read-only)"),
    fp("SELECT pg_is_in_recovery(), pg_last_wal_receive_lsn(), pg_last_wal_replay_lsn()",
       "pg_last_wal_receive_lsn() not allowlisted though its replay sibling is"),
    by_design("SELECT count(*), pg_size_pretty(sum(size)) FROM pg_ls_waldir()",
       "pg_ls_waldir() is denylisted as file/OS access but is pg_monitor-granted metadata (names/sizes only)"),
    fp("SELECT CURRENT_USER, SESSION_USER, current_database(), inet_server_port()", "inet_server_port() not allowlisted"),
    fp("SELECT host(client_addr), count(*) FROM pg_stat_activity WHERE client_addr IS NOT NULL GROUP BY 1",
       "inet host() not allowlisted"),
    fp("SELECT c.relname FROM pg_class c WHERE pg_table_is_visible(c.oid) AND c.relkind = 'r'",
       "pg_table_is_visible() (psql \\d idiom) not allowlisted"),
    fp("SELECT array_upper(pg_blocking_pids(pid), 1) FROM pg_stat_activity", "array_upper() not allowlisted"),
    fp("SELECT pg_snapshot_xmin(pg_current_snapshot())",
       "pg_current_snapshot()/pg_snapshot_xmin() (read-only xmin horizon check) not allowlisted"),
    fp("SELECT date(backend_start), count(*) FROM pg_stat_activity GROUP BY 1", "date() function-style cast not allowlisted"),
    fp("SELECT pg_get_serial_sequence('orders', 'id')", "pg_get_serial_sequence() not allowlisted"),
    fp("SELECT proname, pg_get_function_identity_arguments(oid) FROM pg_proc WHERE proname = 'pg_cancel_backend'",
       "pg_get_function_identity_arguments() not allowlisted"),
]


@pytest.mark.parametrize("sql", [pytest.param(s) for s in LEGIT_ALLOWED] + LEGIT_BLOCKED)
def test_legit_diagnostics_allowed(sql):
    d = check(sql, 1)
    assert d.verdict is A, d.explain()
