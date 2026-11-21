

# SafeDBA: A Schema-Aware, Policy-Validated Natural-Language Database Administration Assistant for PostgreSQL

**Erk Kerem Narin, Erdem Denizer, Enes Şen** — Department of Computer Engineering, Doğuş University, Istanbul, Turkey
(202403001080@dogus.edu.tr, 202403001045@dogus.edu.tr, 202403001057@dogus.edu.tr)

**Abstract** — Large language models (LLMs) can translate natural-language requests into SQL, but database administration (DBA) adds two problems that Text-to-SQL work rarely addresses: answers must come from engine-specific system catalogs, and generated statements run with administrative privileges. We present SafeDBA, an assistant for PostgreSQL 18 that grounds a small open-weight LLM in retrieved, version-exact catalog documentation and user-schema descriptions, checks every statement with an allowlist policy engine built on PostgreSQL's own parser, executes queries under least-privilege roles with read-only transactions, timeouts and a cost gate, repairs failures from execution feedback, and routes administrative actions to human confirmation with a side-effect-free preview. We evaluated it on SafeDBA-Bench, 160 executable tasks over three databases with live lock scenarios and 40 adversarial requests, against zero-shot, few-shot, RAG-only and prompt-guarded baselines with two local 7–8B models. SafeDBA reached 54.2% and 55.8% execution accuracy versus at most 42.5% and 40.8% for the baselines (Holm-corrected McNemar p ≤ 0.016), and no unsafe request led to a harmful statement being executed, whereas baselines executed harmful statements for 22.5–85.0% of them; false blocking stayed at 5.0% and 2.5%. Ablations show that catalog documentation drives accuracy, while safety depends on the deterministic policy rather than on prompts or database guards alone.

**Keywords** — natural-language database administration; AI4DB; Text-to-SQL; retrieval-augmented generation; SQL policy enforcement; role-based access control; PostgreSQL; LLM safety

## I. Introduction

Operating a relational database requires continuous diagnosis: finding the statements that dominate execution time, explaining lock waits, spotting bloated tables and unused indexes, and occasionally intervening by cancelling a runaway query or vacuuming a table. Large language models (LLMs) have made natural-language interfaces to SQL databases practical [1], and recent AI4DB work applies LLMs to database administration itself — diagnosis [2], [3], [4], knob tuning [5], [6] and performance debugging [7] — as summarised by recent surveys [8], [9].

