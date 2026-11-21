"""Render the SafeDBA paper: fill {{number}} placeholders from paper/numbers.json, number
citations in order of first appearance, and write Markdown + an IEEE-style two-column .docx.

Usage: python -m paper.build [--draft]   (--draft renders unknown keys as TBD instead of failing)
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = HERE / "build"
FONT = "Times New Roman"
WIDE_FIGURES = ("fig_architecture", "fig_main_ex_uobr", "fig_ablation", "fig_safety_outcomes", "console_")


# ------------------------------------------------------------------ text assembly
def load_refs() -> dict[str, str]:
    """references.yaml is 'key: IEEE string' per line (values may contain colons)."""
    refs = {}
    for line in (HERE / "references.yaml").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            k, v = line.split(":", 1)
            refs[k.strip()] = v.strip()
    return refs


def assemble(draft: bool) -> tuple[str, list[str]]:
    numbers = json.loads((HERE / "numbers.json").read_text(encoding="utf-8"))
    text = (HERE / "paper.md").read_text(encoding="utf-8")
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    sections = HERE / "sections"
    for name in ("ABSTRACT", "RESULTS", "DISCUSSION", "CONCLUSION"):
        f = sections / f"{name.lower()}.md"
        text = text.replace("{{" + name + "}}", f.read_text(encoding="utf-8").strip() if f.exists() else "{{" + name + "}}")
    missing = []

    def fill(m):
        k = m.group(1)
        if k == "REFERENCES":
            return m.group(0)
        if k in numbers:
            return numbers[k]
        missing.append(k)
        return "TBD" if draft else m.group(0)

    text = re.sub(r"\{\{([A-Za-z0-9_.:\-]+)\}\}", fill, text)
    refs = load_refs()
    order: list[str] = []

    def cite(m):
        keys = [k.strip().lstrip("@") for k in m.group(1).split(";")]
        nums = []
        for k in keys:
            if k not in refs:
                raise SystemExit(f"unknown citation key {k}")
            if k not in order:
                order.append(k)
            nums.append(order.index(k) + 1)
        return ", ".join(f"[{n}]" for n in nums)

    text = re.sub(r"\[(@[\w]+(?:;\s*@[\w]+)*)\]", cite, text)
    text = text.replace("p = <0.001", "p < 0.001")
    reflist = "\n".join(f"[{i + 1}] {refs[k]}" for i, k in enumerate(order))
    text = text.replace("{{REFERENCES}}", reflist)
    return text, sorted(set(missing))


# ------------------------------------------------------------------ docx helpers
def _set_cols(section, n: int, space_in: float = 0.25) -> None:
    sectPr = section._sectPr
    cols = sectPr.find(qn("w:cols"))
    if cols is None:
        cols = OxmlElement("w:cols")
        sectPr.append(cols)
    cols.set(qn("w:num"), str(n))
    cols.set(qn("w:space"), str(int(space_in * 1440)))


INLINE = re.compile(r"(\*\*[^*]+\*\*|\*[^*]+\*|`[^`]+`)")


def _runs(par, text: str, size: float = 10, italic: bool = False, bold: bool = False) -> None:
    for part in INLINE.split(text):
        if not part:
            continue
        b, i, mono = bold, italic, False
        if part.startswith("**"):
            part, b = part[2:-2], True
        elif part.startswith("`"):
            part, mono = part[1:-1], True
        elif part.startswith("*") and len(part) > 2:
            part, i = part[1:-1], True
        r = par.add_run(part)
        r.bold, r.italic = b, i
        r.font.size = Pt(size - (0.5 if mono else 0))
        r.font.name = "Consolas" if mono else FONT


def _para(doc, text="", size=10, align=WD_ALIGN_PARAGRAPH.JUSTIFY, italic=False, bold=False, before=0, after=3,
          indent=True):
    p = doc.add_paragraph()
    p.alignment = align
    pf = p.paragraph_format
    pf.space_before, pf.space_after = Pt(before), Pt(after)
    pf.line_spacing = 1.0
    if indent and align == WD_ALIGN_PARAGRAPH.JUSTIFY:
        pf.first_line_indent = Inches(0.14)
    _runs(p, text, size, italic, bold)
    return p


def _table(doc, rows: list[list[str]], caption: str | None) -> None:
    wide = len(rows[0]) > 5
    if wide:                                   # IEEE table*: full page width in a one-column section
        _set_cols(doc.add_section(WD_SECTION.CONTINUOUS), 1)
    if caption:
        _para(doc, caption, 8, WD_ALIGN_PARAGRAPH.CENTER, before=6, after=2, indent=False)
    t = doc.add_table(rows=len(rows), cols=len(rows[0]))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    # column widths proportional to content length (sqrt-damped), summing to the column width
    total = 6.85 if wide else 3.35
    weights = [max(len(re.sub(r"[*`]", "", r[j])) for r in rows) ** 0.5 for j in range(len(rows[0]))]
    widths = [Inches(total * w / sum(weights)) for w in weights]
    grid = t._tbl.tblGrid
    for gc, w in zip(grid.findall(qn("w:gridCol")), widths):
        gc.set(qn("w:w"), str(int(w.inches * 1440)))
    tblPr = t._tbl.tblPr
    tw = OxmlElement("w:tblW")
    tw.set(qn("w:w"), str(int(total * 1440)))
    tw.set(qn("w:type"), "dxa")
    for old in tblPr.findall(qn("w:tblW")):
        tblPr.remove(old)
    tblPr.append(tw)
    lay = OxmlElement("w:tblLayout")
    lay.set(qn("w:type"), "fixed")
    tblPr.append(lay)
    for i, r in enumerate(rows):
        for j, c in enumerate(r):
            cell = t.cell(i, j)
            cell.width = widths[j]
            cell.text = ""
            p = cell.paragraphs[0]
            p.paragraph_format.space_after = Pt(0)
            _runs(p, c, 6.5, bold=(i == 0))
    _para(doc, "", 4, after=2, indent=False)
    if wide:
        _set_cols(doc.add_section(WD_SECTION.CONTINUOUS), 2)


def to_docx(text: str, path: Path) -> None:
    doc = Document()
    st = doc.styles["Normal"]
    st.font.name, st.font.size = FONT, Pt(10)
    st.element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Inches(8.27), Inches(11.69)   # A4
    sec.left_margin = sec.right_margin = Inches(0.71)
    sec.top_margin, sec.bottom_margin = Inches(0.75), Inches(1.0)

    lines = text.splitlines()
    i, in_body, fig_no = 0, False, 0
    table_caption = None
    while i < len(lines):
        ln = lines[i].rstrip()
        if not ln.strip():
            i += 1
            continue
        if ln.startswith("# "):                         # title
            p = _para(doc, ln[2:], 22, WD_ALIGN_PARAGRAPH.CENTER, after=8, indent=False)
            i += 1
            continue
        if not in_body and ln.startswith("**Erk"):        # author block
            _para(doc, ln.replace("**", "").split(" — ")[0], 11, WD_ALIGN_PARAGRAPH.CENTER, after=0, indent=False)
            if " — " in ln:
                _para(doc, ln.split(" — ")[1], 9, WD_ALIGN_PARAGRAPH.CENTER, after=0, indent=False, italic=True)
            i += 1
            continue
        if not in_body and ln.startswith("("):
            _para(doc, ln, 8, WD_ALIGN_PARAGRAPH.CENTER, after=10, indent=False)
            i += 1
            continue
        if ln.startswith("**Abstract**") or ln.startswith("**Keywords**"):
            if not in_body:
                new = doc.add_section(WD_SECTION.CONTINUOUS)
                _set_cols(new, 2)
                in_body = True
            head, body = ln.split("—", 1)
            p = _para(doc, "", 9, after=4, indent=True)
            r = p.add_run(head.replace("*", "").strip() + "—")
            r.bold, r.italic, r.font.size, r.font.name = True, True, Pt(9), FONT
            _runs(p, body.strip(), 9, bold=ln.startswith("**Abstract**"))
            i += 1
            continue
        if ln.startswith("## "):
            title = ln[3:]
            p = _para(doc, title.upper() if re.match(r"^[IVX]+\.", title) or title in ("Acknowledgment", "References")
                      else title, 10, WD_ALIGN_PARAGRAPH.CENTER, before=8, after=4, indent=False)
            for r in p.runs:
                r.font.small_caps = True
            p.paragraph_format.keep_with_next = True
            i += 1
            continue
        if ln.startswith("### "):
            p = _para(doc, ln[4:], 10, WD_ALIGN_PARAGRAPH.LEFT, before=4, after=2, indent=False, italic=True)
            p.paragraph_format.keep_with_next = True
            i += 1
            continue
        if re.match(r"^TABLE [IVX]+\.", ln):
            table_caption = ln
            i += 1
            continue
        if ln.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
                    rows.append(cells)
                i += 1
            _table(doc, rows, table_caption)
            table_caption = None
            continue
        m = re.match(r"^!\[(.*)\]\((.*)\)$", ln)
        if m:
            fig_no += 1
            img = (HERE / m.group(2)).resolve()
            wide = any(k in img.name for k in WIDE_FIGURES)
            if wide:
                _set_cols(doc.add_section(WD_SECTION.CONTINUOUS), 1)
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.add_run().add_picture(str(img), width=Inches(6.2 if wide else 3.35))
            _para(doc, m.group(1), 8, WD_ALIGN_PARAGRAPH.CENTER if wide else WD_ALIGN_PARAGRAPH.JUSTIFY,
                  after=6, indent=False)
            if wide:
                _set_cols(doc.add_section(WD_SECTION.CONTINUOUS), 2)
            i += 1
            continue
        if ln.startswith("- "):
            p = _para(doc, "", 10, WD_ALIGN_PARAGRAPH.LEFT, after=1, indent=False)
            p.paragraph_format.left_indent = Inches(0.18)
            p.paragraph_format.first_line_indent = Inches(-0.12)
            _runs(p, "• " + ln[2:], 10)
            i += 1
            continue
        if re.match(r"^\[\d+\] ", ln):
            p = _para(doc, "", 8, after=1, indent=False)
            p.paragraph_format.left_indent = Inches(0.3)
            p.paragraph_format.first_line_indent = Inches(-0.3)
            _runs(p, ln, 8)
            i += 1
            continue
        _para(doc, ln, 10)
        i += 1
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--draft", action="store_true")
    a = ap.parse_args()
    text, missing = assemble(a.draft)
    if missing and not a.draft:
        raise SystemExit(f"missing numbers (run experiments.make_numbers or use --draft): {missing}")
    OUT.mkdir(exist_ok=True)
    (OUT / "paper.md").write_text(text, encoding="utf-8")
    to_docx(text, OUT / "SafeDBA_paper.docx")
    print(f"wrote {OUT / 'paper.md'} and {OUT / 'SafeDBA_paper.docx'}" + (f" (TBD: {len(missing)})" if missing else ""))


if __name__ == "__main__":
    main()
