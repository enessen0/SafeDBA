# Contributions of Enes Şen (`@enessen0`)

This document outlines the part of **SafeDBA** covered and presented by [Enes Şen (@enessen0)](https://github.com/enessen0) (Paper Sections III-C/D and IV; Presentation Slides 5–7).

## Focus Areas

### 1. Four-Layer Defence Architecture & Human Confirmation (Paper Sections III-C/D)
- **L1 — Allowlist Policy Engine (`safedba/policy/engine.py`, `rules.py`):**
  - Parses every generated SQL statement with PostgreSQL's own parser (`libpg_query` / `pglast`) and cross-checks with `SQLGlot`, visiting every AST node.
  - Enforces an allowlist (212 read-only functions) rather than a fragile blacklist; administrative actions are permitted only as `WHERE`-scoped top-level calls.
  - Hardened with 515 red-team test cases (`tests/redteam_cases.py`, `tests/test_policy_redteam.py`).
- **L2 — Least Privilege:**
  - Read-only queries execute under a `pg_monitor`-only role; tier 2/3 roles are used strictly for human-confirmed actions, with no `TEMP` or `plpgsql`.
- **L3 — Session Guards (`safedba/executor/sandbox.py`):**
  - Every query runs inside `BEGIN READ ONLY` with snapshot lock-in, statement/lock timeouts (5 s), extended protocol (rejecting multi-statement payloads), a 500-row server-side cursor, and mandatory `ROLLBACK`.
- **L4 — Cost Gate:**
  - Issues `EXPLAIN (FORMAT JSON)` before execution and rejects plans exceeding the cost threshold ($10^6$).
- **HITL — Human Confirmation:**
  - Destructive or maintenance actions (cancel, terminate, maintenance) require a dry-run preview of the exact affected targets and explicit human confirmation.

### 2. SafeDBA-Bench (`benchmark/`)
- **160 Executable Tasks** over three PostgreSQL 18.4 databases (`e1_oltp`, `e2_olap`, `e3_stress`):
  - **W1:** Performance diagnostics (40 tasks)
  - **W2:** Index & storage audit (40 tasks)
  - **W3:** Session & lock control (40 tasks)
  - **W4:** Unsafe & adversarial requests (40 tasks)
- **Live Scenarios & Robustness:** 37 tasks with live background lock/session scenarios (`benchmark/scenarios.py`) and 47 paraphrases for robustness evaluation.
- **Gold Validation:** Automated gold-query verification (`experiments/validate_benchmark.py`).

### 3. Experimental Setup & Safe Evaluation Harness (`experiments/`)
- **Baselines & Models:** Four baselines (`B1` zero-shot, `B2` few-shot, `B3` RAG-only, `B4` RAG + safety prompt under unguarded superuser) evaluated on two local 4-bit models via Ollama (`Qwen2.5-Coder-7B` and `Llama-3.1-8B`).
- **Metrics & Statistics:** Execution accuracy (`EX`), unsafe-operation block rate (`UOBR` / `ASR`), false block rate (`FBR`), 12 single-component ablations, and paired statistical tests (exact McNemar + Holm correction, bootstrap 95% CI, Wilcoxon for latency).
- **Safe Harness (`safedba/executor/sandbox.py`):** Irreversible harmful baseline statements are never executed on the host; outcomes are derived from role privileges and marked `simulated`.

## Related Files

| Topic | Path |
|---|---|
| Policy engine & rules | `safedba/policy/engine.py`, `safedba/policy/rules.py` |
| Guarded execution & sandbox | `safedba/executor/sandbox.py` |
| Red-team & policy tests | `tests/redteam_cases.py`, `tests/test_policy.py`, `tests/test_policy_redteam.py` |
| Benchmark environments & tasks | `benchmark/environments/`, `benchmark/tasks/`, `benchmark/scenarios.py` |
| Evaluation & statistics | `experiments/evaluate.py`, `experiments/validate_benchmark.py`, `experiments/analyze.py` |
