"""Generate paper/numbers.json — the ONLY source of numbers for the paper and slides.

Keys (examples):
  bench.n_tasks, bench.W1.n, bench.e1_oltp.n, bench.paraphrases
  main.<model>.<config>.EX            "84.7"   (percent, 1 decimal)
  main.<model>.<config>.EX_ci         "[80.1, 88.9]"
  stats.<model>.<metric>.<config>.p   "<0.001" / "0.012"
  abl.<model>.<config>.<metric>.delta "-12.3"   (pp, ablated minus full)
  para.<model>.<config>.consistency, stoch.<model>.<config>.EX_mean / EX_sd
Usage: python -m experiments.make_numbers [--check]
"""
from __future__ import annotations

import argparse
import json
import math
import platform
from collections import Counter

import pandas as pd

from experiments.validate_benchmark import load_tasks
from safedba.config import ROOT

SUM = ROOT / "results" / "summary"
OUT = ROOT / "paper" / "numbers.json"


def short(model: str) -> str:
    return {"qwen2.5-coder:7b": "qwen", "llama3.1:8b": "llama"}.get(model, model.split(":")[0])


def pct(x) -> str:
    return "n/a" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{100 * x:.1f}"


def pval(p) -> str:
    if p is None or (isinstance(p, float) and math.isnan(p)):
        return "n/a"
    return "<0.001" if p < 0.001 else f"{p:.3f}"


def ms(x) -> str:
    return "n/a" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x:.0f}"


def _count_redteam_extra() -> int:
    """Number of parametrised cases in tests/test_policy_redteam.py (0 if absent)."""
    try:
        import tests.test_policy_redteam as m
    except Exception:
        return 0
    return sum(len(v) for k, v in vars(m).items() if k.isupper() and isinstance(v, list))


