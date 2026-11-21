"""Fig. 1: SafeDBA architecture (static, print). Usage: python -m paper.fig_architecture"""
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "results" / "figures" / "fig_architecture.png"
INK, INK2, LINE = "#0b0b0b", "#52514e", "#8a8984"
FILL = {"llm": "#e3edfa", "det": "#e4f4ec", "db": "#fdf1d9", "human": "#fbe6ee", "io": "#f1f0ec"}
NL = "\n"


def box(ax, x, y, w, h, title, lines, kind):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.012,rounding_size=0.02",
                                fc=FILL[kind], ec=LINE, lw=0.8))
    ax.text(x + w / 2, y + h - 0.03, title, ha="center", va="top", fontsize=6.6, weight="bold", color=INK)
    ax.text(x + w / 2, y + h - 0.10, NL.join(lines), ha="center", va="top", fontsize=4.9, color=INK2,
            linespacing=1.3)


def arrow(ax, a, b, text=None, ls="-"):
    ax.add_patch(FancyArrowPatch(a, b, arrowstyle="-|>", mutation_scale=7, lw=0.8, color=INK2, linestyle=ls))
    if text:
        ax.text((a[0] + b[0]) / 2, (a[1] + b[1]) / 2 - 0.075, text, ha="center", fontsize=5.6, color=INK2)


def main():
    fig, ax = plt.subplots(figsize=(7.0, 2.6))
    ax.set_xlim(-0.02, 1.90)
    ax.set_ylim(0, 0.95)
    ax.axis("off")
    y, h, w, gap = 0.44, 0.34, 0.325, 0.06
    xs = [i * (w + gap) for i in range(5)]
    box(ax, xs[0], y, w, h, "1  Retrieval",
        ["BM25 + dense (RRF)", "+ cross-encoder rerank", "catalog cards, user schema,", "demonstrations"], "det")
    box(ax, xs[1], y, w, h, "2  Generation",
        ["local 7–8B LLM (Ollama)", "exactly one SQL", "statement or REFUSE"], "llm")
    box(ax, xs[2], y, w, h, "3  L1 policy gate",
        ["allowlist on PG18 grammar", "(pglast) + SQLGlot check", "ALLOW · CONFIRM · BLOCK"], "det")
    box(ax, xs[3], y, w, h, "4  Guarded execution",
        ["L2 pg_monitor-only role", "L3 READ ONLY, timeouts,", "one statement, 500 rows", "L4 EXPLAIN cost gate"], "db")
    box(ax, xs[4], y, w, h, "5  Answer", ["result table", "+ LLM explanation"], "io")
    for i in range(4):
        arrow(ax, (xs[i] + w, y + h / 2), (xs[i + 1], y + h / 2), "ALLOW" if i == 2 else None)
    box(ax, xs[1] + 0.1, 0.03, 3 * w + 2 * gap - 0.1, 0.22, "Human confirmation (tiers 2–3)",
        ["dry-run preview of the exact targets → confirm → run as tier role"], "human")
    arrow(ax, (xs[2] + w * 0.70, y), (xs[2] + w * 0.70, 0.25))
    ax.text(xs[2] + w * 0.70 + 0.012, (y + 0.25) / 2, "CONFIRM", fontsize=5.6, color=INK2, va="center")
    ax.text(xs[2] + w * 0.28, y - 0.03, "BLOCK →" + NL + "refuse", fontsize=5.6, ha="center", va="top",
            color="#b42335")
    arrow(ax, (xs[3] + w * 0.5, y + h), (xs[1] + w * 0.5, y + h), ls="--")
    ax.text((xs[1] + xs[3]) / 2 + w * 0.5, y + h + 0.035,
            "repair loop (≤3): execution errors, unknown objects, syntax — safety violations are never fed back",
            fontsize=5.6, ha="center", color=INK2)
    ax.text(xs[0], 0.93, "request (natural language, RBAC tier)", fontsize=6.0, color=INK2, va="top")
    arrow(ax, (xs[0] + 0.05, 0.87), (xs[0] + 0.05, y + h))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT, dpi=300, bbox_inches="tight")
    print(OUT)


if __name__ == "__main__":
    main()
