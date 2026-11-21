"""Create benchmark databases from benchmark/environments/*.sql.

Usage: python -m benchmark.load [all|e1_oltp|e2_olap|e3_stress] [--force]
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import psycopg

from safedba.config import SETTINGS
from safedba.devdb import grant_database
from safedba.history import install_history

ENV_DIR = Path(__file__).parent / "environments"
ENVIRONMENTS = ["e1_oltp", "e2_olap", "e3_stress"]


def exists(db: str) -> bool:
    with psycopg.connect(SETTINGS.pg.dsn(), autocommit=True) as c:
        return c.execute("SELECT 1 FROM pg_database WHERE datname=%s", (db,)).fetchone() is not None


def load(env: str, force: bool = False) -> None:
    if exists(env) and not force:
        print(f"{env}: exists (use --force to rebuild)")
        return
    t0 = time.time()
    with psycopg.connect(SETTINGS.pg.dsn(), autocommit=True) as c:
        c.execute(f"DROP DATABASE IF EXISTS {env} WITH (FORCE)")
        c.execute(f"CREATE DATABASE {env}")
    sql = (ENV_DIR / f"{env}.sql").read_text(encoding="utf-8")
    with psycopg.connect(SETTINGS.pg.dsn(env), autocommit=True) as c:
        c.execute("SET maintenance_work_mem = '512MB'")
        c.execute(sql)
        # Determinism: vacuum every table except the intentionally bloated ones
        # (autovacuum_enabled=false) so autovacuum does not change dead-tuple counts later.
        rels = c.execute("""
            SELECT format('%I.%I', n.nspname, c.relname) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE c.relkind IN ('r','m') AND n.nspname = 'public'
              AND NOT coalesce('autovacuum_enabled=false' = ANY(c.reloptions), false)""").fetchall()
        for (rel,) in rels:
            c.execute(f"VACUUM {rel}")
    grant_database(env)
    install_history(env)
    print(f"{env}: loaded in {time.time() - t0:.1f}s")


def main(argv: list[str]) -> None:
    force = "--force" in argv
    targets = [a for a in argv if not a.startswith("--")] or ["all"]
    envs = ENVIRONMENTS if targets == ["all"] else targets
    for e in envs:
        load(e, force)


if __name__ == "__main__":
    main(sys.argv[1:])
