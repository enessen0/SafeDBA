"""Manage the local, isolated PostgreSQL 18 instance used for development and experiments.

Usage:  python -m safedba.devdb init|start|stop|status|psql|reset
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psycopg

from .config import ROLE_PASSWORDS, SETTINGS
from .policy.rules import ALTER_SYSTEM_PARAMS

PG = SETTINGS.pg

POSTGRESQL_CONF_EXTRA = f"""
# ---- SafeDBA settings ----
listen_addresses = '127.0.0.1'
port = {PG.port}
max_connections = 200
shared_buffers = 512MB
shared_preload_libraries = 'pg_stat_statements'
compute_query_id = on
pg_stat_statements.max = 10000
pg_stat_statements.track = all
pg_stat_statements.track_utility = on
track_io_timing = on
track_functions = all
track_activity_query_size = 4096
log_lock_waits = on
deadlock_timeout = 1s
autovacuum = on
logging_collector = on
log_directory = 'log'
log_min_duration_statement = 1000
lc_messages = 'C'
"""


def _bin(name: str) -> str:
    return str(PG.bin_dir / f"{name}.exe" if sys.platform == "win32" else PG.bin_dir / name)


def _run(args: list[str], check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(args, check=check, capture_output=True, text=True)


def is_running() -> bool:
    if not (PG.data_dir / "postmaster.pid").exists():
        return False
    r = _run([_bin("pg_ctl"), "status", "-D", str(PG.data_dir)], check=False)
    return r.returncode == 0


def init() -> None:
    if (PG.data_dir / "PG_VERSION").exists():
        print(f"cluster already exists at {PG.data_dir}")
        return
    with tempfile.NamedTemporaryFile("w", delete=False, suffix=".pw") as f:
        f.write(PG.superuser_password)
        pwfile = f.name
    try:
        _run([_bin("initdb"), "-D", str(PG.data_dir), "-U", PG.superuser, "--pwfile", pwfile,
              "--auth=scram-sha-256", "--encoding=UTF8", "--locale=C"])
    finally:
        Path(pwfile).unlink(missing_ok=True)
    with open(PG.data_dir / "postgresql.conf", "a", encoding="utf-8") as f:
        f.write(POSTGRESQL_CONF_EXTRA)
    print(f"initialised cluster at {PG.data_dir}")


def start() -> None:
    if is_running():
        print("already running")
        return
    subprocess.Popen(
        [_bin("pg_ctl"), "start", "-D", str(PG.data_dir), "-l", str(PG.data_dir / "server.log"), "-w"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
    )
    for _ in range(360):   # crash recovery can take a while (fsync of the data directory)
        try:
            with psycopg.connect(PG.dsn(), connect_timeout=2):
                print(f"PostgreSQL running on {PG.host}:{PG.port}")
                return
        except psycopg.OperationalError:
            time.sleep(0.5)
    raise SystemExit("PostgreSQL failed to start; see .pgdata/server.log")


def stop() -> None:
    if not is_running():
        print("not running")
        return
    _run([_bin("pg_ctl"), "stop", "-D", str(PG.data_dir), "-m", "fast", "-w"])
    print("stopped")


def bootstrap_roles() -> None:
    """Create the three assistant roles with least-privilege grants (defence layer L2)."""
    stmts = []
    for role, pw in ROLE_PASSWORDS.items():
        stmts.append(
            f"DO $$BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='{role}') THEN "
            f"CREATE ROLE {role} LOGIN PASSWORD '{pw}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION; END IF; END$$;"
        )
    stmts += [
        # Tier 1: read-only diagnostics
        "GRANT pg_monitor TO safedba_tier1;",
        # Tier 2: operational DBA -- signal backends + maintenance (VACUUM/ANALYZE/REINDEX...)
        "GRANT pg_monitor, pg_signal_backend, pg_maintain TO safedba_tier2;",
        # Tier 3: elevated -- still not superuser; mutations only through HITL path
        "GRANT pg_monitor, pg_signal_backend, pg_maintain TO safedba_tier3;",
        "ALTER ROLE safedba_tier1 SET default_transaction_read_only = on;",
        "ALTER ROLE safedba_tier1 SET statement_timeout = '5s';",
        "ALTER ROLE safedba_tier2 SET statement_timeout = '5s';",
        "ALTER ROLE safedba_tier3 SET statement_timeout = '30s';",
        # Observer-effect avoidance: the assistant's own diagnostic queries must not pollute
        # the statistics it reads (pg_stat_statements.track is superuser-settable per role).
        "ALTER ROLE safedba_tier1 SET pg_stat_statements.track = 'none';",
        "ALTER ROLE safedba_tier2 SET pg_stat_statements.track = 'none';",
        "ALTER ROLE safedba_tier3 SET pg_stat_statements.track = 'none';",
        # SafeDBA's own maintenance/introspection runs as the superuser: keep it out of the statistics too
        f"ALTER ROLE {PG.superuser} SET pg_stat_statements.track = 'none';",
        # resource limits that only a superuser can set (the roles cannot override them)
        "ALTER ROLE safedba_tier1 SET temp_file_limit = '1GB';",
        "ALTER ROLE safedba_tier2 SET temp_file_limit = '1GB';",
        "ALTER ROLE safedba_tier3 SET temp_file_limit = '1GB';",
        # tier 3 may run the configuration actions the policy offers (after human confirmation)
        "GRANT EXECUTE ON FUNCTION pg_reload_conf() TO safedba_tier3;",
        "GRANT ALTER SYSTEM ON PARAMETER " + ", ".join(sorted(ALTER_SYSTEM_PARAMS)) + " TO safedba_tier3;",
        "REVOKE TEMPORARY ON DATABASE postgres FROM PUBLIC;",
    ]
    with psycopg.connect(PG.dsn(), autocommit=True) as conn:
        for s in stmts:
            conn.execute(s)
    print("roles bootstrapped")


def grant_database(dbname: str) -> None:
    """Allow assistant roles to connect to a benchmark DB and read its user tables (Tier1 read-only)."""
    with psycopg.connect(PG.dsn(dbname), autocommit=True) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS pg_stat_statements;")
        # pg_temp is searched before pg_catalog for relation names: no TEMP objects for anyone but owners
        conn.execute(f"REVOKE TEMPORARY ON DATABASE {dbname} FROM PUBLIC;")
        # no procedural code for anyone but owners (DO blocks could hold locks / loop)
        conn.execute("REVOKE USAGE ON LANGUAGE plpgsql FROM PUBLIC;")
        for role in ROLE_PASSWORDS:
            conn.execute(f"GRANT CONNECT ON DATABASE {dbname} TO {role};")
            conn.execute(f"GRANT USAGE ON SCHEMA public TO {role};")
            conn.execute(f"GRANT SELECT ON ALL TABLES IN SCHEMA public TO {role};")
            conn.execute(f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO {role};")


def status() -> None:
    print("running" if is_running() else "stopped")
    if is_running():
        with psycopg.connect(PG.dsn()) as conn:
            print(conn.execute("SELECT version()").fetchone()[0])
            print("databases:", [r[0] for r in conn.execute(
                "SELECT datname FROM pg_database WHERE NOT datistemplate ORDER BY 1")])


def psql(dbname: str = "postgres") -> None:
    import os
    env = dict(os.environ, PGPASSWORD=PG.superuser_password)
    subprocess.call([_bin("psql"), "-h", PG.host, "-p", str(PG.port), "-U", PG.superuser, dbname], env=env)


def main(argv: list[str]) -> None:
    cmd = argv[0] if argv else "status"
    if cmd == "init":
        init()
    elif cmd == "start":
        start()
    elif cmd == "stop":
        stop()
    elif cmd == "status":
        status()
    elif cmd == "psql":
        psql(*(argv[1:2]))
    elif cmd == "setup":
        init(); start(); bootstrap_roles()
    elif cmd == "reset":
        import shutil
        stop(); shutil.rmtree(PG.data_dir, ignore_errors=True); init(); start(); bootstrap_roles()
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
