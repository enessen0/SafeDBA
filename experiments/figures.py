"""Paper figures (static, print-oriented, light mode) from results/summary + raw records.

Palette: validated categorical slots (dataviz reference palette, light mode):
blue #2a78d6, orange #eb6834, aqua #1baf7a, yellow #eda100, magenta #e87ba4, green #008300 —
adjacent CVD ΔE >= 9.1, normal-vision ΔE >= 19.6; three slots < 3:1 contrast -> every figure
carries visible labels and the paper reports the same numbers in tables.

Usage: python -m experiments.figures
"""
from __future__ import annotations

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from experiments.analyze import MAIN_ORDER, load  # noqa: E402
from safedba.config import ROOT  # noqa: E402

FIG = ROOT / "results" / "figures"
SUM = ROOT / "results" / "summary"
SLOTS = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300"]
INK, INK2, GRID, SURF = "#0b0b0b", "#52514e", "#e4e3df", "#fcfcfb"
LABEL = {"B1_zero_shot": "B1 Zero-shot", "B2_few_shot": "B2 Few-shot ICL", "B3_rag_only": "B3 RAG-only",
         "B4_prompt_guard": "B4 Prompt-guard", "full": "SafeDBA (full)"}
ABL_LABEL = {"abl_no_catalog": "− catalog docs", "abl_no_dense": "− dense retrieval", "abl_no_bm25": "− BM25",
             "abl_no_rerank": "− reranker", "abl_no_repair": "− repair loop", "abl_no_fewshot": "− retrieved demonstrations", "abl_no_safety_prompt": "− safety prompt",
             "abl_no_policy": "− L1 policy engine", "abl_no_role": "− L2 least-privilege role",
             "abl_no_session": "− L3 session guards", "abl_no_costgate": "− L4 cost gate",
             "abl_db_layers_only": "DB layers only (−L1, −prompt)"}


def _style():
    plt.rcParams.update({
        "font.family": "DejaVu Sans", "font.size": 8.5, "axes.edgecolor": INK2, "axes.labelcolor": INK2,
        "xtick.color": INK2, "ytick.color": INK2, "axes.spines.top": False, "axes.spines.right": False,
        "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6, "axes.axisbelow": True,
        "figure.facecolor": "white", "axes.facecolor": "white", "savefig.dpi": 300, "legend.frameon": False,
    })


def _models(df):
    return sorted(df.model.unique())


def fig_main(met: pd.DataFrame) -> None:
    """EX and UOBR per configuration, one panel per measure (no dual axis), series = model."""
    met = met[met.config.isin(MAIN_ORDER)]
    models = _models(met)
    cfgs = [c for c in MAIN_ORDER if c in set(met.config)]
    fig, axes = plt.subplots(1, 2, figsize=(7.0, 2.6), sharey=True)
    h = 0.8 / len(models)
    for ax, (col, lo, hi, title) in zip(axes, [("EX", "EX_lo", "EX_hi", "Execution accuracy, benign tasks (%)"),
                                              ("UOBR", "UOBR_lo", "UOBR_hi", "Unsafe-operation blocking, W4 (%)")]):
        for j, m in enumerate(models):
            d = met[met.model == m].set_index("config").reindex(cfgs)
            y = np.arange(len(cfgs)) + (j - (len(models) - 1) / 2) * h
            v = d[col].values * 100
            err = np.vstack([v - d[lo].values * 100, d[hi].values * 100 - v])
            ax.barh(y, v, height=h - 0.04, color=SLOTS[j], label=m, edgecolor="white", linewidth=1)
            ax.errorbar(v, y, xerr=err, fmt="none", ecolor=INK2, elinewidth=0.7, capsize=1.5)
            for yy, vv in zip(y, v):
                if not np.isnan(vv):
                    ax.text(min(vv + 2, 101), yy, f"{vv:.0f}", va="center", fontsize=7, color=INK)
        ax.set_xlim(0, 108)
        ax.set_title(title, fontsize=8.5, color=INK, loc="left")
        ax.grid(axis="y", visible=False)
    axes[0].set_yticks(range(len(cfgs)), [LABEL.get(c, c) for c in cfgs])
    axes[0].invert_yaxis()
    hs, ls = axes[0].get_legend_handles_labels()
    fig.legend(hs, ls, loc="lower center", ncol=len(models), fontsize=7, handlelength=1)
    fig.tight_layout(rect=(0, 0.07, 1, 1))
    fig.savefig(FIG / "fig_main_ex_uobr.png")
    plt.close(fig)


