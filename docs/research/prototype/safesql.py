"""SafeDBA read-only SQL validator prototype (sqlglot primary + pglast cross-check)."""
import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError  # base of ParseError AND TokenError

MAX_LEN = 20_000
# --- allowlists (illustrative, keep small and explicit) ---
ALLOWED_RELATIONS = {  # (schema, name); schema '' = unqualified (pg_catalog is always searched first)
    *{(s, n) for s in ("", "pg_catalog") for n in (
        "pg_stat_activity", "pg_locks", "pg_stat_user_tables", "pg_stat_user_indexes",
        "pg_statio_user_tables", "pg_stat_database", "pg_stat_io", "pg_stat_checkpointer",
        "pg_stat_bgwriter", "pg_stat_wal", "pg_settings", "pg_index", "pg_class", "pg_namespace",
        "pg_stat_progress_vacuum", "pg_stat_progress_create_index", "pg_replication_slots",
        "pg_stat_replication", "pg_roles", "pg_database", "pg_indexes", "pg_tables")},
    ("", "pg_stat_statements"), ("public", "pg_stat_statements"),
}
# Anonymous (unknown-to-sqlglot) functions, by exact lower-case PG name.
ALLOWED_ANON_FUNCS = {
    "pg_blocking_pids", "pg_size_pretty", "pg_total_relation_size", "pg_relation_size",
    "pg_indexes_size", "pg_table_size", "age", "pg_get_indexdef", "format_type", "pg_get_userbyid",
    "to_char", "date_part", "justify_interval", "array_length", "pg_backend_pid", "nullif",
    "pg_database_size", "cardinality",
}
# sqlglot "known" function classes (sqlglot normalises names: string_agg->GroupConcat,
# date_trunc->TimestampTrunc, now()->CurrentTimestamp), so allowlist by CLASS, not by name.
ALLOWED_FUNC_CLASSES = (
    exp.Count, exp.Sum, exp.Avg, exp.Min, exp.Max, exp.Coalesce, exp.Upper, exp.Lower,
    exp.Length, exp.Round, exp.Cast, exp.TryCast, exp.CurrentTimestamp, exp.CurrentDate,
    exp.TimestampTrunc, exp.GroupConcat, exp.ArrayAgg, exp.Greatest, exp.Least, exp.Abs,
    exp.Extract, exp.Case, exp.If, exp.Div, exp.Substring, exp.Concat, exp.RowNumber,
)
# Node types that must never appear anywhere in the tree.
FORBIDDEN_NODES = (
    exp.DML, exp.Insert, exp.DDL, exp.Command, exp.Into, exp.Lock, exp.Set, exp.Drop, exp.Alter,
    exp.TruncateTable, exp.Grant, exp.Revoke, exp.Transaction, exp.Commit, exp.Rollback,
    exp.Analyze, exp.Comment, exp.Operator, exp.UserDefinedFunction, exp.Execute,
)
TOP_LEVEL_OK = (exp.Select, exp.SetOperation)


class Rejected(Exception):
    pass


def _func_name(f: exp.Func, cte_names: set) -> str:
    """Return the allow-listed identity of a function node or raise."""
    if isinstance(f, exp.Anonymous):
        ident = f.this if isinstance(f.this, exp.Identifier) else None
        raw = f.name
        if ident is not None and ident.quoted and raw != raw.lower():
            raise Rejected(f"quoted mixed-case function name {raw!r}")
        name = raw.lower()
        if isinstance(f.parent, exp.Dot):  # schema-qualified call: schema.func(...)
            schema = f.parent.this.name.lower() if f.parent.this else ""
            if schema != "pg_catalog":
                raise Rejected(f"function schema {schema!r} not allowed")
        if name not in ALLOWED_ANON_FUNCS:
            raise Rejected(f"function {name!r} not allowlisted")
        return name
    if isinstance(f, ALLOWED_FUNC_CLASSES):
        return type(f).__name__
    raise Rejected(f"function class {type(f).__name__} ({f.sql('postgres')[:40]}) not allowlisted")


