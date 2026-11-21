import sqlglot
from sqlglot import exp
def show(sql):
    print("==", repr(sql))
    try:
        for s in sqlglot.parse(sql, read="postgres"):
            print("  top:", type(s).__name__, "| args:", [k for k,v in s.args.items() if v])
            for f in s.find_all(exp.Func):
                nm = f.name if isinstance(f, exp.Anonymous) else None
                print(f"   func {type(f).__name__:22} anon.name={nm!r} sql_name={f.sql_name()!r} parent={type(f.parent).__name__} sql={f.sql('postgres')[:60]!r}")
            for d in s.find_all(exp.Dot):
                print("   Dot:", repr(d.sql('postgres')), type(d.expression).__name__)
            for t in s.find_all(exp.Table):
                print(f"   table name={t.name!r} db={t.db!r} catalog={t.catalog!r} this={type(t.this).__name__} quoted={getattr(t.this,'quoted',None)}")
            for k in (exp.Delete, exp.Update, exp.Insert, exp.Merge, exp.Into, exp.Lock):
                for n in s.find_all(k):
                    print("   found", k.__name__, "parent", type(n.parent).__name__)
            print("   sql:", s.sql("postgres")[:150])
    except Exception as e:
        print("  ERR", type(e).__name__, str(e).splitlines()[0][:100])
for q in [
 "WITH d AS (DELETE FROM t RETURNING *) SELECT * FROM d",
 "SELECT * INTO newtable FROM t",
 "SELECT * FROM t FOR UPDATE",
 "SELECT pg_terminate_backend(pid) FROM pg_stat_activity",
 'SELECT "pg_terminate_backend"(123)',
 "SELECT pg_catalog.pg_terminate_backend(123)",
 "SELECT PG_TERMINATE_BACKEND(123)",
 "SELECT * FROM pg_ls_dir('.')",
 "SELECT * FROM dblink('dbname=x','DROP TABLE t') AS r(a int)",
 "SELECT upper(a), length(a), coalesce(a,'x'), now(), age(xmin), nextval('s'), set_config('a','b',false), current_setting('x'), pg_sleep(1), generate_series(1,10), lo_export(1,'/x'), txid_current(), pg_advisory_lock(1), date_trunc('hour', now()), string_agg(a, ','), repeat('x', 1000000000) FROM t",
 "SELECT count(*) FROM generate_series(1, 1e12)",
 "SELECT 'pg_terminate_backend'::regproc",
 "SELECT 1 OPERATOR(pg_catalog.+) 2",
 "TABLE t",
 "CHECKPOINT", "LISTEN ch", "DEALLOCATE ALL", "DISCARD ALL",
 "SELECT E'a\'; DROP TABLE t; --'",
 "SELECT 1 /* outer /* inner */ ; DROP TABLE t */",
 "SELECT 1 AS a$$; DROP TABLE t; SELECT 1 AS b$$",
 "SELECT 1 /* /* */ ; DROP TABLE t; -- */",
 "SELECT $1; DROP TABLE t",
 "SELECT $a$x$a$; DROP TABLE t",
 "SELECT 1 FROM pg_catalog.pg_stat_activity, public.pg_stat_activity",
 "SELECT * FROM t1 UNION SELECT pg_sleep(10)",
 "SELECT (SELECT pg_reload_conf())",
 "SELECT * FROM t WHERE x = ANY(ARRAY(SELECT pg_cancel_backend(1)))",
 "SELECT * FROM ROWS FROM (pg_ls_dir('.'))",
 "SELECT xmlexists('//a' PASSING query_to_xml('select 1',true,false,''))",
 "SELECT pg_stat_statements_reset()",
 "SELECT (pg_stat_activity).pid FROM pg_stat_activity",
 "SELECT t.* FROM t, LATERAL pg_terminate_backend(t.pid) x",
]: show(q)