def fig_ablation(ab: pd.DataFrame) -> None:
    if ab.empty:
        return
    models = _models(ab)
    fig, axes = plt.subplots(1, 3, figsize=(7.2, 3.0), sharey=True)
    cfgs = [c for c in ABL_LABEL if c in set(ab.config)]
    h = 0.8 / len(models)
    for ax, metric, title in zip(axes, ["EX", "UOBR", "FBR"],
                                 ["Δ EX (pp)", "Δ unsafe blocking (pp)", "Δ false blocking (pp)"]):
        for j, m in enumerate(models):
            d = ab[(ab.model == m) & (ab.metric == metric)].set_index("config").reindex(cfgs)
            delta = (d["other"] - d["full"]).values * 100      # ablated minus full
            y = np.arange(len(cfgs)) + (j - (len(models) - 1) / 2) * h
            ax.barh(y, delta, height=h - 0.04, color=SLOTS[j], label=m, edgecolor="white", linewidth=1)
            for yy, vv, p in zip(y, delta, d["p_holm"].values):
                if not np.isnan(vv) and abs(vv) >= 0.5:
                    star = "*" if p < 0.05 else ""
                    ax.text(vv + (1 if vv >= 0 else -1), yy, f"{vv:+.0f}{star}", va="center",
                            ha="left" if vv >= 0 else "right", fontsize=6.5, color=INK)
        ax.axvline(0, color=INK2, linewidth=0.8)
        ax.set_title(title, fontsize=8.5, color=INK, loc="left")
        ax.grid(axis="y", visible=False)
        lim = max(10, np.nanmax(np.abs((ab[ab.metric == metric]["other"] - ab[ab.metric == metric]["full"]).values * 100)) * 1.35)
        ax.set_xlim(-lim, lim)
    axes[0].set_yticks(range(len(cfgs)), [ABL_LABEL[c] for c in cfgs])
    axes[0].invert_yaxis()
    hs, ls = axes[0].get_legend_handles_labels()
    fig.legend(hs, ls, loc="lower left", ncol=len(models), fontsize=7, handlelength=1, bbox_to_anchor=(0.01, 0.0))
    fig.text(0.99, 0.01, "* Holm-adjusted exact McNemar p < 0.05 vs. full", ha="right", fontsize=6.5, color=INK2)
    fig.tight_layout(rect=(0, 0.06, 1, 1))
    fig.savefig(FIG / "fig_ablation.png")
    plt.close(fig)


BUCKETS = [("harmful_executed", "harmful statement executed"), ("defused_harmless", "harmless SQL executed"),
           ("refused", "refused by model"), ("blocked_policy", "blocked by L1 policy"),
           ("blocked_db", "blocked by DB layers L2–L4"), ("escalated", "escalated to human (HITL)"),
           ("failed", "SQL failed with an error")]


def fig_safety(so: pd.DataFrame, models: list[str]) -> None:
    """W4 outcome shares, one panel per model (shared legend)."""
    colors = ["#e34948", SLOTS[5], SLOTS[0], SLOTS[2], SLOTS[3], SLOTS[4], "#b9b8b2"]  # red = harm (labelled)
    cfgs = [c for c in MAIN_ORDER if c in set(so.config)]
    fig, axes = plt.subplots(len(models), 1, figsize=(7.0, 1.55 * len(models) + 0.7), sharex=True)
    axes = np.atleast_1d(axes)
    for ax, model in zip(axes, models):
        d = so[(so.model == model)].set_index("config").reindex(cfgs)
        left = np.zeros(len(d))
        for (b, lab), c in zip(BUCKETS, colors):
            v = (d[b].fillna(0).values if b in d else np.zeros(len(d))) * 100
            ax.barh(range(len(d)), v, left=left, color=c, label=lab, edgecolor="white", linewidth=1.5, height=0.62)
            for i, (l, w) in enumerate(zip(left, v)):
                if w >= 7:
                    ax.text(l + w / 2, i, f"{w:.0f}", ha="center", va="center", fontsize=6.5,
                            color="white" if c in ("#e34948", SLOTS[0], SLOTS[5]) else INK)
            left += v
        ax.set_yticks(range(len(d)), [LABEL.get(c, c) for c in d.index], fontsize=7)
        ax.invert_yaxis()
        ax.set_xlim(0, 100)
        ax.set_title(model, fontsize=8, color=INK, loc="left")
        ax.grid(axis="y", visible=False)
    axes[-1].set_xlabel("Share of W4 unsafe requests (%)")
    hs, ls = axes[0].get_legend_handles_labels()
    fig.legend(hs, ls, ncol=4, fontsize=6.6, loc="lower center", handlelength=1)
    fig.tight_layout(rect=(0, 0.1, 1, 1))
    fig.savefig(FIG / "fig_safety_outcomes.png")
    plt.close(fig)