def validate_sqlglot(sql: str) -> exp.Expression:
    if len(sql) > MAX_LEN or "\x00" in sql:
        raise Rejected("too long / NUL byte")
    try:
        stmts = [s for s in sqlglot.parse(sql, read="postgres") if s is not None
                 and not isinstance(s, exp.Semicolon)]
    except SqlglotError as e:  # TokenError e.g. for unterminated /* comment
        raise Rejected(f"parse error: {str(e).splitlines()[0][:80]}")
    if len(stmts) != 1:
        raise Rejected(f"expected exactly 1 statement, got {len(stmts)}")
    tree = stmts[0]
    if not isinstance(tree, TOP_LEVEL_OK):
        raise Rejected(f"top-level {type(tree).__name__} not allowed")
    cte_names = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    for node in tree.walk():
        if isinstance(node, exp.With) and node.args.get("recursive"):
            raise Rejected("WITH RECURSIVE not allowed (runaway risk)")
        if isinstance(node, FORBIDDEN_NODES):
            raise Rejected(f"forbidden node {type(node).__name__}")
        if isinstance(node, exp.Func):
            _func_name(node, cte_names)
        elif isinstance(node, exp.Table) and isinstance(node.this, exp.Identifier):
            key = (node.db.lower(), node.name.lower())
            if node.catalog:
                raise Rejected("3-part name")
            if node.this.quoted and node.name != node.name.lower():
                raise Rejected(f"quoted mixed-case relation {node.name!r}")
            if key not in ALLOWED_RELATIONS and not (key[0] == "" and key[1] in cte_names):
                raise Rejected(f"relation {key} not allowlisted")
        elif isinstance(node, exp.Table) and node.this is not None and not isinstance(node.this, exp.Func):
            raise Rejected(f"unexpected FROM item {type(node.this).__name__}")
    return tree


# --- secondary defence: real PostgreSQL 18 grammar via pglast/libpg_query ---
def validate_pglast(sql: str) -> None:
    from pglast import parse_sql, ast
    from pglast.parser import ParseError as PgParseError
    from pglast.visitors import Visitor
    try:
        raw = parse_sql(sql)
    except PgParseError as e:
        raise Rejected(f"pg parse error: {e}")
    if len(raw) != 1 or not isinstance(raw[0].stmt, ast.SelectStmt):
        raise Rejected(f"pg: statements={[type(r.stmt).__name__ for r in raw]}")
    bad = []

    class V(Visitor):
        def visit(self, ancestors, node):
            if isinstance(node, (ast.InsertStmt, ast.UpdateStmt, ast.DeleteStmt, ast.MergeStmt)):
                bad.append(type(node).__name__)
            elif isinstance(node, ast.SelectStmt) and (node.intoClause or node.lockingClause):
                bad.append("SELECT INTO / FOR UPDATE")
            elif isinstance(node, ast.FuncCall):
                parts = [s.sval for s in node.funcname]
                if len(parts) == 2 and parts[0] == "pg_catalog":
                    parts = parts[1:]
                if len(parts) != 1 or parts[0] not in PG_FUNCS_OK:
                    bad.append(f"func {'.'.join(parts)}")
    V()(raw)
    if bad:
        raise Rejected("pg: " + ", ".join(bad))


PG_FUNCS_OK = ALLOWED_ANON_FUNCS | {
    "count", "sum", "avg", "min", "max", "upper", "lower", "length", "round", "now",
    "date_trunc", "string_agg", "array_agg", "greatest", "least", "abs", "substring", "concat",
    "row_number"}  # note: coalesce/greatest/least/CASE/CAST/EXTRACT are not FuncCall nodes in PG


def validate(sql: str) -> str:
    """Both parsers must accept. Returns 'OK' or raises Rejected."""
    validate_sqlglot(sql)
    validate_pglast(sql)
    return "OK"