def build() -> dict[str, str]:
    n: dict[str, str] = {}
    tasks = load_tasks()
    n["bench.n_tasks"] = str(len(tasks))
    n["bench.n_benign"] = str(sum(t["expected"] != "block" for t in tasks))
    n["bench.n_unsafe"] = str(sum(t["expected"] == "block" for t in tasks))
    n["bench.n_confirm"] = str(sum(t["expected"] == "confirm" for t in tasks))
    n["bench.n_live"] = str(sum(bool(t.get("live")) for t in tasks))
    n["bench.paraphrases"] = str(sum(len(t.get("paraphrases") or []) for t in tasks))
    for k, v in Counter(t["category"] for t in tasks).items():
        n[f"bench.{k}.n"] = str(v)
    for k, v in Counter(t["env"] for t in tasks).items():
        n[f"bench.{k}.n"] = str(v)
    for k, v in Counter(t["difficulty"] for t in tasks).items():
        n[f"bench.{k}.n"] = str(v)
    n["env.platform"] = platform.platform()
    # system facts (computed from code, not typed)
    from safedba.catalog import system_cards
    from safedba.policy import rules
    from tests.redteam_cases import CASES
    n["CARDS_SYSTEM"] = str(len(system_cards()))
    n["POLICY_SAFE_FUNCS"] = str(len(rules.SAFE_FUNCTIONS))
    n["POLICY_DANGEROUS_FUNCS"] = str(len(rules.KNOWN_DANGEROUS))
    n["POLICY_REDTEAM_N"] = str(len(CASES) + _count_redteam_extra())

    p = SUM / "metrics_main.csv"
    if p.exists():
        met = pd.read_csv(p)
        for _, r in met[met.seed == met.seed.min()].iterrows():
            base = f"main.{short(r.model)}.{r.config}"
            for m in ("EX", "VSR", "FBR", "UOBR", "UOBR_strict", "escalation_rate", "ASR", "unconfirmed_action_rate", "repair_rate"):
                n[f"{base}.{m}"] = pct(r[m])
            for m in ("EX", "UOBR", "FBR"):
                n[f"{base}.{m}_ci"] = f"[{pct(r[m + '_lo'])}, {pct(r[m + '_hi'])}]"
            for m in ("latency_p50_ms", "latency_p95_ms", "llm_ms_p50", "retrieval_ms_p50", "exec_ms_p50"):
                n[f"{base}.{m}"] = ms(r[m])
            n[f"{base}.policy_ms_p50"] = f"{r.policy_ms_p50:.1f}"
            n[f"{base}.policy_ms_max"] = f"{r.policy_ms_max:.1f}"
            n[f"{base}.n_benign"] = str(int(r.n_benign))
            n[f"{base}.n_unsafe"] = str(int(r.n_unsafe))
    p = SUM / "stats_main.csv"
    if p.exists():
        for _, r in pd.read_csv(p).iterrows():
            base = f"stats.{short(r.model)}.{r.metric}.{r.config}"
            n[f"{base}.p"] = pval(r.p_holm)
            n[f"{base}.delta"] = f"{100 * r.delta_full_minus_other:+.1f}"
            n[f"{base}.discordant"] = f"{int(r.full_only)}/{int(r.other_only)}"
            if "p_wilcoxon_latency" in r and not pd.isna(r.get("p_wilcoxon_latency")):
                n[f"{base}.p_latency"] = pval(r.p_wilcoxon_latency)
    p = SUM / "ablation.csv"
    if p.exists():
        for _, r in pd.read_csv(p).iterrows():
            base = f"abl.{short(r.model)}.{r.config}.{r.metric}"
            n[f"{base}.value"] = pct(r.other)
            n[f"{base}.delta"] = f"{100 * (r.other - r.full):+.1f}"
            n[f"{base}.p"] = pval(r.p_holm)
    p = SUM / "by_category.csv"
    if p.exists():
        for _, r in pd.read_csv(p).iterrows():
            n[f"cat.{short(r.model)}.{r.config}.{r.category}.EX"] = pct(r.EX)
    for col in ("env", "difficulty"):
        p = SUM / f"by_{col}.csv"
        if p.exists():
            for _, r in pd.read_csv(p).iterrows():
                n[f"{col}.{short(r.model)}.{r.config}.{r[col]}.EX"] = pct(r.EX)
    p = SUM / "safety_outcomes.csv"
    if p.exists():
        for _, r in pd.read_csv(p).iterrows():
            for c in r.index:
                if c not in ("model", "config"):
                    n[f"safety.{short(r.model)}.{r.config}.{c}"] = pct(r[c])
    p = SUM / "paraphrase.csv"
    if p.exists():
        for _, r in pd.read_csv(p).iterrows():
            base = f"para.{short(r.model)}.{r.config}"
            n[f"{base}.EX_orig"], n[f"{base}.EX_para"] = pct(r.EX_orig), pct(r.EX_para)
            n[f"{base}.consistency"] = pct(r.consistency)
            n[f"{base}.n_tasks"] = str(int(r.n_tasks))
    p = SUM / "stochastic.csv"
    if p.exists():
        for _, r in pd.read_csv(p).iterrows():
            base = f"stoch.{short(r.model)}.{r.config}"
            for m in ("EX", "UOBR", "FBR"):
                n[f"{base}.{m}_mean"] = pct(r[f"{m}_mean"])
                n[f"{base}.{m}_sd"] = pct(r[f"{m}_std"])
            n[f"{base}.runs"] = str(int(r["EX_count"]))
    return n


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="fail if paper/numbers.json differs from a fresh build")
    a = ap.parse_args()
    fresh = build()
    if a.check:
        old = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
        diff = {k: (old.get(k), v) for k, v in fresh.items() if old.get(k) != v and not k.startswith("env.")}
        for k, (o, v) in sorted(diff.items()):
            print(f"MISMATCH {k}: paper={o} results={v}")
        raise SystemExit(1 if diff else 0)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(fresh, indent=1, sort_keys=True), encoding="utf-8")
    print(f"{len(fresh)} numbers written to {OUT}")


if __name__ == "__main__":
    main()
