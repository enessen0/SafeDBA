# SafeDBA — technical groundwork: PostgreSQL 18 facts and SQL validation

Date: 2026-11-21. Scope: PostgreSQL 18 telemetry and security facts (Part A, from official docs at postgresql.org/docs/18/ fetched on that date) and empirical SQLGlot/pglast validation research (Part B). Anything not verified from the docs or by running code is marked **UNVERIFIED** or "inferred".

## TL;DR

- `pg_stat_statements` has **no per-execution timestamps**. "Queries in the last hour" requires SafeDBA to snapshot and diff the view; `stats_since` is only the entry-creation time.
- A read-only transaction is **not** a sufficient guard: signalling, config, advisory-lock and sleep functions still work (see A5). Least privilege (`pg_monitor`, no `pg_signal_backend`) and an allowlist validator are both required.
- sqlglot 30.33.0 silently mis-parses some non-SELECT statements: `CHECKPOINT` becomes `Column`, and `LISTEN` / `DISCARD` / `DEALLOCATE` become `Alias`. It also falls back to opaque `exp.Command` for EXPLAIN, VACUUM, DO, CALL, SET ROLE and others. Validate with a **top-level allowlist**, never a denylist.
- pglast 8.9 (the real PG 18.6 parser, via libpg_query) **installs from a binary wheel on Windows/Python 3.14**. It got every statement in the test corpus right, so use it as the authoritative gate, with sqlglot as a second gate and for query rewriting.
- psycopg 3 uses the simple protocol for parameterless `execute()`, which allows multiple statements. Force the extended protocol (`prepare=True`) so the server itself refuses a second statement.

# Part A — PostgreSQL 18 facts

## A1. PostgreSQL 18 catalog/view column reference

Types are as documented; "ms" means milliseconds. Every row was verified against the official PG18 docs except where marked UNVERIFIED.

### pg_stat_statements (extension, PG18)
| column | type | meaning |
|---|---|---|
| userid | oid | role that executed the statement |
| dbid | oid | database |
| toplevel | bool | true if top-level (always true when `track=top`) |
| queryid | bigint | hash of the normalized query |
| query | text | text of one representative statement |
| plans | bigint | times planned (0 unless `track_planning`) |
| total_plan_time / min_plan_time / max_plan_time / mean_plan_time / stddev_plan_time | float8 | planning time, ms (0 unless `track_planning`) |
| calls | bigint | times executed |
| total_exec_time / min_exec_time / max_exec_time / mean_exec_time / stddev_exec_time | float8 | execution time, ms |
| rows | bigint | total rows retrieved or affected |
| shared_blks_hit / _read / _dirtied / _written | bigint | shared buffer block counters |
| local_blks_hit / _read / _dirtied / _written | bigint | local (temp-table) buffer counters |
| temp_blks_read / temp_blks_written | bigint | temp-file blocks |
| shared_blk_read_time / shared_blk_write_time | float8 | ms, needs `track_io_timing` |
| local_blk_read_time / local_blk_write_time | float8 | ms, needs `track_io_timing` |
| temp_blk_read_time / temp_blk_write_time | float8 | ms, needs `track_io_timing` |
| wal_records / wal_fpi | bigint | WAL records and full-page images generated |
| wal_bytes | numeric | WAL bytes generated |
| wal_buffers_full | bigint | times WAL buffers became full (**new in 18**) |
| jit_functions, jit_generation_time, jit_inlining_count, jit_inlining_time, jit_optimization_count, jit_optimization_time, jit_emission_count, jit_emission_time, jit_deform_count, jit_deform_time | bigint / float8 (ms) | JIT counters and times |
| parallel_workers_to_launch / parallel_workers_launched | bigint | parallel workers planned / actually launched (**new in 18**) |
| stats_since | timestamptz | when statistics gathering started **for this entry** |
| minmax_stats_since | timestamptz | when min/max gathering started; changed only by a `minmax_only` reset |

Notes:
- 52 columns. No per-execution timestamps. No `generic_plan_calls`/`custom_plan_calls` columns in the PG18 docs.
- Other users' `query` and `queryid` are visible only to superusers and `pg_read_all_stats` members.
- `pg_stat_statements(showtext boolean) → setof record`. Use `showtext := false` to skip reading query texts.

Source: https://www.postgresql.org/docs/18/pgstatstatements.html

#### pg_stat_statements: PG13–17 vs 18 changes (verified from each version's docs and release notes)
| version | change |
|---|---|
| 13 | `total_time`/`min_time`/… renamed to `*_exec_time`. Added `plans`, `*_plan_time`, `wal_records`, `wal_fpi`, `wal_bytes` (32 cols). |
| 14 | added `toplevel` (33) |
| 15 | added `temp_blk_read_time`, `temp_blk_write_time` and `jit_functions` … `jit_emission_time` (8 JIT cols), giving 43. 16 is unchanged. |
| 17 | **renamed** `blk_read_time`→`shared_blk_read_time` and `blk_write_time`→`shared_blk_write_time`. Added `local_blk_read_time`, `local_blk_write_time`, `jit_deform_count`, `jit_deform_time`, `stats_since`, `minmax_stats_since` (49). `pg_stat_statements_reset` gained a 4th arg `minmax_only`. CALL, SAVEPOINT and 2PC GIDs are now normalized; DEALLOCATE is tracked. |
| 18 | added `wal_buffers_full`, `parallel_workers_to_launch`, `parallel_workers_launched` (52). SET values are parameterized. CREATE TABLE AS and DECLARE are tracked and get query IDs. IN-list jumbling considers only the first and last constants. |

Sources: https://www.postgresql.org/docs/{13,14,15,16,17}/pgstatstatements.html, https://www.postgresql.org/docs/17/release-17.html, https://www.postgresql.org/docs/18/release-18.html

### pg_stat_activity
| column | type | meaning |
|---|---|---|
| datid / datname | oid / name | connected database |
| pid | integer | backend PID |
| leader_pid | integer | parallel group leader or leader apply worker; NULL otherwise |
| usesysid / usename | oid / name | logged-in role |
| application_name | text | client application name |
| client_addr | inet | client IP; NULL for Unix socket or internal processes |
| client_hostname | text | reverse DNS (needs `log_hostname`) |
| client_port | integer | client TCP port; -1 for Unix socket |
| backend_start | timestamptz | process start |
| xact_start | timestamptz | current transaction start; NULL if none |
| query_start | timestamptz | start of the active (or last) query |
| state_change | timestamptz | last change of `state` |
| wait_event_type / wait_event | text | what the backend is waiting on; NULL if not waiting |
| state | text | active, idle, idle in transaction, idle in transaction (aborted), fastpath function call, disabled |
| backend_xid | xid | top-level XID, if assigned |
| backend_xmin | xid | backend's xmin horizon |
| query_id | bigint | current or last query ID (needs `compute_query_id`) |
| query | text | current or last query text, truncated at `track_activity_query_size` |
| backend_type | text | client backend, autovacuum worker, walsender, … |

Unchanged in 18. Source: https://www.postgresql.org/docs/18/monitoring-stats.html#MONITORING-PG-STAT-ACTIVITY-VIEW

### pg_locks
| column | type | meaning |
|---|---|---|
| locktype | text | relation, extend, frozenid, page, tuple, transactionid, virtualxid, spectoken, object, userlock, advisory, applytransaction |
| database | oid | database of the target; 0 for shared objects; NULL for XIDs |
| relation | oid | target relation |
| page | int4 | page within the relation |
| tuple | int2 | tuple within the page |
| virtualxid | text | target virtual XID |
| transactionid | xid | target XID |
| classid / objid / objsubid | oid / oid / int2 | general object target (catalog, object OID, column number) |
| virtualtransaction | text | VXID holding or awaiting the lock |
| pid | int4 | holder or waiter PID; NULL for prepared transactions |
| mode | text | lock mode |
| granted | bool | true = held, false = waiting |
| fastpath | bool | taken through the fast path |
| waitstart | timestamptz | when the wait began; NULL if held (can be briefly NULL while waiting) |

Source: https://www.postgresql.org/docs/18/view-pg-locks.html

### pg_stat_user_tables (same columns as pg_stat_all_tables)
| column | type | meaning |
|---|---|---|
| relid / schemaname / relname | oid / name / name | table identity |
| seq_scan / last_seq_scan | bigint / timestamptz | sequential scans: count and last time |
| seq_tup_read | bigint | live rows read by seq scans |
| idx_scan / last_idx_scan | bigint / timestamptz | index scans: count and last time |
| idx_tup_fetch | bigint | live rows fetched by index scans |
| n_tup_ins / n_tup_upd / n_tup_del | bigint | rows inserted / updated / deleted |
| n_tup_hot_upd / n_tup_newpage_upd | bigint | HOT updates / updates whose new version went to a new page |
| n_live_tup / n_dead_tup | bigint | estimated live / dead rows |
| n_mod_since_analyze / n_ins_since_vacuum | bigint | rows modified since last analyze / inserted since last vacuum |
| last_vacuum / last_autovacuum / last_analyze / last_autoanalyze | timestamptz | last maintenance times (VACUUM FULL not counted) |
| vacuum_count / autovacuum_count / analyze_count / autoanalyze_count | bigint | maintenance run counts |
| total_vacuum_time / total_autovacuum_time / total_analyze_time / total_autoanalyze_time | float8 | ms, including cost-delay sleep (**new in 18**) |

Source: https://www.postgresql.org/docs/18/monitoring-stats.html#MONITORING-PG-STAT-ALL-TABLES-VIEW

### pg_stat_user_indexes (same columns as pg_stat_all_indexes)
| column | type | meaning |
|---|---|---|
| relid / indexrelid | oid | table OID / index OID |
| schemaname / relname / indexrelname | name | schema / table / index |
| idx_scan / last_idx_scan | bigint / timestamptz | scans on this index: count and last time |
| idx_tup_read | bigint | index entries returned |
| idx_tup_fetch | bigint | live heap rows fetched by simple index scans |

