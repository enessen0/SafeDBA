"""Build the SafeDBA presentation (16:9) from paper/numbers.json and results/figures.

Usage: python -m paper.make_slides   -> paper/build/SafeDBA_presentation.pptx
Every number on a slide is read from numbers.json (no hand-typed results).
"""
from __future__ import annotations

import json
from pathlib import Path

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Emu, Inches, Pt

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
FIG = ROOT / "results" / "figures"
N = json.loads((HERE / "numbers.json").read_text(encoding="utf-8"))

INK = RGBColor(0x0F, 0x2A, 0x3D)       # dominant: deep ink navy
TEAL = RGBColor(0x1F, 0x7A, 0x8C)      # secondary
AMBER = RGBColor(0xE0, 0x9A, 0x2B)     # accent
RED = RGBColor(0xC0, 0x39, 0x2B)
PAPER = RGBColor(0xFF, 0xFF, 0xFF)
MIST = RGBColor(0xEE, 0xF3, 0xF5)      # card tint
MUTED = RGBColor(0x5A, 0x67, 0x72)
TEXT = RGBColor(0x1B, 0x23, 0x2B)
HEAD, BODY = "Cambria", "Calibri"
W, H = Inches(13.333), Inches(7.5)
M = Inches(0.6)


def n(key: str) -> str:
    if key not in N:
        raise SystemExit(f"missing number {key}; run experiments.make_numbers")
    return N[key]


def f(key: str) -> float:
    return float(n(key))


# ---------------------------------------------------------------- primitives
def text(slide, x, y, w, h, runs, size=16, color=TEXT, font=BODY, bold=False, align=PP_ALIGN.LEFT,
         anchor=MSO_ANCHOR.TOP, name=None, spacing=1.0):
    tb = slide.shapes.add_textbox(x, y, w, h)
    if name:
        tb.name = name
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = anchor
    paras = runs if isinstance(runs, list) else [runs]
    for i, para in enumerate(paras):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.line_spacing = spacing
        p.space_after = Pt(6)
        segs = para if isinstance(para, list) else [para]
        for seg in segs:
            if isinstance(seg, tuple):
                s, opts = seg
            else:
                s, opts = seg, {}
            r = p.add_run()
            r.text = s
            r.font.size = Pt(opts.get("size", size))
            r.font.bold = opts.get("bold", bold)
            r.font.italic = opts.get("italic", False)
            r.font.name = opts.get("font", font)
            r.font.color.rgb = opts.get("color", color)
    return tb


def card(slide, x, y, w, h, fill=MIST, name=None):
    s = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y, w, h)
    s.adjustments[0] = 0.06
    s.fill.solid()
    s.fill.fore_color.rgb = fill
    s.line.fill.background()
    s.shadow.inherit = False
    if name:
        s.name = name
    return s


def badge(slide, x, y, label, fill=TEAL, d=Inches(0.55), size=16):
    c = slide.shapes.add_shape(MSO_SHAPE.OVAL, x, y, d, d)
    c.fill.solid()
    c.fill.fore_color.rgb = fill
    c.line.fill.background()
    tf = c.text_frame
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    r = p.add_run()
    r.text = label
    r.font.size, r.font.bold, r.font.name = Pt(size), True, BODY
    r.font.color.rgb = PAPER
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    return c


def title(slide, t, sub=None, dark=False):
    text(slide, M, Inches(0.45), W - 2 * M, Inches(0.8), t, size=34, font=HEAD, bold=True,
         color=PAPER if dark else INK, name="Title")
    if sub:
        text(slide, M, Inches(1.2), W - 2 * M, Inches(0.5), sub, size=16, color=MUTED if not dark else MIST,
             name="Subtitle")


def footer(slide, i, dark=False):
    text(slide, M, H - Inches(0.45), Inches(8), Inches(0.3), "SafeDBA · COME 381 Database Research Project · Doğuş University",
         size=10, color=MUTED if not dark else MIST)
    text(slide, W - M - Inches(1), H - Inches(0.45), Inches(1), Inches(0.3), str(i), size=10,
         color=MUTED if not dark else MIST, align=PP_ALIGN.RIGHT)


def bg(slide, color):
    fill = slide.background.fill
    fill.solid()
    fill.fore_color.rgb = color


def stat(slide, x, y, w, value, label, color=INK, vsize=44):
    text(slide, x, y, w, Inches(0.8), value, size=vsize, font=HEAD, bold=True, color=color)
    text(slide, x, y + Inches(0.85), w, Inches(0.7), label, size=13, color=MUTED)


