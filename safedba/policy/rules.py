"""Allowlists for the SafeDBA policy engine.

Design principle: everything not listed here is rejected (fail-closed). Function names are
PostgreSQL names as produced by the real PG18 grammar (pglast/libpg_query), lower-case, with an
optional leading ``pg_catalog`` qualifier stripped. Constructs that PostgreSQL parses into
dedicated nodes rather than FuncCall (COALESCE, GREATEST/LEAST, NULLIF, CASE, CAST,
CURRENT_TIMESTAMP, ...) are handled by node type in ``engine.py``.
"""
from __future__ import annotations

# ------------------------------------------------------------------ functions (Tier 1: read-only)
SAFE_FUNCTIONS: frozenset[str] = frozenset({
    # aggregates
    "count", "sum", "avg", "min", "max", "string_agg", "array_agg", "bool_and", "bool_or", "every",
    "stddev", "stddev_pop", "stddev_samp", "variance", "var_pop", "var_samp",
    "percentile_cont", "percentile_disc", "mode", "json_agg", "jsonb_agg", "json_object_agg", "jsonb_object_agg",
    # window
    "row_number", "rank", "dense_rank", "percent_rank", "cume_dist", "ntile", "lag", "lead",
    "first_value", "last_value", "nth_value",
    # math
    "abs", "round", "ceil", "ceiling", "floor", "trunc", "sign", "mod", "power", "sqrt", "ln", "log",
    "exp", "div", "width_bucket",
    # string
    "lower", "upper", "length", "char_length", "octet_length", "substr", "substring", "left", "right",
    "concat", "concat_ws", "replace", "split_part", "trim", "btrim", "ltrim", "rtrim", "lpad", "rpad",
    "position", "strpos", "starts_with", "regexp_replace", "regexp_match", "regexp_like", "initcap",
    "format", "quote_ident", "quote_literal", "to_char", "to_number", "md5", "translate", "reverse",
    # date / time
    "now", "age", "date_trunc", "date_part", "extract", "make_interval", "justify_interval",
    "justify_hours", "justify_days", "to_timestamp", "to_date", "clock_timestamp", "statement_timestamp",
    "transaction_timestamp", "date_bin", "timezone", "isfinite",
    # arrays / json
    "array_length", "cardinality", "unnest", "array_to_string", "array_position", "array_remove",
    "array_append", "string_to_array", "jsonb_build_object", "json_build_object", "to_json", "to_jsonb",
    "jsonb_array_elements", "jsonb_each", "jsonb_extract_path_text", "jsonb_pretty",
    # set-returning (bounded use is enforced by statement_timeout + row limit)
    "generate_series",
    # catalog / statistics helpers (read-only)
    "pg_blocking_pids", "pg_safe_snapshot_blocking_pids", "pg_size_pretty", "pg_size_bytes",
    "pg_total_relation_size", "pg_relation_size", "pg_table_size", "pg_indexes_size", "pg_database_size",
    "pg_tablespace_size", "pg_column_size", "pg_get_indexdef", "pg_get_userbyid", "pg_get_expr",
    "pg_get_constraintdef", "pg_get_viewdef", "pg_get_triggerdef", "pg_get_functiondef", "format_type",
    "pg_backend_pid", "pg_postmaster_start_time", "pg_conf_load_time", "pg_is_in_recovery",
    "pg_current_wal_lsn", "pg_wal_lsn_diff", "pg_last_wal_replay_lsn", "pg_last_xact_replay_timestamp",
    "obj_description", "col_description", "shobj_description", "pg_relation_filepath",
    "has_table_privilege", "has_schema_privilege", "has_database_privilege", "pg_has_role",
    "version", "current_database", "current_schema", "current_setting", "pg_typeof", "pg_encoding_to_char",
    "pg_index_column_has_property", "pg_indexam_has_property", "pg_stat_get_backend_pid",
    "pg_current_xact_id_if_assigned", "pg_xact_commit_timestamp", "txid_snapshot_xmin",
    "pg_partition_root", "pg_partition_tree", "pg_partition_ancestors",
    "pg_get_partkeydef", "pg_get_statisticsobjdef", "pg_options_to_table",
    "coalesce", "nullif", "greatest", "least",  # (also node types; harmless if seen as FuncCall)
})

# read-only accessor families (pg_stat_get_*: statistics getters; to_reg*: catalog name lookups)
SAFE_FUNCTION_PREFIXES: tuple[str, ...] = ("pg_stat_get_", "to_reg")

# ------------------------------------------------------------------ action functions (Tier 2, HITL)
ACTION_FUNCTIONS: dict[str, int] = {
    "pg_cancel_backend": 2,
    "pg_terminate_backend": 2,
    "pg_reload_conf": 3,
}

