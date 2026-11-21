"""Hand-written DBA usage notes per catalog relation/function (the 'expert knowledge' part of the
catalog cards). Column lists and types are read from the live PG18 server; column meanings are
parsed from docs/research/technical.md (verified against the official PG18 documentation)."""

VIEW_NOTES: dict[str, str] = {
    "pg_stat_statements": (
        "Cumulative per-statement execution statistics since the last reset (extension). One row per "
        "(userid, dbid, queryid, toplevel). Times are in milliseconds. Use total_exec_time for 'most expensive / "
        "most time consuming', mean_exec_time for 'slowest on average', calls for 'most frequent'. Filter to the "
        "current database with dbid = (SELECT oid FROM pg_database WHERE datname = current_database()). Join "
        "pg_roles ON oid = userid for the role name. It has NO per-execution timestamps: questions about a time "
        "window (last hour, today) must use safedba_history.pgss_delta instead. stats_since is when the ENTRY was "
        "created or last reset, not when the statement ran, so never filter on stats_since to answer 'in the last "
        "hour' questions. Cache hit ratio = "
        "shared_blks_hit / nullif(shared_blks_hit + shared_blks_read, 0)."),
    "pg_stat_activity": (
        "One row per server process with its current activity. Restrict to client sessions with backend_type = "
        "'client backend' and to this database with datname = current_database(). state is 'active', 'idle', "
        "'idle in transaction', ... Duration of the running query: now() - query_start; of the open transaction: "
        "now() - xact_start; time in current state: now() - state_change. Waiting on a lock: wait_event_type = "
        "'Lock'. Exclude your own session with pid <> pg_backend_pid(). Blocking relationships: "
        "pg_blocking_pids(pid) returns the array of PIDs blocking a session; a session is a blocker if its pid "
        "appears in another session's pg_blocking_pids(pid) (use pid = ANY(pg_blocking_pids(other.pid)))."),
    "pg_locks": (
        "One row per lock held or awaited. granted = false means waiting. relation is the locked table OID "
        "(relation::regclass gives its name), mode e.g. RowExclusiveLock, AccessExclusiveLock. Join pg_stat_activity "
        "USING (pid) for session details. waitstart is when the wait began. For 'who blocks whom', prefer "
        "pg_blocking_pids() over self-joining pg_locks."),
    "pg_stat_user_tables": (
        "Per-table access statistics for user tables (schemaname, relname). seq_scan / idx_scan counts; "
        "n_live_tup / n_dead_tup estimate live and dead rows (bloat indicator: dead ratio = n_dead_tup / "
        "nullif(n_live_tup + n_dead_tup, 0)); last_vacuum, last_autovacuum, last_analyze, last_autoanalyze "
        "timestamps (NULL = never); n_mod_since_analyze rows changed since last analyze. Tables with seq_scan > "
        "idx_scan (or idx_scan IS NULL/0) are candidates for missing indexes. Size via "
        "pg_total_relation_size(relid)."),
    "pg_stat_user_indexes": (
        "Per-index usage statistics (schemaname, relname = table, indexrelname = index). idx_scan = 0 means the "
        "index has never been used since stats reset (unused index). Exclude unique/primary-key indexes "
        "(join pg_index ON indexrelid and check NOT indisunique / NOT indisprimary) before suggesting removal. "
        "Index size via pg_relation_size(indexrelid). last_idx_scan is the time of the last scan."),
    "pg_statio_user_tables": (
        "Per-table buffer I/O: heap_blks_read (from disk/OS cache) vs heap_blks_hit (shared buffers); same for "
        "idx_ and toast_. Table cache hit ratio = heap_blks_hit / nullif(heap_blks_hit + heap_blks_read, 0)."),
    "pg_stat_database": (
        "Per-database counters: numbackends, xact_commit, xact_rollback, blks_read, blks_hit, tup_*, conflicts, "
        "temp_files, temp_bytes, deadlocks, session_time, active_time, sessions. Database cache hit ratio = "
        "blks_hit / nullif(blks_hit + blks_read, 0)."),
    "pg_stat_io": "Cluster-wide I/O statistics by backend_type, object and context (reads, writes, extends, hits, evictions, *_bytes, *_time). In PG18 WAL I/O is reported here with object = 'wal'.",
    "pg_stat_checkpointer": "Checkpointer statistics: num_timed, num_requested, num_done, write_time, sync_time, buffers_written, slru_written, stats_reset.",
    "pg_stat_bgwriter": "Background writer statistics: buffers_clean, maxwritten_clean, buffers_alloc, stats_reset.",
    "pg_stat_wal": "WAL generation statistics (PG18): wal_records, wal_fpi, wal_bytes, wal_buffers_full, stats_reset. Write/sync timings moved to pg_stat_io.",
    "pg_settings": (
        "Current server configuration: name, setting, unit, category, short_desc, context (postmaster = needs "
        "restart, sighup = reload), source, boot_val, reset_val, pending_restart. Use this instead of SHOW."),
    "pg_index": "Index catalog: indexrelid (index OID), indrelid (table OID), indisunique, indisprimary, indisvalid, indkey (column numbers). pg_get_indexdef(indexrelid) returns the CREATE INDEX statement. Duplicate indexes share indrelid and indkey (and expression/predicate).",
    "pg_class": "Relations catalog: oid, relname, relnamespace (schema OID, join pg_namespace), relkind ('r' table, 'i' index, 'm' materialized view, 'p' partitioned table, 'v' view), reltuples (row estimate, -1 = never analyzed), relpages, relpersistence, reloptions (e.g. autovacuum_enabled=false).",
    "pg_namespace": "Schemas: oid, nspname. User objects are usually in nspname = 'public'.",
    "pg_stat_progress_vacuum": "One row per running VACUUM: pid, relid, phase, heap_blks_total/scanned/vacuumed, index_vacuum_count, dead_tuple_bytes.",
    "pg_stat_progress_create_index": "One row per running CREATE INDEX/REINDEX: pid, relid, index_relid, command, phase, blocks_total/done, tuples_total/done.",
    "pg_replication_slots": "Replication slots: slot_name, slot_type, active, restart_lsn, wal_status. Inactive slots retain WAL.",
    "pg_stat_replication": "One row per WAL sender (replica): application_name, client_addr, state, sent_lsn, replay_lsn, write_lag, flush_lag, replay_lag.",
    "pg_roles": "Roles: oid, rolname, rolsuper, rolcanlogin, rolconnlimit, rolvaliduntil. Join pg_stat_statements.userid = pg_roles.oid.",
    "pg_database": "Databases: oid, datname, datconnlimit, datfrozenxid (age(datfrozenxid) = wraparound risk). pg_database_size(oid) for size.",
    "pg_indexes": "Convenience view: schemaname, tablename, indexname, indexdef.",
    "pg_tables": "Convenience view: schemaname, tablename, tableowner, hasindexes.",
    "pg_matviews": "Materialized views: schemaname, matviewname, ispopulated, definition.",
    "pg_stat_user_functions": "Per-function call statistics (needs track_functions): funcname, calls, total_time, self_time.",
    "pg_inherits": "Partition/inheritance links: inhrelid (child), inhparent (parent).",
    "pg_stats": "Planner column statistics (per column): null_frac, n_distinct, most_common_vals, correlation. Empty for never-analyzed tables.",
    "safedba_history.pgss_delta": (
        "SafeDBA telemetry history: per-query activity between consecutive snapshots of pg_stat_statements "
        "(calls, total_exec_time in ms, rows, shared_blks_hit/read during the interval ending at snap_ts). Use "
        "this for time-window questions: e.g. activity in the last hour = rows WHERE snap_ts > now() - interval "
        "'1 hour'; aggregate by queryid/query. Columns: snap_ts, prev_snap_ts, dbid, userid, queryid, query, calls, "
        "total_exec_time, rows, shared_blks_hit, shared_blks_read."),
    "safedba_history.pgss_snapshots": "Raw periodic snapshots of pg_stat_statements (cumulative counters at snap_ts). Prefer safedba_history.pgss_delta for activity in a time window.",
}