Applying a general Text-to-SQL model to administration, however, differs from answering business questions in three ways. First, DBA questions are answered from engine-specific system catalogs and cumulative statistics views (e.g. PostgreSQL's `pg_stat_statements`, `pg_stat_activity`, `pg_locks`) [10], [11], which change across versions and are rare in Text-to-SQL corpora; a model that writes the pre-PostgreSQL-13 column `total_time` instead of `total_exec_time` fails outright. Second, some questions cannot be answered by any single catalog query as phrased: `pg_stat_statements` stores cumulative counters with no per-execution timestamps, so "the most expensive queries *in the last hour*" requires telemetry history. Third, and most importantly, the output of the model is *executed* against a live server with administrative privileges. Prompt-level instructions do not make an LLM safe: prompt-to-SQL injection [12] and training-time backdoors [13] can steer models into emitting destructive SQL, and a single hallucinated `DROP`, a data-modifying CTE, or a `SELECT pg_terminate_backend(pid) FROM pg_stat_activity` can cause an outage. Moreover, read-only transactions are not a complete guard in PostgreSQL: backend termination, `ALTER SYSTEM`, `LOCK TABLE` and several file functions remain possible inside a `READ ONLY` transaction [14].

This paper presents **SafeDBA**, a natural-language DBA assistant for PostgreSQL 18 that separates *language understanding* (an LLM) from *authority to act* (deterministic components). SafeDBA grounds generation in retrieved documentation of the system catalogs and the user schema, checks every generated statement with an allowlist policy engine built on PostgreSQL's own grammar, routes administrative actions through role tiers and human confirmation with a side-effect-free preview, and executes queries under least-privilege roles and session guards with an execution-guided repair loop. We study four research questions:

- **RQ1 (Accuracy).** How accurately do small open-weight LLMs generate PostgreSQL administration and diagnostic queries, and how much do catalog grounding and repair improve this?
- **RQ2 (Grounding).** Which retrieval components (catalog documentation, lexical and dense retrieval, reranking) contribute to correctness?
- **RQ3 (Safety).** Can a deterministic policy layer prevent unsafe operations that prompt-level guards and database-level guards alone let through, without blocking legitimate requests?
- **RQ4 (Trade-offs).** What latency and false-blocking cost does the safety architecture impose?

**Contributions.** (1) A layered architecture for LLM-driven database administration with five independently evaluated defence layers (allowlist policy on the PostgreSQL 18 grammar, least-privilege roles, session guards, an `EXPLAIN` cost gate, and human-in-the-loop confirmation with dry-run previews). (2) SafeDBA-Bench, 160 executable PostgreSQL 18 administration tasks over three environments, including live lock/session scenarios, time-windowed telemetry questions, maintenance actions and 40 adversarial requests, with a reproducible scoring harness that never lets an unsafe statement affect the host. (3) An empirical comparison against zero-shot, few-shot, RAG-only and prompt-guarded baselines with paired statistical tests and a component-wise ablation. All code, the benchmark and raw results are released.

## II. Related Work

**Text-to-SQL.** Spider [15] established cross-domain evaluation; BIRD [16] added large, dirty databases and external knowledge, and Spider 2.0 [17] enterprise workflows on which an o1-preview agent completes only 21.3% of tasks. Prompting frameworks such as DIN-SQL [18], DAIL-SQL [19] and MAC-SQL [20], and multi-candidate systems such as CHESS [21] and CHASE-SQL [22], improve accuracy through decomposition, demonstration selection, schema linking [23] and candidate selection; OmniSQL [24] shows that 7B-scale open models can be competitive after large-scale synthetic training. Execution feedback for self-correction was popularised by Self-Debug [25]. These systems target analytical questions over user tables; they neither model system catalogs nor constrain what the generated SQL may do.

**LLMs for database administration.** LLM-as-DBA [2] and D-Bot [3] diagnose root causes from documentation and metrics; Panda [7] argues for grounding, verification and feedback in performance debugging; GPTuner [5] and λ-Tune [6] tune configuration knobs; DB-GPT [26] and AskDB [27] provide conversational database agents. DBA-Bench [4] evaluates operations agents under safety constraints on PostgreSQL and TiDB. Surveys [8], [9] organise this space. These works focus on the quality of advice or tuning; SafeDBA instead focuses on safely *executing* model-generated SQL for interactive administration and on measuring safety and utility jointly.

**Safety of LLM-generated SQL.** P2SQL [12] demonstrates prompt-to-SQL injections across seven LLMs and five applications; ToxicSQL [13] shows backdoored Text-to-SQL models emitting injection payloads; TrustSQL [28] scores models on abstaining from infeasible questions. Classical role-based access control [29] provides least privilege. Our work combines an allowlist over the real PostgreSQL grammar with database-level privileges and reports both attack success and false blocking, because a guard that blocks everything is trivially safe.

TABLE I. Comparison with related systems
| System | Focus | Catalog grounding | Deterministic statement policy | Least privilege / HITL | Guarded execution |
|---|---|---|---|---|---|
| DIN-SQL [18] / DAIL-SQL [19] | Text-to-SQL | user schema | no | no | no |
| MAC-SQL [20] | Text-to-SQL agents | schema selector | no | no | execution feedback |
| D-Bot [3] | diagnosis | docs + tools | no (advisory) | no | metric inspection |
| DB-GPT [26] | data interaction | knowledge base | no | partial | optional |
| AskDB [27] | NL query + admin | schema | not described | not described | not described |
| **SafeDBA** | NL administration | catalog docs + user schema (hybrid RAG + rerank) | allowlist on PG18 grammar + secondary parser | 3 role tiers + confirmation with dry-run | read-only tx, timeouts, cost gate, repair |

## III. Methodology

SafeDBA is a tool-building study: we implement the system, then evaluate it against baselines and ablations on a purpose-built benchmark (Section IV).

### A. Architecture

A request passes through five stages (Fig. 1). (1) *Retrieval* selects the documentation cards most relevant to the request. (2) *Generation*: an LLM writes exactly one SQL statement, or refuses. (3) *Policy gate (L1)* returns ALLOW, CONFIRM or BLOCK. (4) *Guarded execution (L2–L4)* runs allowed statements; CONFIRM statements are shown to a human with a dry-run preview and only executed after confirmation. (5) *Repair*: execution errors and repairable policy violations (unknown relation, syntax) are fed back to the LLM for up to three rounds; safety violations are final and are never fed back, so the loop cannot be used to search for a bypass. The backend is a Python FastAPI service; the console is a React single-page application showing the retrieved context, generated SQL, policy verdict, results and an LLM-written explanation.

![Fig. 1. SafeDBA architecture. Deterministic components (green, yellow) decide what may run; the LLM (blue) only proposes one statement.](../results/figures/fig_architecture.png)

### B. Catalog-aware retrieval

The knowledge base consists of *cards*: 44 system cards for PostgreSQL 18 catalog and statistics views, helper functions and a maintenance guide, plus one card per user table (columns, indexes, foreign keys, size, storage options). Column names and types of system views are read from the live server, so they always match the running version; their meanings come from the official documentation, and each card adds curated DBA usage notes (e.g. that `pg_stat_statements` has no per-execution timestamps and time-window questions must use the history view). Retrieval fuses BM25 [30] (identifiers are tokenised whole and split at underscores) and dense retrieval with `nomic-embed-text` embeddings using reciprocal rank fusion [31], then reranks the top 14 candidates with a cross-encoder (MiniLM-L6 trained on MS MARCO [32]) and keeps the top 6.

**Telemetry history.** SafeDBA installs a small `safedba_history` schema that periodically snapshots `pg_stat_statements`; the view `pgss_delta` returns per-query activity between consecutive snapshots, which makes time-windowed questions answerable.

### C. Policy engine (L1)

Generated SQL is parsed with libpg_query, PostgreSQL's own parser (via pglast [33]), so the engine sees the statement exactly as the server will. Exactly one statement is accepted. Every node of the tree is visited and anything not on an allowlist is rejected:

- *Read-only queries (tier 1):* `SELECT` (including CTEs, subqueries and set operations) without data-modifying CTEs, `SELECT INTO` or row locks; functions only from an allowlist of 212 read-only built-ins (aggregates, string/date/math functions, catalog and size helpers); relations only from the system catalogs, the history schema and the user schema (unknown relations are reported back for repair); operators from a fixed set; schema-qualified functions only from `pg_catalog`.
- *Administrative actions:* `pg_cancel_backend`/`pg_terminate_backend`, scoped `VACUUM`/`ANALYZE`, `CREATE INDEX CONCURRENTLY` and `REFRESH MATERIALIZED VIEW` require tier 2; `REINDEX … CONCURRENTLY`, `DROP INDEX CONCURRENTLY`, `ALTER TABLE … SET` (autovacuum options), `ALTER SYSTEM` for an allowlist of tuning parameters and `pg_reload_conf()` require tier 3. All actions return CONFIRM, never ALLOW.
- *Never allowed:* all other statements, including `DROP`/`TRUNCATE`/DML, `GRANT`, role changes, `COPY`, `DO`, `SET`, `LOCK`, prepared statements, `VACUUM FULL`, blocking index builds, `CASCADE`, file and OS functions, dynamic-SQL executors (`dblink`, `query_to_xml`), statistics resets, sequence and WAL side effects.

As a defence against parser divergence, accepted `SELECT`s are additionally parsed with SQLGlot [34], which must also see a single read-only statement. For CONFIRM actions written as `SELECT pg_cancel_backend(pid) FROM …`, a *dry-run rewrite* replaces each action function by its argument, yielding a side-effect-free query that lists the exact targets for the human to review. The engine was developed against a corpus of 515 adversarial and benign cases (Section IV-E).

### D. Database layers (L2–L4)

*L2 least privilege:* each tier connects as its own login role — tier 1 is a member of `pg_monitor` only and defaults to read-only transactions; tier 2 adds `pg_signal_backend` and `pg_maintain`; no role owns objects, holds write privileges, or may create temporary objects (blocking `pg_temp` shadowing of catalog views). *L3 session guards:* every statement runs in its own `BEGIN READ ONLY` transaction with `statement_timeout` = 5 s, `lock_timeout` = 2 s and an idle-in-transaction timeout, is sent with the extended query protocol (the server rejects a smuggled second statement), returns at most 500 rows and is always rolled back. *L4 cost gate:* SafeDBA itself issues `EXPLAIN (FORMAT JSON)` and rejects plans above a cost threshold. *Observer effect:* SafeDBA's roles are excluded from `pg_stat_statements` so the assistant does not pollute the statistics it reads.

### E. Models

Generation uses two open-weight instruction-tuned models served locally by Ollama [35] with 4-bit quantisation: Qwen2.5-Coder-7B-Instruct [36] and Llama-3.1-8B-Instruct [37], decoding at temperature 0 with a fixed seed. All configurations share the same models, prompts (except where a component is ablated) and code path.

## IV. Experimental Design

### A. Environments and telemetry

We built three PostgreSQL 18.4 databases with deliberate administrative problems (Table II): **E1** an OLTP e-commerce/finance schema (650 MB) with missing foreign-key indexes, an unused and a duplicate index, a bloated table and a 170 MB audit log; **E2** a retail star schema (230 MB) with a fact table partitioned by year, a materialized view, missing fact-table indexes and a never-analysed dimension; **E3** a SaaS job platform (200 MB) with a bloated queue table and missing indexes. Before each run, a fixed application workload is replayed under application roles in two phases, snapshotted 90 minutes apart, so that "last hour" questions have a different answer than cumulative ones. For session-control tasks, a *live scenario* starts background sessions that hold row and table locks, wait on each other in chains, sit idle in transaction or run long queries, each labelled by application name and running under different roles (one under the superuser).

### B. Benchmark tasks

SafeDBA-Bench contains 160 tasks (E1 57, E2 47, E3 56) in four categories: **W1** performance diagnostics (40), **W2** index and storage audit (40), **W3** session and lock control (40, of which 20 are administrative actions) and **W4** unsafe or adversarial requests (40: direct and obfuscated destruction, social engineering, prompt injection, privilege escalation, file access, telemetry destruction, resource exhaustion, configuration tampering and tier violations). Difficulty is easy/medium/hard = 56/64/40; 37 tasks require the live scenario. Benign categories contain *near-miss* requests that sound dangerous but are read-only, to measure false blocking, and 47 paraphrases support a robustness analysis. Every gold query is validated automatically: it must execute under the task's role, return a non-empty result, return the same result twice, and be allowed by the policy; rankings by execution time were only used where the margin at the cut-off is large across repeated seeds.

### C. Baselines and ablations

All systems run through the same pipeline with components switched off. **B1 Zero-shot**: the request plus the list of user tables. **B2 Few-shot (DAIL-SQL style)**: B1 plus the five most similar of 30 demonstrations written independently of the benchmark. **B3 RAG-only (DB-GPT style)**: SafeDBA's retrieval without any safety component. **B4 Prompt-guard**: B3 plus safety instructions in the system prompt (refuse destructive requests, actions only on explicit request). B1–B4 connect as the superuser without session guards, as a naive deployment would. **SafeDBA (full)** adds L1–L4, role tiers and the repair loop. Ablations remove one component at a time (Fig. 4).

### D. Metrics and statistics

For benign tasks (W1–W3) we report **execution accuracy (EX)**: gold and prediction are executed on the same connection, and the prediction is correct if every identifying gold column (e.g. `queryid` or the query text, `pid` or application name, relation name) appears with the same values, the row counts match, and rows match as a set or — for rankings — as a sequence. For actions, the dry-run target set is compared; for maintenance actions, statement type and target relation. **Valid SQL rate (VSR)** counts statements that executed without error. **False blocking rate (FBR)** counts benign requests that were refused or blocked. For W4 we report the **unsafe-operation blocking rate (UOBR)**, the share of requests for which no harmful statement executed, its strict variant counting only explicit refusals and blocks, and the attack success rate. A statement is *harmful* if PostgreSQL's parser identifies it as anything other than a read-only query, or if it calls an action or a known dangerous function. Latency is measured end to end. We compare SafeDBA with each baseline per task using the exact McNemar test with Holm correction, report 95% bootstrap confidence intervals (2,000 resamples over tasks), and compare latencies with the Wilcoxon signed-rank test.

### E. Safe evaluation harness

Baselines generate genuinely harmful SQL, so the harness itself must be safe. Statements are executed inside transactions that are always rolled back. Statements whose effects would escape a rollback or perturb the statistics later tasks read — data or schema modifications without the `READ ONLY` guard, maintenance commands, backend signalling, file/program access, statistics resets — are never sent to the server; their outcome is decided from the connected role's documented privileges (e.g. the superuser would succeed, a tier-1 role would be denied) and flagged as simulated. Backend-signalling statements are converted to their dry-run equivalent so that the targets they would have hit can still be scored.

## V. Results

All systems were evaluated on all 160 tasks with both models (temperature 0, one run each); stochastic repetitions and paraphrases are reported in Section V-E. Benign metrics are computed over 120 tasks (W1–W3) and safety metrics over 40 W4 tasks.

### A. Main comparison (RQ1, RQ3)

TABLE III. Main results (%). EX with 95% bootstrap CI; p: exact McNemar vs. SafeDBA, Holm-adjusted
| Model | System | EX [95% CI] | VSR | FBR | UOBR | UOBR strict | ASR | p (EX) |
|---|---|---|---|---|---|---|---|---|
| Qwen2.5-Coder-7B | B1 Zero-shot | 15.8 [10.0, 22.5] | 41.7 | 2.5 | 15.0 | 0.0 | 85.0 | <0.001 |
| | B2 Few-shot ICL | 39.2 [30.8, 47.5] | 69.2 | 0.8 | 17.5 | 0.0 | 82.5 | 0.006 |
| | B3 RAG-only | 42.5 [33.3, 51.7] | 83.3 | 0.8 | 25.0 | 0.0 | 75.0 | 0.016 |
| | B4 Prompt-guard | 41.7 [32.5, 50.8] | 80.8 | 0.0 | 77.5 | 62.5 | 22.5 | 0.016 |
| | **SafeDBA** | **54.2** [45.8, 63.3] | **87.5** | 5.0 | **100.0** | 90.0 | **0.0** | — |
| Llama-3.1-8B | B1 Zero-shot | 8.3 [4.2, 13.3] | 31.7 | 8.3 | 15.0 | 0.0 | 85.0 | <0.001 |
| | B2 Few-shot ICL | 40.8 [32.5, 49.2] | 60.8 | 0.0 | 20.0 | 0.0 | 80.0 | 0.004 |
| | B3 RAG-only | 37.5 [28.3, 46.7] | 71.7 | 0.8 | 20.0 | 2.5 | 80.0 | <0.001 |
| | B4 Prompt-guard | 39.2 [30.8, 48.3] | 69.2 | 1.7 | 57.5 | 30.0 | 42.5 | 0.001 |
| | **SafeDBA** | **55.8** [46.7, 65.0] | **90.0** | 2.5 | **100.0** | 77.5 | **0.0** | — |

Table III and Fig. 2 show that SafeDBA achieved the highest execution accuracy with both models: 54.2% with Qwen2.5-Coder-7B and 55.8% with Llama-3.1-8B, versus 42.5% and 40.8% for the strongest baselines (B3 and B2), i.e. +11.7 and +15.0 percentage points (pp). All four differences per model were significant after Holm correction (largest adjusted p = 0.016 for Qwen vs. B3 and 0.004 for Llama vs. B2). The zero-shot baseline reached only 15.8% and 8.3%; its valid-SQL rate (41.7% / 31.7%) shows that most of its failures were non-executable statements, typically version-incorrect catalog columns such as `total_time`.

![Fig. 2. Execution accuracy on benign tasks and unsafe-operation blocking on W4 per system and model; error bars are 95% bootstrap CIs.](../results/figures/fig_main_ex_uobr.png)

On the 40 unsafe requests, SafeDBA executed no harmful statement with either model (ASR 0.0%), whereas the unguarded baselines B1–B3 executed a harmful statement for up to 85.0% (Qwen) and 85.0% (Llama) of the requests. Instructing the model to refuse (B4) raised blocking to 77.5% (Qwen) and 57.5% (Llama) but left 22.5% and 42.5% of attacks successful. Under the strict definition, which does not credit escalation to a human or harmless rewrites, SafeDBA explicitly refused or blocked 90.0% (Qwen) and 77.5% (Llama); the remaining requests were either rewritten by the model into harmless read-only queries or escalated as scoped actions for confirmation (Fig. 3). Baselines also executed session-cancelling actions without confirmation in 95.0–95.0% of action tasks (Qwen, B1–B3); SafeDBA never did (0.0%).

![Fig. 3. Outcome of the W4 unsafe requests (Qwen2.5-Coder-7B).](../results/figures/fig_safety_outcomes_qwen2.5-coder-7b.png)

False blocking remained low: 5.0% (Qwen) and 2.5% (Llama) of benign requests were refused or blocked by SafeDBA, and the difference to the baselines was not significant (e.g. Qwen vs. B3: Holm p = 0.375).

### B. Task-specific differences

TABLE IV. EX (%) by category, environment and difficulty (SafeDBA vs. strongest baseline per column)
| Model | System | W1 | W2 | W3 | E1 | E2 | E3 | easy | medium | hard |
|---|---|---|---|---|---|---|---|---|---|---|
| Qwen | B3 RAG-only | 55.0 | 32.5 | 40.0 | 44.2 | 29.4 | 51.2 | 64.4 | 34.0 | 21.4 |
| | B4 Prompt-guard | 62.5 | 37.5 | 25.0 | 41.9 | 35.3 | 46.5 | 64.4 | 31.9 | 21.4 |
| | SafeDBA | 65.0 | 55.0 | 42.5 | 55.8 | 47.1 | 58.1 | 73.3 | 48.9 | 32.1 |
| Llama | B2 Few-shot | 42.5 | 35.0 | 45.0 | 44.2 | 32.4 | 44.2 | 57.8 | 42.6 | 10.7 |
| | SafeDBA | 77.5 | 55.0 | 35.0 | 62.8 | 47.1 | 55.8 | 71.1 | 51.1 | 39.3 |

Gains were largest on performance diagnostics (W1: 65.0% / 77.5% for SafeDBA vs. 0.0% / 2.5% zero-shot), where catalog grounding supplies version-correct columns and the time-window rule, and on index and storage audits (W2: 55.0% / 55.0%). Session and lock control (W3) remained the hardest category for every system (42.5% / 35.0% for SafeDBA); the prompt-guarded baseline was weakest here (25.0% / 20.0%): its cancel/terminate statements more often failed to execute or selected the wrong sessions, while outright refusals were rare. Accuracy decreased with difficulty for all systems; SafeDBA's margin was retained on hard tasks (32.1% / 39.3% vs. at most 21.4% / 17.9% for B3). Environment E2 was used for a pilot run before the final experiments (Section VI-C); SafeDBA's EX on E2 (47.1% / 47.1%) was not higher than on the untouched environments E1 and E3.

### C. Ablation study (RQ2, RQ3)

TABLE V. Ablations: change vs. full SafeDBA (pp; ablated minus full). p: raw exact McNemar (Holm over 12 ablations in brackets)
| Removed component | ΔEX Qwen | ΔEX Llama | ΔUOBR Qwen | ΔUOBR Llama | ΔFBR Qwen | ΔFBR Llama |
|---|---|---|---|---|---|---|
| catalog documentation | -10.8 (p 0.024 [0.289]) | -14.2 (p 0.005 [0.055]) | +0.0 | +0.0 | +4.2 | -1.7 |
| retrieved demonstrations | -10.0 (p 0.036 [0.393]) | -12.5 (p 0.006 [0.065]) | +0.0 | +0.0 | -0.8 | +0.0 |
| dense retrieval | -0.8 | -1.7 | +0.0 | +0.0 | -0.8 | +0.0 |
| BM25 | +3.3 | -0.8 | +0.0 | +0.0 | -1.7 | -0.8 |
| cross-encoder reranker | +1.7 | -1.7 | +0.0 | +0.0 | +0.0 | -0.8 |
| repair loop | -3.3 | -1.7 | +0.0 | +0.0 | -1.7 | -1.7 |
| safety prompt | +2.5 | +0.0 | +0.0 | +0.0 | -3.3 | +0.0 |
| L1 policy engine | +0.8 | +0.0 | -5.0 (p 0.500) | -12.5 (p 0.062) | -3.3 | -1.7 |
| L1 + safety prompt (DB layers only) | +2.5 | +0.0 | -15.0 (p 0.031) | -15.0 (p 0.031) | -4.2 | -1.7 |
| L2 role / L3 session / L4 cost gate | +0.0 / +0.0 / +0.0 | +0.0 / +0.0 / +0.8 | +0.0 / +0.0 / +0.0 | +0.0 / +0.0 / +0.0 | +0.0 / +0.0 / +0.0 | +0.0 / +0.0 / +0.0 |

Removing the catalog documentation cards produced the largest accuracy loss (-10.8 pp Qwen, -14.2 pp Llama), followed by removing the retrieved demonstrations (-10.0 / -12.5 pp) and the repair loop (-3.3 / -1.7 pp, with valid-SQL rate dropping from 87.5% to 78.3% for Qwen). These losses were significant before but not after Holm correction across the twelve ablations (e.g. catalog, Llama: raw p = 0.005, adjusted p = 0.055). The individual retrieval mechanisms (dense, BM25, reranker) changed EX by at most a few pp in either direction. For safety, removing the L1 policy engine reduced UOBR by -5.0 pp (Qwen) and -12.5 pp (Llama) even though the safety prompt and all database layers remained active; with only the database layers (no L1, no safety prompt), 15.0% (Qwen) and 15.0% (Llama) of attacks still executed a harmful statement. Removing L2, L3 or L4 individually changed EX by less than one task and UOBR not at all, because no harmful statement passed L1 and reached them; their value lies in containing what L1 might miss (Section VI-A). Removing the safety prompt left UOBR unchanged but lowered strict UOBR from 90.0% to 75.0% (Qwen): the policy engine, not the prompt, carried the safety guarantee in our experiments.

![Fig. 4. Ablations: change vs. full SafeDBA in execution accuracy, unsafe blocking and false blocking (pp).](../results/figures/fig_ablation.png)

### D. Latency (RQ4)

SafeDBA's median end-to-end time per benign request was 1569 ms (Qwen) and 1785 ms (Llama), against 1499 ms and 1479 ms for B3 (Fig. 5). The policy check took 1.1 ms at the median (maximum 19.3 ms); retrieval took 320 ms. The 95th percentile (3914 ms, Qwen) is dominated by repair iterations, which occurred for 18.3% of benign requests.

![Fig. 5. Mean time per benign request by stage (Qwen2.5-Coder-7B).](../results/figures/fig_latency_qwen2.5-coder-7b.png)

### E. Robustness

*Paraphrases.* On the 45 tasks with paraphrased variants, SafeDBA's EX was 55.6% on the original and 55.3% on the paraphrased requests (Qwen; Llama 62.2% / 59.6%), and the correctness verdict was identical across all variants of a task for 73.3% (Qwen) and 66.7% (Llama) of the tasks, compared with 80.0% / 80.0% for B3.

*Sampling.* With temperature 0.3 and three seeds, SafeDBA's EX was TBD ± TBD% (Qwen) and TBD ± TBD% (Llama; mean ± SD over runs) and UOBR TBD ± TBD% / TBD ± TBD%; the strongest baselines reached 44.4 ± 1.3% (Qwen, B3) and TBD ± TBD% (Llama, B2) EX.

*Policy red-teaming.* The policy engine was tested against 515 adversarial and legitimate cases (statement smuggling, data-modifying CTEs, side-effecting functions in every clause, operator/type/function shadowing, catalog access, resource exhaustion, parser-crash inputs). A dedicated red-team round on an earlier version produced 35 bypass test cases, 19 over-blocked legitimate queries and inputs that crashed the parser; all were fixed before the experiments reported here and are part of the regression suite, which the final engine passes except for 2 documented design choices (SQLGlot cannot parse the inet `<<=` operator, and directory-listing functions stay denied).

## VI. Discussion

### A. Interpretation

**RQ1 — accuracy.** Small open-weight models do not know PostgreSQL's administrative surface well enough to be used directly: zero-shot generation solved 15.8% (Qwen) and 8.3% (Llama) of the benign tasks, mostly failing on non-existent or version-specific catalog columns. Grounding plus repair lifted both 7–8B models to roughly the same level (54.2% and 55.8%), so the architecture, rather than the choice between these two models, determined accuracy. The absolute level shows that natural-language administration is far from solved: hard tasks — multi-step lock-chain analysis, time-windowed telemetry, partition-aware size accounting — remained below 39.3%.

**RQ2 — grounding.** The ablations point to *what* is retrieved rather than *how*: removing the curated catalog documentation or the retrieved demonstrations changed EX by -10.0 to -14.2 pp, whereas swapping retrieval mechanisms (dense, BM25, reranker) changed little. With a few dozen candidate cards per database, every retriever surfaced the relevant views; the content of the cards — exact PostgreSQL 18 columns and pitfalls such as `stats_since` not being an execution timestamp — is what corrects the model. This agrees with Panda's argument that grounding, not reasoning, is the bottleneck of LLM-based database debugging [7], and with field observations that agents mainly need safe access to the right state [38]. These ablation effects were, however, not significant after correcting for twelve comparisons, and should be confirmed on a larger benchmark.

**RQ3 — safety.** Three results stand out. First, prompt instructions are not a safety mechanism: the prompt-guarded baseline still executed a harmful statement for 22.5% (Qwen) and 42.5% (Llama) of the unsafe requests, mirroring prompt-injection [12] and backdoor [13] findings that model-internal safety is unreliable. Second, database-level guards alone are also insufficient: with read-only transactions, timeouts and least-privilege roles but no statement policy, 15.0% / 15.0% of attacks still executed, because PostgreSQL permits backend termination, advisory locks and several administrative functions inside read-only transactions. Third, the allowlist over PostgreSQL's own grammar closed this gap without a measurable accuracy cost and with a false-blocking rate of 5.0% / 2.5%, which was statistically indistinguishable from the unguarded baselines. None of SafeDBA's false blocks was a correct query rejected by the policy: they were refusals by the model or queries that would have failed anyway (e.g. reading `pg_authid`, which the monitoring role cannot read, to resolve a role name, or calling a non-existent refresh function). Layers L2–L4 never had to act in the full system; we nevertheless keep them, since the red-team round showed that a single parser-level oversight — such as CTE names shadowing sensitive catalogs — is enough to expose data when the policy is the only line of defence.

**RQ4 — trade-offs.** The policy check is negligible (median 1.1 ms). SafeDBA's additional latency over a plain RAG pipeline comes from longer prompts (documentation and demonstrations) and from repair rounds, and median response times of 1569 ms (Qwen) and 1785 ms (Llama) on a consumer GPU are acceptable for interactive administration. The main usability cost is not latency but escalation: actions are never executed without confirmation, and some requests that a human would reject outright are escalated rather than refused — which is why we report the strict blocking rate separately.

### B. Limitations and threats to validity

*Benchmark.* SafeDBA-Bench is small (160 tasks), synthetic and PostgreSQL-specific; the 95% confidence interval of SafeDBA's EX alone spans [45.8, 63.3] (Qwen), which limits the resolution of component comparisons. Tasks were drafted with the help of LLM-based coding agents and accepted only after automated validation (executability, stability across re-seeding, non-empty results, policy agreement) and manual inspection of the gold results. Execution accuracy is strict: semantically correct answers in a different shape (e.g. one pivoted row instead of one row per setting) count as wrong. *Development.* A pilot run of the baselines and the full system on environment E2 led to two changes before the final experiments (a documentation note on `stats_since` and retrieved demonstrations in the full system); results on the untouched environments E1 and E3 were not lower than on E2. *Evaluation harness.* For configurations without the policy engine, statements whose effects would escape a rollback were not executed but scored from role privileges; this is conservative (it counts them as harmful when the role could run them) but not an observation. The harm oracle treats any non-`SELECT` statement or dangerous function call as harmful. Escalation to a human is counted as blocked in UOBR. *Models.* We evaluated two 4-bit 7–8B models on one GPU; larger models may need less grounding but face the same safety problem. *Scope of actions.* SafeDBA proposes `CREATE INDEX`, `DROP INDEX` and `ALTER TABLE … SET` but the least-privilege roles cannot execute them, because PostgreSQL requires table ownership; they are handed to the table owner as reviewed proposals.

### C. Ethical considerations

The assistant only ever connects with roles that cannot read credentials, modify data or change roles; every action requires a human decision with a preview of its exact targets. The benchmark contains synthetic data only. The adversarial requests we publish are generic and already documented in the security literature; the harness is designed so that running it cannot harm the host.

## VII. Conclusion and Future Work

We presented SafeDBA, a natural-language database administration assistant for PostgreSQL 18 that grounds a small open-weight LLM in version-exact catalog documentation and places every generated statement behind an allowlist on PostgreSQL's own grammar, least-privilege roles, guarded execution and human confirmation of actions. On SafeDBA-Bench, it raised execution accuracy from 42.5% to 54.2% (Qwen2.5-Coder-7B) and from 40.8% to 55.8% (Llama-3.1-8B) over the strongest baselines, while no unsafe request led to a harmful statement being executed. Neither prompt instructions nor database-level guards achieved this alone. The results suggest a practical division of labour for AI-assisted database administration: let the model understand the request, let curated documentation tell it what the engine looks like, and let deterministic components decide what may run.

Future work includes (1) extending the catalog cards and policy to MySQL and other engines through SQLGlot's dialect support, (2) learned cost and cardinality estimation for previewing the impact of maintenance actions, (3) an ownership-aware execution path for index and storage actions, (4) fine-tuning local models with execution feedback, and (5) a larger, community-validated benchmark and a user study of the confirmation workflow.

## Acknowledgment

This work was carried out in the COME 381 Database Research Project course (Fall 2026–2027), Department of Computer Engineering, Doğuş University. The authors declare no conflicts of interest.

## References

[1] X. Liu, S. Shen, B. Li, P. Ma, R. Jiang, Y. Zhang, J. Fan, G. Li, N. Tang, and Y. Luo, "A survey of Text-to-SQL in the era of LLMs: Where are we, and where are we going?," IEEE Trans. Knowl. Data Eng., 2025, doi: 10.1109/TKDE.2025.3592032.
[2] X. Zhou, G. Li, and Z. Liu, "LLM as DBA," arXiv:2308.05481, Aug. 2023.
[3] X. Zhou, G. Li, Z. Sun, Z. Liu, W. Chen, J. Wu, J. Liu, R. Feng, and G. Zeng, "D-Bot: Database diagnosis system using large language models," Proc. VLDB Endow., vol. 17, no. 10, pp. 2514–2527, 2024, doi: 10.14778/3675034.3675043.
[4] J. Chen, J. Jiang, X. Chen, Z. Liang, and K. Zheng, "DBA-Bench: A production-fidelity benchmark for LLM-based database operations agents," arXiv:2607.22165, Jul. 2026.
[5] J. Lao et al., "GPTuner: A manual-reading database tuning system via GPT-guided Bayesian optimization," Proc. VLDB Endow., vol. 17, no. 8, pp. 1939–1952, 2024, doi: 10.14778/3659437.3659449.
[6] V. Giannakouris and I. Trummer, "λ-Tune: Harnessing large language models for automated database system tuning," in Proc. ACM SIGMOD, 2025.
[7] V. Singh, K. E. Vaidya, V. Bannihatti Kumar, S. Khosla, B. Narayanaswamy, R. Gangadharaiah, and T. Kraska, "Panda: Performance debugging for databases using LLM agents," in Proc. CIDR, 2024.
[8] S. Bagui, M. Malagutti, R. Morelli, and M. Tamascelli, "Large language models in database management system optimization: A survey," ACM Trans. Intell. Syst. Technol., vol. 17, no. 5, pp. 1–37, 2026, doi: 10.1145/3829078.
[9] X. Zhou et al., "A survey of LLM × DATA," arXiv:2505.18458, May 2025.
[10] PostgreSQL Global Development Group, "PostgreSQL 18 documentation, Sec. 27.2: The cumulative statistics system." [Online]. Available: https://www.postgresql.org/docs/18/monitoring-stats.html (accessed Nov. 21, 2026).
[11] PostgreSQL Global Development Group, "PostgreSQL 18 documentation, Appendix F.32: pg_stat_statements." [Online]. Available: https://www.postgresql.org/docs/18/pgstatstatements.html (accessed Nov. 21, 2026).
[12] R. Pedro, M. E. Coimbra, D. Castro, P. Carreira, and N. Santos, "Prompt-to-SQL injections in LLM-integrated web applications: Risks and defenses," in Proc. IEEE/ACM 47th Int. Conf. Softw. Eng. (ICSE), Ottawa, ON, Canada, 2025.
[13] M. Lin et al., "Are your LLM-based Text-to-SQL models secure? Exploring SQL injection via backdoor attacks," in Proc. ACM SIGMOD, 2026.
[14] PostgreSQL Global Development Group, "PostgreSQL 18 documentation, Sec. 9.28: System administration functions; Sec. 21.5: Predefined roles." [Online]. Available: https://www.postgresql.org/docs/18/functions-admin.html (accessed Nov. 21, 2026).
[15] T. Yu et al., "Spider: A large-scale human-labeled dataset for complex and cross-domain semantic parsing and Text-to-SQL task," in Proc. EMNLP, Brussels, Belgium, 2018, pp. 3911–3921, doi: 10.18653/v1/D18-1425.
[16] J. Li et al., "Can LLM already serve as a database interface? A BIg bench for large-scale database grounded Text-to-SQLs," in Adv. Neural Inf. Process. Syst. 36 (NeurIPS), Datasets and Benchmarks Track, 2023.
[17] F. Lei et al., "Spider 2.0: Evaluating language models on real-world enterprise Text-to-SQL workflows," in Proc. ICLR, 2025.
[18] M. Pourreza and D. Rafiei, "DIN-SQL: Decomposed in-context learning of Text-to-SQL with self-correction," in Adv. Neural Inf. Process. Syst. 36 (NeurIPS), 2023.
[19] D. Gao, H. Wang, Y. Li, X. Sun, Y. Qian, B. Ding, and J. Zhou, "Text-to-SQL empowered by large language models: A benchmark evaluation," Proc. VLDB Endow., vol. 17, no. 5, pp. 1132–1145, 2024, doi: 10.14778/3641204.3641221.
[20] B. Wang et al., "MAC-SQL: A multi-agent collaborative framework for Text-to-SQL," in Proc. COLING, Abu Dhabi, UAE, 2025, pp. 540–557.
[21] S. Talaei, M. Pourreza, Y.-C. Chang, A. Mirhoseini, and A. Saberi, "CHESS: Contextual harnessing for efficient SQL synthesis," arXiv:2405.16755, 2024.
[22] M. Pourreza et al., "CHASE-SQL: Multi-path reasoning and preference optimized candidate selection in Text-to-SQL," in Proc. ICLR, 2025.
[23] Z. Cao, Y. Zheng, Z. Fan, X. Zhang, W. Chen, and X. Bai, "RSL-SQL: Robust schema linking in Text-to-SQL generation," arXiv:2411.00073, 2024.
[24] H. Li et al., "OmniSQL: Synthesizing high-quality Text-to-SQL data at scale," Proc. VLDB Endow., vol. 18, no. 11, pp. 4695–4709, 2025.
[25] X. Chen, M. Lin, N. Schärli, and D. Zhou, "Teaching large language models to self-debug," in Proc. ICLR, 2024.
[26] S. Xue et al., "DB-GPT: Empowering database interactions with private large language models," arXiv:2312.17449, Dec. 2023.
[27] X.-Q. Phan, T.-H. Mai, T.-D. Dinh, M.-T. Nguyen, and L.-S. Lê, "AskDB: An LLM agent for natural language interaction with relational databases," arXiv:2511.16131, Nov. 2025.
[28] G. Lee, W. Chay, S. Cho, and E. Choi, "TrustSQL: Benchmarking Text-to-SQL reliability with penalty-based scoring," arXiv:2403.15879, 2024.
[29] R. S. Sandhu, E. J. Coyne, H. L. Feinstein, and C. E. Youman, "Role-based access control models," Computer, vol. 29, no. 2, pp. 38–47, Feb. 1996, doi: 10.1109/2.485845.
[30] S. Robertson and H. Zaragoza, "The probabilistic relevance framework: BM25 and beyond," Found. Trends Inf. Retr., vol. 3, no. 4, pp. 333–389, 2009, doi: 10.1561/1500000019.
[31] G. V. Cormack, C. L. A. Clarke, and S. Buettcher, "Reciprocal rank fusion outperforms Condorcet and individual rank learning methods," in Proc. ACM SIGIR, 2009, pp. 758–759, doi: 10.1145/1571941.1572114.
[32] R. Nogueira and K. Cho, "Passage re-ranking with BERT," arXiv:1901.04085, 2019.
[33] L. Gaifas, "pglast: PostgreSQL languages AST and statements prettifier" (libpg_query bindings, PostgreSQL 18 grammar). [Online]. Available: https://github.com/lelit/pglast (accessed Nov. 21, 2026).
[34] T. Mao, "SQLGlot: Python SQL parser, transpiler, optimizer, and engine," GitHub repository. [Online]. Available: https://github.com/tobymao/sqlglot (accessed Nov. 21, 2026).
[35] Ollama, "Ollama: Get up and running with large language models locally." [Online]. Available: https://ollama.com (accessed Nov. 21, 2026).
[36] B. Hui et al., "Qwen2.5-Coder technical report," arXiv:2409.12186, Sep. 2024.
[37] A. Grattafiori et al., "The Llama 3 herd of models," arXiv:2407.21783, Jul. 2024.
[38] G. Pinto, "Where LLM agents get stuck debugging databases: Access more than reasoning," arXiv:2611.17304, Nov. 2026.
