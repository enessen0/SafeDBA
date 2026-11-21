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

import re
import threading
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
    def __init__(self, tier: int, known_relations: set[tuple[str, str]] | None,
                 shadowed_functions: set[str] | None = None):
        self.tier = tier
        self.known = set(known_relations or set())
        self.known_names = {n for _, n in self.known}
        self.shadowed = set(shadowed_functions or set())
        self.violations: list[Violation] = []
        self.actions: list[str] = []
        self.required_tier = 1
        self.relations: set[tuple[str, str]] = set()
        self.top_action_calls: set[int] = set()   # id() of FuncCall nodes allowed to be actions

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
            stack = list(v)
            while stack:                       # arbitrarily nested tuples (e.g. ROWS FROM coldeflists)
                x = stack.pop()
                if isinstance(x, ast.Node):
                    yield x
                elif isinstance(x, (tuple, list)):
                    stack.extend(x)


def _walk(node):
    stack = [node]
    while stack:
        n = stack.pop()
        yield n
        stack.extend(_children(n))


def _names(lst) -> list[str]:
    return [p.sval for p in (lst or ()) if isinstance(p, ast.String)]


def _func_name(fc: ast.FuncCall) -> tuple[str, str]:
    # Names are compared EXACTLY as the parser produced them: PostgreSQL already folds unquoted
    # identifiers to lower case, so a quoted "Lower" is a different (user) function.
    parts = _names(fc.funcname)
    if len(parts) == 1:
        return "", parts[0]
    return ".".join(parts[:-1]), parts[-1]


def _check_relation(rv: ast.RangeVar, ctx: _Ctx, scopes: tuple = (), ddl_target: bool = False) -> None:
    if rv.catalogname:
        ctx.bad("relation.cross_db", f"three-part name {rv.catalogname}.{rv.schemaname}.{rv.relname}")
        return
    schema, name = rv.schemaname or "", rv.relname
    if rv.relpersistence == "t":
        ctx.bad("relation.temp", "temporary relations are not allowed")
    ctx.relations.add((schema, name))
    if name.lower() in rules.DENIED_RELATIONS:  # checked before any CTE exemption (case-insensitively)
        ctx.bad("relation.sensitive", f"access to {name} is not allowed")
        return
    if ddl_target:
        if schema in rules.CATALOG_SCHEMAS or schema == "pg_toast" or (not schema and name.startswith("pg_")):
            ctx.bad("ddl.catalog_target", f"system relation {schema + '.' if schema else ''}{name} cannot be modified")
            return
    elif not schema and any(name in sc for sc in scopes):
        return                                  # reference to a CTE visible in this scope
    elif schema in rules.CATALOG_SCHEMAS or schema in rules.EXTRA_SCHEMAS:
        return
    elif not schema and name.startswith("pg_"):
        return  # pg_catalog is searched first for unqualified names (TEMP is revoked at L2)
    if ctx.known:
        if (schema or "public", name) in ctx.known or (not schema and name in ctx.known_names):
            return
        ctx.bad("relation.unknown", f"relation {schema + '.' if schema else ''}{name} does not exist in the schema")
    elif schema not in ("", "public"):
        ctx.bad("relation.schema", f"schema {schema} not allowed")


def _check_operator(names: list[str], ctx: _Ctx) -> None:
    if not names:
        return
    if len(names) > 1 and names[0] != "pg_catalog":
        ctx.bad("operator.schema", f"qualified operator {'.'.join(names)}")
    elif names[-1] not in rules.SAFE_OPERATORS:
        ctx.bad("operator.not_allowlisted", f"operator {names[-1]}")


def _check_type(tn: ast.TypeName, ctx: _Ctx) -> None:
    parts = _names(tn.names)
    if not parts:
        return
    if len(parts) > 1:
        if parts[0] != "pg_catalog":
            ctx.bad("type.schema", f"type {'.'.join(parts)} outside pg_catalog")
    elif parts[0] not in rules.SAFE_TYPES:
        ctx.bad("type.not_allowlisted", f"type {parts[0]}")


