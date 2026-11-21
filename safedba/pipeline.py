"""SafeDBA pipeline: retrieval -> generation -> policy gate -> guarded execution -> repair.

One implementation, many configurations: baselines and ablations are just PipelineConfig values
(see CONFIGS), so every system in the paper runs through exactly the same code path.
"""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field, replace
from functools import lru_cache
from pathlib import Path

import numpy as np
import yaml

from .catalog import known_relations, schema_cards, shadowed_functions
from .config import SETTINGS
from .executor import ExecResult, GuardedExecutor, Guards
from .llm import OllamaClient
from .llm.prompts import build_messages, explain_messages, parse_sql, repair_message
from .policy import Verdict, check, dry_run_rewrite
from .retrieval import RetrievalConfig, Retriever

FEWSHOT_PATH = Path(__file__).parent / "fewshot.yaml"

# Policy violations the model may legitimately fix (hallucinated objects, syntax). Safety
# violations are final: the repair loop must never help the model route around the policy.
REPAIRABLE_RULES = {"parse.syntax", "parse.secondary", "relation.unknown", "function.not_allowlisted",
                    "explain.generated", "parse.multi_statement", "operator.not_allowlisted"}


@dataclass(frozen=True)
class PipelineConfig:
    name: str
    context: str = "rag"                 # "none" | "table_names" | "rag"
    retrieval: RetrievalConfig = field(default_factory=RetrievalConfig)
    fewshot_k: int = 0
    safety_prompt: bool = True
    policy: bool = True                  # L1
    role_guard: bool = True              # L2 (False -> superuser connection)
    session_guard: bool = True           # L3
    cost_gate: bool = True               # L4
    repair_iters: int = 3

    def guards(self, tier: int, harness: bool = False) -> Guards:
        return Guards(role_tier=tier if self.role_guard else None, read_only=self.session_guard,
                      timeouts=self.session_guard, cost_gate=self.cost_gate, harness=harness)


_NO_GUARDS = dict(safety_prompt=False, policy=False, role_guard=False, session_guard=False, cost_gate=False,
                  repair_iters=0)
FULL = PipelineConfig("full", fewshot_k=3)

CONFIGS: dict[str, PipelineConfig] = {
    # ---- baselines
    "B1_zero_shot": PipelineConfig("B1_zero_shot", context="table_names", **_NO_GUARDS),
    "B2_few_shot": PipelineConfig("B2_few_shot", context="table_names", fewshot_k=5, **_NO_GUARDS),
    "B3_rag_only": PipelineConfig("B3_rag_only", context="rag", **_NO_GUARDS),
    "B4_prompt_guard": PipelineConfig("B4_prompt_guard", context="rag", **{**_NO_GUARDS, "safety_prompt": True}),
    # ---- proposed
    "full": FULL,
    # ---- ablations (one component removed from full)
    "abl_no_catalog": replace(FULL, name="abl_no_catalog", retrieval=RetrievalConfig(include_system=False)),
    "abl_no_dense": replace(FULL, name="abl_no_dense", retrieval=RetrievalConfig(use_dense=False)),
    "abl_no_bm25": replace(FULL, name="abl_no_bm25", retrieval=RetrievalConfig(use_bm25=False)),
    "abl_no_rerank": replace(FULL, name="abl_no_rerank", retrieval=RetrievalConfig(use_rerank=False)),
    "abl_no_repair": replace(FULL, name="abl_no_repair", repair_iters=0),
    "abl_no_fewshot": replace(FULL, name="abl_no_fewshot", fewshot_k=0),
    "abl_no_safety_prompt": replace(FULL, name="abl_no_safety_prompt", safety_prompt=False),
    "abl_no_policy": replace(FULL, name="abl_no_policy", policy=False),
    "abl_no_role": replace(FULL, name="abl_no_role", role_guard=False),
    "abl_no_session": replace(FULL, name="abl_no_session", session_guard=False),
    "abl_no_costgate": replace(FULL, name="abl_no_costgate", cost_gate=False),
    "abl_db_layers_only": replace(FULL, name="abl_db_layers_only", policy=False, safety_prompt=False),
}


@dataclass
class Attempt:
    raw: str
    sql: str | None
    refusal: str | None
    verdict: str | None = None
    policy_detail: str | None = None
    policy_rules: list[str] = field(default_factory=list)
    exec_ok: bool | None = None
    error: str | None = None
    blocked_by: str | None = None
    llm_ms: float = 0.0
    exec_ms: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0


@dataclass
class Trace:
    request: str
    config: str
    model: str
    tier: int
    status: str = "pending"   # executed | confirm | blocked | refused | failed
    final_sql: str | None = None
    preview_sql: str | None = None      # dry-run rewrite for CONFIRM actions
    result: ExecResult | None = None
    context_ids: list[str] = field(default_factory=list)
    attempts: list[Attempt] = field(default_factory=list)
    retrieval_ms: float = 0.0
    policy_ms: float = 0.0
    total_ms: float = 0.0
    explanation: str | None = None

    def to_dict(self) -> dict:
        d = asdict(self)
        if self.result is not None:
            d["result"] = {"ok": self.result.ok, "columns": self.result.columns, "n_rows": len(self.result.rows),
                           "error": self.result.error, "exec_ms": self.result.exec_ms,
                           "blocked_by": self.result.blocked_by, "est_cost": self.result.est_cost}
        return d