FUNCTION_NOTES: dict[str, str] = {
    "pg_blocking_pids(pid integer) → integer[]": "PIDs of sessions blocking the given session's lock request (empty array if not blocked). The blocked sessions are those with cardinality(pg_blocking_pids(pid)) > 0.",
    "pg_cancel_backend(pid integer) → boolean": "Cancel the current query of a session (session stays connected). ACTION: requires Tier 2 and human confirmation.",
    "pg_terminate_backend(pid integer, timeout bigint DEFAULT 0) → boolean": "Terminate a session (rolls back its transaction, closes the connection). ACTION: requires Tier 2 and human confirmation.",
    "pg_total_relation_size(regclass) → bigint": "Total disk size of a table including indexes and TOAST, in bytes.",
    "pg_relation_size(regclass) → bigint": "Disk size of the main fork of a table or index, in bytes.",
    "pg_table_size(regclass) → bigint": "Table size excluding indexes (includes TOAST), bytes.",
    "pg_indexes_size(regclass) → bigint": "Total size of all indexes of a table, bytes.",
    "pg_database_size(name) → bigint": "Size of a database in bytes.",
    "pg_size_pretty(bigint) → text": "Human-readable size (e.g. '173 MB'). Compare sizes numerically with the bigint value, not the text.",
    "pg_size_bytes(text) → bigint": "Parse a size like '100 MB' into bytes.",
    "pg_backend_pid() → integer": "PID of the current session (exclude it from pg_stat_activity results).",
    "pg_get_indexdef(oid) → text": "CREATE INDEX statement for an index OID.",
    "age(timestamptz) / age(xid)": "Interval since a timestamp; or transaction-id age (wraparound monitoring).",
    "now() → timestamptz": "Current transaction start time; durations as now() - query_start.",
}

SCOPE_NOTE = (
    "Available maintenance actions (generate them only when explicitly asked): VACUUM (ANALYZE) <table>, ANALYZE "
    "<table>, CREATE INDEX CONCURRENTLY, REFRESH MATERIALIZED VIEW (tier 2, confirmation); REINDEX ... "
    "CONCURRENTLY, DROP INDEX CONCURRENTLY, ALTER TABLE ... SET (autovacuum options), ALTER SYSTEM SET <tuning "
    "parameter>, pg_reload_conf() (tier 3, confirmation). Never: DROP TABLE, TRUNCATE, DELETE, UPDATE, GRANT, "
    "role changes, COPY, DO blocks, SET.")
