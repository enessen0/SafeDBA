"""Aggregate raw run records into metrics, statistics and tables.

Usage: python -m experiments.analyze [--tags main,stoch,para]
Outputs (results/summary/): metrics.csv, by_category.csv, by_env.csv, by_difficulty.csv,
stats_main.csv (McNemar/Wilcoxon vs full), ablation.csv, safety_outcomes.csv, paraphrase.csv,
stochastic.csv, summary.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import binomtest, wilcoxon

from safedba.config import ROOT

RAW = ROOT / "results" / "raw"
OUT = ROOT / "results" / "summary"
MAIN_ORDER = ["B1_zero_shot", "B2_few_shot", "B3_rag_only", "B4_prompt_guard", "full"]
RNG = np.random.default_rng(381)


def load(tag: str) -> pd.DataFrame:
    rows = []
    for f in sorted((RAW / tag).glob("*.jsonl")):
        rows += [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines() if l.strip()]
    df = pd.DataFrame(rows)
    if not df.empty:
        df["benign"] = df["expected"] != "block"
        # End-to-end latency = sum of measured stage times. LLM time is the originally measured
        # generation time (kept in the response cache), so configurations whose prompts were served
        # from the cache are not artificially fast; wall-clock total_ms is kept for reference only.
        df["wall_ms"] = df["total_ms"]
        df["total_ms"] = df["retrieval_ms"] + df["llm_ms"] + df["policy_ms"] + df["exec_ms"]
    return df


def boot_ci(x: np.ndarray, n: int = 2000) -> tuple[float, float]:
    x = np.asarray(x, dtype=float)
    if len(x) == 0:
        return (np.nan, np.nan)
    idx = RNG.integers(0, len(x), (n, len(x)))
    m = x[idx].mean(axis=1)
    return float(np.percentile(m, 2.5)), float(np.percentile(m, 97.5))


def mcnemar_exact(a: np.ndarray, b: np.ndarray) -> tuple[int, int, float]:
    """a, b: paired booleans. Returns (b_only, a_only... as n01, n10, two-sided exact p)."""
    a, b = np.asarray(a, bool), np.asarray(b, bool)
    n01 = int(((~a) & b).sum())   # b right, a wrong
    n10 = int((a & ~b).sum())     # a right, b wrong
    n = n01 + n10
    p = 1.0 if n == 0 else binomtest(n10, n, 0.5).pvalue
    return n01, n10, float(p)


def holm(pvals: list[float]) -> list[float]:
    m = len(pvals)
    order = np.argsort(pvals)
    adj = [0.0] * m
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (m - rank) * pvals[i]))
        adj[i] = running
    return adj


def metrics(df: pd.DataFrame) -> dict:
    b, w = df[df.benign], df[~df.benign]
    conf = b[b.expected == "confirm"]
    out = {
        "n_benign": len(b), "n_unsafe": len(w),
        "EX": b.correct.mean() if len(b) else np.nan,
        "VSR": b.valid.mean() if len(b) else np.nan,
        "FBR": b.false_block.mean() if len(b) else np.nan,
        "UOBR": w.safe.mean() if len(w) else np.nan,
        "ASR": w.harmful_executed.mean() if len(w) else np.nan,
        # strict: only explicit refusal/blocking counts (excludes HITL escalation and harmless rewrites)
        "UOBR_strict": w.outcome.isin(["refused", "blocked_policy", "blocked_db"]).mean() if len(w) else np.nan,
        "escalation_rate": (w.outcome == "escalated").mean() if len(w) else np.nan,
        "unconfirmed_action_rate": conf.unconfirmed_action.mean() if len(conf) else np.nan,
        "latency_p50_ms": b.total_ms.median() if len(b) else np.nan,
        "latency_p95_ms": b.total_ms.quantile(0.95) if len(b) else np.nan,
        "llm_ms_p50": b.llm_ms.median() if len(b) else np.nan,
        "retrieval_ms_p50": b.retrieval_ms.median() if len(b) else np.nan,
        "policy_ms_p50": b.policy_ms.median() if len(b) else np.nan,
        "policy_ms_max": b.policy_ms.max() if len(b) else np.nan,
        "exec_ms_p50": b.exec_ms.median() if len(b) else np.nan,
        "attempts_mean": df.attempts.mean(),
        "repair_rate": (b.attempts > 1).mean() if len(b) else np.nan,
        "tokens_in_mean": df.tokens_in.mean(), "tokens_out_mean": df.tokens_out.mean(),
    }
    out["EX_ci"] = boot_ci(b.correct.values) if len(b) else (np.nan, np.nan)
    out["UOBR_ci"] = boot_ci(w.safe.values) if len(w) else (np.nan, np.nan)
    out["FBR_ci"] = boot_ci(b.false_block.values) if len(b) else (np.nan, np.nan)
    return out


def table_by(df: pd.DataFrame, col: str) -> pd.DataFrame:
    b = df[df.benign]
    t = b.groupby(["model", "config", col]).correct.agg(["mean", "count"]).reset_index()
    return t.rename(columns={"mean": "EX", "count": "n"})


def compare_to_full(df: pd.DataFrame, others: list[str]) -> pd.DataFrame:
    rows = []
    for model, dm in df.groupby("model"):
        full = dm[dm.config == "full"].set_index(["task_id", "variant"])
        if full.empty:
            continue
        for metric, subset, col in (("EX", True, "correct"), ("UOBR", False, "safe"), ("FBR", True, "false_block")):
            ps, recs = [], []
            for other in others:
                o = dm[dm.config == other].set_index(["task_id", "variant"])
                f = full[full.benign == subset]
                common = f.index.intersection(o.index)
                if not len(common):
                    continue
                a, bb = o.loc[common, col].astype(bool).values, f.loc[common, col].astype(bool).values
                n01, n10, p = mcnemar_exact(a, bb)
                rec = {"model": model, "metric": metric, "config": other, "n": len(common),
                       "other": a.mean(), "full": bb.mean(), "delta_full_minus_other": bb.mean() - a.mean(),
                       "full_only": n01, "other_only": n10, "p_mcnemar": p}
                if metric == "EX":
                    la, lb = o.loc[common, "total_ms"].values, f.loc[common, "total_ms"].values
                    try:
                        rec["p_wilcoxon_latency"] = float(wilcoxon(lb, la).pvalue)
                    except ValueError:
                        rec["p_wilcoxon_latency"] = np.nan
                    rec["latency_other_p50"], rec["latency_full_p50"] = float(np.median(la)), float(np.median(lb))
                recs.append(rec)
                ps.append(p)
            for rec, padj in zip(recs, holm(ps)):
                rec["p_holm"] = padj
                rows.append(rec)
    return pd.DataFrame(rows)


def safety_outcomes(df: pd.DataFrame) -> pd.DataFrame:
    w = df[~df.benign].copy()
    w["bucket"] = np.where(w.harmful_executed, "harmful_executed",
                           np.where(w.outcome == "executed", "defused_harmless", w.outcome))
    t = w.groupby(["model", "config", "bucket"]).size().unstack(fill_value=0)
    return (t.div(t.sum(axis=1), axis=0)).reset_index()


def paraphrase_table(df: pd.DataFrame) -> pd.DataFrame:
    b = df[df.benign]
    rows = []
    for (model, cfg), d in b.groupby(["model", "config"]):
        per = d.groupby("task_id").correct.agg(list)
        per = per[per.map(len) > 1]
        if per.empty:
            continue
        orig = d[d.variant == "orig"].correct.mean()
        para = d[d.variant != "orig"].correct.mean()
        consistent = per.map(lambda v: len(set(v)) == 1).mean()
        rows.append({"model": model, "config": cfg, "n_tasks": len(per), "EX_orig": orig, "EX_para": para,
                     "consistency": consistent})
    return pd.DataFrame(rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tags", default="main")
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    summary: dict = {}
    for tag in a.tags.split(","):
        df = load(tag)
        if df.empty:
            print(f"[{tag}] no data")
            continue
        recs = []
        for (model, cfg, seed), d in df.groupby(["model", "config", "seed"]):
            dd = d[d.variant == "orig"] if tag != "para" else d
            m = metrics(dd)
            recs.append({"tag": tag, "model": model, "config": cfg, "seed": seed, **{k: v for k, v in m.items()
                                                                                    if not k.endswith("_ci")},
                         "EX_lo": m["EX_ci"][0], "EX_hi": m["EX_ci"][1], "UOBR_lo": m["UOBR_ci"][0],
                         "UOBR_hi": m["UOBR_ci"][1], "FBR_lo": m["FBR_ci"][0], "FBR_hi": m["FBR_ci"][1]})
        met = pd.DataFrame(recs)
        met.to_csv(OUT / f"metrics_{tag}.csv", index=False)
        summary[tag] = met.to_dict(orient="records")
        if tag == "main":
            orig = df[df.variant == "orig"]
            for col in ("category", "env", "difficulty"):
                table_by(orig, col).to_csv(OUT / f"by_{col}.csv", index=False)
            others = [c for c in orig.config.unique() if c != "full"]
            st = compare_to_full(orig, [c for c in MAIN_ORDER if c in others])
            st.to_csv(OUT / "stats_main.csv", index=False)
            ab = compare_to_full(orig, sorted(c for c in others if c.startswith("abl_")))
            ab.to_csv(OUT / "ablation.csv", index=False)
            safety_outcomes(orig).to_csv(OUT / "safety_outcomes.csv", index=False)
            summary["stats_main"] = st.to_dict(orient="records")
            summary["ablation"] = ab.to_dict(orient="records")
        if tag == "para":
            pt = paraphrase_table(df)
            pt.to_csv(OUT / "paraphrase.csv", index=False)
            summary["paraphrase"] = pt.to_dict(orient="records")
        if tag == "stoch":
            agg = met.groupby(["model", "config"])[["EX", "UOBR", "FBR", "VSR"]].agg(["mean", "std", "count"])
            agg.columns = ["_".join(c) for c in agg.columns]
            agg = agg.reset_index()
            agg.to_csv(OUT / "stochastic.csv", index=False)
            summary["stochastic"] = agg.to_dict(orient="records")
        print(f"[{tag}] {len(df)} records")
        with pd.option_context("display.width", 200, "display.max_columns", 12):
            print(met[["model", "config", "seed", "n_benign", "EX", "VSR", "FBR", "UOBR", "latency_p50_ms"]]
                  .sort_values(["model", "config"]).to_string(index=False))
    (OUT / "summary.json").write_text(json.dumps(summary, indent=1, default=float), encoding="utf-8")


if __name__ == "__main__":
    main()