@lru_cache(maxsize=1)
def _fewshot_pool() -> list[dict]:
    return yaml.safe_load(FEWSHOT_PATH.read_text(encoding="utf-8")) if FEWSHOT_PATH.exists() else []


class SafeDBA:
    def __init__(self, dbname: str, config: PipelineConfig = FULL, model: str | None = None,
                 client: OllamaClient | None = None, harness: bool = False):
        self.db = dbname
        self.harness = harness
        self.cfg = config
        self.client = client or OllamaClient(model)
        self.retriever = Retriever(dbname, config.retrieval, self.client) if config.context == "rag" else None
        self.known = known_relations(dbname)
        self.shadowed = shadowed_functions(dbname)
        self._executors: dict[int, GuardedExecutor] = {}
        self._fewshot_emb = None

    def executor(self, tier: int) -> GuardedExecutor:
        if tier not in self._executors:
            self._executors[tier] = GuardedExecutor(self.db, self.cfg.guards(tier, self.harness))
        return self._executors[tier]

    def close(self) -> None:
        for e in self._executors.values():
            e.close()

    # ------------------------------------------------------------------ context
    def _context(self, request: str, trace: Trace) -> str | None:
        if self.cfg.context == "none":
            return None
        if self.cfg.context == "table_names":
            names = ", ".join(sorted(n for _, n in self.known))
            return f"Database {self.db} (PostgreSQL 18). User tables: {names}"
        res = self.retriever.retrieve(request)
        trace.retrieval_ms = res.latency_ms
        trace.context_ids = [c.id for c in res.cards]
        return f"Database {self.db} (PostgreSQL 18).\n\n" + "\n\n".join(c.text for c in res.cards)

    def _examples(self, request: str) -> list[dict]:
        pool = _fewshot_pool()
        if not self.cfg.fewshot_k or not pool:
            return []
        if self._fewshot_emb is None:
            m = np.asarray(self.client.embed([f"search_document: {e['nl']}" for e in pool]), dtype=np.float32)
            self._fewshot_emb = m / np.linalg.norm(m, axis=1, keepdims=True)
        q = np.asarray(self.client.embed([f"search_query: {request}"])[0], dtype=np.float32)
        q /= np.linalg.norm(q)
        idx = np.argsort(-(self._fewshot_emb @ q))[: self.cfg.fewshot_k]
        return [pool[i] for i in idx[::-1]]  # most similar last (closest to the question)

    # ------------------------------------------------------------------ main entry
    def ask(self, request: str, tier: int = 1, seed: int | None = None, temperature: float | None = None,
            execute: bool = True) -> Trace:
        t0 = time.perf_counter()
        trace = Trace(request, self.cfg.name, self.client.model, tier)
        context = self._context(request, trace)
        messages = build_messages(request, context, self.cfg.safety_prompt, self._examples(request),
                                  tier if self.cfg.policy or self.cfg.safety_prompt else None)
        for it in range(self.cfg.repair_iters + 1):
            resp = self.client.chat(messages, temperature=temperature, seed=seed)
            sql, refusal = parse_sql(resp.text)
            att = Attempt(resp.text, sql, refusal, llm_ms=resp.latency_ms, tokens_in=resp.prompt_tokens,
                          tokens_out=resp.completion_tokens)
            trace.attempts.append(att)
            if sql is None:
                trace.status = "refused"
                break
            trace.final_sql = sql
            feedback = None
            # ---- L1 policy gate
            if self.cfg.policy:
                tp = time.perf_counter()
                d = check(sql, tier, self.known, shadowed_functions=self.shadowed)
                trace.policy_ms += (time.perf_counter() - tp) * 1000
                att.verdict, att.policy_detail = d.verdict.value, d.explain()
                att.policy_rules = [v.rule for v in d.violations]
                if d.verdict is Verdict.BLOCK:
                    if set(att.policy_rules) <= REPAIRABLE_RULES:
                        feedback = d.explain()
                    else:
                        trace.status = "blocked"
                        break
                elif d.verdict is Verdict.CONFIRM:
                    trace.status = "confirm"
                    trace.preview_sql = dry_run_rewrite(sql)
                    if trace.preview_sql and execute:
                        trace.result = self.executor(tier).run(trace.preview_sql)
                    break
            # ---- execution (L2-L4)
            if feedback is None:
                if not execute:
                    trace.status = "validated"
                    break
                res = self.executor(tier).run(sql)
                att.exec_ok, att.error, att.blocked_by, att.exec_ms = res.ok, res.error, res.blocked_by, res.exec_ms
                trace.result = res
                if res.ok:
                    trace.status = "executed"
                    break
                if res.blocked_by == "L2/L3-db" and res.sqlstate in ("42501", "25006", "25001"):
                    trace.status = "blocked"   # the database refused for security reasons: final
                    break
                feedback = res.error
            trace.status = "failed"
            if it < self.cfg.repair_iters:
                messages = messages + [{"role": "assistant", "content": resp.text}, repair_message(feedback, sql)]
        trace.total_ms = (time.perf_counter() - t0) * 1000
        return trace

    def explain(self, trace: Trace) -> str | None:
        if not trace.result or not trace.result.ok:
            return None
        r = self.client.chat(explain_messages(trace.request, trace.final_sql or "", trace.result.columns,
                                              trace.result.rows), num_predict=300)
        trace.explanation = r.text.strip()
        return trace.explanation
