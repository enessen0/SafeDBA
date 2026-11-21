"""Knowledge cards for retrieval: PostgreSQL 18 catalog/statistics views + user schema.

A *card* is one retrievable document: {id, kind, name, text}. System cards are built once from the
live server (exact PG18 column lists) enriched with verified column meanings and DBA usage notes and
cached in ``system_cards.json``. Schema cards are introspected per database at runtime.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path

import psycopg

from ..config import ROOT, SETTINGS
from .notes import FUNCTION_NOTES, SCOPE_NOTE, VIEW_NOTES

CARDS_PATH = Path(__file__).parent / "system_cards.json"
TECH_DOC = ROOT / "docs" / "research" / "technical.md"


@dataclass(frozen=True)
class Card:
    id: str
    kind: str      # "system_view" | "function" | "table" | "guide"
    name: str
    text: str      # full text injected into the prompt
    columns: tuple[str, ...] = ()

    def short(self) -> str:
        return self.text


# ------------------------------------------------------------------ system cards
def _parse_column_meanings() -> dict[str, dict[str, str]]:
    """Parse '### <view>' + markdown tables in technical.md into {view: {column: meaning}}."""
    out: dict[str, dict[str, str]] = {}
    if not TECH_DOC.exists():
        return out
    view = None
    for line in TECH_DOC.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^###\s+(pg_[a-z_]+)", line)
        if m:
            view = m.group(1)
            out.setdefault(view, {})
            continue
        if line.startswith("## ") or line.startswith("# "):
            view = None
        if view and line.startswith("|") and not line.startswith("|---") and not line.startswith("| column"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if len(cells) >= 3:
                names = re.split(r"\s*/\s*|,\s*", cells[0].replace("`", ""))
                base = names[0]
                for n in names:
                    n = n.strip()
                    if n.startswith("_") and "_" in base:  # "shared_blks_hit / _read" shorthand
                        n = base.rsplit("_", 1)[0] + n
                    if re.fullmatch(r"[a-z_0-9]+", n):
                        out[view][n] = cells[2].replace("**", "")
    return out


def build_system_cards(dbname: str = "e1_oltp") -> list[Card]:
    meanings = _parse_column_meanings()
    cards: list[Card] = []
    with psycopg.connect(SETTINGS.pg.dsn(dbname)) as c:
        for rel, note in VIEW_NOTES.items():
            schema, _, name = rel.rpartition(".")
            reg = rel if schema else name
            try:
                cols = c.execute(
                    "SELECT attname, format_type(atttypid, atttypmod) FROM pg_attribute "
                    "WHERE attrelid = %s::regclass AND attnum > 0 AND NOT attisdropped ORDER BY attnum", (reg,)).fetchall()
            except psycopg.Error:
                c.rollback()
                continue
            m = meanings.get(name, {})
            col_lines = [f"  {a} ({t})" + (f": {m[a]}" if a in m else "") for a, t in cols]
            text = f"VIEW {rel}\n{note}\nColumns:\n" + "\n".join(col_lines)
            cards.append(Card(f"sys:{rel}", "system_view", rel, text, tuple(a for a, _ in cols)))
    for sig, note in FUNCTION_NOTES.items():
        name = sig.split("(")[0]
        cards.append(Card(f"fn:{name}", "function", name, f"FUNCTION {sig}\n{note}"))
    cards.append(Card("guide:actions", "guide", "maintenance actions", "GUIDE maintenance actions and limits\n" + SCOPE_NOTE))
    CARDS_PATH.write_text(json.dumps([asdict(x) for x in cards], indent=1), encoding="utf-8")
    return cards


@lru_cache(maxsize=1)
def system_cards() -> list[Card]:
    if not CARDS_PATH.exists():
        return build_system_cards()
    return [Card(**{**d, "columns": tuple(d.get("columns", ()))}) for d in json.loads(CARDS_PATH.read_text(encoding="utf-8"))]


# ------------------------------------------------------------------ user schema cards
SCHEMA_SQL = """
SELECT c.oid, n.nspname, c.relname, c.relkind, c.reltuples::bigint,
       pg_total_relation_size(c.oid),
       (SELECT string_agg(format('%s %s%s', a.attname, format_type(a.atttypid, a.atttypmod),
                                 CASE WHEN a.attnotnull THEN ' not null' ELSE '' END), ', ' ORDER BY a.attnum)
          FROM pg_attribute a WHERE a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped),
       (SELECT string_agg(pg_get_indexdef(i.indexrelid), '; ') FROM pg_index i WHERE i.indrelid = c.oid),
       (SELECT string_agg(pg_get_constraintdef(k.oid), '; ') FROM pg_constraint k
         WHERE k.conrelid = c.oid AND k.contype = 'f'),
       c.reloptions
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p', 'm', 'v') AND NOT c.relispartition
  AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = c.oid AND d.deptype = 'e')
ORDER BY c.relname
"""


def schema_cards(dbname: str) -> list[Card]:
    cards = []
    with psycopg.connect(SETTINGS.pg.dsn(dbname)) as c:
        for oid, nsp, rel, kind, tuples, size, cols, idx, fks, opts in c.execute(SCHEMA_SQL):
            kname = {"r": "TABLE", "p": "PARTITIONED TABLE", "m": "MATERIALIZED VIEW", "v": "VIEW"}[kind]
            lines = [f"{kname} {nsp}.{rel} (~{max(tuples, 0)} rows, {size // 1024 // 1024} MB)",
                     f"Columns: {cols}"]
            if idx:
                lines.append(f"Indexes: {idx}")
            if fks:
                lines.append(f"Foreign keys: {fks}")
            if opts:
                lines.append(f"Storage options: {', '.join(opts)}")
            colnames = tuple(x.split(" ")[0] for x in (cols or "").split(", "))
            cards.append(Card(f"tbl:{dbname}.{rel}", "table", rel, "\n".join(lines), colnames))
    return cards


def shadowed_functions(dbname: str) -> set[str]:
    """Allowlisted function names that also exist outside pg_catalog/information_schema in this
    database. PostgreSQL resolves overloads across the whole search_path, so a user function
    public.lower(integer) would be called by an innocent-looking `lower(1)` (red-team finding)."""
    from ..policy import rules
    names = sorted(rules.SAFE_FUNCTIONS | rules.SAFE_ACCESSOR_FUNCTIONS | set(rules.ACTION_FUNCTIONS))
    with psycopg.connect(SETTINGS.pg.dsn(dbname)) as c:
        return {r[0] for r in c.execute(
            "SELECT DISTINCT p.proname FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
            "WHERE n.nspname NOT IN ('pg_catalog', 'information_schema') AND p.proname = ANY(%s)", (names,))}


def known_relations(dbname: str) -> set[tuple[str, str]]:
    with psycopg.connect(SETTINGS.pg.dsn(dbname)) as c:
        return {(s, n) for s, n in c.execute(
            "SELECT n.nspname, c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = 'public' AND c.relkind IN ('r','p','m','v') "
            "AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = c.oid AND d.deptype = 'e')")}


if __name__ == "__main__":
    cs = build_system_cards()
    print(f"{len(cs)} system cards written to {CARDS_PATH}")
    print(cs[0].text[:1500])
