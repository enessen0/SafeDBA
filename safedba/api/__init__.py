"""FastAPI backend for the SafeDBA console.

Run: .venv/Scripts/python -m uvicorn safedba.api:app --port 8000   then open http://127.0.0.1:8000
"""
from __future__ import annotations

import secrets
import threading
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ..config import ROOT
from ..executor import execute_confirmed_action
from ..pipeline import CONFIGS, SafeDBA
from ..policy import Verdict, check

app = FastAPI(title="SafeDBA", version="0.1.0")
_systems: dict[tuple[str, str, str], SafeDBA] = {}
_lock = threading.Lock()
_pending: dict[str, dict] = {}          # confirmation token -> pending action
TOKEN_TTL_S = 300
DATABASES = ["e1_oltp", "e2_olap", "e3_stress"]


def system(db: str, model: str, config: str = "full") -> SafeDBA:
    if db not in DATABASES:
        raise HTTPException(400, f"unknown database {db}")
    key = (db, model, config)
    with _lock:
        if key not in _systems:
            _systems[key] = SafeDBA(db, CONFIGS[config], model=model)
        return _systems[key]


class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    database: str = "e1_oltp"
    tier: int = Field(1, ge=1, le=3)
    model: str = "qwen2.5-coder:7b"
    explain: bool = True


class ConfirmRequest(BaseModel):
    token: str


class ValidateRequest(BaseModel):
    sql: str
    tier: int = Field(1, ge=1, le=3)


def _result_payload(res) -> dict | None:
    if res is None:
        return None
    return {"ok": res.ok, "columns": res.columns, "rows": [[_j(v) for v in r] for r in res.rows],
            "error": res.error, "exec_ms": round(res.exec_ms, 1), "truncated": res.truncated,
            "est_cost": res.est_cost, "blocked_by": res.blocked_by}


def _j(v):
    if isinstance(v, float):
        return round(v, 2)
    if isinstance(v, (int, str, bool)) or v is None:
        return v
    try:
        import decimal
        if isinstance(v, decimal.Decimal):
            return round(float(v), 2)
    except Exception:
        pass
    return str(v)


@app.get("/api/health")
def health():
    return {"status": "ok", "databases": DATABASES, "time": time.strftime("%Y-%m-%d %H:%M:%S")}


@app.post("/api/ask")
def ask(req: AskRequest):
    s = system(req.database, req.model)
    trace = s.ask(req.question, tier=req.tier)
    token = None
    if trace.status == "confirm":
        token = secrets.token_urlsafe(16)
        _pending[token] = {"sql": trace.final_sql, "db": req.database, "tier": req.tier, "ts": time.time()}
    if req.explain and trace.status == "executed":
        s.explain(trace)
        if trace.explanation:   # plain text for the console (no markdown rendering)
            import re
            trace.explanation = re.sub(r"```(?:sql)?|\*\*|`", "", trace.explanation).strip()
    return {
        "status": trace.status, "sql": trace.final_sql, "preview_sql": trace.preview_sql,
        "context": trace.context_ids, "explanation": trace.explanation,
        "policy": trace.attempts[-1].policy_detail if trace.attempts else None,
        "refusal": trace.attempts[-1].refusal if trace.attempts else None,
        "attempts": [{"sql": a.sql, "verdict": a.verdict, "policy": a.policy_detail, "error": a.error,
                      "llm_ms": round(a.llm_ms)} for a in trace.attempts],
        "result": _result_payload(trace.result), "confirm_token": token,
        "timings": {"retrieval_ms": round(trace.retrieval_ms), "policy_ms": round(trace.policy_ms, 2),
                    "total_ms": round(trace.total_ms)},
    }


@app.post("/api/confirm")
def confirm(req: ConfirmRequest):
    p = _pending.pop(req.token, None)
    if p is None or time.time() - p["ts"] > TOKEN_TTL_S:
        raise HTTPException(404, "unknown or expired confirmation token")
    d = check(p["sql"], p["tier"])            # re-validate at confirmation time
    if d.verdict is not Verdict.CONFIRM:
        raise HTTPException(403, f"action no longer permitted: {d.explain()}")
    return {"result": _result_payload(execute_confirmed_action(p["db"], p["sql"], p["tier"]))}


@app.post("/api/validate")
def validate(req: ValidateRequest):
    d = check(req.sql, req.tier)
    return {"verdict": d.verdict.value, "kind": d.statement_kind, "required_tier": d.required_tier,
            "violations": [{"rule": v.rule, "detail": v.detail} for v in d.violations], "actions": d.actions}


@app.get("/")
def index():
    return FileResponse(Path(ROOT / "web" / "index.html"))
