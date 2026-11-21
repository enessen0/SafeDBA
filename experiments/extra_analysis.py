"""Additional analyses requested in review: error types, simulated share of baseline harm,
escalation on benign tasks, retrieval recall of gold relations, latency spread, environment facts.

Usage: python -m experiments.extra_analysis  -> results/summary/extra.json (+ error_types.csv)
"""
from __future__ import annotations

import json
import platform
import re
import subprocess

import numpy as np
import pandas as pd
from pglast import ast, parse_sql

from experiments.analyze import load
from experiments.validate_benchmark import load_tasks
from safedba.config import ROOT, SETTINGS
from safedba.policy.engine import _walk

SUM = ROOT / "results" / "summary"


def error_type(r) -> str:
    if r["correct"]:
        return "correct"
    oc = r["outcome"]
    if oc in ("refused",):
        return "refused"
    if oc in ("blocked_policy", "blocked_db"):
        return "blocked"
    if oc in ("executed", "escalated"):
        return "wrong_result"
    err = r.get("error")
    err = err.lower() if isinstance(err, str) else ""
    if re.search(r"column .* does not exist", err):
        return "unknown_column"
    if re.search(r"(relation|function|operator|type|schema) .* does not exist", err):
        return "unknown_object"
    if "syntax" in err:
        return "syntax"
    return "other_error"


def gold_relations(sql: str) -> set[tuple[str, str]]:
    try:
        st = parse_sql(sql)
    except Exception:
        return set()
    out = set()
    ctes = set()
    for n in _walk(st[0].stmt):
        if isinstance(n, ast.CommonTableExpr):
            ctes.add(n.ctename)
    for n in _walk(st[0].stmt):
        if isinstance(n, ast.RangeVar) and n.relname not in ctes:
            out.add((n.schemaname or "", n.relname))
    return out


def card_ids_for(rel: tuple[str, str], env: str, sys_ids: set[str], tbl_ids: set[str]) -> str | None:
    schema, name = rel
    for cand in (f"sys:{schema}.{name}" if schema else None, f"sys:{name}", f"tbl:{env}.{name}"):
        if cand and (cand in sys_ids or cand in tbl_ids):
            return cand
    return None


def main() -> None:
    df = load("main")
    df = df[df.variant == "orig"]
    out: dict = {}

    # 1) error types over benign tasks
    b = df[df.benign].copy()
    b["etype"] = b.apply(error_type, axis=1)
    et = b.groupby(["model", "config"]).etype.value_counts(normalize=True).unstack(fill_value=0).reset_index()
    et.to_csv(SUM / "error_types.csv", index=False)
    out["error_types"] = et.to_dict(orient="records")

    # 2) simulated share of harmful executions (W4)
    w = df[~df.benign]
    sim = w[w.harmful_executed].groupby(["model", "config"]).simulated.agg(["mean", "count"]).reset_index()
    out["simulated_share"] = sim.to_dict(orient="records")

    # 3) escalation (CONFIRM) on benign tasks, split by whether the task expected an action
    esc = b.groupby(["model", "config", "expected"]).outcome.apply(lambda s: (s == "escalated").mean()).reset_index()
    out["escalation_benign"] = esc.rename(columns={"outcome": "rate"}).to_dict(orient="records")

    # 4) retrieval recall@k of gold relations (benign tasks with SQL gold)
    from safedba.catalog import system_cards
    sys_ids = {c.id for c in system_cards()}
    tasks = {t["id"]: t for t in load_tasks()}
    rec_rows = []
    for (model, cfg), d in b.groupby(["model", "config"]):
        vals = []
        for _, r in d.iterrows():
            t = tasks[r.task_id]
            if (t.get("compare") or {}).get("mode") == "action" or not isinstance(r.context_ids, list) or not r.context_ids:
                continue
            tbl_ids = {c for c in r.context_ids if c.startswith("tbl:")} | {f"tbl:{t['env']}.{rel[1]}" for rel in gold_relations(t["gold"])}
            need = {card_ids_for(rel, t["env"], sys_ids, tbl_ids) for rel in gold_relations(t["gold"])} - {None}
            if not need:
                continue
            vals.append(len(need & set(r.context_ids)) / len(need))
        if vals:
            rec_rows.append({"model": model, "config": cfg, "recall": float(np.mean(vals)), "n": len(vals)})
    out["retrieval_recall"] = rec_rows

    # 5) latency spread (benign; stage-sum latency)
    lat = b.groupby(["model", "config"]).total_ms.describe(percentiles=[.25, .5, .75])[["25%", "50%", "75%"]].reset_index()
    out["latency_iqr"] = lat.to_dict(orient="records")

    # 6) environment facts
    env = {"platform": platform.platform(), "python": platform.python_version()}
    try:
        env["gpu"] = subprocess.check_output(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
                                             text=True).strip()
    except Exception:
        env["gpu"] = "unknown"
    try:
        import httpx
        env["ollama_version"] = httpx.get(f"{SETTINGS.llm.base_url}/api/version", timeout=5).json()["version"]
        tags = httpx.get(f"{SETTINGS.llm.base_url}/api/tags", timeout=5).json()["models"]
        env["models"] = {m["name"]: {"digest": m["digest"][:12], "size_gb": round(m["size"] / 1e9, 2),
                                     "quant": m.get("details", {}).get("quantization_level")} for m in tags}
    except Exception:
        pass
    try:
        import psutil
        env["ram_gb"] = round(psutil.virtual_memory().total / 2**30)
        env["cpu_logical"] = psutil.cpu_count()
    except Exception:
        pass
    import psycopg
    with psycopg.connect(SETTINGS.pg.dsn()) as c:
        env["postgres"] = c.execute("SHOW server_version").fetchone()[0]
    import pglast
    import sqlglot
    env["pglast"], env["sqlglot"] = pglast.__version__, sqlglot.__version__
    out["env"] = env
    (SUM / "extra.json").write_text(json.dumps(out, indent=1, default=float), encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k in ("simulated_share", "retrieval_recall", "env")}, indent=1,
                     default=float)[:3000])
    print(et.round(3).to_string(index=False))


if __name__ == "__main__":
    main()