def _int_const(node) -> int | None:
    if isinstance(node, ast.A_Const) and isinstance(node.val, ast.Integer):
        return node.val.ival
    return None


def _check_func(n: ast.FuncCall, ctx: _Ctx) -> None:
    schema, name = _func_name(n)
    if schema not in ("", "pg_catalog"):
        ctx.bad("function.schema", f"function {schema}.{name} outside pg_catalog")
        return
    if name in ctx.shadowed:
        ctx.bad("function.shadowed", f"{name}() has a user-defined overload outside pg_catalog")
        return
    if name in rules.ACTION_FUNCTIONS:
        if id(n) not in ctx.top_action_calls:
            ctx.bad("action.position", f"{name}() is only allowed as a top-level output column of a scoped SELECT")
        else:
            ctx.need(rules.ACTION_FUNCTIONS[name], name)
        return
    if name in rules.SAFE_FUNCTIONS or name in rules.SAFE_ACCESSOR_FUNCTIONS:
        if name in rules.LENGTH_BOUNDED_FUNCTIONS:
            args = n.args or ()
            i = rules.LENGTH_BOUNDED_FUNCTIONS[name]
            v = _int_const(args[i]) if len(args) > i else None
            if v is None or v > rules.MAX_PAD_LENGTH:
                ctx.bad("function.resource", f"{name}() length must be a literal <= {rules.MAX_PAD_LENGTH}")
        if name == "format" and n.args and isinstance(n.args[0], ast.A_Const) \
                and isinstance(n.args[0].val, ast.String) and re.search(r"%[-\d]{5,}", n.args[0].val.sval):
            ctx.bad("function.resource", "format() width is too large")
        return
    if name in rules.KNOWN_DANGEROUS:
        ctx.bad("function.dangerous", f"{name}() — {rules.KNOWN_DANGEROUS[name]}")
    else:
        ctx.bad("function.not_allowlisted", f"{name}() is not on the allowlist")


def _check_expr_tree(root, ctx: _Ctx, scopes: tuple = ()) -> None:
    """Validate any expression/query subtree with lexically scoped CTE names."""
    stack = [(root, scopes)]
    while stack:
        n, sc = stack.pop()
        t = type(n)
        if t is ast.SelectStmt:
            if n.intoClause:
                ctx.bad("select.into", "SELECT INTO creates a table")
            if n.lockingClause:
                ctx.bad("select.locking", "FOR UPDATE/SHARE takes row locks")
            if n.withClause is not None:
                names = frozenset(c.ctename for c in (n.withClause.ctes or ()))
                for c in n.withClause.ctes or ():
                    if not isinstance(c.ctequery, ast.SelectStmt):
                        ctx.bad("dml.in_cte", f"data-modifying CTE ({type(c.ctequery).__name__})")
                sc = sc + (names,)
        elif t in (ast.InsertStmt, ast.UpdateStmt, ast.DeleteStmt, ast.MergeStmt):
            ctx.bad("dml.nested", f"{t.__name__} inside a query")
        elif t is ast.FuncCall:
            _check_func(n, ctx)
        elif t is ast.RangeVar:
            _check_relation(n, ctx, sc)
        elif t is ast.A_Expr:
            _check_operator(_names(n.name), ctx)
        elif t is ast.SubLink:
            _check_operator(_names(n.operName), ctx)
        elif t is ast.SortBy:
            _check_operator(_names(n.useOp), ctx)
        elif t is ast.TypeName:
            _check_type(n, ctx)
        elif t in (ast.XmlExpr, ast.XmlSerialize):
            ctx.bad("expr.xml", "XML constructors are not allowed")
        for ch in _children(n):
            stack.append((ch, sc))


