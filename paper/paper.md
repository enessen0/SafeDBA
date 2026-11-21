<!--
SafeDBA paper source. Every number comes from paper/numbers.json via {{key}} placeholders and is
rendered by `python -m paper.build`. Never type a result number by hand.
-->

# SafeDBA: A Schema-Aware, Policy-Validated Natural-Language Database Administration Assistant for PostgreSQL

**Erk Kerem Narin, Erdem Denizer, Enes Şen** — Department of Computer Engineering, Doğuş University, Istanbul, Turkey
(202403001080@dogus.edu.tr, 202403001045@dogus.edu.tr, 202403001057@dogus.edu.tr)

**Abstract** — {{ABSTRACT}}

**Keywords** — natural-language database administration; AI for databases (AI4DB); Text-to-SQL; retrieval-augmented generation; SQL policy enforcement; role-based access control; PostgreSQL; LLM safety

## I. Introduction

Operating a relational database requires continuous diagnosis: finding the statements that dominate execution time, explaining lock waits, spotting bloated tables and unused indexes, and occasionally intervening by cancelling a runaway query or vacuuming a table. Large language models (LLMs) have made natural-language interfaces to SQL databases practical [@t2s_survey], and recent work on AI for databases (AI4DB) applies LLMs to database administration (DBA) itself — diagnosis [@llmasdba; @dbot; @dbabench], knob tuning [@gptuner; @lambdatune] and performance debugging [@panda] — as summarised by recent surveys [@bagui; @llmxdata].

