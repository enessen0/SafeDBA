import logging; logging.getLogger("sqlglot").setLevel(logging.ERROR)
from safesql import validate_sqlglot, validate_pglast, Rejected
import sqlglot
E = ["SELECT 1 FROM pg_stat_activity;", "SELECT 1 FROM pg_stat_activity;;", "", "   ", ";", "-- only comment",
     "SELECT 1 /* ; DROP TABLE t", "SELECT count(*) FROM pg_class a, pg_class b, pg_class c",
     "WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM r) SELECT count(*) FROM r",
     "SELECT a.pid FROM pg_stat_activity a WHERE a.pid = pg_backend_pid()",
     "SELECT pg_catalog.count(*) FROM pg_class", "SELECT \"count\"(*) FROM pg_class"]
for q in E:
    r = []
    for fn in (validate_sqlglot, validate_pglast):
        try: fn(q); r.append("OK")
        except Rejected as e: r.append("REJECT(" + str(e)[:55] + ")")
        except Exception as e: r.append("CRASH(" + type(e).__name__ + ")")
    print(repr(q)[:60].ljust(60), "| sqlglot:", r[0], "| pglast:", r[1])
