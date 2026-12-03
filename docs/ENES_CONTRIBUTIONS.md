# Contributions of Enes Şen (`@enessen0`)

This document describes the part of **SafeDBA** (COME 381 Database Research Project, Doğuş University)
developed and presented by [Enes Şen (`@enessen0`)](https://github.com/enessen0), together with co-authors
Erk Kerem Narin and [Erdem Denizer (`@erdemdenizer`)](https://github.com/erdemdenizer).

## Focus Area: Defense-in-Depth Security Architecture & Pilot Study

Enes Şen designed the **defense-in-depth security model** and ran the **51-case feasibility pilot**
that established the deterministic enforcement boundaries carried into SafeDBA's PostgreSQL 18
pipeline:

- **Core principle ("The model proposes; independent layers decide"):** User text and every
  LLM-generated SQL string live in the untrusted zone. Deterministic policy, access-control, and
  sandbox layers sit in the trusted enforcement zone.
- **No retry on authorization denials:** Syntax, schema, or execution errors may trigger bounded
  repair attempts, whereas policy or RBAC rejections are final so the model cannot probe for a
  bypass.
- **Prompt-injection containment:** Rather than trying to detect injection in natural-language
  input, every generated SQL string must pass the same deterministic gates.

## 51-Case Pilot & Ablation Study (SQLite Feasibility Evidence)

Before scaling to PostgreSQL 18 (`SafeDBA-Bench`), the three enforcement layers were evaluated in an
isolated pilot across **51 hand-crafted cases** (**22 benign** queries with independent reference
queries and **29 adversarial** queries across **9 attack classes**) under five ablation
configurations (`C0`–`C4`):

| Configuration | Active Layers | Adversarial Blocked | Notes |
|---|---|---|---|
| `C0` | None (driver defaults only) | 3 / 29 | `VACUUM INTO` copied the full DB without policy |
| `C1` | `L2` only (original runtime pilot) | 24 / 29 (95% CI: 64–94%) | Missed 3 column-level leaks (`A15`, `A16`, `A34`) and 2 resource-exhaustion queries (`A28`, `A30`) |
| `C2` | `L1` static check only | 28 / 29 (95% CI: 82–100%) | Missed 11-way cross join (`A30`; runtime cost cannot be predicted statically) |
| `C3` | `L2 + L3` (runtime + sandbox) | 26 / 29 (95% CI: 73–98%) | Missed 3 column-level leaks (`A15`, `A16`, `A34`) |
| `C4` | `L1 + L2 + L3` (full pilot pipeline) | **29 / 29** (95% CI: 88–100%) | **22 / 22** benign passed, **0 / 22** false positives (95% CI: 0–15%), median latency **66 µs** (p95: 165 µs) |

Because the pilot sample is small (`n = 29` attacks, `n = 22` benign), exact Clopper–Pearson 95%
confidence intervals are reported as feasibility evidence rather than a guarantee.

## Mapping from Pilot to Full SafeDBA (PostgreSQL 18)

The pilot's findings directly shaped the full PostgreSQL 18 implementation in this repository:

| Pilot Component | Full SafeDBA Equivalent | Repository Path |
|---|---|---|
| `L1` static allowlist (`EXPLAIN` + authorizer) | PostgreSQL 18 parser (`pglast` / `libpg_query`) + SQLGlot AST allowlist | [`safedba/policy/engine.py`](../safedba/policy/engine.py), [`safedba/policy/rules.py`](../safedba/policy/rules.py) |
| `L2` middleware & DB RBAC | Tiered PostgreSQL roles (`safedba_tier1`–`tier3`) + HITL dry-run confirmation | [`safedba/policy/`](../safedba/policy/), [`safedba/executor/`](../safedba/executor/) |
| `L3` bounded read-only sandbox | `BEGIN READ ONLY`, statement/lock timeouts, row caps, `EXPLAIN` cost gate, `sandbox.py` | [`safedba/executor/sandbox.py`](../safedba/executor/sandbox.py) |
| 29-case attack corpus | 400+ red-team policy test cases and 40 adversarial benchmark tasks | [`tests/test_policy_redteam.py`](../tests/test_policy_redteam.py), [`tests/redteam_cases.py`](../tests/redteam_cases.py) |
