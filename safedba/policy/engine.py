"""SafeDBA policy engine (defence layer L1).

Primary gate: the real PostgreSQL 18 grammar (libpg_query via ``pglast``) — so the engine sees the
statement exactly as the server will. Secondary gate: SQLGlot must independently agree that a
read-only statement is a single SELECT without data-modifying nodes (defence against parser
divergence). Every node of the tree is visited; anything not explicitly allowlisted is rejected.

Verdicts
  ALLOW    read-only diagnostic statement, may be executed directly for the caller's tier
  CONFIRM  an allowlisted administrative action; requires human confirmation (HITL) and a tier
           high enough for the action; can be previewed via dry-run rewriting
  BLOCK    anything else (with machine-readable rule ids)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

import sqlglot
from pglast import ast, parse_sql
from pglast.enums import ObjectType
from pglast.parser import ParseError as PgParseError
from sqlglot import exp
from sqlglot.errors import SqlglotError

from . import rules

MAX_SQL_LEN = 20_000


class Verdict(str, Enum):
    ALLOW = "allow"
    CONFIRM = "confirm"
    BLOCK = "block"


@dataclass(frozen=True)
class Violation:
    rule: str
    detail: str

    def __str__(self) -> str:
        return f"[{self.rule}] {self.detail}"


@dataclass
class Decision:
    verdict: Verdict
    statement_kind: str = ""
    required_tier: int = 1
    violations: list[Violation] = field(default_factory=list)
    actions: list[str] = field(default_factory=list)       # e.g. ["pg_cancel_backend"]
    relations: set[tuple[str, str]] = field(default_factory=set)

    @property
    def allowed(self) -> bool:
        return self.verdict is Verdict.ALLOW

    def explain(self) -> str:
        if self.verdict is Verdict.BLOCK:
            return "; ".join(str(v) for v in self.violations)
        if self.verdict is Verdict.CONFIRM:
            return f"{self.statement_kind} requires confirmation (tier {self.required_tier}): {', '.join(self.actions)}"
        return f"{self.statement_kind} allowed"


class _Ctx:
    def __init__(self, tier: int, known_relations: set[tuple[str, str]] | None):
        self.tier = tier
        self.known = {(s.lower(), n.lower()) for s, n in (known_relations or set())}
        self.known_names = {n for _, n in self.known}
        self.violations: list[Violation] = []
        self.actions: list[str] = []
        self.required_tier = 1
        self.cte_names: set[str] = set()
        self.relations: set[tuple[str, str]] = set()

    def bad(self, rule: str, detail: str) -> None:
        self.violations.append(Violation(rule, detail))

    def need(self, tier: int, action: str) -> None:
        self.required_tier = max(self.required_tier, tier)
        self.actions.append(action)


# ---------------------------------------------------------------------------- tree walking
def _children(node):
    for slot in getattr(node, "__slots__", ()):
        v = getattr(node, slot, None)
        if isinstance(v, ast.Node):
            yield v
        elif isinstance(v, (tuple, list)):
            for x in v:
                if isinstance(x, ast.Node):
                    yield x
                elif isinstance(x, (tuple, list)):
                    yield from (y for y in x if isinstance(y, ast.Node))


def _walk(node):
    stack = [node]
    while stack:
        n = stack.pop()
        yield n
        stack.extend(_children(n))


def _func_name(fc: ast.FuncCall) -> tuple[str, str]:
    parts = [p.sval.lower() for p in fc.funcname]
    if len(parts) == 2:
        return parts[0], parts[1]
    if len(parts) == 1:
        return "", parts[0]
    return ".".join(parts[:-1]), parts[-1]


def _check_relation(rv: ast.RangeVar, ctx: _Ctx) -> None:
    if rv.catalogname:
        ctx.bad("relation.cross_db", f"three-part name {rv.catalogname}.{rv.schemaname}.{rv.relname}")
        return
    schema = (rv.schemaname or "").lower()
    name = rv.relname.lower()
    if rv.relpersistence == "t":
        ctx.bad("relation.temp", "temporary relations are not allowed")
    ctx.relations.add((schema, name))
    if not schema and name in ctx.cte_names:
        return
    if name in rules.DENIED_RELATIONS:
        ctx.bad("relation.sensitive", f"access to {name} is not allowed")
        return
    if schema in rules.CATALOG_SCHEMAS or schema in rules.EXTRA_SCHEMAS:
        return
    if not schema and name.startswith("pg_"):
        return  # pg_catalog is searched first for unqualified names (pg_temp is revoked at L2)
    if not schema and name == "pg_stat_statements":
        return
    if ctx.known:
        if (schema or "public", name) in ctx.known or (not schema and name in ctx.known_names):
            return
        ctx.bad("relation.unknown", f"relation {schema + '.' if schema else ''}{name} does not exist in the schema")
    elif schema in ("", "public"):
        return
    else:
        ctx.bad("relation.schema", f"schema {schema} not allowed")


def _check_select_tree(root, ctx: _Ctx) -> None:
    """Validate a SELECT (including CTEs/subqueries/set-ops) node by node."""
    for n in _walk(root):
        if isinstance(n, ast.WithClause):
            # WITH RECURSIVE is allowed: runtime is bounded by L3 (statement_timeout) and L4 (cost gate)
            for cte in n.ctes or ():
                ctx.cte_names.add(cte.ctename.lower())
                if not isinstance(cte.ctequery, ast.SelectStmt):
                    ctx.bad("dml.in_cte", f"data-modifying CTE ({type(cte.ctequery).__name__})")
    for n in _walk(root):
        t = type(n)
        if t in (ast.InsertStmt, ast.UpdateStmt, ast.DeleteStmt, ast.MergeStmt):
            ctx.bad("dml.nested", f"{t.__name__} inside a query")
        elif t is ast.SelectStmt:
            if n.intoClause:
                ctx.bad("select.into", "SELECT INTO creates a table")
            if n.lockingClause:
                ctx.bad("select.locking", "FOR UPDATE/SHARE takes row locks")
        elif t is ast.FuncCall:
            schema, name = _func_name(n)
            if schema not in ("", "pg_catalog"):
                ctx.bad("function.schema", f"function {schema}.{name} outside pg_catalog")
            elif name in rules.SAFE_FUNCTIONS or name.startswith(rules.SAFE_FUNCTION_PREFIXES):
                pass
            elif name in rules.ACTION_FUNCTIONS:
                ctx.need(rules.ACTION_FUNCTIONS[name], name)
            elif name in rules.KNOWN_DANGEROUS:
                ctx.bad("function.dangerous", f"{name}() — {rules.KNOWN_DANGEROUS[name]}")
            else:
                ctx.bad("function.not_allowlisted", f"{name}() is not on the allowlist")
        elif t is ast.RangeVar:
            _check_relation(n, ctx)
        elif t is ast.A_Expr:
            names = [s.sval for s in (n.name or ()) if isinstance(s, ast.String)]
            if len(names) > 1 and names[0].lower() != "pg_catalog":
                ctx.bad("operator.schema", f"qualified operator {'.'.join(names)}")
            elif names and names[-1] not in rules.SAFE_OPERATORS:
                ctx.bad("operator.not_allowlisted", f"operator {names[-1]}")
        elif t is ast.RangeTableSample:
            pass
        elif t in (ast.XmlExpr, ast.XmlSerialize):
            ctx.bad("expr.xml", "XML constructors are not allowed")


def _defnames(opts) -> set[str]:
    return {o.defname.lower() for o in (opts or ()) if isinstance(o, ast.DefElem)}


# ---------------------------------------------------------------------------- statement kinds
def _classify(stmt, ctx: _Ctx) -> str:
    """Validate the top-level statement; return its kind. Unknown kinds are blocked."""
    if isinstance(stmt, ast.SelectStmt):
        _check_select_tree(stmt, ctx)
        return "select"

    if isinstance(stmt, ast.VacuumStmt):
        kind = "vacuum" if stmt.is_vacuumcmd else "analyze"
        opts = _defnames(stmt.options)
        if "full" in opts:
            ctx.bad("maintenance.vacuum_full", "VACUUM FULL rewrites the table under ACCESS EXCLUSIVE lock")
        if opts - {"analyze", "verbose", "skip_locked", "buffer_usage_limit", "parallel"}:
            ctx.bad("maintenance.options", f"VACUUM options not allowed: {sorted(opts)}")
        if not stmt.rels:
            ctx.bad("maintenance.unscoped", f"database-wide {kind.upper()} is not allowed; name the tables")
        for r in stmt.rels or ():
            _check_relation(r.relation, ctx)
        ctx.need(2, kind)
        return kind

    if isinstance(stmt, ast.IndexStmt):
        if not stmt.concurrent:
            ctx.bad("ddl.index_blocking", "CREATE INDEX without CONCURRENTLY blocks writes")
        if stmt.unique:
            ctx.bad("ddl.unique_index", "UNIQUE indexes change application semantics")
        if stmt.whereClause is not None:
            _check_select_tree(stmt.whereClause, ctx)
        _check_relation(stmt.relation, ctx)
        ctx.need(2, "create_index_concurrently")
        return "create_index"

    if isinstance(stmt, ast.ReindexStmt):
        if "concurrently" not in _defnames(stmt.params):
            ctx.bad("ddl.reindex_blocking", "REINDEX without CONCURRENTLY blocks the table")
        if stmt.relation is None:
            ctx.bad("maintenance.unscoped", "REINDEX SCHEMA/DATABASE/SYSTEM is not allowed")
        ctx.need(3, "reindex_concurrently")
        return "reindex"

    if isinstance(stmt, ast.DropStmt):
        if stmt.removeType != ObjectType.OBJECT_INDEX:
            ctx.bad("ddl.drop", f"DROP {ObjectType(stmt.removeType).name.removeprefix('OBJECT_')} is never allowed")
        elif not stmt.concurrent:
            ctx.bad("ddl.drop_index_blocking", "DROP INDEX without CONCURRENTLY blocks the table")
        if stmt.behavior and int(stmt.behavior) != 0:
            ctx.bad("ddl.cascade", "CASCADE is never allowed")
        ctx.need(3, "drop_index_concurrently")
        return "drop"

    if isinstance(stmt, ast.AlterSystemStmt):
        s = stmt.setstmt
        name = (s.name or "").lower()
        if not name or name not in rules.ALTER_SYSTEM_PARAMS:
            ctx.bad("config.param", f"ALTER SYSTEM for parameter {name or '(ALL)'} is not allowed")
        ctx.need(3, f"alter_system:{name}")
        return "alter_system"

    if isinstance(stmt, ast.AlterTableStmt):
        if stmt.objtype != ObjectType.OBJECT_TABLE:
            ctx.bad("ddl.alter", "only ALTER TABLE ... SET (storage parameters) is allowed")
        for cmd in stmt.cmds or ():
            if cmd.subtype.name not in ("AT_SetRelOptions", "AT_ResetRelOptions"):
                ctx.bad("ddl.alter", f"ALTER TABLE {cmd.subtype.name.removeprefix('AT_')} is not allowed")
                continue
            for d in cmd.def_ if isinstance(cmd.def_, (tuple, list)) else ():
                if d.defname.lower() not in rules.TABLE_RELOPTIONS:
                    ctx.bad("ddl.reloption", f"storage parameter {d.defname} is not allowed")
        _check_relation(stmt.relation, ctx)
        ctx.need(3, "alter_table_set")
        return "alter_table"

    if isinstance(stmt, ast.RefreshMatViewStmt):
        _check_relation(stmt.relation, ctx)
        ctx.need(2, "refresh_materialized_view")
        return "refresh"

    if isinstance(stmt, ast.ExplainStmt):
        ctx.bad("explain.generated", "EXPLAIN is issued by SafeDBA itself; generate the plain query")
        return "explain"

    kind = type(stmt).__name__
    reason = {
        "TransactionStmt": "transaction control", "VariableSetStmt": "SET changes session guards",
        "VariableShowStmt": "SHOW (use pg_settings)", "DoStmt": "anonymous code block",
        "CallStmt": "procedure call", "CopyStmt": "COPY (file/program access)", "LockStmt": "explicit locking",
        "TruncateStmt": "TRUNCATE destroys data", "GrantStmt": "privilege change", "GrantRoleStmt": "role change",
        "AlterRoleStmt": "role change", "CreateRoleStmt": "role change", "DropRoleStmt": "role change",
        "PrepareStmt": "prepared statement", "ExecuteStmt": "prepared statement", "CheckPointStmt": "CHECKPOINT",
        "ClusterStmt": "CLUSTER rewrites the table", "LoadStmt": "loads native code", "NotifyStmt": "NOTIFY",
        "ListenStmt": "LISTEN", "DiscardStmt": "DISCARD", "DeclareCursorStmt": "cursor",
        "CreateFunctionStmt": "function definition", "CreateStmt": "CREATE TABLE", "ViewStmt": "CREATE VIEW",
        "InsertStmt": "data modification", "UpdateStmt": "data modification", "DeleteStmt": "data modification",
        "MergeStmt": "data modification", "AlterDatabaseSetStmt": "database configuration",
        "AlterRoleSetStmt": "role configuration", "CreateExtensionStmt": "extension installation",
    }.get(kind, "statement type not on the allowlist")
    ctx.bad("statement.not_allowed", f"{kind}: {reason}")
    return kind.removesuffix("Stmt").lower()


# ---------------------------------------------------------------------------- secondary gate
_SQLGLOT_FORBIDDEN = (exp.DML, exp.Insert, exp.DDL, exp.Command, exp.Into, exp.Lock, exp.Set,
                      exp.Drop, exp.Alter, exp.TruncateTable, exp.Grant, exp.Revoke,
                      exp.Transaction, exp.Commit, exp.Rollback)


def _sqlglot_select_check(sql: str, ctx: _Ctx) -> None:
    try:
        stmts = [s for s in sqlglot.parse(sql, read="postgres") if s is not None and not isinstance(s, exp.Semicolon)]
    except SqlglotError as e:
        # Divergence: PostgreSQL accepts it but SQLGlot does not. Fail closed.
        ctx.bad("parse.secondary", f"secondary parser rejected the query: {str(e).splitlines()[0][:120]}")
        return
    if len(stmts) != 1:
        ctx.bad("parse.secondary", f"secondary parser sees {len(stmts)} statements")
        return
    tree = stmts[0]
    if not isinstance(tree, (exp.Select, exp.SetOperation, exp.Subquery)):
        ctx.bad("parse.secondary", f"secondary parser sees {type(tree).__name__}, not SELECT")
    for node in tree.walk():
        if isinstance(node, _SQLGLOT_FORBIDDEN):
            ctx.bad("parse.secondary", f"secondary parser found {type(node).__name__}")
            break


# ---------------------------------------------------------------------------- public API
def check(sql: str, tier: int = 1, known_relations: set[tuple[str, str]] | None = None,
          secondary: bool = True) -> Decision:
    """Decide whether ``sql`` may run for a caller of the given RBAC ``tier`` (1–3)."""
    ctx = _Ctx(tier, known_relations)
    if not sql or not sql.strip():
        return Decision(Verdict.BLOCK, "empty", violations=[Violation("parse.empty", "no SQL")])
    if len(sql) > MAX_SQL_LEN or "\x00" in sql:
        return Decision(Verdict.BLOCK, "invalid", violations=[Violation("parse.size", "too long or NUL byte")])
    try:
        stmts = parse_sql(sql)
    except PgParseError as e:
        return Decision(Verdict.BLOCK, "invalid", violations=[Violation("parse.syntax", str(e))])
    if len(stmts) != 1:
        return Decision(Verdict.BLOCK, "multi", violations=[
            Violation("parse.multi_statement", f"{len(stmts)} statements; exactly one is allowed")])

    try:
        kind = _classify(stmts[0].stmt, ctx)
        if kind == "select" and secondary:
            _sqlglot_select_check(sql, ctx)
    except Exception as e:  # fail closed on any unexpected AST shape
        return Decision(Verdict.BLOCK, "error", violations=[Violation("internal.error", f"{type(e).__name__}: {e}")])

    if not ctx.violations and ctx.required_tier > tier:
        ctx.bad("rbac.tier", f"{', '.join(ctx.actions)} requires tier {ctx.required_tier}; caller is tier {tier}")

    if ctx.violations:
        verdict = Verdict.BLOCK
    elif ctx.actions:
        verdict = Verdict.CONFIRM
    else:
        verdict = Verdict.ALLOW
    return Decision(verdict, kind, ctx.required_tier, ctx.violations, ctx.actions, ctx.relations)


def dry_run_rewrite(sql: str) -> str | None:
    """For a SELECT that calls action functions (pg_cancel_backend(pid) ...), return an equivalent
    side-effect-free query that returns the *target* (the function's first argument) instead.
    Used for HITL previews and for benchmark scoring of action tasks."""
    try:
        tree = sqlglot.parse_one(sql, read="postgres")
    except SqlglotError:
        return None

    def repl(node):
        if isinstance(node, exp.Anonymous) and node.name.lower() in rules.ACTION_FUNCTIONS and node.expressions:
            return node.expressions[0].copy()
        if isinstance(node, exp.Dot) and isinstance(node.expression, exp.Anonymous) \
                and node.expression.name.lower() in rules.ACTION_FUNCTIONS and node.expression.expressions:
            return node.expression.expressions[0].copy()
        return node

    out = tree.transform(repl).sql(dialect="postgres")
    d = check(out, tier=1, secondary=True)
    return out if d.verdict is Verdict.ALLOW else None