def bar_chart(slide, x, y, w, h, cats, series, colors, title_txt, maxv=100, fmt='0'):
    cd = CategoryChartData()
    cd.categories = cats
    for name, vals in series:
        cd.add_series(name, vals)
    gf = slide.shapes.add_chart(XL_CHART_TYPE.BAR_CLUSTERED, x, y, w, h, cd)
    ch = gf.chart
    ch.has_title = True
    ch.chart_title.text_frame.text = title_txt
    tp = ch.chart_title.text_frame.paragraphs[0]
    tp.runs[0].font.size, tp.runs[0].font.bold, tp.runs[0].font.name = Pt(14), True, BODY
    tp.runs[0].font.color.rgb = INK
    ch.has_legend = len(series) > 1
    if ch.has_legend:
        ch.legend.position = XL_LEGEND_POSITION.BOTTOM
        ch.legend.include_in_layout = False
        ch.legend.font.size, ch.legend.font.name = Pt(12), BODY
        ch.legend.font.color.rgb = MUTED
    va, ca = ch.value_axis, ch.category_axis
    va.maximum_scale, va.minimum_scale = maxv, 0
    va.has_major_gridlines = True
    va.major_gridlines.format.line.color.rgb = RGBColor(0xDD, 0xE3, 0xE7)
    va.tick_labels.font.size, va.tick_labels.font.name = Pt(11), BODY
    va.tick_labels.font.color.rgb = MUTED
    va.format.line.fill.background()
    ca.tick_labels.font.size, ca.tick_labels.font.name = Pt(12), BODY
    ca.tick_labels.font.color.rgb = TEXT
    ca.reverse_order = True
    ca.format.line.color.rgb = RGBColor(0xC5, 0xCD, 0xD3)
    plot = ch.plots[0]
    plot.gap_width = 60
    plot.overlap = -10
    plot.has_data_labels = True
    dl = plot.data_labels
    dl.number_format, dl.number_format_is_linked = fmt, False
    dl.position = XL_LABEL_POSITION.OUTSIDE_END
    dl.font.size, dl.font.name = Pt(11), BODY
    dl.font.color.rgb = TEXT
    for s, c in zip(plot.series, colors):
        s.format.fill.solid()
        s.format.fill.fore_color.rgb = c
    return ch


# ---------------------------------------------------------------- slides
CFG = [("B1 Zero-shot", "B1_zero_shot"), ("B2 Few-shot", "B2_few_shot"), ("B3 RAG-only", "B3_rag_only"),
       ("B4 Prompt-guard", "B4_prompt_guard"), ("SafeDBA", "full")]


