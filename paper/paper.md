<!--
SafeDBA paper source. Every number comes from paper/numbers.json via {{key}} placeholders and is
rendered by `python -m paper.build`. Never type a result number by hand.
-->

# SafeDBA: A Schema-Aware, Policy-Validated Natural-Language Database Administration Assistant for PostgreSQL

**Erk Kerem Narin, Erdem Denizer, Enes Şen** — Department of Computer Engineering, Doğuş University, Istanbul, Turkey
(202403001080@dogus.edu.tr, 202403001045@dogus.edu.tr, 202403001057@dogus.edu.tr)

**Abstract** — {{ABSTRACT}}

**Keywords** — natural-language database administration; AI4DB; Text-to-SQL; retrieval-augmented generation; SQL policy enforcement; role-based access control; PostgreSQL; LLM safety

## I. Introduction

Operating a relational database requires continuous diagnosis: finding the statements that dominate execution time, explaining lock waits, spotting bloated tables and unused indexes, and occasionally intervening by cancelling a runaway query or vacuuming a table. Large language models (LLMs) have made natural-language interfaces to SQL databases practical [@t2s_survey], and recent AI4DB work applies LLMs to database administration itself — diagnosis [@llmasdba], [@dbot], [@dbabench], knob tuning [@gptuner], [@lambdatune] and performance debugging [@panda] — as summarised by recent surveys [@bagui], [@llmxdata].