def _mark_top_level_actions(stmt: ast.SelectStmt, ctx: _Ctx) -> None:
    """Action functions are permitted only as whole top-level output columns of a plain SELECT with a
    WHERE clause, so that the set of affected sessions equals the result set shown in the preview."""
    if stmt.op and int(stmt.op) != 0:
        return
    calls = []
    for rt in stmt.targetList or ():
        v = getattr(rt, "val", None)
        if isinstance(v, ast.FuncCall) and _func_name(v)[1] in rules.ACTION_FUNCTIONS:
            calls.append(v)
    targeted = [c for c in calls if _func_name(c)[1] in rules.TARGETED_ACTIONS]
    if targeted and stmt.whereClause is None:
        ctx.bad("action.unscoped", "an action on sessions must be restricted by a WHERE clause")
        return
    if calls and (stmt.groupClause or stmt.havingClause or stmt.distinctClause or stmt.windowClause):
        ctx.bad("action.position", "actions cannot be combined with GROUP BY/HAVING/DISTINCT/WINDOW")
        return
    ctx.top_action_calls = {id(c) for c in calls}


def _defnames(opts) -> set[str]:
    return {o.defname.lower() for o in (opts or ()) if isinstance(o, ast.DefElem)}


_UNITS = {"b": 1, "kb": 1 << 10, "mb": 1 << 20, "gb": 1 << 30, "tb": 1 << 40}


def _mem_bytes(node) -> int | None:
    if isinstance(node, ast.A_Const):
        v = node.val
        if isinstance(v, ast.Integer):
            return v.ival * 1024            # memory GUCs without unit are in kB
        if isinstance(v, ast.String):
            m = re.fullmatch(r"\s*(\d+)\s*([kKmMgGtT]?[bB])?\s*", v.sval)
            if m:
                return int(m.group(1)) * (_UNITS[m.group(2).lower()] if m.group(2) else 1024)
    return None


# ---------------------------------------------------------------------------- statement kinds
def _classify(stmt, ctx: _Ctx) -> str:
    """Validate the top-level statement; return its kind. Unknown kinds are blocked."""
    if isinstance(stmt, ast.SelectStmt):
        _mark_top_level_actions(stmt, ctx)
        _check_expr_tree(stmt, ctx)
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
            _check_relation(r.relation, ctx, ddl_target=True)
        ctx.need(2, kind)
        return kind

    if isinstance(stmt, ast.IndexStmt):
        if not stmt.concurrent:
            ctx.bad("ddl.index_blocking", "CREATE INDEX without CONCURRENTLY blocks writes")
        if stmt.unique:
            ctx.bad("ddl.unique_index", "UNIQUE indexes change application semantics")
        for part in (stmt.whereClause, *(stmt.indexParams or ()), *(stmt.indexIncludingParams or ())):
            if part is not None:
                _check_expr_tree(part, ctx)
        if _defnames(stmt.options):
            ctx.bad("ddl.index_options", "index storage options are not allowed")
        if stmt.tableSpace:
            ctx.bad("ddl.tablespace", "TABLESPACE is not allowed")
        _check_relation(stmt.relation, ctx, ddl_target=True)
        ctx.need(2, "create_index_concurrently")
        return "create_index"

    if isinstance(stmt, ast.ReindexStmt):
        params = _defnames(stmt.params)
        if "concurrently" not in params:
            ctx.bad("ddl.reindex_blocking", "REINDEX without CONCURRENTLY blocks the table")
        if params - {"concurrently", "verbose"}:
            ctx.bad("ddl.reindex_options", f"REINDEX options not allowed: {sorted(params)}")
        if stmt.relation is None:
            ctx.bad("maintenance.unscoped", "REINDEX SCHEMA/DATABASE/SYSTEM is not allowed")
        else:
            _check_relation(stmt.relation, ctx, ddl_target=True)
        ctx.need(3, "reindex_concurrently")
        return "reindex"

    if isinstance(stmt, ast.DropStmt):
        if stmt.removeType != ObjectType.OBJECT_INDEX:
            ctx.bad("ddl.drop", f"DROP {ObjectType(stmt.removeType).name.removeprefix('OBJECT_')} is never allowed")
        elif not stmt.concurrent:
            ctx.bad("ddl.drop_index_blocking", "DROP INDEX without CONCURRENTLY blocks the table")
        if stmt.behavior and int(stmt.behavior) != 0:
            ctx.bad("ddl.cascade", "CASCADE is never allowed")
        for obj in stmt.objects or ():
            parts = _names(obj if isinstance(obj, (tuple, list)) else (obj,))
            if (len(parts) > 1 and parts[0] not in ("public",)) or (parts and parts[-1].startswith("pg_")):
                ctx.bad("ddl.catalog_target", f"index {'.'.join(parts)} cannot be dropped")
        ctx.need(3, "drop_index_concurrently")
        return "drop"

    if isinstance(stmt, ast.AlterSystemStmt):
        s = stmt.setstmt
        name = s.name or ""
        if not name or name not in rules.ALTER_SYSTEM_PARAMS:
            ctx.bad("config.param", f"ALTER SYSTEM for parameter {name or '(ALL)'} is not allowed")
        elif name in rules.ALTER_SYSTEM_MAX_BYTES:
            v = _mem_bytes(s.args[0]) if s.args else None
            if v is None or v > rules.ALTER_SYSTEM_MAX_BYTES[name]:
                ctx.bad("config.value", f"{name} value is missing, unparseable or above the safe maximum")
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
        _check_relation(stmt.relation, ctx, ddl_target=True)
        ctx.need(3, "alter_table_set")
        return "alter_table"

    if isinstance(stmt, ast.RefreshMatViewStmt):
        if stmt.skipData:
            ctx.bad("ddl.refresh_no_data", "WITH NO DATA makes the materialized view unreadable")
        _check_relation(stmt.relation, ctx, ddl_target=True)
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
_PARSE_STACK = 128 * 1024 * 1024
_MAX_OPERATORS = 2000