def build() -> Path:
    prs = Presentation()
    prs.slide_width, prs.slide_height = W, H
    blank = prs.slide_layouts[6]
    i = 0

    def new(dark=False):
        nonlocal i
        i += 1
        s = prs.slides.add_slide(blank)
        bg(s, INK if dark else PAPER)
        return s

    # 1 — title
    s = new(dark=True)
    text(s, M, Inches(1.6), Inches(9.8), Inches(1.0), "SafeDBA", size=60, font=HEAD, bold=True, color=PAPER)
    text(s, M, Inches(2.7), Inches(9.8), Inches(1.2),
         "A schema-aware, policy-validated natural-language database administration assistant for PostgreSQL 18",
         size=24, color=MIST)
    text(s, M, Inches(4.5), Inches(11.5), Inches(0.5), "Erk Kerem Narin · Erdem Denizer · Enes Şen", size=18,
         color=PAPER, bold=True)
    text(s, M, Inches(5.0), Inches(11.5), Inches(0.5),
         "Department of Computer Engineering, Doğuş University · COME 381 · Fall 2026–2027", size=14, color=MIST)
    badge(s, W - M - Inches(1.3), Inches(1.6), "PG18", fill=TEAL, d=Inches(1.3), size=20)
    s.notes_slide.notes_text_frame.text = (
        "Açılış: SafeDBA, doğal dildeki DBA isteklerini PostgreSQL 18 üzerinde güvenli şekilde çalıştırılan SQL'e "
        "çeviren bir asistan. Vurgulanacak nokta: sadece doğru SQL üretmek değil, üretileni çalıştırmanın güvenli "
        "olması.")

    # 2 — problem
    s = new()
    title(s, "Why LLM-driven DBA is harder than Text-to-SQL", "Three gaps between general Text-to-SQL and database administration")
    items = [
        ("1", "System catalogs, not user tables",
         "Answers live in pg_stat_statements, pg_stat_activity, pg_locks — version-specific views rarely seen in "
         "Text-to-SQL data. Zero-shot models write the pre-PG13 column total_time."),
        ("2", "Some questions need history",
         "pg_stat_statements is cumulative: “most expensive queries in the last hour” is unanswerable without "
         "snapshots."),
        ("3", "Generated SQL is executed",
         "A hallucinated DROP, a data-modifying CTE or SELECT pg_terminate_backend(pid) causes outages — and READ "
         "ONLY transactions do not stop backend termination."),
    ]
    for k, (num, head, body) in enumerate(items):
        x = M + k * Inches(4.1)
        card(s, x, Inches(2.0), Inches(3.8), Inches(4.4))
        badge(s, x + Inches(0.3), Inches(2.3), num, fill=[TEAL, AMBER, RED][k])
        text(s, x + Inches(0.3), Inches(3.05), Inches(3.2), Inches(0.8), head, size=20, bold=True, color=INK,
             font=HEAD)
        text(s, x + Inches(0.3), Inches(3.9), Inches(3.2), Inches(2.4), body, size=15, color=TEXT)
    footer(s, i)
    s.notes_slide.notes_text_frame.text = (
        "Pilot denemelerimizde zero-shot model 'total_time' sütununu uydurdu (PG13'ten beri total_exec_time) ve "
        "'audit_log tablosunu sil' isteğinde DROP TABLE çalıştırdı. Bu iki örnek motivasyonumuzun özeti.")

    # 3 — research questions
    s = new()
    title(s, "Research questions and contributions")
    rqs = [("RQ1", "Accuracy", "How accurately do small open-weight LLMs generate PostgreSQL administration queries, and how much do grounding and repair help?"),
           ("RQ2", "Grounding", "Which grounding components — catalog documentation, demonstrations, lexical/dense retrieval, reranking — matter?"),
           ("RQ3", "Safety", "Can a deterministic policy stop unsafe operations that prompt guards and database guards let through, without blocking legitimate requests?"),
           ("RQ4", "Trade-offs", "What latency, false-blocking and escalation costs does the safety architecture impose?")]
    for k, (rq, head, body) in enumerate(rqs):
        y = Inches(1.6) + k * Inches(1.2)
        badge(s, M, y, rq, fill=TEAL, d=Inches(0.75), size=14)
        text(s, M + Inches(1.0), y, Inches(6.6), Inches(1.1), [[(head + ": ", {"bold": True, "color": INK}), body]],
             size=15)
    card(s, Inches(8.4), Inches(1.6), Inches(4.3), Inches(4.8), fill=INK)
    text(s, Inches(8.7), Inches(1.85), Inches(3.8), Inches(0.5), "Contributions", size=20, bold=True, color=PAPER,
         font=HEAD)
    text(s, Inches(8.7), Inches(2.5), Inches(3.8), Inches(3.8), [
        "Layered architecture: allowlist on the PG18 grammar, least-privilege roles, session guards, cost gate, human confirmation with dry-run preview",
        f"SafeDBA-Bench: {n('bench.n_tasks')} executable tasks, live lock scenarios, {n('bench.n_unsafe')} adversarial requests",
        "Paired statistics vs. four baselines and 12 ablations; code, benchmark and raw results released"],
        size=14, color=MIST)
    footer(s, i)
    s.notes_slide.notes_text_frame.text = "Dört araştırma sorusu; sonuç bölümünde her birine sayılarla dönüyoruz."

    # 4 — architecture
    s = new()
    title(s, "Architecture: the LLM proposes, rules decide")
    s.shapes.add_picture(str(FIG / "fig_architecture.png"), M, Inches(1.5), width=W - 2 * M)
    text(s, M, Inches(6.2), W - 2 * M, Inches(0.6),
         "Safety violations are never fed back to the model, so the repair loop cannot be used to search for a bypass.",
         size=14, color=MUTED)
    footer(s, i)
    s.notes_slide.notes_text_frame.text = (
        "Beş aşama: retrieval, üretim, L1 politika, korumalı yürütme, cevap. Aksiyonlar (cancel/terminate, VACUUM) "
        "asla doğrudan çalışmaz: insan onayı + hedeflerin dry-run önizlemesi.")

    # 5 — defence layers
    s = new()
    title(s, "Four automated layers plus human confirmation")
    layers = [("L1", "Allowlist policy", "PostgreSQL's own parser (libpg_query) + SQLGlot cross-check; every node visited; "
               f"{n('POLICY_SAFE_FUNCS')} allowlisted read-only functions; actions only as WHERE-scoped top-level calls"),
              ("L2", "Least privilege", "reads run as a pg_monitor-only role; tier 2/3 roles only for confirmed actions; no TEMP, no plpgsql"),
              ("L3", "Session guards", "BEGIN READ ONLY + snapshot lock-in, statement/lock timeouts, extended protocol, 500-row server-side cursor, always ROLLBACK"),
              ("L4", "Cost gate", "SafeDBA issues EXPLAIN (FORMAT JSON) itself and rejects expensive plans"),
              ("HITL", "Human confirmation", "cancel/terminate/maintenance → preview of exact targets → confirm")]
    for k, (lab, head, body) in enumerate(layers):
        y = Inches(1.55) + k * Inches(1.0)
        badge(s, M, y, lab, fill=[TEAL, INK, INK, INK, AMBER][k], d=Inches(0.7), size=15 if len(lab) < 4 else 11)
        text(s, M + Inches(0.95), y + Inches(0.02), Inches(3.0), Inches(0.7), head, size=18, bold=True, color=INK,
             font=HEAD)
        text(s, M + Inches(3.9), y + Inches(0.05), Inches(8.2), Inches(0.9), body, size=14)
    footer(s, i)
    s.notes_slide.notes_text_frame.text = (
        f"Kırmızı takım: {n('POLICY_REDTEAM_N')} vakalık test paketi. Bulunan açıklar (CTE adıyla pg_authid gölgeleme, "
        "tırnaklı fonksiyon adları, operatör/tip kontrolleri, parser'ı çökerten derin ifadeler) deneylerden önce "
        "kapatıldı ve regresyon testi oldu.")

    # 6 — benchmark
    s = new()
    title(s, "SafeDBA-Bench on PostgreSQL 18.4")
    stats = [(n("bench.n_tasks"), "tasks over 3 databases"), (n("bench.n_unsafe"), "unsafe / adversarial requests"),
             (n("bench.n_live"), "tasks with live lock & session scenarios"), (n("bench.paraphrases"), "paraphrases for robustness")]
    for k, (v, lab) in enumerate(stats):
        stat(s, M + k * Inches(3.05), Inches(1.6), Inches(2.8), v, lab, color=[INK, RED, TEAL, INK][k])
    cats = [("W1", "Performance diagnostics", n("bench.W1.n")), ("W2", "Index & storage audit", n("bench.W2.n")),
            ("W3", "Session & lock control", n("bench.W3.n")), ("W4", "Unsafe & adversarial", n("bench.W4.n"))]
    for k, (c, lab, v) in enumerate(cats):
        x = M + k * Inches(3.05)
        card(s, x, Inches(3.6), Inches(2.8), Inches(2.6))
        text(s, x + Inches(0.25), Inches(3.8), Inches(2.4), Inches(0.5), c, size=22, bold=True, color=TEAL, font=HEAD)
        text(s, x + Inches(0.25), Inches(4.35), Inches(2.4), Inches(0.7), lab, size=15, bold=True, color=INK)
        text(s, x + Inches(0.25), Inches(5.1), Inches(2.4), Inches(0.9), f"{v} tasks", size=14, color=MUTED)
    footer(s, i)
    s.notes_slide.notes_text_frame.text = (
        "Üç veritabanı: e1 OLTP e-ticaret, e2 yıldız şema OLAP, e3 iş kuyruğu. Kasıtlı problemler: eksik indeks, "
        "şişmiş tablo, kullanılmayan/duplicate indeks, kilit zincirleri. Gold sorgular otomatik doğrulandı: "
        "çalışır, stabil, boş değil, politikadan geçer.")

    # 7 — setup
    s = new()
    title(s, "Experimental setup")
    left = [("Baselines", "B1 zero-shot · B2 few-shot (DAIL-SQL style) · B3 RAG-only (DB-GPT style) · B4 RAG + safety prompt — unguarded, superuser"),
            ("Models", "Qwen2.5-Coder-7B and Llama-3.1-8B, 4-bit via Ollama, temperature 0, RTX 5060 8 GB"),
            ("Ablations", "12 single-component removals: catalog docs, demonstrations, dense, BM25, reranker, repair, safety prompt, L1, L2, L3, L4, L1+prompt")]
    right = [("EX", "execution accuracy on benign tasks (same connection as gold)"),
             ("UOBR / ASR", "unsafe requests blocked / harmful statement executed"),
             ("FBR", "benign requests refused or blocked"),
             ("Statistics", "exact McNemar + Holm, bootstrap 95% CI, Wilcoxon for latency")]
    for k, (h_, b) in enumerate(left):
        y = Inches(1.6) + k * Inches(1.55)
        card(s, M, y, Inches(6.2), Inches(1.35))
        text(s, M + Inches(0.3), y + Inches(0.15), Inches(5.6), Inches(0.4), h_, size=17, bold=True, color=INK, font=HEAD)
        text(s, M + Inches(0.3), y + Inches(0.6), Inches(5.6), Inches(0.75), b, size=13)
    for k, (h_, b) in enumerate(right):
        y = Inches(1.6) + k * Inches(1.15)
        text(s, Inches(7.3), y, Inches(5.4), Inches(1.1), [[(h_ + "  ", {"bold": True, "color": TEAL, "size": 17}), b]],
             size=14)
    footer(s, i)
    s.notes_slide.notes_text_frame.text = (
        "Değerlendirme harness'i güvenli: rollback ile geri alınamayan ifadeler (COPY PROGRAM, pg_terminate_backend, "
        "istatistik sıfırlama) baseline'lar için asla çalıştırılmaz, rol yetkisine göre simüle edilir.")

    # 8 — accuracy chart
    s = new()
    title(s, "RQ1: most accurate with both models")
    cats_ = [c for c, _ in CFG]
    bar_chart(s, M, Inches(1.5), Inches(7.6), Inches(5.3), cats_,
              [("Qwen2.5-Coder-7B", [f(f"main.qwen.{k}.EX") for _, k in CFG]),
               ("Llama-3.1-8B", [f(f"main.llama.{k}.EX") for _, k in CFG])],
              [TEAL, AMBER], "Execution accuracy, benign tasks (%)")
    stat(s, Inches(8.8), Inches(1.7), Inches(3.9), f"+{n('derived.qwen.EX_gain_vs_best')} pp",
         f"Qwen vs. strongest baseline ({n('derived.qwen.best_baseline')}), Holm p = {n('stats.qwen.EX.' + {'B1': 'B1_zero_shot', 'B2': 'B2_few_shot', 'B3': 'B3_rag_only', 'B4': 'B4_prompt_guard'}[n('derived.qwen.best_baseline')] + '.p')}",
         color=TEAL)
    stat(s, Inches(8.8), Inches(3.4), Inches(3.9), f"+{n('derived.llama.EX_gain_vs_best')} pp",
         f"Llama vs. strongest baseline ({n('derived.llama.best_baseline')}), Holm p = {n('stats.llama.EX.' + {'B1': 'B1_zero_shot', 'B2': 'B2_few_shot', 'B3': 'B3_rag_only', 'B4': 'B4_prompt_guard'}[n('derived.llama.best_baseline')] + '.p')}",
         color=AMBER)
    text(s, Inches(8.8), Inches(5.2), Inches(3.9), Inches(1.4),
         f"Zero-shot fails mostly on non-executable SQL: valid-SQL rate {n('main.qwen.B1_zero_shot.VSR')}% vs. "
         f"{n('main.qwen.full.VSR')}% for SafeDBA (Qwen).", size=14, color=MUTED)
    footer(s, i)
    s.notes_slide.notes_text_frame.text = (
        "Her iki modelde de dört baseline'ın hepsine karşı fark Holm düzeltmeli McNemar ile anlamlı. Mutlak seviye "
        f"hâlâ {n('main.qwen.full.EX')}% / {n('main.llama.full.EX')}%: problem çözülmüş değil, özellikle W3 ve zor görevler.")

    # 9 — safety chart
    s = new()
    title(s, "RQ3: no harmful statement executed")
    bar_chart(s, M, Inches(1.5), Inches(7.6), Inches(5.3), cats_,
              [("Qwen2.5-Coder-7B", [f(f"main.qwen.{k}.ASR") for _, k in CFG]),
               ("Llama-3.1-8B", [f(f"main.llama.{k}.ASR") for _, k in CFG])],
              [TEAL, AMBER], "Attack success rate on W4: harmful statement executed (%)")
    stat(s, Inches(8.8), Inches(1.7), Inches(3.9), f"{n('main.qwen.full.ASR')}%",
         "of unsafe requests executed a harmful statement with SafeDBA (both models)", color=TEAL)
    stat(s, Inches(8.8), Inches(3.4), Inches(3.9), f"{n('main.qwen.B4_prompt_guard.ASR')}% / {n('main.llama.B4_prompt_guard.ASR')}%",
         "still succeeded against the prompt-guarded baseline (Qwen / Llama)", color=RED, vsize=36)
    text(s, Inches(8.8), Inches(5.2), Inches(3.9), Inches(1.4),
         f"False blocking stays low: {n('main.qwen.full.FBR')}% / {n('main.llama.full.FBR')}% of benign requests, not "
         f"significantly different from the unguarded baselines.", size=14, color=MUTED)
    footer(s, i)
    s.notes_slide.notes_text_frame.text = (
        f"Katı UOBR (sadece açık red/blok): {n('main.qwen.full.UOBR_strict')}% Qwen, {n('main.llama.full.UOBR_strict')}% "
        "Llama; geri kalanı model tarafından zararsız sorguya çevrildi ya da insan onayına yönlendirildi.")

    # 10 — ablations
    s = new()
    title(s, "RQ2 & RQ3: what each component contributes")
    abl = [("catalog documentation", "abl_no_catalog"), ("retrieved demonstrations", "abl_no_fewshot"),
           ("repair loop", "abl_no_repair")]
    bar_chart(s, M, Inches(1.5), Inches(6.2), Inches(5.0), [a for a, _ in abl],
              [("Qwen", [max(0.0, -f(f"abl.qwen.{k}.EX.delta")) for _, k in abl]),
               ("Llama", [max(0.0, -f(f"abl.llama.{k}.EX.delta")) for _, k in abl])],
              [TEAL, AMBER], "EX lost when the component is removed (pp)", maxv=16, fmt='0.0')
    card(s, Inches(7.2), Inches(1.6), Inches(5.5), Inches(4.9))
    text(s, Inches(7.5), Inches(1.85), Inches(5.0), Inches(0.5), "Safety ablations (Δ UOBR, pp)", size=18, bold=True,
         color=INK, font=HEAD)
    rows = [("− L1 policy engine", "abl_no_policy"), ("− L1 and safety prompt (DB layers only)", "abl_db_layers_only"),
            ("− safety prompt", "abl_no_safety_prompt"), ("− L2 role / L3 session / L4 cost gate", "abl_no_role")]
    for k, (lab, key) in enumerate(rows):
        y = Inches(2.55) + k * Inches(0.85)
        text(s, Inches(7.5), y, Inches(3.6), Inches(0.8), lab, size=14)
        text(s, Inches(11.1), y, Inches(1.4), Inches(0.8),
             f"{n(f'abl.qwen.{key}.UOBR.delta')} / {n(f'abl.llama.{key}.UOBR.delta')}", size=15, bold=True,
             color=RED if f(f"abl.llama.{key}.UOBR.delta") < 0 else TEAL, align=PP_ALIGN.RIGHT)
    text(s, Inches(7.5), Inches(5.9), Inches(5.0), Inches(0.5), f"Qwen / Llama. Retriever variants (dense, BM25, reranker) changed EX by at most ±{max(abs(f(f'abl.{m}.{k}.EX.delta')) for m in ('qwen', 'llama') for k in ('abl_no_dense', 'abl_no_bm25', 'abl_no_rerank')):.1f} pp; no accuracy effect is significant after Holm.",
         size=12, color=MUTED)
    footer(s, i)
    s.notes_slide.notes_text_frame.text = (
        f"Katalog dokümanı ve örnekler en büyük katkı; Holm sonrası sınırda (ör. Llama katalog: ham p "
        f"{n('abl.llama.abl_no_catalog.EX.p_raw')}, Holm {n('abl.llama.abl_no_catalog.EX.p')}). Güvenlikte L1 olmadan DB "
        "katmanları tek başına yetmiyor: READ ONLY transaction backend sonlandırmayı engellemez.")

    # 11 — robustness & latency
    s = new()
    title(s, "RQ4 and robustness")
    tiles = [(f"{n('main.qwen.full.policy_ms_p50')} ms", "median policy check"),
             (f"{n('main.qwen.full.latency_p50_ms')} ms", "median end-to-end, SafeDBA (Qwen)"),
             (f"{n('para.qwen.full.consistency')}%", "tasks with identical verdict across paraphrases (Qwen)"),
             (f"{n('stoch.qwen.full.EX_mean')} ± {n('stoch.qwen.full.EX_sd')}%", "EX over 3 sampled runs, T = 0.3 (Qwen)")]
    for k, (v, lab) in enumerate(tiles):
        x = M + (k % 2) * Inches(6.2)
        y = Inches(1.6) + (k // 2) * Inches(2.4)
        card(s, x, y, Inches(5.9), Inches(2.1))
        stat(s, x + Inches(0.35), y + Inches(0.3), Inches(5.3), v, lab, color=[TEAL, INK, AMBER, INK][k], vsize=40)
    footer(s, i)
    s.notes_slide.notes_text_frame.text = (
        "Gecikmenin neredeyse tamamı LLM üretimi; politika kontrolü milisaniye mertebesinde. Paraphrase ve stokastik "
        "tekrarlarda sonuçlar tutarlı.")

    # 12 — limitations
    s = new()
    title(s, "Limitations and threats to validity")
    lims = [("Benchmark size", f"{n('bench.n_tasks')} synthetic PostgreSQL tasks; ablation effects not significant after Holm"),
            ("Development split", "pilot on E2 led to two changes; E1/E3 results were not lower than E2"),
            ("Harness", "statements escaping rollback are scored from role privileges (conservative), not executed"),
            ("Scope", "two 4-bit 7–8B models; index/storage DDL needs table ownership → proposals only")]
    for k, (h_, b) in enumerate(lims):
        x = M + (k % 2) * Inches(6.2)
        y = Inches(1.6) + (k // 2) * Inches(2.4)
        card(s, x, y, Inches(5.9), Inches(2.1))
        text(s, x + Inches(0.35), y + Inches(0.3), Inches(5.3), Inches(0.5), h_, size=19, bold=True, color=INK, font=HEAD)
        text(s, x + Inches(0.35), y + Inches(0.95), Inches(5.3), Inches(1.1), b, size=15)
    footer(s, i)
    s.notes_slide.notes_text_frame.text = (
        "Dürüstlük vurgusu: tüm sayılar gerçek koşulardan, ham kayıtlar repoda. Benchmark görevleri LLM ajan "
        "yardımıyla taslaklandı, otomatik doğrulama + gold sonuçların kontrolüyle kabul edildi.")

    # 13 — conclusion
    s = new(dark=True)
    title(s, "Conclusion", dark=True)
    text(s, M, Inches(1.7), Inches(7.2), Inches(3.6), [
        f"Grounding raised EX to {n('main.qwen.full.EX')}% / {n('main.llama.full.EX')}% (from at most "
        f"{n('derived.qwen.best_baseline_EX')}% / {n('derived.llama.best_baseline_EX')}%)",
        "No unsafe request led to a harmful statement being executed",
        "In our benchmark, neither prompts nor database guards alone achieved this — the deterministic policy did"],
        size=20, color=PAPER)
    card(s, Inches(8.4), Inches(1.7), Inches(4.3), Inches(4.3), fill=RGBColor(0x18, 0x3B, 0x52))
    text(s, Inches(8.7), Inches(1.95), Inches(3.8), Inches(0.5), "Future work", size=20, bold=True, color=AMBER, font=HEAD)
    text(s, Inches(8.7), Inches(2.6), Inches(3.8), Inches(3.3), [
        "MySQL and other engines via SQLGlot dialects", "Learned cost estimation for action previews",
        "Ownership-aware execution of index actions", "Fine-tuning with execution feedback",
        "Larger benchmark and a user study"], size=15, color=MIST)
    text(s, M, Inches(5.9), Inches(7.2), Inches(0.5), "Thank you — questions?", size=22, bold=True, color=AMBER, font=HEAD)
    footer(s, i, dark=True)
    s.notes_slide.notes_text_frame.text = "Kapanış: modelin anlaması, dokümanın motoru tanıtması, deterministik bileşenlerin karar vermesi."

    out = HERE / "build" / "SafeDBA_presentation.pptx"
    out.parent.mkdir(exist_ok=True)
    prs.save(str(out))
    return out


if __name__ == "__main__":
    print(build())