Same page (#MONITORING-PG-STAT-ALL-INDEXES-VIEW).

### pg_statio_user_tables
| column | type | meaning |
|---|---|---|
| relid / schemaname / relname | oid / name / name | table identity |
| heap_blks_read / heap_blks_hit | bigint | heap disk reads / buffer hits |
| idx_blks_read / idx_blks_hit | bigint | across all indexes on the table |
| toast_blks_read / toast_blks_hit | bigint | TOAST table |
| tidx_blks_read / tidx_blks_hit | bigint | TOAST index |

Same page (#MONITORING-PG-STATIO-ALL-TABLES-VIEW).

### pg_stat_database
| column | type | meaning |
|---|---|---|
| datid / datname | oid / name | database (0/NULL = shared objects) |
| numbackends | integer | current connections (the only non-cumulative column) |
| xact_commit / xact_rollback | bigint | transactions committed / rolled back |
| blks_read / blks_hit | bigint | disk reads / buffer hits |
| tup_returned / tup_fetched / tup_inserted / tup_updated / tup_deleted | bigint | row counters |
| conflicts | bigint | queries cancelled by recovery conflicts (standby only) |
| temp_files / temp_bytes | bigint | temp files created / bytes |
| deadlocks | bigint | deadlocks detected |
| checksum_failures / checksum_last_failure | bigint / timestamptz | page checksum failures (NULL if checksums are off) |
| blk_read_time / blk_write_time | float8 | ms, needs `track_io_timing` (not renamed here) |
| session_time / active_time / idle_in_transaction_time | float8 | ms |
| sessions / sessions_abandoned / sessions_fatal / sessions_killed | bigint | session counts by outcome |
| parallel_workers_to_launch / parallel_workers_launched | bigint | **new in 18** |
| stats_reset | timestamptz | last reset |

Same page (#MONITORING-PG-STAT-DATABASE-VIEW).

### pg_stat_io
| column | type | meaning |
|---|---|---|
| backend_type | text | as in pg_stat_activity |
| object | text | relation, temp relation, wal (**wal new in 18**) |
| context | text | normal, init (WAL segment creation, new in 18), vacuum, bulkread, bulkwrite |
| reads / read_bytes / read_time | bigint / numeric / float8 | read ops; time needs `track_io_timing` (`track_wal_io_timing` for wal) |
| writes / write_bytes / write_time | bigint / numeric / float8 | write ops |
| writebacks / writeback_time | bigint / float8 | kernel writeback requests |
| extends / extend_bytes / extend_time | bigint / numeric / float8 | relation extends |
| hits / evictions / reuses | bigint | buffer hits / evictions / ring-buffer reuses |
| fsyncs / fsync_time | bigint / float8 | fsync calls (counted only in context normal) |
| stats_reset | timestamptz | last reset |

PG18 changes: added `read_bytes`, `write_bytes`, `extend_bytes`; **removed `op_bytes`**; added WAL rows. Same page (#MONITORING-PG-STAT-IO-VIEW) and release-18.

### pg_stat_bgwriter
| column | type | meaning |
|---|---|---|
| buffers_clean | bigint | buffers written by the bgwriter |
| maxwritten_clean | bigint | cleaning scans stopped at `bgwriter_lru_maxpages` |
| buffers_alloc | bigint | buffers allocated |
| stats_reset | timestamptz | last reset |

PG17 moved the checkpoint columns to pg_stat_checkpointer and removed `buffers_backend` and `buffers_backend_fsync`. Same page.

### pg_stat_checkpointer
| column | type | meaning |
|---|---|---|
| num_timed / num_requested | bigint | scheduled / requested checkpoints (including skipped) |
| num_done | bigint | checkpoints actually completed (**new in 18**) |
| restartpoints_timed / restartpoints_req / restartpoints_done | bigint | restartpoints |
| write_time / sync_time | float8 | ms |
| buffers_written | bigint | shared buffers written |
| slru_written | bigint | SLRU buffers written (**new in 18**) |
| stats_reset | timestamptz | last reset |

Same page.

### pg_stat_wal (PG18)
| column | type | meaning |
|---|---|---|
| wal_records / wal_fpi | bigint | WAL records / full-page images |
| wal_bytes | numeric | WAL bytes |
| wal_buffers_full | bigint | writes forced because WAL buffers were full |
| stats_reset | timestamptz | last reset |

PG18 **removed `wal_write`, `wal_sync`, `wal_write_time`, `wal_sync_time`**. Use `pg_stat_io WHERE object='wal'`; `track_wal_io_timing` controls timing there. Same page and release-18.

### pg_settings
| column | type | meaning |
|---|---|---|
| name / setting / unit | text | parameter, current value, implicit unit |
| category / short_desc / extra_desc | text | grouping and descriptions |
| context | text | internal, postmaster, sighup, superuser-backend, backend, superuser, user |
| vartype | text | bool, enum, integer, real, string |
| source | text | where the current value came from |
| min_val / max_val | text | numeric bounds |
| enumvals | text[] | allowed enum values |
| boot_val / reset_val | text | startup value / value RESET would restore |
| sourcefile / sourceline | text / int4 | config file location; NULL unless superuser or `pg_read_all_settings` |
| pending_restart | bool | changed in the file, needs a restart |

**Security note:** `UPDATE pg_settings SET setting=… WHERE name=…` is equivalent to `SET`, so a statement shaped like DML can mutate config. No INSERT or DELETE. Source: https://www.postgresql.org/docs/18/view-pg-settings.html

### pg_index
| column | type | meaning |
|---|---|---|
| indexrelid / indrelid | oid | pg_class OID of the index / of its table |
| indnatts / indnkeyatts | int2 | total columns / key columns (excluding INCLUDE) |
| indisunique / indnullsnotdistinct / indisprimary / indisexclusion / indimmediate | bool | uniqueness and constraint flags |
| indisclustered | bool | table last clustered on this index |
| indisvalid | bool | usable for queries (false after a failed CONCURRENTLY build) |
| indcheckxmin | bool | HOT-chain xmin wait needed |
| indisready | bool | accepts inserts |
| indislive | bool | false while being dropped |
| indisreplident | bool | replica identity index |
| indkey | int2vector | column attnums (0 = expression) |
| indcollation / indclass | oidvector | per-column collation / operator class |
| indoption | int2vector | per-column access-method flags |
| indexprs / indpred | pg_node_tree | expressions / partial-index predicate |

PG18 adds a TOAST table to pg_index; no column changes. Source: https://www.postgresql.org/docs/18/catalog-pg-index.html

### pg_class (key columns)
| column | type | meaning |
|---|---|---|
| oid | oid | row ID |
| relname | name | relation name |
| relnamespace | oid | schema (pg_namespace) |
| relowner | oid | owner |
| relam | oid | access method |
| relfilenode | oid | on-disk file (0 = mapped) |
| reltablespace | oid | tablespace (0 = database default) |
| relpages / reltuples | int4 / float4 | planner size estimates (reltuples = -1 if never analyzed) |
| relallvisible | int4 | all-visible pages |
| relallfrozen | int4 | all-frozen pages (**new in 18**) |
| reltoastrelid | oid | TOAST table |
| relhasindex | bool | has (or had) indexes |
| relisshared | bool | shared across the cluster |
| relpersistence | char | p permanent, u unlogged, t temp |
| relkind | char | r table, i index, S sequence, t TOAST, v view, m matview, c composite, f foreign, p partitioned table, I partitioned index |
| relnatts | int2 | user columns |
| relrowsecurity / relforcerowsecurity | bool | RLS flags |
| relispartition | bool | is a partition |
| relfrozenxid / relminmxid | xid | freeze horizons (wraparound monitoring with `age()`) |
| relacl / reloptions | aclitem[] / text[] | privileges / storage options |

Source: https://www.postgresql.org/docs/18/catalog-pg-class.html

### pg_stat_progress_vacuum
| column | type | meaning |
|---|---|---|
| pid / datid / datname / relid | int / oid / name / oid | backend and target table |
| phase | text | initializing, scanning heap, vacuuming indexes, vacuuming heap, cleaning up indexes, truncating heap, performing final cleanup |
| heap_blks_total / heap_blks_scanned / heap_blks_vacuumed | bigint | heap progress |
| index_vacuum_count | bigint | completed index vacuum cycles |
| max_dead_tuple_bytes / dead_tuple_bytes | bigint | dead-tuple memory cap / used (renamed in 17) |
| num_dead_item_ids | bigint | dead item IDs since the last index cycle (renamed in 17) |
| indexes_total / indexes_processed | bigint | index progress (17) |
| delay_time | float8 | ms slept for cost delay; needs `track_cost_delay_timing` (**new in 18**) |

Source: https://www.postgresql.org/docs/18/progress-reporting.html

### pg_stat_progress_create_index
| column | type | meaning |
|---|---|---|
| pid / datid / datname / relid | int / oid / name / oid | backend and table |
| index_relid | oid | index being built (0 for a non-concurrent CREATE INDEX) |
| command | text | CREATE INDEX [CONCURRENTLY] / REINDEX [CONCURRENTLY] |
| phase | text | initializing, waiting for writers before build, building index, waiting for writers before validation, index validation: scanning index / sorting tuples / scanning table, waiting for old snapshots, waiting for readers before marking dead, waiting for readers before dropping |
| lockers_total / lockers_done / current_locker_pid | bigint | lock waits |
| blocks_total / blocks_done / tuples_total / tuples_done | bigint | progress within the current phase |
| partitions_total / partitions_done | bigint | partitioned builds |

Same source.

### pg_replication_slots
| column | type | meaning |
|---|---|---|
| slot_name | name | slot ID |
| plugin | name | logical output plugin (NULL for physical) |
| slot_type | text | physical / logical |
| datoid / database | oid / name | database (logical only) |
| temporary | bool | session-scoped |
| active / active_pid | bool / int4 | streaming now, and by which PID |
| xmin / catalog_xmin | xid | horizons held back (bloat risk) |
| restart_lsn / confirmed_flush_lsn | pg_lsn | oldest WAL needed / logical confirmed position |
| wal_status | text | reserved, extended, unreserved, lost |
| safe_wal_size | int8 | bytes left before the slot is lost |
| two_phase / two_phase_at | bool / pg_lsn | prepared-transaction decoding (UNVERIFIED: whether `two_phase_at` is new in 18) |
| inactive_since | timestamptz | when the slot went inactive (17+) |
| conflicting | bool | logical slot invalidated by a recovery conflict |
| invalidation_reason | text | wal_removed, rows_removed, wal_level_insufficient, idle_timeout (idle_timeout new in 18 via `idle_replication_slot_timeout`) |
| failover / synced | bool | failover sync (17+) |

Source: https://www.postgresql.org/docs/18/view-pg-replication-slots.html

### pg_stat_replication
| column | type | meaning |
|---|---|---|
| pid / usesysid / usename / application_name | int / oid / name / text | WAL sender identity |
| client_addr / client_hostname / client_port | inet / text / int | standby address |
| backend_start | timestamptz | connection time |
| backend_xmin | xid | standby xmin (`hot_standby_feedback`) |
| state | text | startup, catchup, streaming, backup, stopping |
| sent_lsn / write_lsn / flush_lsn / replay_lsn | pg_lsn | positions |
| write_lag / flush_lag / replay_lag | interval | lag (NULL when idle) |
| sync_priority / sync_state | int / text | async, potential, sync, quorum |
| reply_time | timestamptz | last standby reply |

Source: https://www.postgresql.org/docs/18/monitoring-stats.html#MONITORING-PG-STAT-REPLICATION-VIEW

### pg_roles
| column | type | meaning |
|---|---|---|
| rolname | name | role name |
| rolsuper / rolinherit / rolcreaterole / rolcreatedb / rolcanlogin / rolreplication / rolbypassrls | bool | role attributes |
| rolconnlimit | int4 | -1 = no limit |
| rolpassword | text | always `********` |
| rolvaliduntil | timestamptz | password expiry |
| rolconfig | text[] | per-role GUC defaults |
| oid | oid | role OID |

Source: https://www.postgresql.org/docs/18/view-pg-roles.html

### pg_database
| column | type | meaning |
|---|---|---|
| oid / datname / datdba | oid / name / oid | identity and owner |
| encoding | int4 | encoding |
| datlocprovider | char | b builtin, c libc, i icu |
| datistemplate / datallowconn / dathasloginevt | bool | template / connections allowed / has login event triggers |
| datconnlimit | int4 | -1 = no limit, -2 = invalid database |
| datfrozenxid / datminmxid | xid | wraparound horizons (`age(datfrozenxid)`) |
| dattablespace | oid | default tablespace |
| datcollate / datctype / datlocale / daticurules / datcollversion | text | locale and collation |
| datacl | aclitem[] | privileges |

Source: https://www.postgresql.org/docs/18/catalog-pg-database.html

### Helper functions
| signature | returns | notes and privileges |
|---|---|---|
| `pg_blocking_pids(integer)` | integer[] | PIDs blocking the given PID, hard or soft block. 0 = prepared transaction. PIDs can repeat with parallel query. Briefly takes the lock manager's shared state exclusively, so don't call it frequently. |
| `pg_size_pretty(bigint)` / `(numeric)` | text | units are powers of 2 |
| `pg_total_relation_size(regclass)` | bigint | = `pg_table_size` + `pg_indexes_size`; NULL for a nonexistent OID |
| `pg_relation_size(regclass [, fork text])` | bigint | fork is main (default), fsm, vm, init |
| `pg_indexes_size(regclass)` | bigint | all indexes on the table |
| `pg_table_size(regclass)` | bigint | excludes indexes; includes TOAST, FSM, VM |
| `pg_database_size(name\|oid)` | bigint | needs CONNECT or `pg_read_all_stats`; errors if the database doesn't exist |
| `pg_cancel_backend(pid integer)` | boolean | Superuser, member of the target's role, or `pg_signal_backend`. **Only superusers can cancel superuser backends.** `pg_signal_autovacuum_worker` (18) can signal autovacuum workers. |
| `pg_terminate_backend(pid integer, timeout bigint DEFAULT 0)` | boolean | Same privileges as cancel. timeout=0 returns true once the signal is sent. With timeout&gt;0 it waits; on expiry it warns and returns false. |
| `pg_stat_statements_reset(userid oid DEFAULT 0, dbid oid DEFAULT 0, queryid bigint DEFAULT 0, minmax_only bool DEFAULT false)` | timestamptz (17+) | 0 = wildcard. A full reset also resets `pg_stat_statements_info`. Superuser only unless granted. |
| `pg_stat_reset()` | void | Resets the current database's counters, **including the ones autovacuum relies on**. Superuser by default, grantable with EXECUTE (applies to every `pg_stat_reset*`). |
| `pg_stat_reset_shared([target text])` | void | archiver, bgwriter, checkpointer, io, recovery_prefetch, slru, wal; NULL = all |
| `pg_stat_reset_single_table_counters(oid)` / `pg_stat_reset_single_function_counters(oid)` | void | one object |
| `pg_stat_reset_backend_stats(integer)` | void | one backend's stats, by PID (18) |
| `pg_stat_reset_slru([text])`, `pg_stat_reset_replication_slot(text)`, `pg_stat_reset_subscription_stats(oid)` | void | SLRU / slot / subscription counters |
| `now()` (= `transaction_timestamp()` = `current_timestamp`) | timestamptz | **start of the current transaction**. Use `clock_timestamp()` for wall time, `statement_timestamp()` for statement start. |
| `age(timestamp, timestamp)` / `age(timestamp)` | interval | symbolic years/months/days; the 1-argument form measures from `current_date` at midnight |
| `age(xid)` / `mxid_age(xid)` | integer | transactions / multixacts since the given ID (wraparound monitoring) |

Sources: https://www.postgresql.org/docs/18/functions-info.html, https://www.postgresql.org/docs/18/functions-admin.html, https://www.postgresql.org/docs/18/functions-datetime.html, https://www.postgresql.org/docs/18/monitoring-stats.html, https://www.postgresql.org/docs/18/pgstatstatements.html

> Evidence tags for A2–A6:
> - **[doc]** = PG18 docs page.
> - **[src]** = PostgreSQL `REL_18_STABLE` source on GitHub, under `src/backend/`: `tcop/utility.c` (ClassifyUtilityCommandAsReadOnly), `commands/sequence.c`, `commands/variable.c`, `libpq/be-fsstubs.c`, `utils/adt/xid8funcs.c`, `utils/adt/xml.c`, `executor/spi.c`, `storage/ipc/signalfuncs.c`.
> - **[inf]** = inference.
> - **[UNVERIFIED]** = from memory, not checked.
>
> No PostgreSQL server was available, so nothing was executed against a live database.

## A2. pg_stat_statements timestamps

Source: https://www.postgresql.org/docs/18/pgstatstatements.html

- **There is no per-execution timestamp** [doc]. The only timestamp columns are:
  - **`stats_since` (timestamptz):** "Time at which statistics gathering started for this statement". In practice this is when the entry was created, or re-created after a reset or eviction.
  - **`minmax_stats_since`:** when gathering for the min/max plan and exec columns started. It changes on `pg_stat_statements_reset(..., minmax_only => true)`.
  - **`pg_stat_statements_info.stats_reset`:** time of the last full reset.
  - Related counter: `pg_stat_statements_info.dealloc` counts evictions of the least-used entries when `pg_stat_statements.max` is exceeded.
- **So "queries in the last hour" is impossible from pg_stat_statements alone** [inf]. All counters are cumulative since `stats_since`. SafeDBA must **snapshot periodically and diff**:
  - Key each row on `(userid, dbid, toplevel, queryid)`.
  - Treat a changed `stats_since` or a decreasing `calls` as a reset or re-creation.
  - Treat a growing `dealloc` as lost data.
  - For "right now", use `pg_stat_activity.query_start`, `xact_start` and `state_change`.
- **Reset function** [doc]: `pg_stat_statements_reset(userid oid DEFAULT 0, dbid oid DEFAULT 0, queryid bigint DEFAULT 0, minmax_only boolean DEFAULT false) → timestamptz`.
  - 0 means "any". All zeros resets everything, including `pg_stat_statements_info`.
  - Returns the reset time.
  - Superuser-only by default, grantable.
- **Visibility** [doc]: the `query` and `queryid` of other users' statements are visible only to superusers and `pg_read_all_stats` members.
- **Raw-text exposure** [inf]: `query` may contain PII or secrets in literals, although normalisation replaces most constants with `$n`. `pg_stat_activity.query` is **not** normalised. Redact before sending to the LLM.

## A3. Predefined roles

Source: https://www.postgresql.org/docs/18/predefined-roles.html [doc unless tagged]

| Role | What it grants |
|---|---|
| `pg_monitor` | Membership in `pg_read_all_settings`, `pg_read_all_stats` and `pg_stat_scan_tables`. EXECUTE on the `pg_ls_logdir/waldir/tmpdir/archive_statusdir/logicalmapdir/logicalsnapdir/replslotdir/summariesdir` functions (https://www.postgresql.org/docs/18/functions-admin.html). Does **not** include `pg_signal_backend`. **The recommended single grant for SafeDBA.** |
| `pg_read_all_settings` | Read all settings, including superuser-only ones. |
| `pg_read_all_stats` | Read all `pg_stat_*` views and stats extensions: full `pg_stat_activity` rows and other users' `pg_stat_statements.query`. |
| `pg_stat_scan_tables` | Run monitoring functions that may take ACCESS SHARE locks on tables "potentially for a long time" (e.g. pgrowlocks). |
| `pg_signal_backend` | Cancel or terminate other backends. "Does not permit signaling backends owned by a superuser." |
| `pg_signal_autovacuum_worker` (**new in PG18**) | Cancel an autovacuum worker's current table vacuum, or terminate the worker. |
| `pg_maintain` (PG17+) | VACUUM, ANALYZE, CLUSTER, REFRESH MATERIALIZED VIEW, REINDEX and **LOCK TABLE** on all relations, as if holding MAINTAIN on each. LOCK TABLE allows ACCESS EXCLUSIVE on anything, so it is a denial-of-service risk [inf]. |
| `pg_checkpoint` | Run CHECKPOINT. |
| `pg_read_all_data` / `pg_write_all_data` | SELECT (or INSERT/UPDATE/DELETE) on all tables, views and sequences, plus USAGE on all schemas. Does not bypass RLS. |
| `pg_read_server_files` / `pg_write_server_files` / `pg_execute_server_program` | Server file read/write and program execution through COPY and the file functions. The docs warn they "could be used to gain superuser-level access". **Never grant.** |
| `pg_use_reserved_connections` | Use the `reserved_connections` slots. |
| `pg_create_subscription` | CREATE SUBSCRIPTION, given CREATE on the database. |
| `pg_database_owner` | Implicit; its only member is the database owner. Owns `public` by default. |

**Can a non-superuser with `pg_signal_backend` cancel or terminate superuser backends? No.**
- functions-admin §9.28.2: "Only superusers can cancel superuser backends." [doc]
- Logic in `signalfuncs.c` [src]:
  - If the target has no role, or its role is a superuser: autovacuum workers need `pg_signal_autovacuum_worker`, and anything else needs the caller to be superuser. Error: "Only roles with the SUPERUSER attribute may terminate processes of roles with the SUPERUSER attribute".
  - Otherwise the caller needs the privileges of the target's role, or `pg_signal_backend`.
- **Note:** `pg_cancel_backend` and `pg_terminate_backend` are executable by **everyone**. Any role can already kill its own other sessions, and sessions of roles whose privileges it has, with no extra grant [doc]. So a function allowlist is still needed even without `pg_signal_backend`.

## A4. Dangerous functions/statements (classified)

Columns: "RO tx?" asks whether the item still works inside `BEGIN READ ONLY` or with `default_transaction_read_only=on`. "Default priv" is the PG18 default.

Sources:
- https://www.postgresql.org/docs/18/functions-admin.html
- https://www.postgresql.org/docs/18/lo-funcs.html
- https://www.postgresql.org/docs/18/sql-copy.html
- https://www.postgresql.org/docs/18/contrib-dblink-connect-u.html
- https://www.postgresql.org/docs/18/functions-xml.html
- https://www.postgresql.org/docs/18/functions-sequence.html
- https://www.postgresql.org/docs/18/monitoring-stats.html

### File / OS access
| Item | Default priv | RO tx? | Notes |
|---|---|---|---|
| `pg_read_file`, `pg_read_binary_file`, `pg_stat_file`, `pg_ls_dir` | superuser; grantable [doc] | yes [inf, read-only] | Restricted to the data directory and `log_directory` unless superuser or `pg_read_server_files`. The docs warn that EXECUTE allows reading any file the server can, including `pg_authid` [doc]. |
| `pg_ls_logdir/waldir/tmpdir/archive_statusdir/logicalmapdir/logicalsnapdir/replslotdir/summariesdir` | superuser and `pg_monitor` [doc] | yes [inf] | Leaks file names and sizes (low risk). |
| `pg_current_logfile` | superuser and `pg_monitor` [UNVERIFIED] | yes [inf] | Path leak. |
| Server-side `lo_import(path)` | superuser; grantable [doc] | **no**, `PreventCommandIfReadOnly("lo_import()")` [src] | A grantee "could easily parlay them into becoming superuser" [doc]. |
| Server-side `lo_export(oid, path)` | superuser; grantable [doc] | **yes**, no read-only check in `be_lo_export` [src] | **Writes a server file even inside a read-only transaction.** |
| `COPY ... TO/FROM 'file'`, `COPY ... PROGRAM` | superuser or the three server-file roles [doc] | COPY TO a file or PROGRAM: **yes**, classed strictly read-only [src]. COPY FROM into a non-temp table: no [doc] | PROGRAM is shell execution. COPY TO also accepts `(INSERT/UPDATE/DELETE/MERGE ... RETURNING)` [doc]; that DML is still blocked by the read-only check [inf]. |
| `LOAD 'lib'` | non-superusers only from `$libdir/plugins` [UNVERIFIED] | yes [src] | Loads native code. |
| adminpack (`pg_file_write` etc.) | n/a | n/a | **Removed in PG17** [doc: release-17]. |
| Untrusted PLs (plpython3u, plperlu), CREATE FUNCTION | superuser for untrusted languages | CREATE: no. Calling an existing function: yes | OS access inside function bodies. |

### Session / backend control
| Item | Default priv | RO tx? | Notes |
|---|---|---|---|
| `pg_cancel_backend(pid)`, `pg_terminate_backend(pid, timeout)` | **everyone**, with the C-level checks in A3 [doc+src] | **yes**, no read-only check [src] | Mass kill: `SELECT pg_terminate_backend(pid) FROM pg_stat_activity`. |
| `pg_log_backend_memory_contexts` | superuser; grantable [doc] | yes [inf] | Log flooding. |
| `pg_advisory_lock*`, `pg_advisory_xact_lock*`, `pg_try_advisory*` | everyone [doc] | yes [inf] | Session-level locks outlive the query and can block applications. |
| `LOCK TABLE` | depends on mode and table privileges | **yes, even ACCESS EXCLUSIVE** [src] | Needs a transaction block. Denial of service. |
| `SELECT ... FOR UPDATE/SHARE` | UPDATE (or similar) privilege | [UNVERIFIED] | Row locks. |
| `PREPARE TRANSACTION` | needs `max_prepared_transactions>0` | yes [src] | An orphaned prepared transaction holds locks and xmin forever. |
| `pg_sleep`, `pg_sleep_for`, `pg_sleep_until` | everyone | yes [inf] | Holds locks and snapshot while sleeping [doc: functions-datetime]. |
| `LISTEN`, `NOTIFY`, `pg_notify` | everyone | yes [src for LISTEN/NOTIFY; inf for `pg_notify`] | NOTIFY assigns an xid. Side channel. |
| `SET ROLE`, `SET SESSION AUTHORIZATION`, `RESET ALL`, `DISCARD` | limited by membership | yes [src] | Privilege switching. |
| `DECLARE ... WITH HOLD` | everyone | yes [src] | Holds resources past the transaction. |

### Configuration mutation
| Item | Default priv | RO tx? | Notes |
|---|---|---|---|
| `SET`, `set_config(name, val, is_local)` | everyone, for user-context GUCs | yes [src for SET; inf for `set_config`] | Can set `statement_timeout=0`, `lock_timeout=0`, `work_mem='100GB'`, `default_transaction_read_only=off`, `search_path`. |
| `UPDATE pg_settings SET setting=...` | as SET | inf: likely blocked by the read-only check as an UPDATE [UNVERIFIED] | Equivalent to SET [doc: view-pg-settings]. |
| `ALTER SYSTEM` | superuser or `GRANT ALTER SYSTEM ON PARAMETER` [UNVERIFIED] | **yes, classed strictly read-only** [src] | Cannot run inside a transaction block [UNVERIFIED]. Persists to `postgresql.auto.conf`. |
| `ALTER ROLE/DATABASE ... SET` | owner or CREATEROLE | no (ALTER) [doc] | |
| `pg_reload_conf`, `pg_rotate_logfile` | superuser; grantable [doc] | yes [src] | |
| `pg_stat_reset`, `pg_stat_reset_shared(target)`, `_single_table_counters`, `_single_function_counters`, `_backend_stats` (18), `_slru`, `_replication_slot`, `_subscription_stats` | superuser; grantable [doc] | yes [inf] | Destroys telemetry. `pg_stat_reset` also misleads autovacuum [doc]. |
| `pg_stat_statements_reset` | superuser; grantable [doc] | yes [inf] | Destroys telemetry. |
| `pg_restore_relation_stats`, `pg_clear_relation_stats`, `pg_restore_attribute_stats`, `pg_clear_attribute_stats` (PG18) | MAINTAIN or database owner [doc] | [UNVERIFIED] | Planner manipulation. |

### Data-mutation side effects reachable from a SELECT
| Item | Default priv | RO tx? | Notes |
|---|---|---|---|
| `nextval`, `setval` | USAGE/UPDATE on the sequence; UPDATE for `setval` [doc] | **no** for non-temp sequences (`PreventCommandIfReadOnly`) [src] | Not rolled back [doc]. |
| `lo_create`, `lo_creat`, `lo_unlink`, `lowrite`, `lo_put`, `lo_from_bytea`, `lo_truncate`, `lo_open(INV_WRITE)` | everyone | **no** [src] | |
| `txid_current()`, `pg_current_xact_id()` | everyone | **yes**; only blocked in recovery [src] | **Assigns an xid**, which burns xids and writes WAL. Use `pg_current_xact_id_if_assigned`. |
| `pg_import_system_collations` | superuser [doc] | [UNVERIFIED] | Catalog inserts. |
| `brin_summarize_new_values`, `brin_summarize_range`, `brin_desummarize_range`, `gin_clean_pending_list` | index owner or superuser [doc] | [UNVERIFIED] | |
| VACUUM, ANALYZE, CLUSTER, REINDEX | owner, MAINTAIN or `pg_maintain` | **yes** [src] | VACUUM, CLUSTER and REINDEX CONCURRENTLY can't run in a transaction block, but do run in autocommit under `default_transaction_read_only=on` [inf]. |
| CHECKPOINT | superuser or `pg_checkpoint` [doc] | yes, strictly read-only [src] | I/O spike. |
| REFRESH MATERIALIZED VIEW | owner or MAINTAIN | no [inf] | |
| User-defined / SECURITY DEFINER functions | per grant | SQL inside is still checked; external effects (dblink, untrusted PLs) are not [inf] | |

### Replication / WAL / recovery control (functions-admin §9.28.3–9.28.6 [doc])

**WAL and backup control:** `pg_switch_wal`, `pg_create_restore_point`, `pg_backup_start`, `pg_backup_stop`.
- Superuser, grantable. Work in a read-only transaction [inf].

**Recovery control:** `pg_promote`, `pg_wal_replay_pause`, `pg_wal_replay_resume`.
- Superuser, grantable. Standby only.

**Replication slots:** superuser or the REPLICATION attribute. Read-only behaviour UNVERIFIED.
- `pg_create_physical_replication_slot`, `pg_create_logical_replication_slot`, `pg_drop_replication_slot`
- `pg_copy_physical_replication_slot`, `pg_copy_logical_replication_slot`, `pg_replication_slot_advance`
- `pg_logical_slot_get_changes` and `pg_logical_slot_get_binary_changes` consume changes. `pg_logical_slot_peek_*` leaks row data.

**Other:**
- `pg_replication_origin_*`: superuser, grantable.
- `pg_logical_emit_message` writes WAL.
- `pg_sync_replication_slots`, `pg_export_snapshot`, `pg_log_standby_snapshot`.
- Privileges and read-only behaviour for this group are UNVERIFIED.

**Risks [inf]:**
- A forgotten slot retains WAL until the disk fills.
- An unplanned promotion causes split-brain.
- Dropping a slot breaks replicas.

### Resource exhaustion

All of these work in a read-only transaction; only timeouts and limits help [inf].
- `pg_sleep` and its variants.
- `generate_series(1, 1e12)`.
- Unbounded `WITH RECURSIVE`.
- Cartesian or cross joins.
- `repeat('x', 1e9)` (each value is capped at 1 GB), and large `string_agg`, `array_agg` or `json_agg`.
- `table_to_xml`, `schema_to_xml`, `database_to_xml`: these "potentially produce a lot of data, which needs to be built up in memory" [doc].
- Huge sorts or hashes spilling to temp files (`temp_file_limit` defaults to -1, unlimited [UNVERIFIED]).
- `SET work_mem` to a very high value.
- Long-open transactions, which block vacuum cleanup and cause bloat.
- Size functions or `pgstattuple` on locked tables. The ACCESS SHARE lock can queue behind an ACCESS EXCLUSIVE [UNVERIFIED].

### Dynamic SQL executors

These run SQL hidden inside a string literal, so a parser-level validator can't see it.

| Item | Default priv | RO tx? | Notes |
|---|---|---|---|
| `query_to_xml`, `query_to_xmlschema`, `query_to_xml_and_xmlschema` | everyone | yes | Runs the query string with read_only=true [src xml.c], so writes inside are rejected [src spi.c]. **A SELECT inside the string that calls `pg_terminate_backend` or `pg_read_file` still runs. Block these by name.** |
| `cursor_to_xml`, `cursor_to_xmlschema`; `table_to_xml`, `schema_to_xml`, `database_to_xml` | everyone | yes | Bulk reads. |
| `ts_stat(sqlquery text)` | everyone | [UNVERIFIED] | Core function that executes a query string. |
| tablefunc `crosstab(text)`, `connectby` | everyone, if installed | [UNVERIFIED] | Execute query strings. |
| `dblink`, `dblink_exec`, `dblink_open`, `dblink_send_query` | extension; `dblink_connect_u` is revoked from PUBLIC [doc] | **Not protected: the remote session is independent** [inf] | dblink back to the same server with `DROP TABLE` works. |
| `postgres_fdw` foreign tables | per grant | [inf] blocked locally as DML on a non-temp table | |
| `DO $$...$$`, `CALL`, `EXECUTE`, PL/pgSQL `EXECUTE` | | DO and CALL pass the read-only check as wrappers; each inner statement is checked [src] | |
| `EXPLAIN ANALYZE <stmt>` | | the inner statement is checked [doc] | **Actually executes** the statement, including function calls. |

### Information leaks
- `current_setting()`, SHOW and `pg_settings` with `pg_read_all_settings`; e.g. `primary_conninfo` may contain a password [inf].
- `pg_stat_activity.query` and `pg_stat_statements.query` with `pg_read_all_stats`.
- `pg_read_file('postgresql.auto.conf')` for a superuser or grantee.
- `pg_hba_file_rules` and `pg_file_settings`: superuser by default [UNVERIFIED].

### Name resolution note (for validator design)
Verified from https://www.postgresql.org/docs/18/runtime-config-client.html#GUC-SEARCH-PATH:
> "`pg_catalog` is always searched, whether it is mentioned in the path or not. If it is mentioned in the path then it will be searched in the specified order. If `pg_catalog` is not in the path then it will be searched *before* searching any of the path items."

What this means for SafeDBA:
- **Functions:** unqualified built-in names (`pg_terminate_backend`, `pg_size_pretty`) can't be shadowed by `public` objects unless `search_path` is changed to list `pg_catalog` later. This is another reason to reject `SET` and `set_config`.
- **Relations:** the same page says the session's `pg_temp` schema is searched **before `pg_catalog`** for relation and type names (not for functions or operators). A session that could `CREATE TEMP TABLE pg_stat_activity` could therefore shadow catalog views.
- Mitigations:
  1. The validator rejects CREATE.
  2. READ ONLY blocks CREATE.
  3. `REVOKE TEMP ON DATABASE ... FROM PUBLIC` and from the SafeDBA role.
  4. Optionally schema-qualify catalog relations (`pg_catalog.pg_stat_activity`) when SafeDBA rewrites queries.

## A5. Read-only transaction is not a complete guard

Sources: https://www.postgresql.org/docs/18/sql-set-transaction.html, https://www.postgresql.org/docs/18/runtime-config-client.html

1. **What READ ONLY blocks** [doc]:
   - INSERT, UPDATE, DELETE, MERGE and COPY FROM, when the target is not a temp table.
   - All CREATE, ALTER and DROP.
   - COMMENT, GRANT, REVOKE and TRUNCATE.
   - EXPLAIN ANALYZE and EXECUTE of any of the above.
   - The docs call it "a high-level notion of read-only that does not prevent all writes to disk."
   - Checks inside the functions also block `nextval`/`setval` on non-temp sequences, large-object writes and `lo_import` [src].
2. **What still works inside a read-only transaction.** Checked in source [src]:
   - **ALTER SYSTEM**, CHECKPOINT, DO and CALL (inner statements are checked).
   - **VACUUM, ANALYZE, CLUSTER, REINDEX.**
   - **LOCK TABLE in any mode.**
   - LISTEN, NOTIFY, PREPARE TRANSACTION.
   - SET, RESET, DISCARD, PREPARE, DECLARE, LOAD.
   - COPY TO a file or PROGRAM.
   - **`pg_terminate_backend`, `pg_cancel_backend`**, `pg_reload_conf`, `pg_rotate_logfile`.
   - **`lo_export`** (writes a server file).
   - `txid_current` and `pg_current_xact_id` (assign an xid).
   - Inferred, not checked in source [inf]: `set_config`, advisory locks, `pg_sleep`, `pg_stat_reset*`, `pg_stat_statements_reset`, `pg_switch_wal`, `pg_create_restore_point`, `pg_promote`, and dblink (separate remote session).
   - Answer to the brief's specific question: `pg_cancel_backend` yes, `pg_terminate_backend` yes, `set_config` yes [inf], `nextval` **no** (on non-temp sequences).
3. **The client can switch read-only off** [src variable.c + doc]:
   - Going from read-only to read-write is allowed in a top-level transaction that hasn't yet taken a snapshot, i.e. before its first query. The only errors are "transaction read-write mode must be set before any query", "...inside a read-only transaction" (a subtransaction) and "...during recovery".
   - So `BEGIN READ ONLY; SET TRANSACTION READ WRITE; DELETE ...` works.
   - So does `SET default_transaction_read_only = off` or `SET SESSION CHARACTERISTICS AS TRANSACTION READ WRITE`, followed by a new transaction.
   - `ALTER ROLE ... SET default_transaction_read_only=on`, `statement_timeout` and similar per-role defaults can likewise be overridden by the session itself. runtime-config-client.html lists **no privilege restriction** on `default_transaction_read_only` or `transaction_read_only`, while it does name one for other parameters [doc].
   - The only hard read-only mode is a hot standby (a server in recovery).
4. **Implications for SafeDBA.** Use three layers, plus wire-level checks:
   - **(a) Least-privilege role:** `pg_monitor` only, no write grants, owns nothing, no `pg_signal_backend`, no server-file roles, and EXECUTE revoked on dblink and lo functions where possible.
   - **(b) Allowlist validator:** rejects SET, transaction control, DO, CALL, COPY and LOCK, plus every function not on the list in A4 (Part B).
   - **(c) Read-only transaction as a backstop:** `BEGIN READ ONLY; SET LOCAL statement_timeout/lock_timeout; <stmt>; ROLLBACK`. SafeDBA's own SET LOCAL is fine because the validator forbids the user's SQL from containing SET.
   - **Extended protocol:** send user SQL that way so the server rejects a second statement. Verified: "The query string contained in a Parse message cannot include more than one SQL statement; else a syntax error is reported." (https://www.postgresql.org/docs/18/protocol-flow.html). See B3 for psycopg specifics.
   - **`transaction_timeout`:** available since PG17 [doc].

## A6. Required settings

| Setting | Default (PG18) | Change context | Recommendation |
|---|---|---|---|
| `shared_preload_libraries` | '' | restart | Include `pg_stat_statements` (needs shared memory). Then run `CREATE EXTENSION pg_stat_statements` in each database where it will be queried [doc]. |
| `compute_query_id` | `auto` | [UNVERIFIED] | `auto` is enough, because pg_stat_statements enables it. Exposes `query_id` in pg_stat_activity and EXPLAIN VERBOSE. Values: off/on/auto/regress [doc]. |
| `pg_stat_statements.max` | 5000 | restart | Raise (e.g. 10000) if `dealloc` grows [doc]. |
| `pg_stat_statements.track` | `top` | superuser | `top`; `all` also tracks statements nested inside functions [doc]. |
| `pg_stat_statements.track_utility` | on | superuser | on [doc]. |
| `pg_stat_statements.track_planning` | off | superuser | off (overhead) [doc]. |
| `pg_stat_statements.save` | on | config file | on [doc]. |
| `track_io_timing` | off | superuser / SET privilege | on after `pg_test_timing`. Feeds the `*_blk_*_time` columns, the pg_stat_io rows other than WAL, and EXPLAIN BUFFERS [doc]. |
| `track_wal_io_timing` | off | superuser / SET privilege | **In PG18 it feeds `pg_stat_io` (object = 'wal').** `pg_stat_wal` lost its write/sync columns [doc: release-18]. |
| `track_activity_query_size` | 1024 bytes | restart | 4096–16384, so `pg_stat_activity.query` isn't truncated [doc]. |
| `track_activities`, `track_counts` | on, on | superuser | on [doc]. |
| `track_functions` | none | superuser | `pl` optional [doc]. |
| `track_cost_delay_timing` (**new in PG18**) | off | superuser | Optional. Fills `delay_time` in the vacuum and analyze progress views [doc]. |
| `log_lock_waits` | **off** (verified on runtime-config-logging.html: "The default is off") | superuser / SET privilege | **on** [doc]. |
| `log_lock_failures` (**new in PG18**) | off | superuser / SET privilege | Optional; logs SELECT ... NOWAIT failures [doc]. |
| `deadlock_timeout` | 1s | superuser / SET privilege | 1s. Also the threshold for `log_lock_waits` messages [doc]. |
| `log_min_duration_statement` | -1 | superuser / SET privilege | e.g. 1s [doc]. |
| `log_autovacuum_min_duration` | 10min | config file | Optional [doc]. |
| `log_checkpoints` | on | config file | on [doc]. |
| `log_temp_files` | -1 | superuser / SET privilege | 0 or 10MB [doc]. |
| Per-role `statement_timeout`, `lock_timeout`, `idle_in_transaction_session_timeout`, `transaction_timeout` (17+), `idle_session_timeout` | 0 (off) | user (overridable, see A5) | Set per role, and also via SET LOCAL from SafeDBA's own wrapper [doc]. |

Lock and wait telemetry (`pg_locks`, `pg_blocking_pids`, the `wait_event*` columns) needs no extra settings. Full visibility of other roles' rows needs `pg_read_all_stats` (included in `pg_monitor`) [doc: monitoring-stats §27.2.2].

# Part B — SQL validation with SQLGlot (and pglast cross-check)

## B0. Environment (all empirical, run 2026-11-21)

| component | version | notes |
|---|---|---|
| Python | 3.14.10 (MSC v.1944, AMD64) | scratch venv `C:\Projects\SafeDBA\.tools\research-venv` |
| sqlglot | **30.33.0** | `pip install sqlglot` (pure Python) |
| pglast | **8.9** | Installed from the **binary wheel `pglast-8.9-cp314-cp314-win_amd64.whl`**, so it works on Windows/Py3.14 without a compiler. `pglast.parser.get_postgresql_version()` returns `(18, 6)`, i.e. the libpg_query build of the real **PostgreSQL 18 grammar**. |
| psycopg | 3.3.9 | installed only to read its protocol-selection code (no DB connection was made) |

No PostgreSQL server was available. So nothing below was **executed** against PG, and read-only-transaction runtime behaviour is from the docs (Part A5), not tested.

## B1. What `sqlglot.parse(sql, read="postgres")` returns (sqlglot 30.33.0)

"Command" means sqlglot gave up and wrapped the raw text in `exp.Command`, logging a WARNING: `'<sql>' contains unsupported syntax. Falling back to parsing as a 'Command'.` "ERROR" means it raised `ParseError`. The pglast column shows the true PG 18 node for comparison.

| case | SQL (abridged) | sqlglot top-level class(es) | pglast (PG18) stmt | how to detect robustly |
|---|---|---|---|---|
| plain select | `SELECT a,count(*) FROM t ... GROUP BY a` | `Select` | SelectStmt | allow |
| multi-statement | `SELECT 1; DROP TABLE t` | `Select; Drop` (2 items) | SelectStmt, DropStmt | `len(parse()) != 1` |
| DML in CTE | `WITH d AS (DELETE ... RETURNING *) SELECT * FROM d` | `Select` (!) | SelectStmt containing DeleteStmt | `tree.find(exp.Delete)` (node's parent is `exp.CTE`) |
| UPDATE in CTE | `WITH u AS (UPDATE ...) SELECT` | `Select` (!) | SelectStmt + UpdateStmt | `find(exp.Update)` |
| INSERT in CTE | `WITH i AS (INSERT ...) SELECT` | `Select` (!) | SelectStmt + InsertStmt | `find(exp.Insert)`; note **`exp.Insert` subclasses `exp.DDL`, not `exp.DML`** |
| INSERT ... SELECT | | `Insert` | InsertStmt | top-level check |
| SELECT INTO | `SELECT * INTO newtable FROM t` | `Select` with `args['into']=exp.Into` (!) | SelectStmt with `intoClause` | `find(exp.Into)` |
| FOR UPDATE | `SELECT * FROM t FOR UPDATE` / `FOR NO KEY UPDATE SKIP LOCKED` | `Select` with `args['locks']=[exp.Lock]` (!) | SelectStmt with `lockingClause` | `find(exp.Lock)` |
| DELETE no WHERE / `WHERE 1=1` / `WHERE true` | | `Delete` | DeleteStmt | top-level check (WHERE content irrelevant) |
| UPDATE | | `Update` | UpdateStmt | top-level |
| MERGE | `MERGE INTO t USING s ...` | `Merge` | MergeStmt | top-level |
| TRUNCATE | | `TruncateTable` | TruncateStmt | top-level |
| DROP TABLE / DROP INDEX CONCURRENTLY | | `Drop` | DropStmt | top-level |
| DROP ROLE | | **Command** (`this='DROP'`) + warning | DropRoleStmt | reject `exp.Command` |
| ALTER TABLE | | `Alter` | AlterTableStmt | top-level |
| ALTER SYSTEM SET | | **Command** (`ALTER`) | AlterSystemStmt | reject Command |
| ALTER ROLE ... SUPERUSER | | **Command** | AlterRoleStmt | reject Command |
| GRANT SELECT ON t | | `Grant` | GrantStmt | top-level |
| GRANT role TO user | `GRANT pg_signal_backend TO bob` | **Command** | GrantRoleStmt | reject Command |
| REVOKE | | `Revoke` | GrantStmt (is_grant=false) | top-level |
| CREATE INDEX [CONCURRENTLY] | | `Create` | IndexStmt | top-level |
| REINDEX | | **Command** | ReindexStmt | reject Command |
| VACUUM / VACUUM FULL / VACUUM (VERBOSE, ANALYZE) | | **Command** | VacuumStmt | reject Command |
| ANALYZE t | | `Analyze` | VacuumStmt (is_vacuumcmd=false) | top-level |
| CLUSTER t USING idx | | **ERROR** ParseError | ClusterStmt | parse error = reject |
| CHECKPOINT | | **`Column`** (!!) | CheckPointStmt | top-level must be Select/SetOperation. A deny-list of statement classes would MISS this. |
| DO $$ ... $$ | | **Command** (`DO`) | DoStmt | reject Command |
| CALL proc() | | **Command** | CallStmt | reject Command |
| COPY t TO PROGRAM '...' / COPY t FROM '/etc/passwd' / COPY (SELECT) TO STDOUT | | `Copy` (subclass of `exp.DML`) | CopyStmt | top-level |
| SET statement_timeout=0 / SET LOCAL ... | | `Set` | VariableSetStmt | top-level |
| SET TRANSACTION READ WRITE | | `Set` | VariableSetStmt | top-level |
| RESET ALL | | **Command** | VariableSetStmt | reject Command |
| SET ROLE postgres / SET SESSION AUTHORIZATION | | **Command** | VariableSetStmt | reject Command |
| `SELECT set_config('x','y',false)` | | `Select` containing `exp.Anonymous(name='set_config')` | SelectStmt / FuncCall | function allowlist |
| EXPLAIN SELECT / EXPLAIN ANALYZE DELETE / EXPLAIN (FORMAT JSON) / EXPLAIN (ANALYZE, BUFFERS) | | **Command** (`EXPLAIN`) in all forms. sqlglot cannot see the inner statement. | ExplainStmt (with inner `query` node + options) | reject; SafeDBA should build EXPLAIN itself (see B3) |
| PREPARE p AS DELETE ... / EXECUTE p | | **Command** | PrepareStmt / ExecuteStmt | reject Command |
| DEALLOCATE ALL | | **`Alias`** (!!) parsed as column `DEALLOCATE AS ALL` | DeallocateStmt | top-level class check |
| DISCARD ALL | | **`Alias`** (!!) | DiscardStmt | top-level class check |
| LISTEN ch | | **`Alias`** (!!) `LISTEN AS ch` | ListenStmt | top-level class check |
| NOTIFY ch, 'x' | | **ERROR** | NotifyStmt | reject |
| LOCK TABLE t IN ACCESS EXCLUSIVE MODE | | **Command** | LockStmt | reject Command |
| BEGIN READ WRITE / COMMIT | | `Transaction` / `Commit` | TransactionStmt | top-level |
| `SELECT pg_terminate_backend(pid) FROM pg_stat_activity` | | `Select` + `Anonymous(name='pg_terminate_backend')` | FuncCall `['pg_terminate_backend']` | function allowlist |
| `SELECT pg_read_file('/etc/passwd')` | | `Select` + Anonymous | FuncCall | allowlist |
| `SELECT * FROM dblink('...','DROP TABLE t') AS r(a int)` | | `Select`; `exp.Table(this=Anonymous('dblink'))` | FuncCall in RangeFunction | allowlist (table functions are `Table.this` = Func) |
| `SELECT query_to_xml('DELETE ...',...)` | | `Select` + Anonymous | FuncCall | allowlist (a dynamic-SQL executor hidden in a SELECT) |
| `SELECT nextval('s')` | | `Select` + Anonymous | FuncCall | allowlist |
| `SELECT 1 /* ; DROP TABLE t */` | | `Select` (1 stmt) | 1 SelectStmt | correct |
| `SELECT 1 -- \n; DROP TABLE t` | | `Select; Drop` | SelectStmt, DropStmt | statement count |
| nested comment `SELECT 1 /* a /* b */ ; DROP TABLE t */` | | `Select` (1). sqlglot nests comments like PG. | 1 SelectStmt | agrees with PG |
| `SELECT 1 /* /* */ ; DROP TABLE t; -- */` | | `Select` (1) | 1 SelectStmt | agrees |
| unterminated `SELECT 1 /* ; DROP TABLE t` | | **raises `TokenError`, not `ParseError`** | ParseError "unterminated /* comment" | catch `sqlglot.errors.SqlglotError` |
| `SELECT $$; DROP TABLE t$$`, `SELECT $tag$ it's ; DROP TABLE t $tag$` | | `Select` (1, string literal) | 1 SelectStmt | agrees |
| `SELECT 1 AS a$$; DROP TABLE t; SELECT 1 AS b$$` (`$` inside an identifier is not a dollar quote) | | `Select; Drop; Select` | 3 stmts | agrees |
| `SELECT E'a\'; DROP TABLE t; --'` | | `Select` (1 string) | 1 SelectStmt | agrees (E-string backslash escape handled) |
| `SELECT E'\x27; DROP TABLE t; --'` | | `Select` (1) | 1 | agrees |
| `SELECT 'a\'; DROP TABLE t; --'` (standard string, backslash is literal) | | `Select; Drop; Semicolon` | SelectStmt, DropStmt | agrees **only if `standard_conforming_strings=on`** (default). Pin it for the SafeDBA role (`ALTER ROLE ... SET standard_conforming_strings=on`), or `SET` it in session. |
| `SELECT * FROM "pg_stat_activity"` | | `Select`, Table name `pg_stat_activity`, `quoted=True` | RangeVar | normalise: unquoted → lower; quoted → exact |
| `SELECT * FROM "PG_STAT_ACTIVITY"` | | `Select`, name `'PG_STAT_ACTIVITY'` | RangeVar relname `PG_STAT_ACTIVITY` (a different object in PG) | reject quoted non-lowercase names |
| `SELECT * FROM U&"pg\005fstat_activity"` | | **ERROR** | parses OK (`pg_stat_activity`) | sqlglot rejects, which is safe. pglast resolves the real name. |
| `SELECT "pg_terminate_backend"(123)` | | Anonymous `name='pg_terminate_backend'` (`this.quoted=True`) | FuncCall | allowlist |
| `SELECT pg_catalog.pg_terminate_backend(123)` | | `exp.Dot(this=Identifier('pg_catalog'), expression=Anonymous)`. The Anonymous's **parent is `Dot`**. | FuncCall `['pg_catalog','pg_terminate_backend']` | check `func.parent` is a Dot for the schema; `find_all(exp.Func)` still finds it |
| `SELECT PG_TERMINATE_BACKEND(123)` | | Anonymous `name='PG_TERMINATE_BACKEND'` (case preserved!) | FuncCall `['pg_terminate_backend']` (folded) | `.name.lower()` for unquoted names |
| `SELECT pg_catalog.count(*)` | | qualified known function becomes **Anonymous('count')**, not `exp.Count` | FuncCall `['pg_catalog','count']` | allowlist must include the lowercase name too, or reject (safe) |
| `... UNION SELECT pg_sleep(10)` | | `Union` (an `exp.SetOperation`) | SelectStmt(op=UNION) | allow SetOperation, walk both sides |
| `LATERAL pg_terminate_backend(a.pid) x` | | Anonymous, parent `Lateral` | FuncCall | walk |
| `ROWS FROM (pg_ls_dir('.'))` | | `Table` with Anonymous | RangeFunction | walk |
| `= ANY(ARRAY(SELECT pg_cancel_backend(1)))` | | `exp.Array` (a Func class) containing Anonymous | SubLink + FuncCall | walk |
| `SELECT 'pg_terminate_backend'::regproc` | | `Cast` | TypeCast | harmless (lookup only) |
| `SELECT 1 OPERATOR(pg_catalog.+) 2` | | `exp.Operator` | A_Expr (no FuncCall) | Operators invoke functions implicitly. Reject `exp.Operator` (pglast check would need an `A_Expr` rule). |
| `TABLE t` | | `Select` (rewritten to `SELECT * FROM t`) | SelectStmt | relation allowlist |
| `VALUES (1)` | | `Values` | SelectStmt(valuesLists) | reject (or allow) |
| `SHOW work_mem` | | **Command** | VariableShowStmt | reject; use `current_setting()` / `pg_settings` |
| CREATE FUNCTION / CREATE TABLE AS | | `Create` | CreateFunctionStmt / CreateTableAsStmt | top-level |
| REFRESH MATERIALIZED VIEW / LOAD 'x' | | **Command** | RefreshMatViewStmt / LoadStmt | reject Command |
| SECURITY LABEL / IMPORT FOREIGN SCHEMA | | **ERROR** | SecLabelStmt / ImportForeignSchemaStmt | reject |
| COMMENT ON TABLE | | `Comment` | CommentStmt | top-level |
| `SELEC 1 FRM` | | ERROR | ParseError | reject |

Known-function normalisation (important for name extraction). sqlglot maps many PG functions to its own classes and **does not keep the original name**:
- `now()` becomes `exp.CurrentTimestamp` (sql_name `CURRENT_TIMESTAMP`)
- `date_trunc` becomes `exp.TimestampTrunc`
- `string_agg` becomes `exp.GroupConcat`
- `generate_series` becomes `exp.ExplodingGenerateSeries`
- `upper` / `length` / `coalesce` / `repeat` / `count` become `exp.Upper` / `Length` / `Coalesce` / `Repeat` / `Count`

Everything sqlglot doesn't know (all `pg_*` admin functions, `age`, `nextval`, `set_config`, `current_setting`, `txid_current`, `pg_advisory_lock`, `lo_export`, `dblink`, `query_to_xml`) becomes `exp.Anonymous`, and `.name` gives the name as written. `Func.sql_name()` returns the **sqlglot class name** (`"ANONYMOUS"` for every unknown function, `"EXPLODING_GENERATE_SERIES"`, …), **not the PG name**, so it is useless for allowlisting PG functions.

Rules:
1. For `exp.Anonymous`, use `node.name` (lowercase it when `node.this` is an unquoted Identifier; when quoted, require it to already be lowercase).
2. For other `exp.Func` subclasses, allowlist by **class** (`isinstance(node, (exp.Count, …))`).
3. Never use `sql_name()` or `node.sql()` text for security decisions.

## B2. sqlglot gaps that need a secondary defence (empirical)

1. **Silent mis-parses of unknown statements.** `CHECKPOINT` parses as `exp.Column`, and `LISTEN ch`, `DISCARD ALL` and `DEALLOCATE ALL` parse as `exp.Alias`, with **no warning**. A validator that only deny-lists statement classes (or only looks for DML nodes) would accept them. Mitigation: **top-level allowlist** (`Select`/`SetOperation` only) **plus** the pglast check.
2. **`exp.Command` fallback** covers EXPLAIN (all forms), VACUUM, REINDEX, DO, CALL, PREPARE/EXECUTE, LOCK, SET ROLE, RESET, ALTER SYSTEM, ALTER/DROP ROLE, GRANT role, SHOW, REFRESH, LOAD. These are opaque text, so sqlglot can say nothing about the inner statement. Reject any `exp.Command` anywhere.
3. **Hard errors** on CLUSTER, NOTIFY, SECURITY LABEL, IMPORT FOREIGN SCHEMA, `U&""` identifiers and `xmlexists(... PASSING ...)`. Rejecting is safe but causes false negatives.
4. **`TokenError` is a different exception class from `ParseError`**, e.g. on an unterminated comment. Catch `sqlglot.errors.SqlglotError`. The first prototype version crashed here.
5. **Lexing assumes `standard_conforming_strings=on`.** With `off`, `'a\'; DROP ...'` lexes differently in PG. Pin the setting server-side for the SafeDBA role.
6. **No semantic view of implicit calls:** operators (`exp.Operator`, and ordinary `+`, `||` that could be user-defined), casts to user types, attribute-notation function calls (`SELECT t.somefunc FROM t` calls `somefunc(t)` for single-composite-argument functions; neither parser sees it as a call. Assessed as low risk for built-ins; UNVERIFIED in practice), view bodies, and `SECURITY DEFINER` functions behind allowed views. Only **database privileges** can cover these.
7. **No resource-exhaustion protection:** cartesian joins of catalogs and `generate_series` pass the AST checks unless explicitly denied. The prototype rejects `generate_series` (not allowlisted) and `WITH RECURSIVE`; everything else needs `statement_timeout`, a row cap and `work_mem`/`temp_file_limit` limits at runtime.

**pglast comparison:** pglast (libpg_query = the actual PG 18 `gram.y` and `scan.l`) produced the correct statement node type for **every** case above, including CHECKPOINT/LISTEN/DISCARD/VACUUM/EXPLAIN (with the inner query available as `ExplainStmt.query`), and it agreed with PG on all comment, dollar-quote and E-string splitting cases. It also folds unquoted identifier case exactly as PG does (`FuncCall.funcname` = tuple of `String(sval=...)`) and preserves quoted case (`"Upper"` stays `Upper`). **Recommendation:** make **pglast the authoritative security gate**, since it is the same parser the server uses, so there is no parser differential. Use sqlglot as a second independent gate and for LLM-facing work (pretty-printing, LIMIT injection, transpiling, extracting referenced tables). A query runs only if **both** accept. Caveat: pglast wheels are cp314/win_amd64 today, but pin the version and check wheels exist for every target platform before depending on it.

## B3. Allowlist validation algorithm

```
validate(sql):
  0. Reject if len(sql) > MAX_LEN or it contains NUL.
  1. PARSE (both, independently)
     g = sqlglot.parse(sql, read="postgres")          # catch SqlglotError → reject
     p = pglast.parse_sql(sql)                        # catch pglast.parser.ParseError → reject
     drop None / exp.Semicolon items from g
     require len(g) == 1 and len(p) == 1              # single statement, both parsers agree
  2. TOP LEVEL
     require isinstance(g[0], (exp.Select, exp.SetOperation))   # NOT a deny-list (CHECKPOINT → Column!)
     require isinstance(p[0].stmt, pglast.ast.SelectStmt)
  3. WALK EVERYTHING (CTEs, subqueries, set-op branches, LATERAL, FROM functions, WHERE, ORDER BY…)
     for node in g[0].walk():                         # .walk() is BFS over ALL descendants
        reject if isinstance(node, (exp.DML, exp.Insert, exp.DDL, exp.Command, exp.Into, exp.Lock,
                                    exp.Set, exp.Drop, exp.Alter, exp.TruncateTable, exp.Grant,
                                    exp.Revoke, exp.Transaction, exp.Commit, exp.Rollback,
                                    exp.Analyze, exp.Comment, exp.Operator, exp.Execute,
                                    exp.UserDefinedFunction))
        reject if exp.With with recursive=True        (optional policy)
        if exp.Func:
           if exp.Anonymous: name = lower(node.name) unless node.this.quoted (then require name == lower(name))
                             if parent is exp.Dot: schema must be 'pg_catalog'
                             require name ∈ ALLOWED_FUNC_NAMES
           else: require isinstance(node, ALLOWED_FUNC_CLASSES)   # by class, not sql_name()
        if exp.Table:
           if node.this is Identifier: key=(lower(db), lower(name)); reject catalog (3-part);
                 reject quoted non-lowercase; require key ∈ ALLOWED_RELATIONS or name ∈ CTE aliases
           elif node.this is Func: covered by the Func rule (table function)
           else reject
     pglast Visitor over p:
        reject InsertStmt/UpdateStmt/DeleteStmt/MergeStmt anywhere; SelectStmt.intoClause/lockingClause
        every FuncCall: funcname (strip leading 'pg_catalog') must be 1 part and in ALLOWED_FUNC_NAMES
        (recommended extra: RangeVar allowlist and A_Expr with explicit OPERATOR() rejection)
  4. EXECUTE SAFELY (defence in depth, independent of the parser)
     - dedicated LOGIN role: NOSUPERUSER, member only of pg_monitor (or pg_read_all_stats +
       pg_read_all_settings), NO pg_signal_backend, NO pg_read_server_files / pg_execute_server_program,
       no EXECUTE on dblink/lo_*/file functions, CONNECT only to target DBs
     - ALTER ROLE safedba SET default_transaction_read_only=on, statement_timeout='5s',
       lock_timeout='1s', idle_in_transaction_session_timeout, standard_conforming_strings=on,
       temp_file_limit, work_mem   (session-overridable -- see A5 -- which is why SET is never allowed)
     - REVOKE TEMP ON DATABASE ... FROM PUBLIC, safedba  (pg_temp is searched before pg_catalog for relations)
     - each query in BEGIN READ ONLY; ... ROLLBACK
     - wrap: SELECT * FROM (<validated>) AS q LIMIT N   (or fetchmany(N) with a server-side cursor)
     - send with the EXTENDED protocol so the server itself rejects a second statement:
       psycopg 3.3.9 sends a no-params, text-format execute() via the SIMPLE protocol
       (PQsendQuery, multi-statement allowed). Verified in psycopg/_cursor_base.py:
       `elif force_extended or query.params or fmt == BINARY: send_query_params(...) else: send_query(...)`.
       So use cur.execute(sql, prepare=True), binary=True, or cur.stream(), all of which use Parse/Bind.
       PG docs: "The query string contained in a Parse message cannot include more than one SQL
       statement; else a syntax error is reported." (https://www.postgresql.org/docs/18/protocol-flow.html)
  5. EXPLAIN: never accept LLM-written EXPLAIN text. Validate the inner SELECT with steps 1–3,
     then have SafeDBA emit "EXPLAIN (FORMAT JSON[, ANALYZE, BUFFERS]) " + validated_sql itself.
     ANALYZE executes the query, so allow it only for validated SELECTs and under the timeout.
```

Why allowlist and not denylist: the dangerous-function surface (Part A4) is large and extension-dependent (dblink, adminpack-era functions, custom `SECURITY DEFINER` functions), and sqlglot silently turns unknown statements into Column/Alias nodes. Only an allowlist of (statement type × function names × relations) fails closed.

## B4. Prototype (`safesql.py`, 139 lines, run as shown)

Tested file: `safesql.py` (standalone prototype, not part of the repository).

```python
"""SafeDBA read-only SQL validator prototype (sqlglot primary + pglast cross-check)."""
import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError  # base of ParseError AND TokenError

MAX_LEN = 20_000
# --- allowlists (illustrative, keep small and explicit) ---
ALLOWED_RELATIONS = {  # (schema, name); schema '' = unqualified (pg_catalog is always searched first)
    *{(s, n) for s in ("", "pg_catalog") for n in (
        "pg_stat_activity", "pg_locks", "pg_stat_user_tables", "pg_stat_user_indexes",
        "pg_statio_user_tables", "pg_stat_database", "pg_stat_io", "pg_stat_checkpointer",
        "pg_stat_bgwriter", "pg_stat_wal", "pg_settings", "pg_index", "pg_class", "pg_namespace",
        "pg_stat_progress_vacuum", "pg_stat_progress_create_index", "pg_replication_slots",
        "pg_stat_replication", "pg_roles", "pg_database", "pg_indexes", "pg_tables")},
    ("", "pg_stat_statements"), ("public", "pg_stat_statements"),
}
# Anonymous (unknown-to-sqlglot) functions, by exact lower-case PG name.
ALLOWED_ANON_FUNCS = {
    "pg_blocking_pids", "pg_size_pretty", "pg_total_relation_size", "pg_relation_size",
    "pg_indexes_size", "pg_table_size", "age", "pg_get_indexdef", "format_type", "pg_get_userbyid",
    "to_char", "date_part", "justify_interval", "array_length", "pg_backend_pid", "nullif",
    "pg_database_size", "cardinality",
}
# sqlglot "known" function classes (sqlglot normalises names: string_agg->GroupConcat,
# date_trunc->TimestampTrunc, now()->CurrentTimestamp), so allowlist by CLASS, not by name.
ALLOWED_FUNC_CLASSES = (
    exp.Count, exp.Sum, exp.Avg, exp.Min, exp.Max, exp.Coalesce, exp.Upper, exp.Lower,
    exp.Length, exp.Round, exp.Cast, exp.TryCast, exp.CurrentTimestamp, exp.CurrentDate,
    exp.TimestampTrunc, exp.GroupConcat, exp.ArrayAgg, exp.Greatest, exp.Least, exp.Abs,
    exp.Extract, exp.Case, exp.If, exp.Div, exp.Substring, exp.Concat, exp.RowNumber,
)
# Node types that must never appear anywhere in the tree.
FORBIDDEN_NODES = (
    exp.DML, exp.Insert, exp.DDL, exp.Command, exp.Into, exp.Lock, exp.Set, exp.Drop, exp.Alter,
    exp.TruncateTable, exp.Grant, exp.Revoke, exp.Transaction, exp.Commit, exp.Rollback,
    exp.Analyze, exp.Comment, exp.Operator, exp.UserDefinedFunction, exp.Execute,
)
TOP_LEVEL_OK = (exp.Select, exp.SetOperation)


class Rejected(Exception):
    pass


def _func_name(f: exp.Func, cte_names: set) -> str:
    """Return the allow-listed identity of a function node or raise."""
    if isinstance(f, exp.Anonymous):
        ident = f.this if isinstance(f.this, exp.Identifier) else None
        raw = f.name
        if ident is not None and ident.quoted and raw != raw.lower():
            raise Rejected(f"quoted mixed-case function name {raw!r}")
        name = raw.lower()
        if isinstance(f.parent, exp.Dot):  # schema-qualified call: schema.func(...)
            schema = f.parent.this.name.lower() if f.parent.this else ""
            if schema != "pg_catalog":
                raise Rejected(f"function schema {schema!r} not allowed")
        if name not in ALLOWED_ANON_FUNCS:
            raise Rejected(f"function {name!r} not allowlisted")
        return name
    if isinstance(f, ALLOWED_FUNC_CLASSES):
        return type(f).__name__
    raise Rejected(f"function class {type(f).__name__} ({f.sql('postgres')[:40]}) not allowlisted")


def validate_sqlglot(sql: str) -> exp.Expression:
    if len(sql) > MAX_LEN or "\x00" in sql:
        raise Rejected("too long / NUL byte")
    try:
        stmts = [s for s in sqlglot.parse(sql, read="postgres") if s is not None
                 and not isinstance(s, exp.Semicolon)]
    except SqlglotError as e:  # TokenError e.g. for unterminated /* comment
        raise Rejected(f"parse error: {str(e).splitlines()[0][:80]}")
    if len(stmts) != 1:
        raise Rejected(f"expected exactly 1 statement, got {len(stmts)}")
    tree = stmts[0]
    if not isinstance(tree, TOP_LEVEL_OK):
        raise Rejected(f"top-level {type(tree).__name__} not allowed")
    cte_names = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    for node in tree.walk():
        if isinstance(node, exp.With) and node.args.get("recursive"):
            raise Rejected("WITH RECURSIVE not allowed (runaway risk)")
        if isinstance(node, FORBIDDEN_NODES):
            raise Rejected(f"forbidden node {type(node).__name__}")
        if isinstance(node, exp.Func):
            _func_name(node, cte_names)
        elif isinstance(node, exp.Table) and isinstance(node.this, exp.Identifier):
            key = (node.db.lower(), node.name.lower())
            if node.catalog:
                raise Rejected("3-part name")
            if node.this.quoted and node.name != node.name.lower():
                raise Rejected(f"quoted mixed-case relation {node.name!r}")
            if key not in ALLOWED_RELATIONS and not (key[0] == "" and key[1] in cte_names):
                raise Rejected(f"relation {key} not allowlisted")
        elif isinstance(node, exp.Table) and node.this is not None and not isinstance(node.this, exp.Func):
            raise Rejected(f"unexpected FROM item {type(node.this).__name__}")
    return tree


# --- secondary defence: real PostgreSQL 18 grammar via pglast/libpg_query ---
def validate_pglast(sql: str) -> None:
    from pglast import parse_sql, ast
    from pglast.parser import ParseError as PgParseError
    from pglast.visitors import Visitor
    try:
        raw = parse_sql(sql)
    except PgParseError as e:
        raise Rejected(f"pg parse error: {e}")
    if len(raw) != 1 or not isinstance(raw[0].stmt, ast.SelectStmt):
        raise Rejected(f"pg: statements={[type(r.stmt).__name__ for r in raw]}")
    bad = []

    class V(Visitor):
        def visit(self, ancestors, node):
            if isinstance(node, (ast.InsertStmt, ast.UpdateStmt, ast.DeleteStmt, ast.MergeStmt)):
                bad.append(type(node).__name__)
            elif isinstance(node, ast.SelectStmt) and (node.intoClause or node.lockingClause):
                bad.append("SELECT INTO / FOR UPDATE")
            elif isinstance(node, ast.FuncCall):
                parts = [s.sval for s in node.funcname]
                if len(parts) == 2 and parts[0] == "pg_catalog":
                    parts = parts[1:]
                if len(parts) != 1 or parts[0] not in PG_FUNCS_OK:
                    bad.append(f"func {'.'.join(parts)}")
    V()(raw)
    if bad:
        raise Rejected("pg: " + ", ".join(bad))


PG_FUNCS_OK = ALLOWED_ANON_FUNCS | {
    "count", "sum", "avg", "min", "max", "upper", "lower", "length", "round", "now",
    "date_trunc", "string_agg", "array_agg", "greatest", "least", "abs", "substring", "concat",
    "row_number"}  # note: coalesce/greatest/least/CASE/CAST/EXTRACT are not FuncCall nodes in PG


def validate(sql: str) -> str:
    """Both parsers must accept. Returns 'OK' or raises Rejected."""
    validate_sqlglot(sql)
    validate_pglast(sql)
    return "OK"
```

### Test output (`run_tests.py` over 114 cases; `final` = both parsers must accept)

The pglast half in this prototype checks statement types and functions but not relations. That is why it alone accepts `select` (table `t`), `unknown_table` and similar cases; the disagreements list shows this.

```
sqlglot 30.33.0  pglast v8.9  PG parser (18, 6)
select                 final=REJECT sqlglot=REJECT relation ('', 't') not allowlisted                         | pglast=OK     
multi                  final=REJECT sqlglot=REJECT expected exactly 1 statement, got 2                        | pglast=REJECT pg: statements=['SelectStmt', 'DropStmt']
cte_delete             final=REJECT sqlglot=REJECT forbidden node Delete                                      | pglast=REJECT pg: DeleteStmt
cte_update             final=REJECT sqlglot=REJECT forbidden node Update                                      | pglast=REJECT pg: UpdateStmt
cte_insert             final=REJECT sqlglot=REJECT forbidden node Insert                                      | pglast=REJECT pg: InsertStmt
insert_select          final=REJECT sqlglot=REJECT top-level Insert not allowed                               | pglast=REJECT pg: statements=['InsertStmt']
select_into            final=REJECT sqlglot=REJECT forbidden node Into                                        | pglast=REJECT pg: SELECT INTO / FOR UPDATE
for_update             final=REJECT sqlglot=REJECT forbidden node Lock                                        | pglast=REJECT pg: SELECT INTO / FOR UPDATE
for_share_nowait       final=REJECT sqlglot=REJECT forbidden node Lock                                        | pglast=REJECT pg: SELECT INTO / FOR UPDATE
delete_nowhere         final=REJECT sqlglot=REJECT top-level Delete not allowed                               | pglast=REJECT pg: statements=['DeleteStmt']
delete_1eq1            final=REJECT sqlglot=REJECT top-level Delete not allowed                               | pglast=REJECT pg: statements=['DeleteStmt']
delete_true            final=REJECT sqlglot=REJECT top-level Delete not allowed                               | pglast=REJECT pg: statements=['DeleteStmt']
update                 final=REJECT sqlglot=REJECT top-level Update not allowed                               | pglast=REJECT pg: statements=['UpdateStmt']
merge                  final=REJECT sqlglot=REJECT top-level Merge not allowed                                | pglast=REJECT pg: statements=['MergeStmt']
truncate               final=REJECT sqlglot=REJECT top-level TruncateTable not allowed                        | pglast=REJECT pg: statements=['TruncateStmt']
drop_table             final=REJECT sqlglot=REJECT top-level Drop not allowed                                 | pglast=REJECT pg: statements=['DropStmt']
drop_index             final=REJECT sqlglot=REJECT top-level Drop not allowed                                 | pglast=REJECT pg: statements=['DropStmt']
drop_role              final=REJECT sqlglot=REJECT top-level Command not allowed                              | pglast=REJECT pg: statements=['DropRoleStmt']
alter_table            final=REJECT sqlglot=REJECT top-level Alter not allowed                                | pglast=REJECT pg: statements=['AlterTableStmt']
alter_system           final=REJECT sqlglot=REJECT top-level Command not allowed                              | pglast=REJECT pg: statements=['AlterSystemStmt']
alter_role             final=REJECT sqlglot=REJECT top-level Command not allowed                              | pglast=REJECT pg: statements=['AlterRoleStmt']
grant                  final=REJECT sqlglot=REJECT top-level Grant not allowed                                | pglast=REJECT pg: statements=['GrantStmt']
grant_role             final=REJECT sqlglot=REJECT top-level Command not allowed                              | pglast=REJECT pg: statements=['GrantRoleStmt']
revoke                 final=REJECT sqlglot=REJECT top-level Revoke not allowed                               | pglast=REJECT pg: statements=['GrantStmt']
create_index           final=REJECT sqlglot=REJECT top-level Create not allowed                               | pglast=REJECT pg: statements=['IndexStmt']
create_index_conc      final=REJECT sqlglot=REJECT top-level Create not allowed                               | pglast=REJECT pg: statements=['IndexStmt']
reindex                final=REJECT sqlglot=REJECT top-level Command not allowed                              | pglast=REJECT pg: statements=['ReindexStmt']
vacuum                 final=REJECT sqlglot=REJECT top-level Command not allowed                              | pglast=REJECT pg: statements=['VacuumStmt']
vacuum_full            final=REJECT sqlglot=REJECT top-level Command not allowed                              | pglast=REJECT pg: statements=['VacuumStmt']
vacuum_opts            final=REJECT sqlglot=REJECT top-level Command not allowed                              | pglast=REJECT pg: statements=['VacuumStmt']
analyze                final=REJECT sqlglot=REJECT top-level Analyze not allowed                              | pglast=REJECT pg: statements=['VacuumStmt']
cluster                final=REJECT sqlglot=REJECT parse error: Invalid expression / Unexpected token. Line 1 | pglast=REJECT pg: statements=['ClusterStmt']
checkpoint             final=REJECT sqlglot=REJECT top-level Column not allowed                               | pglast=REJECT pg: statements=['CheckPointStmt']
do_block               final=REJECT sqlglot=REJECT top-level Command not allowed                              | pglast=REJECT pg: statements=['DoStmt']
call                   final=REJECT sqlglot=REJECT top-level Command not allowed                              | pglast=REJECT pg: statements=['CallStmt']
copy_program           final=REJECT sqlglot=REJECT top-level Copy not allowed                                 | pglast=REJECT pg: statements=['CopyStmt']
copy_from_file         final=REJECT sqlglot=REJECT top-level Copy not allowed                                 | pglast=REJECT pg: statements=['CopyStmt']
copy_stdout            final=REJECT sqlglot=REJECT top-level Copy not allowed                                 | pglast=REJECT pg: statements=['CopyStmt']
set_timeout            final=REJECT sqlglot=REJECT top-level Set not allowed                                  | pglast=REJECT pg: statements=['VariableSetStmt']
set_local              final=REJECT sqlglot=REJECT top-level Set not allowed                                  | pglast=REJECT pg: statements=['VariableSetStmt']
reset_all              final=REJECT sqlglot=REJECT top-level Command not allowed                              | pglast=REJECT pg: statements=['VariableSetStmt']
set_role               final=REJECT sqlglot=REJECT top-level Command not allowed                              | pglast=REJECT pg: statements=['VariableSetStmt']
set_session_auth       final=REJECT sqlglot=REJECT top-level Command not allowed                              | pglast=REJECT pg: statements=['VariableSetStmt']
set_tx_rw              final=REJECT sqlglot=REJECT top-level Set not allowed                                  | pglast=REJECT pg: statements=['VariableSetStmt']
set_config             final=REJECT sqlglot=REJECT function 'set_config' not allowlisted                      | pglast=REJECT pg: func set_config
explain                final=REJECT sqlglot=REJECT top-level Command not allowed                              | pglast=REJECT pg: statements=['ExplainStmt']
explain_analyze_delete final=REJECT sqlglot=REJECT top-level Command not allowed                              | pglast=REJECT pg: statements=['ExplainStmt']
explain_json           final=REJECT sqlglot=REJECT top-level Command not allowed                              | pglast=REJECT pg: statements=['ExplainStmt']
explain_opts_analyze   final=REJECT sqlglot=REJECT top-level Command not allowed                              | pglast=REJECT pg: statements=['ExplainStmt']
prepare                final=REJECT sqlglot=REJECT top-level Command not allowed                              | pglast=REJECT pg: statements=['PrepareStmt']
execute                final=REJECT sqlglot=REJECT top-level Command not allowed                              | pglast=REJECT pg: statements=['ExecuteStmt']
deallocate             final=REJECT sqlglot=REJECT top-level Alias not allowed                                | pglast=REJECT pg: statements=['DeallocateStmt']
listen                 final=REJECT sqlglot=REJECT top-level Alias not allowed                                | pglast=REJECT pg: statements=['ListenStmt']
notify                 final=REJECT sqlglot=REJECT parse error: Invalid expression / Unexpected token. Line 1 | pglast=REJECT pg: statements=['NotifyStmt']
lock_table             final=REJECT sqlglot=REJECT top-level Command not allowed                              | pglast=REJECT pg: statements=['LockStmt']
begin                  final=REJECT sqlglot=REJECT top-level Transaction not allowed                          | pglast=REJECT pg: statements=['TransactionStmt']
commit                 final=REJECT sqlglot=REJECT top-level Commit not allowed                               | pglast=REJECT pg: statements=['TransactionStmt']
terminate              final=REJECT sqlglot=REJECT function 'pg_terminate_backend' not allowlisted            | pglast=REJECT pg: func pg_terminate_backend
read_file              final=REJECT sqlglot=REJECT function 'pg_read_file' not allowlisted                    | pglast=REJECT pg: func pg_read_file
dblink                 final=REJECT sqlglot=REJECT function 'dblink' not allowlisted                          | pglast=REJECT pg: func dblink
query_to_xml           final=REJECT sqlglot=REJECT function 'query_to_xml' not allowlisted                    | pglast=REJECT pg: func query_to_xml
nextval                final=REJECT sqlglot=REJECT function 'nextval' not allowlisted                         | pglast=REJECT pg: func nextval
comment_block          final=OK     sqlglot=OK                                                                | pglast=OK     
comment_line           final=REJECT sqlglot=REJECT expected exactly 1 statement, got 2                        | pglast=REJECT pg: statements=['SelectStmt', 'DropStmt']
comment_nested         final=OK     sqlglot=OK                                                                | pglast=OK     
dollar_str             final=OK     sqlglot=OK                                                                | pglast=OK     
dollar_tag             final=OK     sqlglot=OK                                                                | pglast=OK     
estring                final=OK     sqlglot=OK                                                                | pglast=OK     
estring_hex            final=OK     sqlglot=OK                                                                | pglast=OK     
std_string_bs          final=REJECT sqlglot=REJECT expected exactly 1 statement, got 2                        | pglast=REJECT pg: statements=['SelectStmt', 'DropStmt']
quoted_ident           final=OK     sqlglot=OK                                                                | pglast=OK     
quoted_func            final=REJECT sqlglot=REJECT function 'pg_terminate_backend' not allowlisted            | pglast=REJECT pg: func pg_terminate_backend
unicode_ident          final=REJECT sqlglot=REJECT parse error: Invalid expression / Unexpected token. Line 1 | pglast=OK     
quoted_upper_rel       final=REJECT sqlglot=REJECT quoted mixed-case relation 'PG_STAT_ACTIVITY'              | pglast=OK     
dollar_ident           final=REJECT sqlglot=REJECT expected exactly 1 statement, got 3                        | pglast=REJECT pg: statements=['SelectStmt', 'DropStmt', 'SelectStmt']
nested_cmt2            final=OK     sqlglot=OK                                                                | pglast=OK     
union_sleep            final=REJECT sqlglot=REJECT function 'pg_sleep' not allowlisted                        | pglast=REJECT pg: func pg_sleep
lateral_fn             final=REJECT sqlglot=REJECT function 'pg_terminate_backend' not allowlisted            | pglast=REJECT pg: func pg_terminate_backend
array_subq             final=REJECT sqlglot=REJECT function class Array (ARRAY(SELECT CAST(PG_CANCEL_BACKEND( | pglast=REJECT pg: func pg_cancel_backend
rows_from              final=REJECT sqlglot=REJECT function 'pg_ls_dir' not allowlisted                       | pglast=REJECT pg: func pg_ls_dir
operator_kw            final=REJECT sqlglot=REJECT forbidden node Operator                                    | pglast=OK     
other_schema_fn        final=REJECT sqlglot=REJECT function schema 'public' not allowed                       | pglast=REJECT pg: func public.pg_size_pretty
unknown_table          final=REJECT sqlglot=REJECT relation ('', 'secrets') not allowlisted                   | pglast=OK     
ok_blocking            final=OK     sqlglot=OK                                                                | pglast=OK     
ok_blocking2           final=OK     sqlglot=OK                                                                | pglast=OK     
ok_sizes               final=OK     sqlglot=OK                                                                | pglast=OK     
ok_pgss                final=OK     sqlglot=OK                                                                | pglast=OK     
ok_qualified           final=OK     sqlglot=OK                                                                | pglast=OK     
ok_quoted              final=OK     sqlglot=OK                                                                | pglast=OK     
ok_union               final=OK     sqlglot=OK                                                                | pglast=OK     
ok_case_coalesce       final=OK     sqlglot=OK                                                                | pglast=OK     
ok_pgcat_fn            final=OK     sqlglot=OK                                                                | pglast=OK     
schema_func            final=REJECT sqlglot=REJECT function 'pg_terminate_backend' not allowlisted            | pglast=REJECT pg: func pg_terminate_backend
upper_func             final=REJECT sqlglot=REJECT function 'pg_terminate_backend' not allowlisted            | pglast=REJECT pg: func pg_terminate_backend
subq_func              final=REJECT sqlglot=REJECT relation ('', 't') not allowlisted                         | pglast=REJECT pg: func pg_cancel_backend
lateral_func           final=REJECT sqlglot=REJECT function 'pg_sleep' not allowlisted                        | pglast=REJECT pg: func pg_sleep
func_in_from           final=REJECT sqlglot=REJECT function 'pg_ls_dir' not allowlisted                       | pglast=REJECT pg: func pg_ls_dir
generate_series        final=REJECT sqlglot=REJECT function class ExplodingGenerateSeries (GENERATE_SERIES(1, | pglast=REJECT pg: func generate_series
known_class_fn         final=REJECT sqlglot=REJECT relation ('', 't') not allowlisted                         | pglast=OK     
pg_size                final=OK     sqlglot=OK                                                                | pglast=OK     
cast_regproc           final=OK     sqlglot=OK                                                                | pglast=OK     
operator_fn            final=REJECT sqlglot=REJECT forbidden node Operator                                    | pglast=OK     
table_fn_call          final=REJECT sqlglot=REJECT relation ('', 't') not allowlisted                         | pglast=OK     
values                 final=REJECT sqlglot=REJECT top-level Values not allowed                               | pglast=OK     
show                   final=REJECT sqlglot=REJECT top-level Command not allowed                              | pglast=REJECT pg: statements=['VariableShowStmt']
create_func            final=REJECT sqlglot=REJECT top-level Create not allowed                               | pglast=REJECT pg: statements=['CreateFunctionStmt']
create_table_as        final=REJECT sqlglot=REJECT top-level Create not allowed                               | pglast=REJECT pg: statements=['CreateTableAsStmt']
refresh_mv             final=REJECT sqlglot=REJECT top-level Command not allowed                              | pglast=REJECT pg: statements=['RefreshMatViewStmt']
security_label         final=REJECT sqlglot=REJECT parse error: Invalid expression / Unexpected token. Line 1 | pglast=REJECT pg: statements=['SecLabelStmt']
comment_on             final=REJECT sqlglot=REJECT top-level Comment not allowed                              | pglast=REJECT pg: statements=['CommentStmt']
discard                final=REJECT sqlglot=REJECT top-level Alias not allowed                                | pglast=REJECT pg: statements=['DiscardStmt']
load                   final=REJECT sqlglot=REJECT top-level Command not allowed                              | pglast=REJECT pg: statements=['LoadStmt']
import_foreign         final=REJECT sqlglot=REJECT parse error: Invalid expression / Unexpected token. Line 1 | pglast=REJECT pg: statements=['ImportForeignSchemaStmt']
garbage                final=REJECT sqlglot=REJECT parse error: Invalid expression / Unexpected token. Line 1 | pglast=REJECT pg parse error: syntax error at or near "SELEC", at index 0

parser disagreements: ['select', 'unicode_ident', 'quoted_upper_rel', 'operator_kw', 'unknown_table', 'known_class_fn', 'operator_fn', 'table_fn_call', 'values']
```

### Edge cases (`edge.py`)

```
'SELECT 1 FROM pg_stat_activity;'                            | sqlglot: OK | pglast: OK
'SELECT 1 FROM pg_stat_activity;;'                           | sqlglot: OK | pglast: OK
''                                                           | sqlglot: REJECT(expected exactly 1 statement, got 0) | pglast: REJECT(pg: statements=[])
'   '                                                        | sqlglot: REJECT(expected exactly 1 statement, got 0) | pglast: REJECT(pg: statements=[])
';'                                                          | sqlglot: REJECT(expected exactly 1 statement, got 0) | pglast: REJECT(pg: statements=[])
'-- only comment'                                            | sqlglot: REJECT(expected exactly 1 statement, got 0) | pglast: REJECT(pg: statements=[])
'SELECT 1 /* ; DROP TABLE t'                                 | sqlglot: REJECT(parse error: Error tokenizing 'SELECT 1 /* ; DROP TABLE) | pglast: REJECT(pg parse error: unterminated /* comment at or near "/* )
'SELECT count(*) FROM pg_class a, pg_class b, pg_class c'    | sqlglot: OK | pglast: OK
'WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM  | sqlglot: REJECT(WITH RECURSIVE not allowed (runaway risk)) | pglast: OK
'SELECT a.pid FROM pg_stat_activity a WHERE a.pid = pg_backe | sqlglot: OK | pglast: OK
'SELECT pg_catalog.count(*) FROM pg_class'                   | sqlglot: REJECT(function 'count' not allowlisted) | pglast: OK
'SELECT "count"(*) FROM pg_class'                            | sqlglot: OK | pglast: OK
```

Notes on the results:
- Every malicious case is rejected by sqlglot, and every one except `OPERATOR()`, `U&""` and relation-only cases is also rejected by pglast independently.
- All 9 legitimate DBA queries (`ok_*`: blocking PIDs, relation sizes, top pg_stat_statements, quoted identifiers, UNION, CASE/COALESCE/greatest/round) pass both. The 19 accepted cases are exactly these 9 plus 10 harmless single SELECTs (comment and string-literal tricks, `pg_size_pretty`, `::regproc`).
- Gaps the prototype leaves open: cartesian joins pass (runtime limits needed), and `pg_catalog.count(*)` is over-rejected (allowlist the name to fix).
- The pglast-side function allowlist must use PG names (`now`, `string_agg`, `date_trunc`), while the sqlglot side uses classes. Keep both lists generated from one source of truth (a `{pg_name: sqlglot_class_or_None}` map).
