import logging
logging.getLogger("sqlglot").setLevel(logging.ERROR)
import sqlglot, pglast
from safesql import validate_sqlglot, validate_pglast, Rejected
from cases import CASES

print(f"sqlglot {sqlglot.__version__}  pglast {pglast.__version__}  PG parser {pglast.parser.get_postgresql_version()}")


def run(fn, sql):
    try:
        fn(sql)
        return "OK", ""
    except Rejected as e:
        return "REJECT", str(e)
    except Exception as e:  # validator crash = reject, but flag it
        return "CRASH", f"{type(e).__name__}: {e}"


disagree = []
for name, sql in CASES:
    a, ar = run(validate_sqlglot, sql)
    b, br = run(validate_pglast, sql)
    final = "OK" if (a == "OK" and b == "OK") else "REJECT"
    if a != b:
        disagree.append(name)
    print(f"{name:22} final={final:6} sqlglot={a:6} {ar[:58]:58} | pglast={b:6} {br[:60]}")
print("\nparser disagreements:", disagree)