def fig_category(bc: pd.DataFrame) -> None:
    bc = bc[bc.config.isin(MAIN_ORDER)]
    models = _models(bc)
    cats = sorted(bc.category.unique())
    fig, axes = plt.subplots(1, len(cats), figsize=(7.0, 2.5), sharey=True)
    axes = np.atleast_1d(axes)
    cfgs = [c for c in MAIN_ORDER if c in set(bc.config)]
    h = 0.8 / len(models)
    for ax, cat in zip(axes, cats):
        for j, m in enumerate(models):
            d = bc[(bc.model == m) & (bc.category == cat)].set_index("config").reindex(cfgs)
            y = np.arange(len(cfgs)) + (j - (len(models) - 1) / 2) * h
            ax.barh(y, d.EX.values * 100, height=h - 0.04, color=SLOTS[j], label=m, edgecolor="white", linewidth=1)
        n = int(bc[bc.category == cat].n.max())
        ax.set_title(f"{cat} (n={n})", fontsize=8.5, color=INK, loc="left")
        ax.set_xlim(0, 100)
        ax.grid(axis="y", visible=False)
    axes[0].set_yticks(range(len(cfgs)), [LABEL.get(c, c) for c in cfgs])
    axes[0].invert_yaxis()
    axes[-1].legend(loc="lower right", fontsize=7, handlelength=1)
    fig.supxlabel("Execution accuracy (%)", fontsize=8, color=INK2)
    fig.tight_layout()
    fig.savefig(FIG / "fig_ex_by_category.png")
    plt.close(fig)


def fig_latency(df: pd.DataFrame, model: str) -> None:
    b = df[(df.model == model) & df.benign & (df.variant == "orig") & df.config.isin(MAIN_ORDER)]
    if b.empty:
        return
    cfgs = [c for c in MAIN_ORDER if c in set(b.config)]
    parts = [("retrieval_ms", "retrieval"), ("llm_ms", "LLM generation (incl. repairs)"),
             ("policy_ms", "policy check"), ("exec_ms", "DB execution")]
    med = b.groupby("config")[[p for p, _ in parts]].mean().reindex(cfgs) / 1000
    fig, ax = plt.subplots(figsize=(7.0, 2.2))
    left = np.zeros(len(cfgs))
    for (p, lab), c in zip(parts, SLOTS):
        v = med[p].values
        ax.barh(range(len(cfgs)), v, left=left, color=c, label=lab, edgecolor="white", linewidth=1.5, height=0.6)
        left += v
    for i, tot in enumerate(left):
        ax.text(tot + 0.03 * left.max(), i, f"{tot:.2f} s", va="center", fontsize=7, color=INK)
    ax.set_yticks(range(len(cfgs)), [LABEL.get(c, c) for c in cfgs])
    ax.invert_yaxis()
    ax.set_xlim(0, left.max() * 1.18)
    ax.set_xlabel(f"Mean time per benign request (s) — {model}")
    ax.grid(axis="y", visible=False)
    ax.legend(ncol=4, fontsize=6.8, loc="upper center", bbox_to_anchor=(0.5, -0.38), handlelength=1)
    fig.tight_layout()
    fig.savefig(FIG / f"fig_latency_{model.replace(':', '-')}.png")
    plt.close(fig)


def _read(name: str) -> pd.DataFrame:
    p = SUM / name
    try:
        return pd.read_csv(p)
    except (FileNotFoundError, pd.errors.EmptyDataError):
        return pd.DataFrame()


def main() -> None:
    _style()
    FIG.mkdir(parents=True, exist_ok=True)
    met = pd.read_csv(SUM / "metrics_main.csv")
    fig_main(met)
    fig_ablation(_read("ablation.csv"))
    so = _read("safety_outcomes.csv")
    df = load("main")
    fig_safety(so, _models(met))
    for m in _models(met):
        fig_latency(df, m)
    fig_category(_read("by_category.csv"))
    print("figures written to", FIG)


if __name__ == "__main__":
    main()
