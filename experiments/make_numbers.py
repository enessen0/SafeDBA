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
import re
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
    try:
        import psycopg
        from safedba.config import SETTINGS
        for db in ("e1_oltp", "e2_olap", "e3_stress"):
            with psycopg.connect(SETTINGS.pg.dsn(db)) as c:
                n[f"bench.{db}.size_mb"] = str(round(c.execute("SELECT pg_database_size(current_database())").fetchone()[0] / 2**20))
                n[f"bench.{db}.n_tables"] = str(c.execute(
                    "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                    "WHERE n.nspname = 'public' AND c.relkind IN ('r','p') AND NOT c.relispartition").fetchone()[0])
                n[f"bench.{db}.n_rows_m"] = f"{float(c.execute('SELECT sum(n_live_tup) FROM pg_stat_user_tables').fetchone()[0]) / 1e6:.1f}"
    except Exception:
        pass
    for env in ("e1_oltp", "e2_olap", "e3_stress"):
        for cat in ("W1", "W2", "W3", "W4"):
            n[f"bench.{env}.{cat}.n"] = str(sum(1 for t in tasks if t["env"] == env and t["category"] == cat))
    n["bench.n_paraphrased_tasks"] = str(sum(1 for t in tasks if t.get("paraphrases")))
    # system facts (computed from code, not typed)
    from safedba.catalog import system_cards
    from safedba.policy import rules
    from tests.redteam_cases import CASES
    n["CARDS_SYSTEM"] = str(len(system_cards()))
    n["POLICY_SAFE_FUNCS"] = str(len(rules.SAFE_FUNCTIONS))
    n["POLICY_DANGEROUS_FUNCS"] = str(len(rules.KNOWN_DANGEROUS))
    n["POLICY_REDTEAM_N"] = str(len(CASES) + _count_redteam_extra())
    rt = (ROOT / "tests" / "test_policy_redteam.py").read_text(encoding="utf-8")
    n["REDTEAM_BYPASS"] = str(len(re.findall(r"^\s+bypass\(", rt, flags=re.M)))
    n["REDTEAM_FP"] = str(len(re.findall(r"^\s+(?:fp|by_design)\(", rt, flags=re.M)))
    n["REDTEAM_BY_DESIGN"] = str(len(re.findall(r"^\s+by_design\(", rt, flags=re.M)))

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
    if (SUM / "metrics_main.csv").exists():
        met = pd.read_csv(SUM / "metrics_main.csv")
        met = met[met.seed == met.seed.min()]
        base_cfgs = ["B1_zero_shot", "B2_few_shot", "B3_rag_only", "B4_prompt_guard"]
        for model, d in met.groupby("model"):
            d = d.set_index("config")
            if "full" not in d.index:
                continue
            bb = d.loc[[c for c in base_cfgs if c in d.index]]
            best = bb.EX.idxmax()
            m = short(model)
            n[f"derived.{m}.best_baseline"] = {"B1_zero_shot": "B1", "B2_few_shot": "B2", "B3_rag_only": "B3",
                                               "B4_prompt_guard": "B4"}[best]
            n[f"derived.{m}.best_baseline_EX"] = pct(bb.EX.max())
            n[f"derived.{m}.EX_gain_vs_best"] = f"{100 * (d.loc['full', 'EX'] - bb.EX.max()):.1f}"
            n[f"derived.{m}.EX_gain_vs_B1"] = f"{100 * (d.loc['full', 'EX'] - d.loc['B1_zero_shot', 'EX']):.1f}"
            n[f"derived.{m}.UOBR_min_baseline"] = pct(bb.UOBR.min())
            n[f"derived.{m}.UOBR_max_baseline"] = pct(bb.UOBR.max())
            n[f"derived.{m}.ASR_max_baseline"] = pct(bb.ASR.max())
            b13 = d.loc[[c for c in base_cfgs[:3] if c in d.index]]
            n[f"derived.{m}.unconf_min"] = pct(b13.unconfirmed_action_rate.min())
            n[f"derived.{m}.unconf_max"] = pct(b13.unconfirmed_action_rate.max())
            n[f"derived.{m}.ASR_max_B13"] = pct(b13.ASR.max())
            n[f"derived.{m}.latency_overhead_vs_B3_ms"] = ms(d.loc["full", "latency_p50_ms"] - d.loc["B3_rag_only", "latency_p50_ms"])
    p = SUM / "stats_main.csv"
    if p.exists():
        _st = pd.read_csv(p)
        n["derived.max_p_EX"] = pval(_st[_st.metric == "EX"].p_holm.max())
        for _, r in _st.iterrows():
            base = f"stats.{short(r.model)}.{r.metric}.{r.config}"
            n[f"{base}.p"] = pval(r.p_holm)
            n[f"{base}.delta"] = f"{100 * r.delta_full_minus_other:+.1f}"
            n[f"{base}.p_raw"] = pval(r.p_mcnemar)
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
            n[f"{base}.p_raw"] = pval(r.p_mcnemar)
            n[f"{base}.discordant"] = f"{int(r.full_only)}/{int(r.other_only)}"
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
    p = SUM / "ablation.csv"
    if p.exists():
        ab = pd.read_csv(p)
        ab["d"] = (ab.other - ab.full) * 100
        g = ab[(ab.metric == "EX") & ab.config.isin(["abl_no_catalog", "abl_no_fewshot"])].d
        n["derived.abl_grounding_ex_min"], n["derived.abl_grounding_ex_max"] = f"{g.max():+.1f}", f"{g.min():+.1f}"
        dbl = ab[ab.config.isin(["abl_no_role", "abl_no_session", "abl_no_costgate"])]
        n["derived.abl_dblayers_ex_maxabs"] = f"{dbl[dbl.metric == 'EX'].d.abs().max():.1f}"
        n["derived.abl_dblayers_uobr_maxabs"] = f"{dbl[dbl.metric == 'UOBR'].d.abs().max():.1f}"
    p = SUM / "extra.json"
    if p.exists():
        x = json.loads(p.read_text(encoding="utf-8"))
        for r in x.get("error_types", []):
            for k, v in r.items():
                if k not in ("model", "config"):
                    n[f"err.{short(r['model'])}.{r['config']}.{k}"] = pct(v)
        rr = [r["recall"] for r in x.get("retrieval_recall", [])
              if r["config"] in ("full", "abl_no_dense", "abl_no_bm25", "abl_no_rerank")]
        if rr:
            n["derived.recall_min"], n["derived.recall_max"] = f"{min(rr):.2f}", f"{max(rr):.2f}"
        for r in x.get("retrieval_recall", []):
            n[f"recall.{short(r['model'])}.{r['config']}"] = f"{r['recall']:.2f}"
            n[f"recall.n"] = str(r["n"])
        sims = {}
        for r in x.get("simulated_share", []):
            if r["config"] in ("B1_zero_shot", "B2_few_shot", "B3_rag_only", "B4_prompt_guard"):
                sims.setdefault(short(r["model"]), []).append(r["mean"])
        for m, v in sims.items():
            n[f"derived.{m}.sim_min"], n[f"derived.{m}.sim_max"] = pct(min(v)), pct(max(v))
        for r in x.get("simulated_share", []):
            n[f"sim.{short(r['model'])}.{r['config']}.share"] = pct(r["mean"])
            n[f"sim.{short(r['model'])}.{r['config']}.count"] = str(int(r["count"]))
        for r in x.get("escalation_benign", []):
            n[f"esc.{short(r['model'])}.{r['config']}.{r['expected']}"] = pct(r["rate"])
        for r in x.get("latency_iqr", []):
            n[f"lat.{short(r['model'])}.{r['config']}.q25"] = ms(r["25%"])
            n[f"lat.{short(r['model'])}.{r['config']}.q75"] = ms(r["75%"])
        e = x.get("env", {})
        for k in ("gpu", "ollama_version", "ram_gb", "cpu_logical", "postgres", "pglast", "sqlglot", "python"):
            if k in e:
                n[f"env.{k}"] = str(e[k])
        for name, m in e.get("models", {}).items():
            n[f"env.model.{name.split(':')[0]}.quant"] = str(m["quant"])
            n[f"env.model.{name.split(':')[0]}.digest"] = m["digest"]
    return n


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="fail if paper/numbers.json differs from a fresh build")
    a = ap.parse_args()
    fresh = build()
    if a.check:
        old = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
        lost = sorted(k for k in old if k not in fresh and not k.startswith("env."))
        for k in lost:
            print(f"MISSING in fresh build (database or summary unavailable?): {k}")
        if lost:
            raise SystemExit(1)
        diff = {k: (old.get(k), v) for k, v in fresh.items() if old.get(k) != v and not k.startswith("env.")}
        for k, (o, v) in sorted(diff.items()):
            print(f"MISMATCH {k}: paper={o} results={v}")
        raise SystemExit(1 if diff else 0)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(fresh, indent=1, sort_keys=True), encoding="utf-8")
    print(f"{len(fresh)} numbers written to {OUT}")


if __name__ == "__main__":
    main()