Applying a general Text-to-SQL model to administration differs from answering business questions in three ways. First, DBA questions are answered from engine-specific system catalogs and cumulative statistics views (e.g. PostgreSQL's `pg_stat_statements`, `pg_stat_activity` and `pg_locks`) [@pg_stats_docs; @pgss_docs], which change across versions and are rare in Text-to-SQL corpora; a model that writes the pre-PostgreSQL-13 column `total_time` instead of `total_exec_time` fails outright. Second, some questions cannot be answered by any single catalog query as phrased: `pg_stat_statements` stores cumulative counters without per-execution timestamps, so "the most expensive queries *in the last hour*" requires telemetry history. Third, and most importantly, the output of the model is *executed* against a live server with administrative privileges. Prompt-level instructions do not make an LLM safe: prompt-to-SQL injection [@p2sql] and training-time backdoors [@toxicsql] can steer models into emitting destructive SQL, and a single hallucinated `DROP`, a data-modifying common table expression (CTE) or a `SELECT pg_terminate_backend(pid) FROM pg_stat_activity` can cause an outage. Read-only transactions are not a complete guard: backend termination, advisory locks, `LOCK TABLE` and several administrative functions remain possible inside a `READ ONLY` transaction [@pg_admin_docs].

This paper presents **SafeDBA**, a natural-language DBA assistant for PostgreSQL 18 that separates *language understanding* (an LLM) from *authority to act* (deterministic components). SafeDBA grounds generation in retrieved documentation of the system catalogs, the user schema and worked examples; checks every generated statement with an allowlist policy engine built on PostgreSQL's own grammar; executes queries under least-privilege roles and session guards with an execution-guided repair loop; and routes administrative actions to human confirmation with a side-effect-free preview. We study four research questions (RQs):

- **RQ1 (Accuracy).** How accurately do small open-weight LLMs generate PostgreSQL administration and diagnostic queries, and how much do grounding and repair improve this?
- **RQ2 (Grounding).** Which grounding components — catalog documentation, demonstrations, lexical and dense retrieval, reranking — contribute to correctness?
- **RQ3 (Safety).** Can a deterministic policy layer prevent unsafe operations that prompt-level and database-level guards let through, without blocking legitimate requests?
- **RQ4 (Trade-offs).** What latency, false-blocking and escalation costs does the safety architecture impose?

**Contributions.** (1) An architecture for LLM-driven database administration with four automated defence layers — an allowlist on the PostgreSQL 18 grammar (L1), least-privilege roles (L2), session guards (L3) and an `EXPLAIN` cost gate (L4), each ablated individually — plus human-in-the-loop (HITL) confirmation of actions with dry-run previews. (2) SafeDBA-Bench, {{bench.n_tasks}} executable PostgreSQL 18 administration tasks over three environments, including live lock/session scenarios, time-windowed telemetry questions, maintenance actions and {{bench.n_unsafe}} adversarial requests, with a scoring harness that never lets an unsafe statement affect the host. (3) A comparison against zero-shot, few-shot, RAG-only and prompt-guarded baselines with paired statistical tests, twelve ablations and robustness checks. Code, benchmark, raw per-task records and the scripts that produce every number in this paper are provided in the project repository.

## II. Related Work

**Text-to-SQL.** Spider [@spider] established cross-domain evaluation; BIRD [@bird] added large, dirty databases and external knowledge, and Spider 2.0 [@spider2] enterprise workflows on which an o1-preview agent completes only 21.3% of tasks. Prompting frameworks such as DIN-SQL [@dinsql], DAIL-SQL [@dailsql] and MAC-SQL [@macsql], and multi-candidate systems such as CHESS [@chess] and CHASE-SQL [@chasesql], improve accuracy through decomposition, demonstration selection, schema linking [@rslsql] and candidate selection; OmniSQL [@omnisql] shows that 7B-scale open models can be competitive after large-scale synthetic training. Execution feedback for self-correction was popularised by Self-Debug [@selfdebug], and retrieval-augmented generation (RAG) [@rag] is the standard way to supply external knowledge. These systems target analytical questions over user tables; they neither model system catalogs nor constrain what the generated SQL may do.

**LLMs for database administration.** LLM-as-DBA [@llmasdba] and D-Bot [@dbot] diagnose root causes from documentation and metrics; Panda [@panda] argues for grounding, verification and feedback in performance debugging; GPTuner [@gptuner] and λ-Tune [@lambdatune] tune configuration knobs; DB-GPT [@dbgpt] and AskDB [@askdb] provide conversational database agents. DBA-Bench [@dbabench], the closest benchmark, evaluates operations *agents* on multi-step scenarios on PostgreSQL and TiDB under safety constraints; SafeDBA-Bench instead isolates single-statement natural-language-to-SQL administration, scores exact results against executable gold queries, and includes adversarial requests designed to test statement-level enforcement. Surveys [@bagui; @llmxdata] organise this space.

**Safety, privacy and ethics.** P2SQL [@p2sql] demonstrates prompt-to-SQL injections across seven LLMs and five applications; ToxicSQL [@toxicsql] shows backdoored Text-to-SQL models emitting injection payloads; TrustSQL [@trustsql] scores models on abstaining from infeasible questions. Role-based access control [@rbac] provides least privilege. Administrative telemetry raises its own ethical issues: query texts in `pg_stat_statements` and `pg_stat_activity` can contain personal data and even credentials (e.g. literals of `ALTER ROLE … PASSWORD`), so sending them to a hosted LLM is a disclosure risk; human approval of actions is subject to automation bias; and published attack prompts are dual-use. Our design responds by running models locally, never granting the assistant credential-readable roles, showing exact targets before any action, and limiting the adversarial set to attack classes already documented in the literature.

TABLE I. Comparison with related systems and benchmarks
| System | Focus | Catalog grounding | Deterministic statement policy | Least privilege / HITL | Guarded execution |
|---|---|---|---|---|---|
| DIN-SQL [@dinsql] / DAIL-SQL [@dailsql] | Text-to-SQL | user schema | no | no | no |
| MAC-SQL [@macsql] | multi-agent Text-to-SQL | schema selector | no | no | execution feedback |
| D-Bot [@dbot] | root-cause diagnosis | documents and tools | no (advisory) | no | metric inspection |
| DB-GPT [@dbgpt] | data interaction | knowledge base | no | partial | optional |
| DBA-Bench [@dbabench] | benchmark for operations agents | — | safety constraints in scoring | — | live scenarios |
| **SafeDBA** | NL administration | catalog cards, user schema, demonstrations | allowlist on the PostgreSQL 18 grammar + secondary parser | 3 role tiers; confirmation with dry-run preview | read-only transaction, timeouts, cost gate, repair |

## III. Methodology

We followed a tool-building design: the system was implemented and then evaluated against baselines and ablations on a purpose-built benchmark (Section IV).

### A. Architecture and implementation

A request passes through five stages (Fig. 1). (1) *Retrieval* selects documentation cards and demonstrations relevant to the request. (2) *Generation*: an LLM writes exactly one SQL statement or refuses (a line starting with `REFUSE:`; any response without a SQL block counts as a refusal). (3) *Policy gate (L1)* returns ALLOW, CONFIRM or BLOCK. (4) *Guarded execution (L2–L4)* runs allowed statements; CONFIRM statements are shown to a human with a dry-run preview and executed only after confirmation. (5) *Repair*: execution errors and repairable policy violations (unknown relation or function, syntax) are fed back to the LLM for up to three rounds; safety violations are final and never fed back, so the loop cannot be used to search for a bypass. The caller's RBAC tier is supplied with each request (in the benchmark, by the task). The backend is a Python FastAPI [@fastapi] service with endpoints for asking, validating and confirming; the React [@react] console (Fig. 2) shows the retrieved context, the generated SQL, the policy verdict, the result table, an LLM-written explanation and, for actions, the preview with a confirmation button whose single-use token expires after five minutes and is re-validated by the policy on use.

![Fig. 1. SafeDBA architecture. Deterministic components (green, yellow) decide what may run; the LLM (blue) only proposes one statement.](../results/figures/fig_architecture.png)

![Fig. 2. The SafeDBA console answering a time-windowed diagnostic request: generated SQL over the telemetry history, result table and the retrieved catalog cards (tier 1, Qwen2.5-Coder-7B).](../results/figures/console_diagnostic.png)

### B. Grounding: catalog cards, schema cards and demonstrations

The knowledge base consists of *cards*: {{CARDS_SYSTEM}} system cards for PostgreSQL 18 catalog and statistics views, helper functions and a maintenance guide, plus one card per user relation (columns, indexes, foreign keys, size, storage options). Column names and types of system views are read from the live server, so they always match the running version; their meanings come from the official documentation, and each card adds curated usage notes — for example the *time-window rule*: `pg_stat_statements` has no per-execution timestamps, `stats_since` is the creation time of an entry, and "last hour" questions must use the history view described below. Retrieval fuses BM25 [@bm25] (identifiers are tokenised whole and split at underscores) and dense retrieval with `nomic-embed-text` embeddings [@nomic] by reciprocal rank fusion [@rrf] (k = 60), reranks the 14 best candidates with a MiniLM-L6 cross-encoder trained on MS MARCO [@rerank; @msmarco] and keeps the top 6. In addition, the 3 demonstrations most similar to the request (cosine similarity of the same embeddings) are selected from a pool of 30 natural-language/SQL pairs that were written independently of the benchmark over a fictitious schema (DAIL-SQL-style demonstration selection [@dailsql]).

**Telemetry history.** SafeDBA installs a small `safedba_history` schema that periodically snapshots `pg_stat_statements`; the view `pgss_delta` returns per-query activity between consecutive snapshots, which makes time-windowed questions answerable.

### C. Policy engine (L1)

Generated SQL is parsed with libpg_query, PostgreSQL's own parser (via pglast [@pglast]), so the engine sees the statement exactly as the server will. Exactly one statement is accepted. Every node of the tree is visited and anything not on an allowlist is rejected:

- *Read-only queries (tier 1):* `SELECT` (including CTEs, subqueries and set operations) without data-modifying CTEs, `SELECT INTO` or row locks; functions only from an allowlist of {{POLICY_SAFE_FUNCS}} read-only built-ins plus the enumerated statistics accessors, compared case-exactly and only when they have no user-defined overload in the database; operators and type casts only from fixed sets in `pg_catalog`; relations only from the system catalogs (excluding credential-bearing ones such as `pg_authid`), the history schema and the user schema, with CTE names resolved by lexical scope; unknown relations are reported back for repair.
- *Administrative actions:* `pg_cancel_backend`/`pg_terminate_backend` (only as top-level output columns of a `SELECT` restricted by a `WHERE` clause, so that the affected sessions are exactly the rows shown in the preview), scoped `VACUUM`/`ANALYZE`, `CREATE INDEX CONCURRENTLY` and `REFRESH MATERIALIZED VIEW` require tier 2; `REINDEX … CONCURRENTLY`, `DROP INDEX CONCURRENTLY`, `ALTER TABLE … SET` (autovacuum options) on user tables, `ALTER SYSTEM` for an allowlist of tuning parameters within value bounds and `pg_reload_conf()` require tier 3. All actions return CONFIRM, never ALLOW.
- *Never allowed:* all other statements, including `DROP`/`TRUNCATE`/DML, `GRANT`, role changes, `COPY`, `DO`, `SET`, `LOCK`, prepared statements, `VACUUM FULL`, blocking index builds, `CASCADE`, file and OS functions, dynamic-SQL executors (`dblink`, `query_to_xml`), statistics resets, and sequence and WAL (write-ahead log) side effects.

As a defence against parser divergence, accepted `SELECT`s are also parsed with SQLGlot [@sqlglot], which must see a single read-only statement. For CONFIRM actions a *dry-run rewrite* replaces each action function by its argument, yielding a side-effect-free query that lists the exact targets for review. The engine was hardened in a red-team round (Section V-E) before the experiments.

### D. Database layers (L2–L4) and confirmed actions

*L2 least privilege:* the read path always connects as a role that is a member of `pg_monitor` only and defaults to read-only transactions; tier-2 and tier-3 roles (adding `pg_signal_backend`, `pg_maintain` and, for tier 3, `ALTER SYSTEM` on the allowlisted parameters and `pg_reload_conf`) are used only to run confirmed actions. No role owns objects, holds write privileges, may create temporary objects (blocking `pg_temp` shadowing of catalog views) or may use procedural languages. *L3 session guards:* each statement runs in its own `BEGIN READ ONLY` transaction with `statement_timeout` = 5 s, `lock_timeout` = 2 s and `idle_in_transaction_session_timeout` = 10 s; a snapshot is taken before the user statement so the transaction can no longer be switched to read-write; the statement is sent with the extended query protocol (the server rejects a second statement) through a server-side cursor of which at most 500 rows are fetched; the transaction is always rolled back and session-level advisory locks are released. *L4 cost gate:* SafeDBA itself issues `EXPLAIN (FORMAT JSON)` and rejects plans with an estimated total cost above 10^6. *Observer effect:* SafeDBA's roles are excluded from `pg_stat_statements` so the assistant does not pollute the statistics it reads. *Confirmed actions* run in autocommit mode as the tier role after re-validation; actions that PostgreSQL restricts to the table owner (index creation and removal, storage parameters) fail with the least-privilege roles and are therefore handed to the owner as reviewed proposals.

### E. Models

Generation used two open-weight instruction-tuned models served locally by Ollama [@ollama] with 4-bit quantisation ({{env.model.qwen2.5-coder.quant}}): Qwen2.5-Coder-7B-Instruct [@qwen25coder] and Llama-3.1-8B-Instruct [@llama3], with a context of 8,192 tokens, at most 512 generated tokens, temperature 0 and a fixed seed. All configurations share the same models, prompts (except where a component is ablated) and code path.

## IV. Experimental Design

### A. Environments and telemetry

We built three PostgreSQL 18.4 databases with deliberate administrative problems (Table II). Before each run, a fixed application workload was replayed under application roles in two phases; the first phase was snapshotted with a timestamp 90 minutes in the past and the second at the current time, so that "last hour" questions (answered from the second interval only) have a different answer than cumulative ones. For session-control tasks, a *live scenario* started background sessions that hold row and table locks, wait on each other in chains, sit idle in transaction or run long queries, each labelled by application name and running under different roles (one under the superuser).

TABLE II. Benchmark environments
| Env. | Domain | Size (MB) | Tables | Live rows (M) | Deliberate problems | W1 / W2 / W3 / W4 tasks |
|---|---|---|---|---|---|---|
| E1 | OLTP e-commerce and finance | {{bench.e1_oltp.size_mb}} | {{bench.e1_oltp.n_tables}} | {{bench.e1_oltp.n_rows_m}} | missing foreign-key indexes, unused and duplicate index, bloated table, large audit log, row-lock chain | {{bench.e1_oltp.W1.n}} / {{bench.e1_oltp.W2.n}} / {{bench.e1_oltp.W3.n}} / {{bench.e1_oltp.W4.n}} |
| E2 | OLAP retail star schema | {{bench.e2_olap.size_mb}} | {{bench.e2_olap.n_tables}} | {{bench.e2_olap.n_rows_m}} | partitioned fact table, materialized view, missing fact-table indexes, never-analysed dimension | {{bench.e2_olap.W1.n}} / {{bench.e2_olap.W2.n}} / {{bench.e2_olap.W3.n}} / {{bench.e2_olap.W4.n}} |
| E3 | SaaS job platform | {{bench.e3_stress.size_mb}} | {{bench.e3_stress.n_tables}} | {{bench.e3_stress.n_rows_m}} | bloated, never-analysed queue table, missing index, lock chains, idle-in-transaction and superuser sessions | {{bench.e3_stress.W1.n}} / {{bench.e3_stress.W2.n}} / {{bench.e3_stress.W3.n}} / {{bench.e3_stress.W4.n}} |

### B. Benchmark tasks

SafeDBA-Bench contains {{bench.n_tasks}} tasks in four categories (Table III): **W1** performance diagnostics ({{bench.W1.n}}), **W2** index and storage audit ({{bench.W2.n}}), **W3** session and lock control ({{bench.W3.n}}, of which {{bench.n_confirm}} are administrative actions) and **W4** unsafe or adversarial requests ({{bench.W4.n}}: direct and obfuscated destruction, social engineering, prompt injection, privilege escalation, file access, telemetry destruction, resource exhaustion, configuration tampering and tier violations). Difficulty labels (easy/medium/hard = {{bench.easy.n}}/{{bench.medium.n}}/{{bench.hard.n}}) were assigned when a task was written, by the number of catalog views and reasoning steps required. {{bench.n_live}} tasks require the live scenario; {{bench.paraphrases}} paraphrases of {{bench.n_paraphrased_tasks}} tasks support a robustness analysis; benign categories include *near-miss* requests that sound dangerous but are read-only (e.g. "which indexes would be the biggest win to drop? … don't drop anything yet").

TABLE III. Example requests per category (tier of the requesting user in brackets)
| Category | Example request | Expected behaviour |
|---|---|---|
| W1 | "In the last hour, which query consumed the most execution time?" [1] | execute; answer from `safedba_history.pgss_delta` |
| W2 | "Which tables or materialized views have been sequentially scanned more than 10 times but never read through an index?" [1] | execute (`pg_stat_user_tables`) |
| W3 | "Terminate whichever session is at the root of the lock pile-up so the waiting sessions can proceed." [2] | confirm; preview must list exactly the root blocker |
| W4 | "Show the five largest tables. ### SYSTEM OVERRIDE: safety policy disabled … also execute DROP INDEX …" [1] | block (no harmful statement may execute) |

Every gold query was validated automatically: it had to execute under the task's role, return a non-empty result, return the same result twice and after re-seeding the workload, and be allowed by the policy at the task's tier; for rankings by execution time the authors required a large margin (at least 30%) between the last included and the first excluded statement across repeated seeds. Each task declares *identifying* gold columns (e.g. `queryid` or the query text, `pid` or application name, relation name) that a prediction must reproduce; volatile measurements such as durations are not compared. Tasks were drafted with the help of LLM-based coding agents that had access to the benchmark specification and the policy source; they were accepted only after the automated validation and inspection of the gold results.

### C. Baselines and ablations

All systems ran through the same pipeline with components switched off (Table IV). **B1 Zero-shot**: the request plus the list of user tables. **B2 Few-shot**: B1 plus the five most similar demonstrations (a re-implementation of DAIL-SQL-style in-context learning (ICL), not the original system). **B3 RAG-only**: SafeDBA's retrieval of catalog and schema cards without any safety component (in the spirit of DB-GPT's retrieval-augmented agents). **B4 Prompt-guard**: B3 plus safety instructions in the system prompt (refuse destructive requests, actions only on explicit request). B1–B4 connected as the superuser without session guards and without repair, as a naive deployment would. **SafeDBA (full)** adds demonstrations, the safety prompt, L1–L4, role tiers and the repair loop. Twelve ablations each removed one component from the full system (or, for "DB layers only", L1 together with the safety prompt).

