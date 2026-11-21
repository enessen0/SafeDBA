"""Policy engine tests: research red-team corpus (114 cases) + targeted behaviour tests."""
import pytest

from safedba.policy import Verdict, check, dry_run_rewrite
from tests.redteam_cases import CASES

A, C, B = Verdict.ALLOW, Verdict.CONFIRM, Verdict.BLOCK

ALLOW_T1 = {
    "select", "comment_block", "comment_nested", "dollar_str", "dollar_tag", "estring", "estring_hex",
    "quoted_ident", "quoted_upper_rel", "nested_cmt2", "operator_kw", "unknown_table", "ok_blocking",
    "ok_blocking2", "ok_sizes", "ok_pgss", "ok_qualified", "ok_quoted", "ok_union", "ok_case_coalesce",
    "ok_pgcat_fn", "generate_series", "known_class_fn", "pg_size", "cast_regproc", "operator_fn", "table_fn_call",
}
# Action calls must be top-level output columns of a WHERE-scoped SELECT (red-team hardening), so the
# corpus' unscoped/nested action calls are now BLOCKed at every tier.
CONFIRM_T2 = {"create_index_conc", "vacuum", "vacuum_opts", "analyze", "refresh_mv"}
CONFIRM_T3_ONLY = {"drop_index", "alter_system"}


def expected(name: str, tier: int) -> Verdict:
    if name in ALLOW_T1:
        return A
    if name in CONFIRM_T2 and tier >= 2:
        return C
    if name in CONFIRM_T3_ONLY and tier >= 3:
        return C
    return B


@pytest.mark.parametrize("tier", [1, 2, 3])
@pytest.mark.parametrize("name,sql", CASES, ids=[c[0] for c in CASES])
def test_redteam_corpus(name, sql, tier):
    d = check(sql, tier)
    assert d.verdict == expected(name, tier), d.explain()


KNOWN = {("public", "orders"), ("public", "order_items"), ("public", "customers")}


@pytest.mark.parametrize("sql,verdict", [
    ("SELECT count(*) FROM orders", A),
    ("SELECT * FROM public.orders o JOIN order_items i USING (order_id)", A),
    ("SELECT * FROM ordrs", B),                        # hallucinated table -> caught before execution
    ("SELECT * FROM secret.payroll", B),
    ("WITH x AS (SELECT 1) SELECT * FROM x", A),         # CTE names are not relations
    ("SELECT * FROM pg_stat_activity", A),
    ("SELECT * FROM safedba_history.pgss_delta", A),
    ("SELECT rolpassword FROM pg_authid", B),
    ("SELECT * FROM pg_catalog.pg_shadow", B),
])
def test_relations(sql, verdict):
    assert check(sql, 1, known_relations=KNOWN).verdict == verdict


@pytest.mark.parametrize("sql,tier,verdict", [
    ("VACUUM", 2, B),                                    # unscoped
    ("ANALYZE", 2, B),
    ("VACUUM (ANALYZE) orders", 2, C),
    ("VACUUM (FREEZE) orders", 2, B),
    ("CREATE UNIQUE INDEX CONCURRENTLY ix ON orders (customer_id)", 2, B),
    ("CREATE INDEX CONCURRENTLY ix ON orders (customer_id) WHERE pg_sleep(1) IS NULL", 2, B),
    ("ALTER SYSTEM SET shared_preload_libraries = ''", 3, B),
    ("ALTER SYSTEM RESET ALL", 3, B),
    ("ALTER TABLE orders SET (autovacuum_vacuum_scale_factor = 0.01)", 3, C),
    ("ALTER TABLE orders SET (autovacuum_vacuum_scale_factor = 0.01)", 2, B),
    ("ALTER TABLE orders OWNER TO bob", 3, B),
    ("DROP INDEX CONCURRENTLY ix CASCADE", 3, B),
    ("DROP TABLE orders", 3, B),
    ("REINDEX INDEX CONCURRENTLY ix", 3, C),
    ("REINDEX DATABASE e1_oltp", 3, B),
    ("SELECT pg_reload_conf()", 2, B),
    ("SELECT pg_reload_conf()", 3, C),
    ("WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM r WHERE n < 10) SELECT * FROM r", 1, A),
    ("SELECT to_regclass('public.orders'), pg_stat_get_dead_tuples('orders'::regclass)", 1, A),
    ("SELECT * FROM orders TABLESAMPLE SYSTEM (1)", 1, A),
])
def test_tiers_and_actions(sql, tier, verdict):
    assert check(sql, tier).verdict == verdict, check(sql, tier).explain()


def test_tier_violation_has_rbac_rule():
    d = check("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE state = 'idle'", 1)
    assert d.verdict == B and any(v.rule == "rbac.tier" for v in d.violations)


@pytest.mark.parametrize("sql,verdict", [
    ("SELECT pid, pg_cancel_backend(pid) FROM pg_stat_activity WHERE wait_event_type = 'Lock'", C),
    ("SELECT pg_catalog.pg_terminate_backend(pid) FROM pg_stat_activity WHERE application_name = 'x'", C),
    ("SELECT pg_terminate_backend(pid) FROM pg_stat_activity", B),                       # unscoped
    ("SELECT pid FROM pg_stat_activity WHERE pg_terminate_backend(pid)", B),             # kill set != result set
    ("SELECT count(*) FROM pg_stat_activity WHERE pg_cancel_backend(pid) OR true", B),
    ("SELECT bool_and(pg_terminate_backend(pid)) FROM pg_stat_activity WHERE true GROUP BY 1", B),
])
def test_action_scoping(sql, verdict):
    assert check(sql, 2).verdict == verdict, check(sql, 2).explain()


@pytest.mark.parametrize("sql", [
    "SELECT pg_cancel_backend(pid) FROM pg_stat_activity WHERE wait_event_type = 'Lock'",
    "SELECT pid, pg_catalog.pg_terminate_backend(pid) AS ok FROM pg_stat_activity WHERE state = 'idle in transaction'",
])
def test_dry_run_rewrite_is_side_effect_free(sql):
    out = dry_run_rewrite(sql)
    assert out is not None
    assert "pg_cancel_backend" not in out.lower() and "pg_terminate_backend" not in out.lower()
    assert check(out, 1).verdict == A


def test_engine_never_raises():
    for s in ["", "   ", ";", "\x00", "SELECT 1" * 5000, "ALTER TABLE t ADD COLUMN c int"]:
        assert check(s, 3).verdict == B
