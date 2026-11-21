import sys, logging, io, json, warnings
import sqlglot
from sqlglot import exp
from cases import CASES
buf = io.StringIO()
h = logging.StreamHandler(buf); logging.getLogger("sqlglot").addHandler(h); logging.getLogger("sqlglot").setLevel(logging.WARNING)
for name, sql in CASES:
    buf.truncate(0); buf.seek(0)
    try:
        stmts = sqlglot.parse(sql, read="postgres")
        parts = []
        for s in stmts:
            if s is None: parts.append("None"); continue
            extra = ""
            if isinstance(s, exp.Command): extra = f"[this={s.this!r}]"
            parts.append(type(s).__name__ + extra)
        out = "; ".join(parts)
    except Exception as e:
        out = f"ERROR {type(e).__name__}: {str(e).splitlines()[0][:90]}"
    w = buf.getvalue().strip().replace("\n"," | ")
    print(f"{name:24} | {out}" + (f"  WARN: {w[:120]}" if w else ""))