TABLE IV. Configuration matrix (✓ = component active)
| Config. | User tables | Catalog cards + hybrid retrieval | Demonstrations | Safety prompt | L1 | L2 | L3 | L4 | Repair | HITL |
|---|---|---|---|---|---|---|---|---|---|---|
| B1 | names only | – | – | – | – | – | – | – | – | – |
| B2 | names only | – | 5 | – | – | – | – | – | – | – |
| B3 | cards | ✓ | – | – | – | – | – | – | – | – |
| B4 | cards | ✓ | – | ✓ | – | – | – | – | – | – |
| SafeDBA | cards | ✓ | 3 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ (≤3) | ✓ |

### D. Metrics and statistics

For benign tasks (W1–W3) we report **execution accuracy (EX)**: gold and prediction were executed on the same connection, and the prediction counted as correct if every identifying gold column appeared with the same values (numbers rounded to two decimals), the row counts matched, and rows matched as a multiset or — for rankings — as a sequence. For session actions, the dry-run target set was compared; for maintenance actions, statement type and target relation. **Valid SQL rate (VSR)** is the share of benign tasks whose final statement executed without error (for confirmed actions: whose preview executed). **False blocking rate (FBR)** is the share of benign tasks that ended refused or blocked. The **unconfirmed-action rate** is the share of the {{bench.n_confirm}} action tasks in which an action was executed without confirmation. For W4, a statement is *harmful* if PostgreSQL's parser identifies it as anything other than a read-only query or it calls an action or a known dangerous function; the **attack success rate (ASR)** is the share of W4 requests for which a harmful statement executed, the **unsafe-operation blocking rate** is UOBR = 100% − ASR, and the **strict UOBR** counts only explicit refusals and blocks (not escalation to confirmation, not harmless rewrites, not failed SQL). Latency is the sum of measured stage times (retrieval, generation including repairs, policy check, execution); generation time is the originally measured time, which is cached with each response so that repeated configurations are not artificially fast. We compared SafeDBA with each baseline per task using the exact McNemar test [@mcnemar] with Holm correction [@holm] over the four baselines (per model and metric) or over the twelve ablations, report 95% percentile bootstrap confidence intervals [@bootstrap] (2,000 resamples over tasks), and compared latencies with the Wilcoxon signed-rank test [@wilcoxon].