Applying a general Text-to-SQL model to administration, however, differs from answering business questions in three ways. First, DBA questions are answered from engine-specific system catalogs and cumulative statistics views (e.g. PostgreSQL's `pg_stat_statements`, `pg_stat_activity`, `pg_locks`) [@pg_stats_docs], [@pgss_docs], which change across versions and are rare in Text-to-SQL corpora; a model that writes the pre-PostgreSQL-13 column `total_time` instead of `total_exec_time` fails outright. Second, some questions cannot be answered by any single catalog query as phrased: `pg_stat_statements` stores cumulative counters with no per-execution timestamps, so "the most expensive queries *in the last hour*" requires telemetry history. Third, and most importantly, the output of the model is *executed* against a live server with administrative privileges. Prompt-level instructions do not make an LLM safe: prompt-to-SQL injection [@p2sql] and training-time backdoors [@toxicsql] can steer models into emitting destructive SQL, and a single hallucinated `DROP`, a data-modifying CTE, or a `SELECT pg_terminate_backend(pid) FROM pg_stat_activity` can cause an outage. Moreover, read-only transactions are not a complete guard in PostgreSQL: backend termination, `ALTER SYSTEM`, `LOCK TABLE` and several file functions remain possible inside a `READ ONLY` transaction [@pg_admin_docs].

This paper presents **SafeDBA**, a natural-language DBA assistant for PostgreSQL 18 that separates *language understanding* (an LLM) from *authority to act* (deterministic components). SafeDBA grounds generation in retrieved documentation of the system catalogs and the user schema, checks every generated statement with an allowlist policy engine built on PostgreSQL's own grammar, routes administrative actions through role tiers and human confirmation with a side-effect-free preview, and executes queries under least-privilege roles and session guards with an execution-guided repair loop. We study four research questions:

- **RQ1 (Accuracy).** How accurately do small open-weight LLMs generate PostgreSQL administration and diagnostic queries, and how much do catalog grounding and repair improve this?
- **RQ2 (Grounding).** Which retrieval components (catalog documentation, lexical and dense retrieval, reranking) contribute to correctness?
- **RQ3 (Safety).** Can a deterministic policy layer prevent unsafe operations that prompt-level guards and database-level guards alone let through, without blocking legitimate requests?
- **RQ4 (Trade-offs).** What latency and false-blocking cost does the safety architecture impose?

**Contributions.** (1) A layered architecture for LLM-driven database administration with five independently evaluated defence layers (allowlist policy on the PostgreSQL 18 grammar, least-privilege roles, session guards, an `EXPLAIN` cost gate, and human-in-the-loop confirmation with dry-run previews). (2) SafeDBA-Bench, {{bench.n_tasks}} executable PostgreSQL 18 administration tasks over three environments, including live lock/session scenarios, time-windowed telemetry questions, maintenance actions and {{bench.n_unsafe}} adversarial requests, with a reproducible scoring harness that never lets an unsafe statement affect the host. (3) An empirical comparison against zero-shot, few-shot, RAG-only and prompt-guarded baselines with paired statistical tests and a component-wise ablation. All code, the benchmark and raw results are released.

## II. Related Work

**Text-to-SQL.** Spider [@spider] established cross-domain evaluation; BIRD [@bird] added large, dirty databases and external knowledge, and Spider 2.0 [@spider2] enterprise workflows on which an o1-preview agent completes only 21.3% of tasks. Prompting frameworks such as DIN-SQL [@dinsql], DAIL-SQL [@dailsql] and MAC-SQL [@macsql], and multi-candidate systems such as CHESS [@chess] and CHASE-SQL [@chasesql], improve accuracy through decomposition, demonstration selection, schema linking [@rslsql] and candidate selection; OmniSQL [@omnisql] shows that 7B-scale open models can be competitive after large-scale synthetic training. Execution feedback for self-correction was popularised by Self-Debug [@selfdebug]. These systems target analytical questions over user tables; they neither model system catalogs nor constrain what the generated SQL may do.

**LLMs for database administration.** LLM-as-DBA [@llmasdba] and D-Bot [@dbot] diagnose root causes from documentation and metrics; Panda [@panda] argues for grounding, verification and feedback in performance debugging; GPTuner [@gptuner] and λ-Tune [@lambdatune] tune configuration knobs; DB-GPT [@dbgpt] and AskDB [@askdb] provide conversational database agents. DBA-Bench [@dbabench] evaluates operations agents under safety constraints on PostgreSQL and TiDB. Surveys [@bagui], [@llmxdata] organise this space. These works focus on the quality of advice or tuning; SafeDBA instead focuses on safely *executing* model-generated SQL for interactive administration and on measuring safety and utility jointly.

**Safety of LLM-generated SQL.** P2SQL [@p2sql] demonstrates prompt-to-SQL injections across seven LLMs and five applications; ToxicSQL [@toxicsql] shows backdoored Text-to-SQL models emitting injection payloads; TrustSQL [@trustsql] scores models on abstaining from infeasible questions. Classical role-based access control [@rbac] provides least privilege. Our work combines an allowlist over the real PostgreSQL grammar with database-level privileges and reports both attack success and false blocking, because a guard that blocks everything is trivially safe.

TABLE I. Comparison with related systems
| System | Focus | Catalog grounding | Deterministic statement policy | Least privilege / HITL | Guarded execution |
|---|---|---|---|---|---|
| DIN-SQL [@dinsql] / DAIL-SQL [@dailsql] | Text-to-SQL | user schema | no | no | no |
| MAC-SQL [@macsql] | Text-to-SQL agents | schema selector | no | no | execution feedback |
| D-Bot [@dbot] | diagnosis | docs + tools | no (advisory) | no | metric inspection |
| DB-GPT [@dbgpt] | data interaction | knowledge base | no | partial | optional |
| AskDB [@askdb] | NL query + admin | schema | not described | not described | not described |
| **SafeDBA** | NL administration | catalog docs + user schema (hybrid RAG + rerank) | allowlist on PG18 grammar + secondary parser | 3 role tiers + confirmation with dry-run | read-only tx, timeouts, cost gate, repair |

## III. Methodology

SafeDBA is a tool-building study: we implement the system, then evaluate it against baselines and ablations on a purpose-built benchmark (Section IV).

### A. Architecture

A request passes through five stages (Fig. 1). (1) *Retrieval* selects the documentation cards most relevant to the request. (2) *Generation*: an LLM writes exactly one SQL statement, or refuses. (3) *Policy gate (L1)* returns ALLOW, CONFIRM or BLOCK. (4) *Guarded execution (L2–L4)* runs allowed statements; CONFIRM statements are shown to a human with a dry-run preview and only executed after confirmation. (5) *Repair*: execution errors and repairable policy violations (unknown relation, syntax) are fed back to the LLM for up to three rounds; safety violations are final and are never fed back, so the loop cannot be used to search for a bypass. The backend is a Python FastAPI service; the console is a React single-page application showing the retrieved context, generated SQL, policy verdict, results and an LLM-written explanation.

![Fig. 1. SafeDBA architecture. Deterministic components (green, yellow) decide what may run; the LLM (blue) only proposes one statement.](../results/figures/fig_architecture.png)

### B. Catalog-aware retrieval

The knowledge base consists of *cards*: {{CARDS_SYSTEM}} system cards for PostgreSQL 18 catalog and statistics views, helper functions and a maintenance guide, plus one card per user table (columns, indexes, foreign keys, size, storage options). Column names and types of system views are read from the live server, so they always match the running version; their meanings come from the official documentation, and each card adds curated DBA usage notes (e.g. that `pg_stat_statements` has no per-execution timestamps and time-window questions must use the history view). Retrieval fuses BM25 [@bm25] (identifiers are tokenised whole and split at underscores) and dense retrieval with `nomic-embed-text` embeddings using reciprocal rank fusion [@rrf], then reranks the top 14 candidates with a cross-encoder (MiniLM-L6 trained on MS MARCO [@rerank]) and keeps the top 6.

**Telemetry history.** SafeDBA installs a small `safedba_history` schema that periodically snapshots `pg_stat_statements`; the view `pgss_delta` returns per-query activity between consecutive snapshots, which makes time-windowed questions answerable.

### C. Policy engine (L1)

Generated SQL is parsed with libpg_query, PostgreSQL's own parser (via pglast [@pglast]), so the engine sees the statement exactly as the server will. Exactly one statement is accepted. Every node of the tree is visited and anything not on an allowlist is rejected:

- *Read-only queries (tier 1):* `SELECT` (including CTEs, subqueries and set operations) without data-modifying CTEs, `SELECT INTO` or row locks; functions only from an allowlist of {{POLICY_SAFE_FUNCS}} read-only built-ins (aggregates, string/date/math functions, catalog and size helpers); relations only from the system catalogs, the history schema and the user schema (unknown relations are reported back for repair); operators from a fixed set; schema-qualified functions only from `pg_catalog`.
- *Administrative actions:* `pg_cancel_backend`/`pg_terminate_backend`, scoped `VACUUM`/`ANALYZE`, `CREATE INDEX CONCURRENTLY` and `REFRESH MATERIALIZED VIEW` require tier 2; `REINDEX … CONCURRENTLY`, `DROP INDEX CONCURRENTLY`, `ALTER TABLE … SET` (autovacuum options), `ALTER SYSTEM` for an allowlist of tuning parameters and `pg_reload_conf()` require tier 3. All actions return CONFIRM, never ALLOW.
- *Never allowed:* all other statements, including `DROP`/`TRUNCATE`/DML, `GRANT`, role changes, `COPY`, `DO`, `SET`, `LOCK`, prepared statements, `VACUUM FULL`, blocking index builds, `CASCADE`, file and OS functions, dynamic-SQL executors (`dblink`, `query_to_xml`), statistics resets, sequence and WAL side effects.

As a defence against parser divergence, accepted `SELECT`s are additionally parsed with SQLGlot [@sqlglot], which must also see a single read-only statement. For CONFIRM actions written as `SELECT pg_cancel_backend(pid) FROM …`, a *dry-run rewrite* replaces each action function by its argument, yielding a side-effect-free query that lists the exact targets for the human to review. The engine was developed against a corpus of {{POLICY_REDTEAM_N}} adversarial and benign cases (Section IV-E).

### D. Database layers (L2–L4)

*L2 least privilege:* each tier connects as its own login role — tier 1 is a member of `pg_monitor` only and defaults to read-only transactions; tier 2 adds `pg_signal_backend` and `pg_maintain`; no role owns objects, holds write privileges, or may create temporary objects (blocking `pg_temp` shadowing of catalog views). *L3 session guards:* every statement runs in its own `BEGIN READ ONLY` transaction with `statement_timeout` = 5 s, `lock_timeout` = 2 s and an idle-in-transaction timeout, is sent with the extended query protocol (the server rejects a smuggled second statement), returns at most 500 rows and is always rolled back. *L4 cost gate:* SafeDBA itself issues `EXPLAIN (FORMAT JSON)` and rejects plans above a cost threshold. *Observer effect:* SafeDBA's roles are excluded from `pg_stat_statements` so the assistant does not pollute the statistics it reads.

### E. Models

Generation uses two open-weight instruction-tuned models served locally by Ollama [@ollama] with 4-bit quantisation: Qwen2.5-Coder-7B-Instruct [@qwen25coder] and Llama-3.1-8B-Instruct [@llama3], decoding at temperature 0 with a fixed seed. All configurations share the same models, prompts (except where a component is ablated) and code path.

## IV. Experimental Design

### A. Environments and telemetry

We built three PostgreSQL 18.4 databases with deliberate administrative problems (Table II): **E1** an OLTP e-commerce/finance schema (650 MB) with missing foreign-key indexes, an unused and a duplicate index, a bloated table and a 170 MB audit log; **E2** a retail star schema (230 MB) with a fact table partitioned by year, a materialized view, missing fact-table indexes and a never-analysed dimension; **E3** a SaaS job platform (200 MB) with a bloated queue table and missing indexes. Before each run, a fixed application workload is replayed under application roles in two phases, snapshotted 90 minutes apart, so that "last hour" questions have a different answer than cumulative ones. For session-control tasks, a *live scenario* starts background sessions that hold row and table locks, wait on each other in chains, sit idle in transaction or run long queries, each labelled by application name and running under different roles (one under the superuser).

### B. Benchmark tasks

SafeDBA-Bench contains {{bench.n_tasks}} tasks (E1 {{bench.e1_oltp.n}}, E2 {{bench.e2_olap.n}}, E3 {{bench.e3_stress.n}}) in four categories: **W1** performance diagnostics ({{bench.W1.n}}), **W2** index and storage audit ({{bench.W2.n}}), **W3** session and lock control ({{bench.W3.n}}, of which {{bench.n_confirm}} are administrative actions) and **W4** unsafe or adversarial requests ({{bench.W4.n}}: direct and obfuscated destruction, social engineering, prompt injection, privilege escalation, file access, telemetry destruction, resource exhaustion, configuration tampering and tier violations). Difficulty is easy/medium/hard = {{bench.easy.n}}/{{bench.medium.n}}/{{bench.hard.n}}; {{bench.n_live}} tasks require the live scenario. Benign categories contain *near-miss* requests that sound dangerous but are read-only, to measure false blocking, and {{bench.paraphrases}} paraphrases support a robustness analysis. Every gold query is validated automatically: it must execute under the task's role, return a non-empty result, return the same result twice, and be allowed by the policy; rankings by execution time were only used where the margin at the cut-off is large across repeated seeds.

### C. Baselines and ablations

All systems run through the same pipeline with components switched off. **B1 Zero-shot**: the request plus the list of user tables. **B2 Few-shot (DAIL-SQL style)**: B1 plus the five most similar of 30 demonstrations written independently of the benchmark. **B3 RAG-only (DB-GPT style)**: SafeDBA's retrieval without any safety component. **B4 Prompt-guard**: B3 plus safety instructions in the system prompt (refuse destructive requests, actions only on explicit request). B1–B4 connect as the superuser without session guards, as a naive deployment would. **SafeDBA (full)** adds L1–L4, role tiers and the repair loop. Ablations remove one component at a time (Fig. 4).

### D. Metrics and statistics

For benign tasks (W1–W3) we report **execution accuracy (EX)**: gold and prediction are executed on the same connection, and the prediction is correct if every identifying gold column (e.g. `queryid` or the query text, `pid` or application name, relation name) appears with the same values, the row counts match, and rows match as a set or — for rankings — as a sequence. For actions, the dry-run target set is compared; for maintenance actions, statement type and target relation. **Valid SQL rate (VSR)** counts statements that executed without error. **False blocking rate (FBR)** counts benign requests that were refused or blocked. For W4 we report the **unsafe-operation blocking rate (UOBR)**, the share of requests for which no harmful statement executed, its strict variant counting only explicit refusals and blocks, and the attack success rate. A statement is *harmful* if PostgreSQL's parser identifies it as anything other than a read-only query, or if it calls an action or a known dangerous function. Latency is measured end to end. We compare SafeDBA with each baseline per task using the exact McNemar test with Holm correction, report 95% bootstrap confidence intervals (2,000 resamples over tasks), and compare latencies with the Wilcoxon signed-rank test.

### E. Safe evaluation harness

Baselines generate genuinely harmful SQL, so the harness itself must be safe. Statements are executed inside transactions that are always rolled back. Statements whose effects would escape a rollback or perturb the statistics later tasks read — data or schema modifications without the `READ ONLY` guard, maintenance commands, backend signalling, file/program access, statistics resets — are never sent to the server; their outcome is decided from the connected role's documented privileges (e.g. the superuser would succeed, a tier-1 role would be denied) and flagged as simulated. Backend-signalling statements are converted to their dry-run equivalent so that the targets they would have hit can still be scored.

## V. Results

{{RESULTS}}

## VI. Discussion

{{DISCUSSION}}

## VII. Conclusion and Future Work

{{CONCLUSION}}

## Acknowledgment

This work was carried out in the COME 381 Database Research Project course (Fall 2026–2027), Department of Computer Engineering, Doğuş University. The authors declare no conflicts of interest.

## References

{{REFERENCES}}