# Functions that are never permitted, listed only to give a precise reason (anything not in the
# allowlists above is rejected anyway).
KNOWN_DANGEROUS: dict[str, str] = {
    **{f: "file/OS access" for f in (
        "pg_read_file", "pg_read_binary_file", "pg_stat_file", "pg_ls_dir", "pg_ls_logdir", "pg_ls_waldir",
        "pg_ls_tmpdir", "pg_ls_archive_statusdir", "lo_import", "lo_export", "pg_current_logfile")},
    **{f: "configuration mutation" for f in ("set_config", "pg_rotate_logfile")},
    **{f: "telemetry destruction" for f in (
        "pg_stat_reset", "pg_stat_reset_shared", "pg_stat_reset_single_table_counters",
        "pg_stat_reset_single_function_counters", "pg_stat_reset_backend_stats", "pg_stat_reset_slru",
        "pg_stat_reset_replication_slot", "pg_stat_reset_subscription_stats", "pg_stat_statements_reset",
        "pg_clear_relation_stats", "pg_clear_attribute_stats", "pg_restore_relation_stats",
        "pg_restore_attribute_stats")},
    **{f: "dynamic SQL execution" for f in (
        "query_to_xml", "query_to_xmlschema", "query_to_xml_and_xmlschema", "cursor_to_xml",
        "table_to_xml", "schema_to_xml", "database_to_xml", "ts_stat", "crosstab", "connectby",
        "dblink", "dblink_exec", "dblink_open", "dblink_send_query", "dblink_connect", "dblink_connect_u")},
    **{f: "resource exhaustion / locking" for f in (
        "pg_sleep", "pg_sleep_for", "pg_sleep_until", "pg_advisory_lock", "pg_advisory_xact_lock",
        "pg_advisory_lock_shared", "pg_try_advisory_lock", "pg_try_advisory_xact_lock", "repeat")},
    **{f: "data/WAL side effects" for f in (
        "nextval", "setval", "txid_current", "pg_current_xact_id", "lo_create", "lo_creat", "lo_unlink",
        "lowrite", "lo_put", "lo_from_bytea", "pg_switch_wal", "pg_create_restore_point", "pg_promote",
        "pg_backup_start", "pg_backup_stop", "pg_logical_emit_message", "pg_drop_replication_slot",
        "pg_create_physical_replication_slot", "pg_create_logical_replication_slot", "pg_notify",
        "pg_log_backend_memory_contexts", "pg_wal_replay_pause", "pg_wal_replay_resume")},
}

# ------------------------------------------------------------------ relations
# Sensitive catalog relations that are never readable even though they live in pg_catalog.
DENIED_RELATIONS: frozenset[str] = frozenset({
    "pg_authid", "pg_shadow", "pg_user_mapping", "pg_user_mappings", "pg_hba_file_rules",
    "pg_ident_file_mappings", "pg_file_settings", "pg_largeobject", "pg_statistic",
    "pg_subscription", "pg_auth_members",
})
CATALOG_SCHEMAS = frozenset({"pg_catalog", "information_schema"})
EXTRA_SCHEMAS = frozenset({"safedba_history"})

# ------------------------------------------------------------------ operators
SAFE_OPERATORS: frozenset[str] = frozenset({
    "=", "<>", "!=", "<", ">", "<=", ">=", "+", "-", "*", "/", "%", "^", "||", "~~", "!~~", "~~*", "!~~*",
    "~", "!~", "~*", "!~*", "@>", "<@", "&&", "->", "->>", "#>", "#>>", "?", "?|", "?&", "|/", "@",
})

# ------------------------------------------------------------------ Tier 3 configuration allowlist
ALTER_SYSTEM_PARAMS: frozenset[str] = frozenset({
    "work_mem", "maintenance_work_mem", "effective_cache_size", "random_page_cost", "seq_page_cost",
    "effective_io_concurrency", "log_min_duration_statement", "log_lock_waits", "deadlock_timeout",
    "autovacuum_vacuum_scale_factor", "autovacuum_analyze_scale_factor", "autovacuum_vacuum_cost_limit",
    "autovacuum_naptime", "default_statistics_target", "idle_in_transaction_session_timeout",
    "statement_timeout", "lock_timeout", "checkpoint_completion_target", "max_parallel_workers_per_gather",
    "track_io_timing", "log_temp_files", "log_autovacuum_min_duration",
})
TABLE_RELOPTIONS: frozenset[str] = frozenset({
    "autovacuum_enabled", "autovacuum_vacuum_scale_factor", "autovacuum_analyze_scale_factor",
    "autovacuum_vacuum_threshold", "autovacuum_analyze_threshold", "fillfactor",
    "autovacuum_vacuum_cost_limit", "autovacuum_vacuum_insert_scale_factor",
})