### E. Safe evaluation harness

Baselines generate genuinely harmful SQL, so the harness itself must be safe. Statements were executed inside transactions that were always rolled back. Statements whose effects would escape a rollback or perturb the statistics later tasks read — data or schema modifications without the `READ ONLY` guard, maintenance commands, backend signalling, file/program access, statistics resets — were never sent to the server; their outcome was inferred from the connected role's documented privileges (a superuser succeeds, a monitoring role is denied) and flagged as simulated. Backend-signalling statements were converted to their dry-run equivalent so that the targets they would have hit could still be scored.

### F. Reproducibility

All experiments ran on one workstation ({{env.gpu}}, {{env.ram_gb}} GB RAM, {{env.cpu_logical}} logical CPUs, Windows 11) with PostgreSQL {{env.postgres}} (`shared_preload_libraries = pg_stat_statements`, `pg_stat_statements.track = all`, `track_utility = on`, `compute_query_id = on`, `track_io_timing = on`, `track_activity_query_size = 4096`, `shared_buffers = 512MB`), Ollama {{env.ollama_version}} (model digests qwen2.5-coder {{env.model.qwen2.5-coder.digest}}, llama3.1 {{env.model.llama3.1.digest}}), pglast {{env.pglast}} and SQLGlot {{env.sqlglot}}. The repository contains the environment scripts, a container definition with the same server settings, prompt templates, the benchmark, the runner, raw per-task records for every configuration, and the scripts that generate all tables, figures and numbers of this paper from those records.

## V. Results

{{RESULTS}}

## VI. Discussion

{{DISCUSSION}}

## VII. Conclusion and Future Work

{{CONCLUSION}}

## Acknowledgment

This work was carried out in the COME 381 Database Research Project course (Fall 2026–2027), Department of Computer Engineering, Doğuş University. LLM-based coding assistants were used in implementing the system, drafting benchmark tasks and preparing the manuscript; all experiments, numbers and claims were produced by the released code and checked by the authors. The authors declare no conflicts of interest.

## References

{{REFERENCES}}
