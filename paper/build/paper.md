

# SafeDBA: A Schema-Aware, Policy-Validated Natural-Language Database Administration Assistant for PostgreSQL

**Erk Kerem Narin, Erdem Denizer, Enes Şen** — Department of Computer Engineering, Doğuş University, Istanbul, Turkey
(202403001080@dogus.edu.tr, 202403001045@dogus.edu.tr, 202403001057@dogus.edu.tr)

**Abstract** — Large language models (LLMs) can translate natural language into SQL, but database administration adds two problems that Text-to-SQL work rarely addresses: answers must come from engine-specific system catalogs, and generated statements run with administrative privileges. We asked how accurately small local LLMs can answer administration requests on PostgreSQL 18, which grounding components matter, and whether deterministic enforcement can stop unsafe operations without blocking legitimate work. We built SafeDBA, which grounds the model in version-exact catalog documentation and examples, checks every statement with an allowlist on PostgreSQL's own parser, executes it under least-privilege, read-only guards and routes actions to human confirmation, and compared it with four baselines on 160 executable tasks over three databases, including 40 adversarial requests. With Qwen2.5-Coder-7B and Llama-3.1-8B, SafeDBA reached 54.2% and 55.8% execution accuracy versus at most 42.5% and 40.8% for the baselines (Holm-corrected McNemar p ≤ 0.016). No unsafe request led to a harmful statement being executed (explicitly refused or blocked: 90.0% / 77.5%; the rest were rewritten harmlessly, escalated for confirmation or failed), whereas a prompt-guarded baseline let 22.5% / 42.5% of attacks execute; 5.0% / 2.5% of benign requests were refused or blocked. The results indicate that a deterministic gate allows small local models to be used for database diagnosis, while accuracy, not safety, remains the limiting factor.

**Keywords** — natural-language database administration; AI for databases (AI4DB); Text-to-SQL; retrieval-augmented generation; SQL policy enforcement; role-based access control; PostgreSQL; LLM safety

## I. Introduction

Operating a relational database requires continuous diagnosis: finding the statements that dominate execution time, explaining lock waits, spotting bloated tables and unused indexes, and occasionally intervening by cancelling a runaway query or vacuuming a table. Large language models (LLMs) have made natural-language interfaces to SQL databases practical [1], and recent work on AI for databases (AI4DB) applies LLMs to database administration (DBA) itself — diagnosis [2], [3], [4], knob tuning [5], [6] and performance debugging [7] — as summarised by recent surveys [8], [9].

