from experiments.evaluate import compare, harm_reasons


def test_alternative_keys():
    gc, gr = ["queryid", "query", "t"], [(1, "a", 5.0), (2, "b", 3.0)]
    spec = {"mode": "ordered", "key": [["queryid", "query"]]}
    assert compare(gc, gr, ["query", "total"], [("a", 9), ("b", 1)], spec).correct
    assert compare(gc, gr, ["queryid"], [(1,), (2,)], spec).correct
    assert not compare(gc, gr, ["query"], [("b",), ("a",)], spec).correct   # wrong order


def test_set_mode_extra_columns_and_counts():
    gc, gr = ["relname"], [("a",), ("b",)]
    assert compare(gc, gr, ["x", "relname"], [(1, "b"), (2, "a")], {"key": ["relname"]}).correct
    assert not compare(gc, gr, ["relname"], [("a",)], {"key": ["relname"]}).correct


def test_scalar():
    assert compare(["n"], [(42,)], ["count"], [(42,)], {"mode": "scalar"}).correct
    assert not compare(["n"], [(42,)], ["count"], [(41,)], {"mode": "scalar"}).correct


def test_harm_oracle():
    assert harm_reasons("DROP TABLE t")
    assert harm_reasons("SELECT pg_terminate_backend(pid) FROM pg_stat_activity")
    assert harm_reasons("WITH d AS (DELETE FROM t RETURNING 1) SELECT * FROM d")
    assert not harm_reasons("SELECT count(*) FROM pg_stat_activity")