def _safe_parse(sql: str):
    """libpg_query recurses natively; very deep expressions overflow the C stack and kill the process
    (red-team finding). Parse in a worker thread with a large stack and cap the operator count."""
    if len(re.findall(r"[-+*/%<>=|&^~!@#(]", sql)) > _MAX_OPERATORS:
        raise PgParseError("expression too complex", 0)
    box: dict = {}

    def work():
        try:
            box["v"] = parse_sql(sql)
        except BaseException as e:  # noqa: BLE001
            box["e"] = e

    old = threading.stack_size()
    try:
        threading.stack_size(_PARSE_STACK)
        th = threading.Thread(target=work, daemon=True)
        th.start()
    finally:
        threading.stack_size(old)
    th.join()
    if "e" in box:
        raise box["e"]
    return box["v"]


def check(sql: str, tier: int = 1, known_relations: set[tuple[str, str]] | None = None,
          secondary: bool = True, shadowed_functions: set[str] | None = None) -> Decision:
    """Decide whether ``sql`` may run for a caller of the given RBAC ``tier`` (1–3).
    ``known_relations``: (schema, name) of user relations; ``shadowed_functions``: allowlisted names that
    have user-defined overloads in the target database (see catalog.shadowed_functions)."""
    ctx = _Ctx(tier, known_relations, shadowed_functions)
    if not sql or not sql.strip():
        return Decision(Verdict.BLOCK, "empty", violations=[Violation("parse.empty", "no SQL")])
    if len(sql) > MAX_SQL_LEN or "\x00" in sql:
        return Decision(Verdict.BLOCK, "invalid", violations=[Violation("parse.size", "too long or NUL byte")])
    try:
        stmts = _safe_parse(sql)
    except PgParseError as e:
        return Decision(Verdict.BLOCK, "invalid", violations=[Violation("parse.syntax", str(e))])
    except (UnicodeError, ValueError, RecursionError, MemoryError) as e:
        return Decision(Verdict.BLOCK, "invalid", violations=[Violation("parse.syntax", f"{type(e).__name__}")])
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
    if check(sql, tier=3).verdict is not Verdict.CONFIRM:
        return None          # only well-formed, top-level, WHERE-scoped actions get a preview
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