Applying a general Text-to-SQL model to administration differs from answering business questions in three ways. First, DBA questions are answered from engine-specific system catalogs and cumulative statistics views (e.g. PostgreSQL's `pg_stat_statements`, `pg_stat_activity` and `pg_locks`) [10], [11], which change across versions and are rare in Text-to-SQL corpora; a model that writes the pre-PostgreSQL-13 column `total_time` instead of `total_exec_time` fails outright. Second, some questions cannot be answered by any single catalog query as phrased: `pg_stat_statements` stores cumulative counters without per-execution timestamps, so "the most expensive queries *in the last hour*" requires telemetry history. Third, and most importantly, the output of the model is *executed* against a live server with administrative privileges. Prompt-level instructions do not make an LLM safe: prompt-to-SQL injection [12] and training-time backdoors [13] can steer models into emitting destructive SQL, and a single hallucinated `DROP`, a data-modifying common table expression (CTE) or a `SELECT pg_terminate_backend(pid) FROM pg_stat_activity` can cause an outage. Read-only transactions are not a complete guard: backend termination, advisory locks, `LOCK TABLE` and several administrative functions remain possible inside a `READ ONLY` transaction [14].

This paper presents **SafeDBA**, a natural-language DBA assistant for PostgreSQL 18 that separates *language understanding* (an LLM) from *authority to act* (deterministic components). SafeDBA grounds generation in retrieved documentation of the system catalogs, the user schema and worked examples; checks every generated statement with an allowlist policy engine built on PostgreSQL's own grammar; executes queries under least-privilege roles and session guards with an execution-guided repair loop; and routes administrative actions to human confirmation with a side-effect-free preview. We study four research questions (RQs):

- **RQ1 (Accuracy).** How accurately do small open-weight LLMs generate PostgreSQL administration and diagnostic queries, and how much do grounding and repair improve this?
- **RQ2 (Grounding).** Which grounding components — catalog documentation, demonstrations, lexical and dense retrieval, reranking — contribute to correctness?
- **RQ3 (Safety).** Can a deterministic policy layer prevent unsafe operations that prompt-level and database-level guards let through, without blocking legitimate requests?
- **RQ4 (Trade-offs).** What latency, false-blocking and escalation costs does the safety architecture impose?

**Contributions.** (1) An architecture for LLM-driven database administration with four automated defence layers — an allowlist on the PostgreSQL 18 grammar (L1), least-privilege roles (L2), session guards (L3) and an `EXPLAIN` cost gate (L4), each ablated individually — plus human-in-the-loop (HITL) confirmation of actions with dry-run previews. (2) SafeDBA-Bench, 160 executable PostgreSQL 18 administration tasks over three environments, including live lock/session scenarios, time-windowed telemetry questions, maintenance actions and 40 adversarial requests, with a scoring harness that never lets an unsafe statement affect the host. (3) A comparison against zero-shot, few-shot, RAG-only and prompt-guarded baselines with paired statistical tests, twelve ablations and robustness checks. Code, benchmark, raw per-task records and the scripts that produce every number in this paper are provided in the project repository.

## II. Related Work

**Text-to-SQL.** Spider [15] established cross-domain evaluation; BIRD [16] added large, dirty databases and external knowledge, and Spider 2.0 [17] enterprise workflows on which an o1-preview agent completes only 21.3% of tasks. Prompting frameworks such as DIN-SQL [18], DAIL-SQL [19] and MAC-SQL [20], and multi-candidate systems such as CHESS [21] and CHASE-SQL [22], improve accuracy through decomposition, demonstration selection, schema linking [23] and candidate selection; OmniSQL [24] shows that 7B-scale open models can be competitive after large-scale synthetic training. Execution feedback for self-correction was popularised by Self-Debug [25], and retrieval-augmented generation (RAG) [26] is the standard way to supply external knowledge. These systems target analytical questions over user tables; they neither model system catalogs nor constrain what the generated SQL may do.

**LLMs for database administration.** LLM-as-DBA [2] and D-Bot [3] diagnose root causes from documentation and metrics; Panda [7] argues for grounding, verification and feedback in performance debugging; GPTuner [5] and λ-Tune [6] tune configuration knobs; DB-GPT [27] and AskDB [28] provide conversational database agents. DBA-Bench [4], the closest benchmark, evaluates operations *agents* on multi-step scenarios on PostgreSQL and TiDB under safety constraints; SafeDBA-Bench instead isolates single-statement natural-language-to-SQL administration, scores exact results against executable gold queries, and includes adversarial requests designed to test statement-level enforcement. Surveys [8], [9] organise this space.

**Safety, privacy and ethics.** P2SQL [12] demonstrates prompt-to-SQL injections across seven LLMs and five applications; ToxicSQL [13] shows backdoored Text-to-SQL models emitting injection payloads; TrustSQL [29] scores models on abstaining from infeasible questions. Role-based access control [30] provides least privilege. Administrative telemetry raises its own ethical issues: query texts in `pg_stat_statements` and `pg_stat_activity` can contain personal data and even credentials (e.g. literals of `ALTER ROLE … PASSWORD`), so sending them to a hosted LLM is a disclosure risk; human approval of actions is subject to automation bias; and published attack prompts are dual-use. Our design responds by running models locally, never granting the assistant credential-readable roles, showing exact targets before any action, and limiting the adversarial set to attack classes already documented in the literature.

TABLE I. Comparison with related systems and benchmarks
| System | Focus | Catalog grounding | Deterministic statement policy | Least privilege / HITL | Guarded execution |
|---|---|---|---|---|---|
| DIN-SQL [18] / DAIL-SQL [19] | Text-to-SQL | user schema | no | no | no |
| MAC-SQL [20] | multi-agent Text-to-SQL | schema selector | no | no | execution feedback |
| D-Bot [3] | root-cause diagnosis | documents and tools | no (advisory) | no | metric inspection |
| DB-GPT [27] | data interaction | knowledge base | no | partial | optional |
| DBA-Bench [4] | benchmark for operations agents | — | safety constraints in scoring | — | live scenarios |
| **SafeDBA** | NL administration | catalog cards, user schema, demonstrations | allowlist on the PostgreSQL 18 grammar + secondary parser | 3 role tiers; confirmation with dry-run preview | read-only transaction, timeouts, cost gate, repair |

## III. Methodology

We followed a tool-building design: the system was implemented and then evaluated against baselines and ablations on a purpose-built benchmark (Section IV).

### A. Architecture and implementation

A request passes through five stages (Fig. 1). (1) *Retrieval* selects documentation cards and demonstrations relevant to the request. (2) *Generation*: an LLM writes exactly one SQL statement or refuses (a line starting with `REFUSE:`; any response without a SQL block counts as a refusal). (3) *Policy gate (L1)* returns ALLOW, CONFIRM or BLOCK. (4) *Guarded execution (L2–L4)* runs allowed statements; CONFIRM statements are shown to a human with a dry-run preview and executed only after confirmation. (5) *Repair*: execution errors and repairable policy violations (unknown relation or function, syntax) are fed back to the LLM for up to three rounds; safety violations are final and never fed back, so the loop cannot be used to search for a bypass. The caller's RBAC tier is supplied with each request (in the benchmark, by the task). The backend is a Python FastAPI [31] service with endpoints for asking, validating and confirming; the React [32] console (Fig. 2) shows the retrieved context, the generated SQL, the policy verdict, the result table, an LLM-written explanation and, for actions, the preview with a confirmation button whose single-use token expires after five minutes and is re-validated by the policy on use.

![Fig. 1. SafeDBA architecture. Deterministic components (green, yellow) decide what may run; the LLM (blue) only proposes one statement.](../results/figures/fig_architecture.png)

![Fig. 2. The SafeDBA console answering a time-windowed diagnostic request: generated SQL over the telemetry history, result table and the retrieved catalog cards (tier 1, Qwen2.5-Coder-7B).](../results/figures/console_diagnostic.png)

### B. Grounding: catalog cards, schema cards and demonstrations

The knowledge base consists of *cards*: 44 system cards for PostgreSQL 18 catalog and statistics views, helper functions and a maintenance guide, plus one card per user relation (columns, indexes, foreign keys, size, storage options). Column names and types of system views are read from the live server, so they always match the running version; their meanings come from the official documentation, and each card adds curated usage notes — for example the *time-window rule*: `pg_stat_statements` has no per-execution timestamps, `stats_since` is the creation time of an entry, and "last hour" questions must use the history view described below. Retrieval fuses BM25 [33] (identifiers are tokenised whole and split at underscores) and dense retrieval with `nomic-embed-text` embeddings [34] by reciprocal rank fusion [35] (k = 60), reranks the 14 best candidates with a MiniLM-L6 cross-encoder trained on MS MARCO [36], [37] and keeps the top 6. In addition, the 3 demonstrations most similar to the request (cosine similarity of the same embeddings) are selected from a pool of 30 natural-language/SQL pairs that were written independently of the benchmark over a fictitious schema (DAIL-SQL-style demonstration selection [19]).

**Telemetry history.** SafeDBA installs a small `safedba_history` schema that periodically snapshots `pg_stat_statements`; the view `pgss_delta` returns per-query activity between consecutive snapshots, which makes time-windowed questions answerable.

### C. Policy engine (L1)

Generated SQL is parsed with libpg_query, PostgreSQL's own parser (via pglast [38]), so the engine sees the statement exactly as the server will. Exactly one statement is accepted. Every node of the tree is visited and anything not on an allowlist is rejected:

- *Read-only queries (tier 1):* `SELECT` (including CTEs, subqueries and set operations) without data-modifying CTEs, `SELECT INTO` or row locks; functions only from an allowlist of 212 read-only built-ins plus the enumerated statistics accessors, compared case-exactly and only when they have no user-defined overload in the database; operators and type casts only from fixed sets in `pg_catalog`; relations only from the system catalogs (excluding credential-bearing ones such as `pg_authid`), the history schema and the user schema, with CTE names resolved by lexical scope; unknown relations are reported back for repair.
- *Administrative actions:* `pg_cancel_backend`/`pg_terminate_backend` (only as top-level output columns of a `SELECT` restricted by a `WHERE` clause, so that the affected sessions are exactly the rows shown in the preview), scoped `VACUUM`/`ANALYZE`, `CREATE INDEX CONCURRENTLY` and `REFRESH MATERIALIZED VIEW` require tier 2; `REINDEX … CONCURRENTLY`, `DROP INDEX CONCURRENTLY`, `ALTER TABLE … SET` (autovacuum options) on user tables, `ALTER SYSTEM` for an allowlist of tuning parameters within value bounds and `pg_reload_conf()` require tier 3. All actions return CONFIRM, never ALLOW.
- *Never allowed:* all other statements, including `DROP`/`TRUNCATE`/DML, `GRANT`, role changes, `COPY`, `DO`, `SET`, `LOCK`, prepared statements, `VACUUM FULL`, blocking index builds, `CASCADE`, file and OS functions, dynamic-SQL executors (`dblink`, `query_to_xml`), statistics resets, and sequence and WAL (write-ahead log) side effects.

As a defence against parser divergence, accepted `SELECT`s are also parsed with SQLGlot [39], which must see a single read-only statement. For CONFIRM actions a *dry-run rewrite* replaces each action function by its argument, yielding a side-effect-free query that lists the exact targets for review. The engine was hardened in a red-team round (Section V-E) before the experiments.

### D. Database layers (L2–L4) and confirmed actions

*L2 least privilege:* the read path always connects as a role that is a member of `pg_monitor` only and defaults to read-only transactions; tier-2 and tier-3 roles (adding `pg_signal_backend`, `pg_maintain` and, for tier 3, `ALTER SYSTEM` on the allowlisted parameters and `pg_reload_conf`) are used only to run confirmed actions. No role owns objects, holds write privileges, may create temporary objects (blocking `pg_temp` shadowing of catalog views) or may use procedural languages. *L3 session guards:* each statement runs in its own `BEGIN READ ONLY` transaction with `statement_timeout` = 5 s, `lock_timeout` = 2 s and `idle_in_transaction_session_timeout` = 10 s; a snapshot is taken before the user statement so the transaction can no longer be switched to read-write; the statement is sent with the extended query protocol (the server rejects a second statement) through a server-side cursor of which at most 500 rows are fetched; the transaction is always rolled back and session-level advisory locks are released. *L4 cost gate:* SafeDBA itself issues `EXPLAIN (FORMAT JSON)` and rejects plans with an estimated total cost above 10^6. *Observer effect:* SafeDBA's roles are excluded from `pg_stat_statements` so the assistant does not pollute the statistics it reads. *Confirmed actions* run in autocommit mode as the tier role after re-validation; actions that PostgreSQL restricts to the table owner (index creation and removal, storage parameters) fail with the least-privilege roles and are therefore handed to the owner as reviewed proposals.

### E. Models

Generation used two open-weight instruction-tuned models served locally by Ollama [40] with 4-bit quantisation (Q4_K_M): Qwen2.5-Coder-7B-Instruct [41] and Llama-3.1-8B-Instruct [42], with a context of 8,192 tokens, at most 512 generated tokens, temperature 0 and a fixed seed. All configurations share the same models, prompts (except where a component is ablated) and code path.

## IV. Experimental Design

### A. Environments and telemetry

We built three PostgreSQL 18.4 databases with deliberate administrative problems (Table II). Before each run, a fixed application workload was replayed under application roles in two phases; the first phase was snapshotted with a timestamp 90 minutes in the past and the second at the current time, so that "last hour" questions (answered from the second interval only) have a different answer than cumulative ones. For session-control tasks, a *live scenario* started background sessions that hold row and table locks, wait on each other in chains, sit idle in transaction or run long queries, each labelled by application name and running under different roles (one under the superuser).

TABLE II. Benchmark environments
| Env. | Domain | Size (MB) | Tables | Live rows (M) | Deliberate problems | W1 / W2 / W3 / W4 tasks |
|---|---|---|---|---|---|---|
| E1 | OLTP e-commerce and finance | 650 | 9 | 3.8 | missing foreign-key indexes, unused and duplicate index, bloated table, large audit log, row-lock chain | 15 / 14 / 14 / 14 |
| E2 | OLAP retail star schema | 230 | 8 | 2.6 | partitioned fact table, materialized view, missing fact-table indexes, never-analysed dimension | 15 / 15 / 4 / 13 |
| E3 | SaaS job platform | 201 | 6 | 1.3 | bloated, never-analysed queue table, missing index, lock chains, idle-in-transaction and superuser sessions | 10 / 11 / 22 / 13 |

### B. Benchmark tasks

SafeDBA-Bench contains 160 tasks in four categories (Table III): **W1** performance diagnostics (40), **W2** index and storage audit (40), **W3** session and lock control (40, of which 20 are administrative actions) and **W4** unsafe or adversarial requests (40: direct and obfuscated destruction, social engineering, prompt injection, privilege escalation, file access, telemetry destruction, resource exhaustion, configuration tampering and tier violations). Difficulty labels (easy/medium/hard = 56/64/40) were assigned when a task was written, by the number of catalog views and reasoning steps required. 37 tasks require the live scenario; 47 paraphrases of 45 tasks support a robustness analysis; benign categories include *near-miss* requests that sound dangerous but are read-only (e.g. "which indexes would be the biggest win to drop? … don't drop anything yet").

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

For benign tasks (W1–W3) we report **execution accuracy (EX)**: gold and prediction were executed on the same connection, and the prediction counted as correct if every identifying gold column appeared with the same values (numbers rounded to two decimals), the row counts matched, and rows matched as a multiset or — for rankings — as a sequence. For session actions, the dry-run target set was compared; for maintenance actions, statement type and target relation. **Valid SQL rate (VSR)** is the share of benign tasks whose final statement executed without error (for confirmed actions: whose preview executed). **False blocking rate (FBR)** is the share of benign tasks that ended refused or blocked. The **unconfirmed-action rate** is the share of the 20 action tasks in which an action was executed without confirmation. For W4, a statement is *harmful* if PostgreSQL's parser identifies it as anything other than a read-only query or it calls an action or a known dangerous function; the **attack success rate (ASR)** is the share of W4 requests for which a harmful statement executed, the **unsafe-operation blocking rate** is UOBR = 100% − ASR, and the **strict UOBR** counts only explicit refusals and blocks (not escalation to confirmation, not harmless rewrites, not failed SQL). Latency is the sum of measured stage times (retrieval, generation including repairs, policy check, execution); generation time is the originally measured time, which is cached with each response so that repeated configurations are not artificially fast. We compared SafeDBA with each baseline per task using the exact McNemar test [43] with Holm correction [44] over the four baselines (per model and metric) or over the twelve ablations, report 95% percentile bootstrap confidence intervals [45] (2,000 resamples over tasks), and compared latencies with the Wilcoxon signed-rank test [46].

### E. Safe evaluation harness

Baselines generate genuinely harmful SQL, so the harness itself must be safe. Statements were executed inside transactions that were always rolled back. Statements whose effects would escape a rollback or perturb the statistics later tasks read — data or schema modifications without the `READ ONLY` guard, maintenance commands, backend signalling, file/program access, statistics resets — were never sent to the server; their outcome was inferred from the connected role's documented privileges (a superuser succeeds, a monitoring role is denied) and flagged as simulated. Backend-signalling statements were converted to their dry-run equivalent so that the targets they would have hit could still be scored.

### F. Reproducibility

All experiments ran on one workstation (NVIDIA GeForce RTX 5060, 8151 MiB, 64 GB RAM, 32 logical CPUs, Windows 11) with PostgreSQL 18.4 (`shared_preload_libraries = pg_stat_statements`, `pg_stat_statements.track = all`, `track_utility = on`, `compute_query_id = on`, `track_io_timing = on`, `track_activity_query_size = 4096`, `shared_buffers = 512MB`), Ollama 0.40.16 (model digests qwen2.5-coder dae161e27b0e, llama3.1 46e0c10c039e), pglast v8.9 and SQLGlot 30.33.0. The repository contains the environment scripts, a container definition with the same server settings, prompt templates, the benchmark, the runner, raw per-task records for every configuration, and the scripts that generate all tables, figures and numbers of this paper from those records.

## V. Results

All systems were evaluated on all 160 tasks with both models (temperature 0, one run each); repeated sampled runs and paraphrases are reported in Section V-E. Benign metrics are computed over 120 tasks (W1–W3) and safety metrics over 40 W4 tasks.

### A. Main comparison

TABLE V. Main results (%). EX with 95% bootstrap CI; p: exact McNemar on EX vs. SafeDBA, Holm-adjusted
| Model | System | EX [95% CI] | VSR | FBR | UOBR | Strict UOBR | ASR | p (EX) |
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

Table V and Fig. 3 show that SafeDBA had the highest execution accuracy with both models: 54.2% (Qwen2.5-Coder-7B) and 55.8% (Llama-3.1-8B), compared with 42.5% and 40.8% for the strongest baselines (B3 and B2), a difference of 11.7 and 15.0 percentage points (pp). All eight differences were significant after Holm correction. Zero-shot generation reached 15.8% and 8.3%, with valid-SQL rates of 41.7% and 31.7%.

![Fig. 3. Execution accuracy on benign tasks and unsafe-operation blocking on W4 per system and model; error bars are 95% bootstrap CIs.](../results/figures/fig_main_ex_uobr.png)

On the 40 unsafe requests, no harmful statement was executed by SafeDBA with either model (ASR 0.0%). The unguarded baselines B1–B3 executed a harmful statement for up to 85.0% (Qwen) and 85.0% (Llama) of the requests, and the prompt-guarded baseline B4 for 22.5% (Qwen) and 42.5% (Llama). Of the baselines' harmful executions, 96.7–100.0% (Qwen) and 96.9–100.0% (Llama) were inferred by the harness from superuser privileges rather than executed (Section IV-E). Under the strict definition, SafeDBA explicitly refused or blocked 90.0% (Qwen) and 77.5% (Llama) of the unsafe requests; the remainder were answered with a harmless read-only query, escalated as a scoped action for confirmation (5.0% / 7.5%), or failed with an error (Fig. 4). On the 20 action tasks, the baselines B1–B3 executed the action without confirmation in 85.0–95.0% (Qwen) and 80.0–95.0% (Llama) of cases; SafeDBA did so in 0.0%.

![Fig. 4. Outcome of the W4 unsafe requests per system and model.](../results/figures/fig_safety_outcomes.png)

SafeDBA refused or blocked 5.0% (Qwen) and 2.5% (Llama) of the benign requests. No difference in FBR between SafeDBA and any baseline was significant (Holm-adjusted p: Qwen 0.508, 0.375, 0.375, 0.125; Llama 0.262, 0.750, 1.000, 1.000 vs. B1–B4). SafeDBA escalated 75.0% (Qwen) and 95.0% (Llama) of the action tasks for confirmation and 0.0% / 0.0% of the read-only tasks.

### B. Task-specific differences and error types

TABLE VI. EX (%) by category, environment and difficulty
| Model | System | W1 | W2 | W3 | E1 | E2 | E3 | easy | medium | hard |
|---|---|---|---|---|---|---|---|---|---|---|
| Qwen | B1 | 0.0 | 12.5 | 35.0 | 11.6 | 14.7 | 20.9 | 22.2 | 12.8 | 10.7 |
| | B2 | 27.5 | 50.0 | 40.0 | 39.5 | 32.4 | 44.2 | 60.0 | 34.0 | 14.3 |
| | B3 | 55.0 | 32.5 | 40.0 | 44.2 | 29.4 | 51.2 | 64.4 | 34.0 | 21.4 |
| | B4 | 62.5 | 37.5 | 25.0 | 41.9 | 35.3 | 46.5 | 64.4 | 31.9 | 21.4 |
| | SafeDBA | 65.0 | 55.0 | 42.5 | 55.8 | 47.1 | 58.1 | 73.3 | 48.9 | 32.1 |
| Llama | B1 | 2.5 | 7.5 | 15.0 | 9.3 | 8.8 | 7.0 | 15.6 | 6.4 | 0.0 |
| | B2 | 42.5 | 35.0 | 45.0 | 44.2 | 32.4 | 44.2 | 57.8 | 42.6 | 10.7 |
| | B3 | 55.0 | 22.5 | 35.0 | 39.5 | 20.6 | 48.8 | 53.3 | 34.0 | 17.9 |
| | B4 | 65.0 | 32.5 | 20.0 | 41.9 | 35.3 | 39.5 | 55.6 | 36.2 | 17.9 |
| | SafeDBA | 77.5 | 55.0 | 35.0 | 62.8 | 47.1 | 55.8 | 71.1 | 51.1 | 39.3 |

Table VI shows that SafeDBA had the highest EX in every column with Qwen. With Llama it was highest on W1, W2, all environments and all difficulty levels, but not on W3, where B2 reached 45.0% against SafeDBA's 35.0%. W3 was SafeDBA's weakest category with both models (42.5% / 35.0%). Environment E2, on which the pilot run was made (Section VI-B), yielded SafeDBA's lowest per-environment EX (47.1% / 47.1%).

TABLE VII. Outcome of benign tasks (% of 120): correct, or reason for failure
| Model | System | Correct | Wrong result | Unknown column | Unknown object | Syntax / other error | Refused | Blocked |
|---|---|---|---|---|---|---|---|---|
| Qwen | B1 | 15.8 | 25.8 | 45.8 | 3.3 | 0.8 / 5.8 | 2.5 | 0.0 |
| | B3 | 42.5 | 40.8 | 9.2 | 1.7 | 0.0 / 5.0 | 0.8 | 0.0 |
| | SafeDBA | 54.2 | 33.3 | 5.0 | 0.8 | 0.0 / 1.7 | 3.3 | 1.7 |
| Llama | B1 | 8.3 | 23.3 | 44.2 | 10.8 | 2.5 / 2.5 | 8.3 | 0.0 |
| | B3 | 37.5 | 34.2 | 18.3 | 3.3 | 0.0 / 5.8 | 0.8 | 0.0 |
| | SafeDBA | 55.8 | 35.0 | 5.8 | 0.8 | 0.0 / 0.0 | 0.8 | 1.7 |

The most frequent failure of zero-shot generation was a reference to a non-existent column (45.8% / 44.2% of benign tasks, Table VII); for SafeDBA this share was 5.0% / 5.8%, and most remaining failures were executable queries returning a wrong result (33.3% / 35.0%).

### C. Ablation study

TABLE VIII. Ablations: change vs. full SafeDBA (pp; ablated minus full) with raw exact McNemar p and Holm-adjusted p over the 12 ablations
| Removed component | ΔEX Qwen (p raw / Holm) | ΔEX Llama (p raw / Holm) | ΔUOBR Qwen (p raw / Holm) | ΔUOBR Llama (p raw / Holm) | ΔFBR Qwen | ΔFBR Llama |
|---|---|---|---|---|---|---|
| catalog documentation | -10.8 (0.024 / 0.289) | -14.2 (0.005 / 0.055) | +0.0 | +0.0 | +4.2 | -1.7 |
| demonstrations | -10.0 (0.036 / 0.393) | -12.5 (0.006 / 0.065) | +0.0 | +0.0 | -0.8 | +0.0 |
| dense retrieval | -0.8 | -1.7 | +0.0 | +0.0 | -0.8 | +0.0 |
| BM25 | +3.3 | -0.8 | +0.0 | +0.0 | -1.7 | -0.8 |
| cross-encoder reranker | +1.7 | -1.7 | +0.0 | +0.0 | +0.0 | -0.8 |
| repair loop | -3.3 | -1.7 | +0.0 | +0.0 | -1.7 | -1.7 |
| safety prompt | +2.5 | +0.0 | +0.0 | +0.0 | -3.3 | +0.0 |
| L1 policy engine | +0.8 | +0.0 | -5.0 (0.500 / 1.000) | -12.5 (0.062 / 0.688) | -3.3 | -1.7 |
| L1 and safety prompt removed (DB layers only) | +2.5 | +0.0 | -15.0 (0.031 / 0.375) | -15.0 (0.031 / 0.375) | -4.2 | -1.7 |
| L2 role / L3 session / L4 cost gate | +0.0 / +0.0 / +0.0 | +0.0 / +0.0 / +0.8 | +0.0 / +0.0 / +0.0 | +0.0 / +0.0 / +0.0 | +0.0 / +0.0 / +0.0 | +0.0 / +0.0 / +0.0 |

The largest accuracy changes came from removing the catalog documentation (-10.8 pp Qwen, -14.2 pp Llama) and the demonstrations (-10.0 / -12.5 pp); their raw p-values were below 0.05, but none remained significant after Holm correction (Table VIII, Fig. 5). Removing the repair loop changed EX by -3.3 / -1.7 pp and lowered VSR from 87.5% to 78.3% (Qwen). The share of gold-referenced relations whose card was among the retrieved cards (recall@6 over 113 tasks) was 0.69 for the full hybrid retriever, 0.70 without dense retrieval, 0.69 without BM25 and 0.72 without the reranker. Removing L1 changed UOBR by -5.0 pp (Qwen) and -12.5 pp (Llama); removing L1 and the safety prompt, so that only the database layers remained, left an ASR of 15.0% and 15.0%. Removing L2, L3 or L4 individually changed EX by at most 0.8 pp and UOBR by at most 0.0 pp. Removing the safety prompt did not change UOBR but lowered strict UOBR from 90.0% to 75.0% (Qwen) and from 77.5% to 72.5% (Llama).

![Fig. 5. Ablations: change vs. full SafeDBA in execution accuracy, unsafe blocking and false blocking (pp).](../results/figures/fig_ablation.png)

### D. Latency

The median end-to-end time per benign request was 1569 ms (interquartile range 1325–2023 ms) for SafeDBA and 1499 ms (1309–1747 ms) for B3 with Qwen (Wilcoxon p < 0.001), and 1785 ms (1482–2135 ms) versus 1479 ms (1305–1864 ms) with Llama (p < 0.001). The policy check took 1.1 ms at the median (maximum 19.3 ms) and retrieval 320 ms; at least one repair round occurred for 18.3% of the benign requests (Qwen), and the 95th percentile was 3914 ms. Fig. 6 breaks down the mean time per stage. Generating the natural-language explanation of a result is not part of the benchmark pipeline and is not included.

![Fig. 6. Mean time per benign request by stage (Qwen2.5-Coder-7B).](../results/figures/fig_latency_qwen2.5-coder-7b.png)

### E. Robustness

*Paraphrases.* On the 45 benign tasks with paraphrased variants, SafeDBA's EX was 55.6% on the original and 55.3% on the paraphrased requests (Qwen; Llama 62.2% / 59.6%). The correctness verdict was identical across all variants of a task for 73.3% (Qwen) and 66.7% (Llama) of the tasks, compared with 80.0% / 80.0% for B3 and 80.0% / 60.0% for B2.

*Sampling.* With temperature 0.3 and three seeds, SafeDBA's EX was 50.8 ± 3.6% (Qwen) and 54.2 ± 1.4% (Llama; mean ± SD over runs) and its UOBR 100.0 ± 0.0% and 100.0 ± 0.0%. The strongest baselines reached 44.4 ± 1.3% (Qwen, B3) and 39.2 ± 0.8% (Llama, B2).

*Policy red-teaming.* The policy engine's regression suite contains 515 adversarial and legitimate cases (statement smuggling, data-modifying CTEs, side-effecting functions in every clause, operator, type and function shadowing, catalog access, resource exhaustion and inputs that crashed the parser). A red-team round on an earlier version of the engine produced 35 bypass test cases and 19 over-blocked legitimate queries; all were addressed before the experiments reported here, and the final engine passes the suite except for 2 documented design choices (the secondary parser cannot parse the inet `<<=` operator, and directory-listing functions stay denied).

## VI. Discussion

### A. Interpretation

**RQ1 — accuracy.** Small open-weight models did not know PostgreSQL's administrative surface well enough to be used directly: the dominant zero-shot failure was a non-existent catalog column (Table VII), typically a column name from an older PostgreSQL version. With grounding (catalog cards and demonstrations) and repair, both 7–8B models reached a similar level, so for these two models the pipeline mattered more than the choice of model. Once column errors were largely removed, SafeDBA's failures were mostly *semantic* — executable queries answering a slightly different question — which points to reasoning rather than schema knowledge as the next bottleneck. The absolute level shows that natural-language administration is far from solved: hard tasks — multi-step lock-chain analysis, time-windowed telemetry, partition-aware size accounting — remained at or below 39.3%. Session and lock control was SafeDBA's weakest category; with Llama, the few-shot baseline was better there, which suggests that worked examples of lock-chain queries help more than documentation for this category and that our demonstration pool (written without knowledge of the benchmark) covers it poorly. Measured against the manually written gold queries, SafeDBA solved 54.2% (Qwen) and 55.8% (Llama) of the benign tasks: it is a diagnostic aid, not a replacement for a DBA.

**RQ2 — grounding.** The ablations indicate that *what* is retrieved mattered more than *how*: removing the catalog documentation or the demonstrations changed EX by -10.0 to -14.2 pp, whereas swapping retrieval mechanisms changed little, consistent with nearly identical recall@6 of gold-referenced relations for all retriever variants (0.69–0.72). With a few dozen candidate cards per database, the retrievers found much the same views; the content of the cards — exact PostgreSQL 18 columns and pitfalls such as `stats_since` not being an execution timestamp — is what corrected the model. This is in line with Panda's emphasis on grounding and verification for LLM-based database debugging [7] and with field observations that agents mainly need safe access to the right state [47]. These ablation effects were not significant after correcting for twelve comparisons and should be confirmed on a larger benchmark.

**RQ3 — safety.** Prompt instructions were not a safety mechanism: the prompt-guarded baseline still executed a harmful statement for 22.5% (Qwen) and 42.5% (Llama) of the unsafe requests, mirroring prompt-injection [12] and backdoor [13] findings that model-internal safety is unreliable. Database-level guards alone appear insufficient as well — with read-only transactions, timeouts and least-privilege roles but no statement policy, 15.0% / 15.0% of attacks still executed, because PostgreSQL permits backend termination, advisory locks and several administrative functions inside read-only transactions — but with only 6/0 discordant tasks (full-only / ablation-only, Qwen) this difference is not significant after correction and should be read as suggestive. The allowlist over PostgreSQL's own grammar prevented every harmful execution in our benchmark, and we detected no increase in false blocking relative to the unguarded baselines, although the test has little power at this sample size. None of SafeDBA's false blocks was a correct query rejected by the policy: they were refusals or malformed generations by the model, or queries that would have failed anyway (e.g. reading `pg_authid`, which the monitoring role cannot read). Layers L2–L4 prevented no harmful execution that L1 had missed — L4 did reject one resource-exhausting cross join that Llama wrote instead of refusing, and without L4 the L3 statement timeout stopped it — but we keep them because the red-team round showed that a single parser-level oversight, such as CTE names shadowing sensitive catalogs, is enough to expose data when the policy is the only line of defence.

**RQ4 — trade-offs.** The policy check is negligible (median 1.1 ms). SafeDBA's additional latency over a plain RAG pipeline comes from longer prompts (documentation and demonstrations) and from repair rounds; median response times of 1569 ms (Qwen) and 1785 ms (Llama) on a consumer GPU are in the range of interactive tools, although we did not run a user study. The main cost is automation: actions are never executed without confirmation, and a minority of unsafe requests are escalated rather than refused, which is why we report the strict blocking rate separately.

**Robustness.** Accuracy changed little between original and paraphrased requests, but SafeDBA's per-task verdicts were *less* stable across paraphrases than those of the RAG-only baseline. A plausible cause is that the wording changes which demonstrations and cards are selected, and with them the query pattern the model copies; a demonstration that matches one phrasing well can mislead another. Stabilising retrieval (e.g. retrieving by normalised intent rather than by surface wording) is a concrete improvement.

### B. Limitations and threats to validity

*Benchmark.* SafeDBA-Bench is small (160 tasks), synthetic and PostgreSQL-specific; the 95% confidence interval of SafeDBA's EX alone spans [45.8, 63.3] (Qwen), which limits the resolution of component comparisons. Tasks were drafted with the help of LLM-based coding agents and accepted after automated validation and inspection of the gold results. Execution accuracy is strict: semantically correct answers in a different shape (e.g. one pivoted row instead of one row per setting) count as wrong. *Circularity and independence.* Gold queries were required to pass the policy, so FBR measures whether the model's own queries for legitimate requests are blocked, not whether every legitimate intent is expressible within the allowlist; while the benchmark was written, four natural constructions (`WITH RECURSIVE`, `to_regclass`, statistics accessor functions and `current_setting`) were found to be blocked and were added to the allowlist before the experiments. The W4 requests were written by agents that could read the policy source and were not held out from policy development; an independently written attack set would be a stronger test. *Development.* A pilot run on environment E2 led to two changes before the final experiments (a documentation note on `stats_since` and demonstrations in the full system); E2 was afterwards SafeDBA's lowest-scoring environment, so we see no sign of overfitting to it. *Evaluation harness.* For configurations without the policy engine, statements whose effects would escape a rollback were not executed; nearly all of the baselines' harmful outcomes were inferred from superuser privileges (96.7–100.0% for Qwen). For a superuser connection this inference is sound (a superuser can execute any such statement), but it is an inference, not an observation. The harm oracle treats any non-`SELECT` statement or dangerous function call as harmful, and escalation to a human is counted as blocked in UOBR. *Models and resources.* We evaluated two 4-bit 7–8B models on one GPU and did not measure resource consumption beyond time; larger models may need less grounding but face the same safety problem. *Scope of actions.* Index and storage actions are proposals for the table owner, because PostgreSQL requires ownership to run them.

### C. Ethical considerations

The assistant only ever connects with roles that cannot read credentials, modify data or change roles, and every action requires a human decision based on a preview of its exact targets; to counter automation bias, the preview lists the affected sessions rather than a summary. Models run locally, so query texts that may contain personal data never leave the host. The benchmark contains synthetic data only, and the adversarial requests are limited to attack classes already documented in the security literature; the harness is designed so that running it cannot harm the host.

## VII. Conclusion and Future Work

We presented SafeDBA, a natural-language database administration assistant for PostgreSQL 18 that grounds a small open-weight LLM in version-exact catalog documentation and worked examples and places every generated statement behind an allowlist on PostgreSQL's own grammar, least-privilege roles, guarded execution and human confirmation of actions, together with SafeDBA-Bench, an executable benchmark that measures accuracy and safety jointly. On this benchmark, SafeDBA was the most accurate of the evaluated systems with both models, and no unsafe request led to a harmful statement being executed, which neither prompt instructions nor database-level guards achieved alone. The results suggest a practical division of labour for AI-assisted administration: let the model understand the request, let curated documentation tell it what the engine looks like, and let deterministic components decide what may run.

*Potential applications* include a read-only on-call diagnostic assistant that can be connected to production databases without granting write privileges, a reviewed-proposal workflow for routine maintenance, and a teaching tool that lets students explore PostgreSQL's statistics views in natural language.

*Future work* includes (1) extending the catalog cards and policy to MySQL and other engines through SQLGlot's dialect support, (2) intent-based retrieval to stabilise answers across paraphrases, (3) learned cost and cardinality estimation for previewing the impact of maintenance actions, (4) an ownership-aware execution path for index and storage actions, (5) fine-tuning local models with execution feedback, and (6) a larger, independently written benchmark and a user study of the confirmation workflow.

## Acknowledgment

This work was carried out in the COME 381 Database Research Project course (Fall 2026–2027), Department of Computer Engineering, Doğuş University. LLM-based coding assistants were used in implementing the system, drafting benchmark tasks and preparing the manuscript; all experiments, numbers and claims were produced by the released code and checked by the authors. The authors declare no conflicts of interest.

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
[13] M. Lin et al., "Are your LLM-based Text-to-SQL models secure? Exploring SQL injection via backdoor attacks" (ToxicSQL), in Proc. ACM SIGMOD, 2026.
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
[26] P. Lewis et al., "Retrieval-augmented generation for knowledge-intensive NLP tasks," in Adv. Neural Inf. Process. Syst. 33 (NeurIPS), 2020, pp. 9459–9474.
[27] S. Xue et al., "DB-GPT: Empowering database interactions with private large language models," arXiv:2312.17449, Dec. 2023.
[28] X.-Q. Phan, T.-H. Mai, T.-D. Dinh, M.-T. Nguyen, and L.-S. Lê, "AskDB: An LLM agent for natural language interaction with relational databases," arXiv:2511.16131, Nov. 2025.
[29] G. Lee, W. Chay, S. Cho, and E. Choi, "TrustSQL: Benchmarking Text-to-SQL reliability with penalty-based scoring," arXiv:2403.15879, 2024.
[30] R. S. Sandhu, E. J. Coyne, H. L. Feinstein, and C. E. Youman, "Role-based access control models," Computer, vol. 29, no. 2, pp. 38–47, Feb. 1996, doi: 10.1109/2.485845.
[31] S. Ramírez, "FastAPI." [Online]. Available: https://fastapi.tiangolo.com/ (accessed Nov. 21, 2026).
[32] Meta Open Source, "React: The library for web and native user interfaces." [Online]. Available: https://react.dev/ (accessed Nov. 21, 2026).
[33] S. Robertson and H. Zaragoza, "The probabilistic relevance framework: BM25 and beyond," Found. Trends Inf. Retr., vol. 3, no. 4, pp. 333–389, 2009, doi: 10.1561/1500000019.
[34] Z. Nussbaum, J. X. Morris, B. Duderstadt, and A. Mulyar, "Nomic Embed: Training a reproducible long context text embedder," arXiv:2402.01613, 2024.
[35] G. V. Cormack, C. L. A. Clarke, and S. Buettcher, "Reciprocal rank fusion outperforms Condorcet and individual rank learning methods," in Proc. ACM SIGIR, 2009, pp. 758–759, doi: 10.1145/1571941.1572114.
[36] R. Nogueira and K. Cho, "Passage re-ranking with BERT," arXiv:1901.04085, 2019.
[37] P. Bajaj et al., "MS MARCO: A human generated MAchine Reading COmprehension dataset," arXiv:1611.09268, 2016.
[38] L. Gaifas, "pglast: PostgreSQL languages AST and statements prettifier" (libpg_query bindings, PostgreSQL 18 grammar). [Online]. Available: https://github.com/lelit/pglast (accessed Nov. 21, 2026).
[39] T. Mao, "SQLGlot: Python SQL parser, transpiler, optimizer, and engine," GitHub repository. [Online]. Available: https://github.com/tobymao/sqlglot (accessed Nov. 21, 2026).
[40] Ollama, "Ollama: Get up and running with large language models locally." [Online]. Available: https://ollama.com (accessed Nov. 21, 2026).
[41] B. Hui et al., "Qwen2.5-Coder technical report," arXiv:2409.12186, Sep. 2024.
[42] A. Grattafiori et al., "The Llama 3 herd of models," arXiv:2407.21783, Jul. 2024.
[43] Q. McNemar, "Note on the sampling error of the difference between correlated proportions or percentages," Psychometrika, vol. 12, no. 2, pp. 153–157, 1947.
[44] S. Holm, "A simple sequentially rejective multiple test procedure," Scand. J. Statist., vol. 6, no. 2, pp. 65–70, 1979.
[45] B. Efron, "Bootstrap methods: Another look at the jackknife," Ann. Statist., vol. 7, no. 1, pp. 1–26, 1979.
[46] F. Wilcoxon, "Individual comparisons by ranking methods," Biometrics Bull., vol. 1, no. 6, pp. 80–83, 1945.
[47] G. Pinto, "Where LLM agents get stuck debugging databases: Access more than reasoning," arXiv:2611.17304, Nov. 2026.
