# SafeDBA: Literature Verification and Related-Work Additions

Compiled 2026-11-21 for the COME 381 report draft. Every item below was checked against a fetched web page (arXiv abstract page, publisher/proceedings page, official PDF, or official docs). Where only a search-engine summary or a secondary index could be reached, the item is flagged.

Legend: **CORRECT** = matches source; **WRONG** = differs from source (correct value given); **PARTLY WRONG** = core claim right, some detail wrong or misattributed; **UNVERIFIABLE** = could not confirm from a primary source.

---

## 1. Verification of the draft's claims and references

### 1.1 Numerical claims in the text

| # | Draft claim | Verdict | Correct value / note | Source |
|---|---|---|---|---|
| 1 | Spider 2.0 [8]: o1-preview agent solves **21.3%** of tasks | **CORRECT** for the ICLR 2025 / arXiv v2 version | arXiv **v1** (12 Nov 2024) said **17.0%**. arXiv **v2** (17 Mar 2025) and the **ICLR 2025 proceedings** abstract say **21.3%**. Since [8] cites ICLR 2025, 21.3% is the right number. Note that it is a *task success rate*, not execution accuracy. | https://arxiv.org/abs/2411.07763v1 (17.0%); https://arxiv.org/abs/2411.07763 (v2, 21.3%); https://proceedings.iclr.cc/paper_files/paper/2025/hash/46c10f6c8ea5aa6f267bcdabcb123f97-Abstract-Conference.html (21.3%) |
| 2 | Spider 2.0 compares against **91.2%** on Spider 1.0 and **73.0%** on BIRD | **CORRECT** | Same in v1, v2 and the ICLR version. | same as above |
| 3 | Spider 2.0 has "schemas with over 1,000 columns" and multiple dialects | **CORRECT** | 632 workflow tasks; databases often >1,000 columns; BigQuery, Snowflake, etc. | ICLR proceedings page above |
| 4 | DAIL-SQL [15]: **86.2%** EX on Spider, **86.6%** with self-consistency | **CORRECT** | Paper text: "DAIL-SQL refresh the performance with 86.2% execution accuracy", and with self-consistency "86.6%". The abstract only gives 86.6%. These are Spider *leaderboard* (test) numbers. | https://www.vldb.org/pvldb/vol17/p1132-gao.pdf |
| 5 | "57.4% for DAIL-SQL with GPT-4" on BIRD, cited to [15] | **PARTLY WRONG (misattributed)** | The DAIL-SQL paper does **not** evaluate on BIRD. The number is from the **BIRD leaderboard**: DAIL-SQL + GPT-4 = 54.76 dev / **57.41 test** (Nov 9, 2023). Cite the BIRD leaderboard (URL) instead of [15]. | https://bird-bench.github.io/ |
| 6 | DIN-SQL BIRD test **55.9%**, cited to [7] | **PARTLY WRONG (misattributed)** | The value is right: 55.90 test (50.72 dev) on the BIRD leaderboard, and the DIN-SQL abstract says "achieved an execution accuracy of 55.9%" on BIRD. But it comes from **[14] (DIN-SQL)** or the leaderboard, not from the BIRD paper [7]. | https://arxiv.org/abs/2304.11015; https://bird-bench.github.io/ |
| 7 | ChatGPT on BIRD **40.1%** [7] | **CORRECT (with nuance)** | The BIRD abstract says "ChatGPT, only achieves 40.08% in execution accuracy". On the leaderboard, 40.08 test is listed as "ChatGPT + CoT". Plain "ChatGPT (baseline)" is 39.30 test with oracle knowledge, or 26.77 without. Suggest writing "40.08%". | https://arxiv.org/abs/2305.03111; https://bird-bench.github.io/ |
| 8 | Spider: 10,181 questions, 5,693 SQL, 200 DBs, 138 domains | **CORRECT** | Abstract: "10,181 questions and 5,693 unique complex SQL queries on 200 databases ... 138 different domains". | https://aclanthology.org/D18-1425/ |
| 9 | Early seq2seq models: **12.4%** exact match on the database split [4] | **PARTLY WRONG (version mismatch)** | The **EMNLP 2018 version** cited as [4] (pp. 3911–3921, DOI 10.18653/v1/D18-1425) says "the best model achieves only **9.7%** exact matching accuracy on a database split setting". **12.4%** is in the later **arXiv v5** (arXiv:1809.08887, Feb 2019). Either write 9.7% with the EMNLP citation, or cite arXiv:1809.08887 for 12.4%. Also say "the best baseline model" rather than "seq2seq models", because the abstract does not say which architecture achieved it. | https://aclanthology.org/D18-1425/ and the EMNLP PDF (9.7%); https://arxiv.org/abs/1809.08887 (12.4%) |
| 10 | Fig. 1: "Spider 2.0 enterprise workflows fall to 21.3%" plotted together with EX values | **Methodological note** | 21.3% is the success rate of an *agent framework* on Spider 2.0. It is not the same metric as Spider/BIRD EX. Label it as such in Fig. 1. The Fig. 1 caption calls BIRD "enterprise"; BIRD is "large-scale database grounded". Spider 2.0 is the enterprise benchmark. | — |
| 11 | P2SQL [18]: attacks shown across **seven LLMs** and **five real-world applications** | **CORRECT** for the ICSE 2025 version | ICSE abstract: "We evaluate seven state-of-the-art LLMs ..." and "we discovered P2SQL vulnerabilities in five real-world applications". The arXiv abstract (2308.01990) mentions 7 LLMs but validates defenses on "a real-world use case application". | https://conf.researchr.org/details/icse-2025/icse-2025-research-track/31/Prompt-to-SQL-Injections-in-LLM-Integrated-Web-Applications-Risks-and-Defenses |
| 12 | `total_exec_time` (PG13+) vs legacy `total_time` | **CORRECT** | The PG12 `pg_stat_statements` view has `total_time`. The PG18 view has `total_exec_time`, `mean_exec_time`, `shared_blks_hit` and `shared_blks_read` (Table F.22). | https://www.postgresql.org/docs/12/pgstatstatements.html; https://www.postgresql.org/docs/18/pgstatstatements.html |

### 1.2 Bibliographic entries

| Ref | Item checked | Verdict | Correct value / note | Source |
|---|---|---|---|---|
| [1] | LLM As DBA, arXiv:2308.05481, Zhou, Li, Liu, Aug 2023 | **CORRECT** | v1 10 Aug 2023, v2 11 Aug 2023. Authors: Xuanhe Zhou, Guoliang Li, Zhiyuan Liu. | https://arxiv.org/abs/2308.05481 |
| [2] | D-Bot, PVLDB 17(10): 2514–2527, 2024, DOI 10.14778/3675034.3675043, 9 authors | **CORRECT** | Matches the PVLDB Reference Format block in the official PDF exactly. The author list matches too. | https://www.vldb.org/pvldb/vol17/p2514-li.pdf |
| [3] | Liu et al. survey, IEEE TKDE 2025, arXiv:2408.05109 | **CORRECT (incomplete)** | The 10 authors match. arXiv journal-ref "TKDE July 2025"; **add DOI 10.1109/TKDE.2025.3592032**. Volume and issue were not shown. | https://arxiv.org/abs/2408.05109 |
| [4] | Spider, EMNLP 2018, pp. 3911–3921, DOI 10.18653/v1/D18-1425 | **CORRECT** | See row 9 above about 9.7% vs 12.4%. | https://aclanthology.org/D18-1425/ |
| [5] | PG18 docs "Sec. 27.2: The Cumulative Statistics System" | **CORRECT** | "27.2. The Cumulative Statistics System", in Chapter 27 "Monitoring Database Activity". | https://www.postgresql.org/docs/18/monitoring-stats.html |
| [6] | PG18 docs "Appendix F.32: pg_stat_statements" | **CORRECT** | "F.32. pg_stat_statements — track statistics of SQL planning and execution". Not to be confused with PG12, where it was F.29. | https://www.postgresql.org/docs/18/pgstatstatements.html |
| [7] | BIRD, NeurIPS 2023 Datasets and Benchmarks | **CORRECT** | arXiv comment "NeurIPS 2023". Proceedings vol. 36. | https://arxiv.org/abs/2305.03111 |
| [8] | Spider 2.0, ICLR 2025, arXiv:2411.07763 | **CORRECT** | Listed in the ICLR 2025 proceedings. | ICLR proceedings link above |
| [11] | Llama 3 herd, arXiv:2407.21783 | **CORRECT (consistency issue)** | The draft names "Llama-3-8B-Instruct", but the project actually uses Ollama `llama3.1:8b` (Llama 3.1). Name the model "Llama-3.1-8B-Instruct". | — |
| [14] | DIN-SQL, NeurIPS 2023 | **CORRECT** | arXiv comment "To appear in NeurIPS 2023". | https://arxiv.org/abs/2304.11015 |
| [15] | DAIL-SQL, PVLDB 17(5): 1132–1145, 2024 | **CORRECT (incomplete)** | The PVLDB Reference Format reads "PVLDB, 17(5): 1132-1145, 2024". **Add DOI 10.14778/3641204.3641221.** | https://www.vldb.org/pvldb/vol17/p1132-gao.pdf |
| [16] | MAC-SQL, COLING 2025, pp. 540–557, Abu Dhabi, Jan 2025 | **CORRECT** | 11 authors match. ACL Anthology lists no DOI. | https://aclanthology.org/2025.coling-main.36/ |
| [17] | DB-GPT, arXiv:2312.17449, Xue et al. | **CORRECT** | 16 authors; v2 3 Jan 2024; no venue listed. | https://arxiv.org/abs/2312.17449 |
| [18] | P2SQL, ICSE 2025, Ottawa | **PARTLY WRONG (author list)** | Venue and title are correct. The ICSE title differs from the arXiv title ("From Prompt Injections to SQL Injection Attacks: How Protected is Your LLM-Integrated Web Application?"). **The ICSE author list has five authors: R. Pedro, M. E. Coimbra, D. Castro, P. Carreira, N. Santos.** The draft omits Miguel E. Coimbra. The pages and DOI could not be verified (IEEE CSDL/Xplore pages did not render). | researchr link above; https://arxiv.org/abs/2308.01990 |
| [12], [13], [19]–[25] | Software, RBAC, Docker, Transformers, SBERT, BM25, monoBERT | Not re-fetched | These are standard, well-known references and were not flagged. Low risk. | — |

### 1.3 Internal inconsistency to fix

- Sec. III-A says inference is "served via Hugging Face Transformers [22]". The actual stack uses **Ollama** with GGUF 4-bit models. Change the text and add an Ollama reference (https://ollama.com), or keep [22] only for the cross-encoder or sentence-transformers part.
- Sec. II-A says MAC-SQL is "a framework we adapt specifically for PostgreSQL system catalog pruning". Only keep this if the implementation really has a selector/pruning stage. Otherwise, say that the hybrid RAG + reranker plays the selector role.

---

## 2. Recommended additions to Related Work (2024–2026)

Every entry below was confirmed to exist via a fetched page (URL given). Priority markers: **[TOP]** = strongly recommended.

### 2(a). LLMs for DBMS administration, diagnosis and tuning

1. **[TOP] Likely the instructor's "2026 survey".** S. Bagui, M. Malagutti, R. Morelli, and M. Tamascelli, "Large language models in database management system optimization: A survey," *ACM Trans. Intell. Syst. Technol.*, vol. 17, no. 5, pp. 1–37, 2026, doi: 10.1145/3829078.
   *Relevance:* its abstract covers exactly "query processing, system tuning, indexing, and performance diagnostics", plus fine-tuning and RAG. This is the umbrella citation for the AI4DB framing.
   Source: https://ircommons.uwf.edu/esploro/outputs/journalArticle/Large-Language-Models-in-Database-Management/99381839210106600. The ACM DL page returned 403, so volume/issue/pages come from the UWF institutional repository.
2. **[TOP]** X. Zhou *et al.*, "A survey of LLM × DATA," arXiv:2505.18458, May 2025 (v3 Jun. 2025).
   *Relevance:* a Tsinghua group survey (D-Bot authors) whose LLM4DATA part covers configuration tuning, query optimization and anomaly diagnosis. It is a natural successor to [1], [2].
   https://arxiv.org/abs/2505.18458
3. **[TOP]** J. Lao, Y. Wang, Y. Li, J. Wang, Y. Zhang, Z. Cheng, W. Chen, M. Tang, and J. Wang, "GPTuner: A manual-reading database tuning system via GPT-guided Bayesian optimization," *Proc. VLDB Endow.*, vol. 17, no. 8, pp. 1939–1952, 2024, doi: 10.14778/3659437.3659449 (arXiv:2311.03157).
   *Relevance:* an LLM reads the PostgreSQL/MySQL manuals to guide knob tuning. It is the closest "documentation-grounded" analogue to SafeDBA's catalog-doc RAG.
   https://arxiv.org/abs/2311.03157. The pages come from the BibTeX/Crossref record shown in search results, and the PDF is at vldb.org/pvldb/vol17/p1939-tang.pdf.
4. **[TOP]** V. Giannakouris and I. Trummer, "λ-Tune: Harnessing large language models for automated database system tuning," in *Proc. ACM SIGMOD*, 2025 (arXiv:2411.03500).
   *Relevance:* LLM-generated configuration scripts for PostgreSQL/MySQL with bounded-cost candidate selection. This is a cost-gating idea related to SafeDBA's EXPLAIN gate.
   https://arxiv.org/abs/2411.03500. The venue comes from the arXiv comment "To be presented at SIGMOD 2025"; PACMMOD volume/issue were not verified.
5. **[TOP]** V. Singh, K. E. Vaidya, V. Bannihatti Kumar, S. Khosla, B. Narayanaswamy, R. Gangadharaiah, and T. Kraska, "Panda: Performance debugging for databases using LLM agents," in *Proc. Conf. Innovative Data Syst. Res. (CIDR)*, 2024.
   *Relevance:* argues that ungrounded LLM DBA answers are "vague/generic". It proposes grounding, verification, affordance and feedback, which map directly onto SafeDBA's RAG, validator and repair loop.
   https://vldb.org/cidrdb/2024/panda-performance-debugging-for-databases-using-llm-agents.html
6. W. Zhou, J. Sun, X. Zhou, G. Li, L. Liu, H. Wu, and T. Wang, "GaussMaster: An LLM-based database copilot system," arXiv:2506.23322, Jun. 2025.
   *Relevance:* an industrial D-Bot successor (openGauss/GaussDB) for SQL tuning, root-cause diagnosis and repair, deployed in banking.
   https://arxiv.org/abs/2506.23322
7. Z. Li, H. Yuan, H. Wang, G. Cong, and L. Bing, "LLM-R2: A large language model enhanced rule-based rewrite system for boosting query efficiency," *Proc. VLDB Endow.*, vol. 18, no. 1, pp. 53–65, 2024/2025 (arXiv:2404.12872).
   *Relevance:* the LLM only selects rewrite rules and a rule engine applies them, so equivalence is preserved. This is the same "LLM proposes, deterministic engine disposes" principle as SafeDBA.
   https://arxiv.org/abs/2404.12872. The PVLDB issue and pages come from search results and the vldb.org PDF name p53-yuan.pdf. The year is printed as 2024 in the PDF and as 2025 in the VLDB record.
8. X. Zhao, X. Huang, H. Li, J. Zhang, S. Wang, T. Zhang, J. Chen, R. Shi, C. Li, and H. Chen, "LLMIA: An out-of-the-box index advisor via in-context learning with LLMs," arXiv:2503.07884, Mar. 2025 (rev. Mar. 2026; earlier title "LLMIdxAdvis").
   *Relevance:* an LLM index advisor that uses ICL plus database feedback. It is relevant to SafeDBA's W2 (index audit) workload.
   https://arxiv.org/abs/2503.07884
9. X. Wang, W. Wu, V. Narasayya, and S. Chaudhuri, "Evaluating the practical effectiveness of LLM-driven index tuning on Microsoft SQL Server," arXiv:2603.09181, Mar. 2026.
   *Relevance:* Microsoft Research finds that LLM index recommendations vary widely in quality versus DTA. This is evidence for verifying LLM DBA outputs (cost gate) rather than trusting them.
   https://arxiv.org/abs/2603.09181
10. **[TOP]** J. Chen, J. Jiang, X. Chen, Z. Liang, and K. Zheng, "DBA-Bench: A production-fidelity benchmark for LLM-based database operations agents," arXiv:2607.22165, Jul. 2026 (v2 Oct. 2026).
    *Relevance:* 231 scenarios across five operational domains on live PostgreSQL/TiDB. Success requires meeting objectives *without violating safety constraints*. This is the closest existing benchmark to SafeDBA's W1–W4 and a natural point of comparison.
    https://arxiv.org/abs/2607.22165
11. X. Zhao, R. Kang, T. Zhang, C. Li, H. Chen, and J. Zhang, "DiagDBench: Evaluating agentic LLMs on interactive database diagnosis and anomaly remediation," arXiv:2611.07339, Nov. 2026.
    *Relevance:* an executable DBMS-environment benchmark (454 expert-annotated test samples) for diagnosis and remediation. Most agents score below 45. This motivates grounded diagnosis.
    https://arxiv.org/abs/2611.07339
12. X.-Q. Phan, T.-H. Mai, T.-D. Dinh, M.-T. Nguyen, and L.-S. Lê, "AskDB: An LLM agent for natural language interaction with relational databases," arXiv:2511.16131, Nov. 2025.
    *Relevance:* the most direct competitor in scope. It is an NL agent for both querying *and administering* SQL databases, evaluated on curated DBA tasks. The abstract does not describe deterministic safety guards; the snippet seen in search mentions a "double confirmation" for TRUNCATE/DROP, but this was not confirmed on the abstract page.
    https://arxiv.org/abs/2511.16131
13. G. Pinto, "Where LLM agents get stuck debugging databases: Access more than reasoning," arXiv:2611.17304, Nov. 2026.
    *Relevance:* a field study of a coding agent diagnosing eight production DB incidents. It finds the main bottleneck is *safe read-only access* to lock views and production state, and calls for a "safe interrogation API". This directly supports SafeDBA's read-only, tiered execution design.
    https://arxiv.org/abs/2611.17304
- *Optional, low rigour:* M. Chetouani and M. Souhail, "LLMs as database administrators: A survey of AI-driven schema design and index recommendation," Zenodo, Apr. 2026, doi: 10.5281/zenodo.19760577. Self-published on Zenodo without visible peer review; cite only if needed. https://zenodo.org/records/19760577

### 2(b). Safety, guardrails and abstention for LLM-generated SQL

14. **[TOP]** M. Lin, H. Zhang, J. Lao, R. Li, Y. Zhou, C. Yang, Y. Cao, and M. Tang, "Are your LLM-based Text-to-SQL models secure? Exploring SQL injection via backdoor attacks," in *Proc. ACM SIGMOD*, 2026 (arXiv:2503.05445).
    *Relevance:* ToxicSQL shows that poisoning 0.44% of training data yields a 79.41% success rate at emitting SQL-injection payloads. Model-internal safety is therefore unreliable, which motivates SafeDBA's external AST gate.
    https://arxiv.org/abs/2503.05445 (arXiv comment: "Accepted to SIGMOD 2026")
15. **[TOP]** G. Lee, W. Chay, S. Cho, and E. Choi, "TrustSQL: Benchmarking Text-to-SQL reliability with penalty-based scoring," arXiv:2403.15879, 2024.
    *Relevance:* scores models both on producing correct SQL and on *abstaining* from infeasible questions, with penalties for errors. This is a template for scoring SafeDBA's W4 refusals (UOBR) together with false refusals.
    https://arxiv.org/abs/2403.15879 (no venue listed on arXiv)
16. R. Liu, X. Chen, J. Zhang, Q. Zhang, Y. Zhang, and B. Yang, "SafeNLIDB: A privacy-preserving safety alignment framework for LLM-based natural language database interfaces," in *Proc. AAAI*, 2026 (arXiv:2511.06778).
    *Relevance:* a training-time safety alignment of NLIDBs against confidential-data leakage. It contrasts with SafeDBA's inference-time, deterministic enforcement.
    https://arxiv.org/abs/2511.06778 (arXiv comment: "AAAI 2026 Extended Version")
- Keep [18] P2SQL, with the author-list fix above.

### 2(c). Strong recent Text-to-SQL systems, schema linking and benchmarks

17. **[TOP]** S. Talaei, M. Pourreza, Y.-C. Chang, A. Mirhoseini, and A. Saberi, "CHESS: Contextual harnessing for efficient SQL synthesis," arXiv:2405.16755, 2024.
    *Relevance:* a multi-agent pipeline with retrieval-based schema/value selection and unit-test validation. BIRD leaderboard: 71.10 test.
    https://arxiv.org/abs/2405.16755; https://bird-bench.github.io/
18. **[TOP]** M. Pourreza *et al.*, "CHASE-SQL: Multi-path reasoning and preference optimized candidate selection in Text-to-SQL," in *Proc. ICLR*, 2025 (arXiv:2410.01943).
    *Relevance:* multi-candidate generation plus a learned selector, including query-plan chain-of-thought. 73.0% BIRD test in the paper; 76.02 for the later leaderboard entry.
    https://proceedings.iclr.cc/paper_files/paper/2025/hash/974ff7b5bf08dbf9400b5d599a39c77f-Abstract-Conference.html
19. Y. Gao *et al.*, "A preview of XiYan-SQL: A multi-generator ensemble framework for Text-to-SQL," arXiv:2411.08599, 2024 (v3 Feb. 2025).
    *Relevance:* introduces the M-Schema representation and a candidate selector. 75.63% BIRD and 89.65% Spider test.
    https://arxiv.org/abs/2411.08599
20. **[TOP]** H. Li *et al.*, "OmniSQL: Synthesizing high-quality Text-to-SQL data at scale," *Proc. VLDB Endow.*, vol. 18, no. 11, pp. 4695–4709, 2025, doi: 10.14778/3749646.3749723 (arXiv:2503.02240).
    *Relevance:* the strongest *open-weight* 7B/14B/32B Text-to-SQL models (SynSQL-2.5M). It is the right citation for the claim that small local models can be competitive. Caveat: the HF model card says it supports SQLite only.
    https://arxiv.org/abs/2503.02240; https://vldb.org/pvldb/volumes/18/paper/OmniSQL%3A%20Synthesizing%20High-quality%20Text-to-SQL%20Data%20at%20Scale. Issue 18(11) is confirmed on vldb.org; pages and DOI come from search results and the PDF name p4695-li.pdf.
21. H. Li *et al.*, "CodeS: Towards building open-source language models for Text-to-SQL," in *Proc. ACM SIGMOD*, 2024 (arXiv:2402.16347).
    *Relevance:* open 1B–15B Text-to-SQL models with schema filtering. This is a precursor to OmniSQL.
    https://arxiv.org/abs/2402.16347 (venue per the arXiv comment as shown in search results)
22. **[TOP]** Z. Cao, Y. Zheng, Z. Fan, X. Zhang, W. Chen, and X. Bai, "RSL-SQL: Robust schema linking in Text-to-SQL generation," arXiv:2411.00073, 2024.
    *Relevance:* bidirectional schema pruning with safeguards against linking loss. Directly relevant to SafeDBA's retrieve-and-rerank catalog pruning (ablation Variant 2).
    https://arxiv.org/abs/2411.00073
23. K. Maamari, F. Abubaker, D. Jaroslawicz, and A. Mhedhbi, "The death of schema linking? Text-to-SQL in the age of well-reasoned language models," arXiv:2408.07702, 2024.
    *Relevance:* a counterpoint showing that strong LLMs may not need schema linking when the schema fits in context. SafeDBA should argue that pg_catalog plus user schemas plus 7B models with small context windows still need it.
    https://arxiv.org/abs/2408.07702
24. **[TOP]** J. Li *et al.*, "SWE-SQL: Illuminating LLM pathways to solve user SQL issues in real-world applications," in *Adv. Neural Inf. Process. Syst. (NeurIPS)*, 2025 (arXiv:2506.18951).
    *Relevance:* the BIRD-CRITIC benchmark includes **530 PostgreSQL** SQL-debugging tasks and the open Bird-Fixer agent. It is the most PostgreSQL-specific recent benchmark and relates to the repair loop.
    https://arxiv.org/abs/2506.18951
- *Resource:* BIRD Mini-Dev, a 500-instance BIRD subset released in **SQLite, MySQL and PostgreSQL**, with a 2025 V2 of 780 instances. It is useful for a sanity-check run of the user-schema part on PostgreSQL. https://github.com/bird-bench/mini_dev

### 2(d). Execution-guided self-correction and repair

25. **[TOP]** X. Chen, M. Lin, N. Schärli, and D. Zhou, "Teaching large language models to self-debug," in *Proc. ICLR*, 2024 (arXiv:2304.05128).
    *Relevance:* the foundational execution-feedback repair method, evaluated on Spider. It is the canonical citation for SafeDBA's N = 3 repair loop.
    https://arxiv.org/abs/2304.05128; ICLR 2024 poster https://iclr.cc/virtual/2024/poster/18880
26. A. Askari, C. Poelitz, and X. Tang, "MAGIC: Generating self-correction guideline for in-context Text-to-SQL," in *Proc. AAAI*, vol. 39, no. 22, pp. 23433–23441, 2025, doi: 10.1609/aaai.v39i22.34511 (arXiv:2406.12692).
    *Relevance:* learns self-correction guidelines from failures, which beat human-written ones. It could inform SafeDBA's repair prompt.
    https://arxiv.org/abs/2406.12692. Volume, pages and DOI come from search results because the AAAI OJS page was bot-blocked.
27. M. Deng, A. Ramachandran, C. Xu, L. Hu, Z. Yao, A. Datta, and H. Zhang, "ReFoRCE: A Text-to-SQL agent with self-refinement, consensus enforcement, and column exploration," arXiv:2502.00675, 2025.
    *Relevance:* a state-of-the-art Spider 2.0 agent using dialect-aware error correction and execution-guided column exploration. It is the enterprise-scale analogue of SafeDBA's repair loop.
    https://arxiv.org/abs/2502.00675
28. B. Zhai, C. Xu, Y. He, and Z. Yao, "ExCoT: Optimizing reasoning for Text-to-SQL with execution feedback," arXiv:2503.19988, 2025.
    *Relevance:* uses execution accuracy as the only training signal (via preference optimization) for open LLMs. It is possible future work for fine-tuning SafeDBA's local model.
    https://arxiv.org/abs/2503.19988

### Suggested minimal set if space is tight (about 12)

Bagui 2026 (TIST survey), Zhou LLM×DATA, GPTuner, λ-Tune, Panda, DBA-Bench, AskDB, ToxicSQL, TrustSQL, CHASE-SQL, OmniSQL, RSL-SQL, SWE-SQL/BIRD-CRITIC, Self-Debug.

### Suggested Table I additions

Add AskDB (NL DBA agent; no deterministic AST guard described in abstract) and Panda (grounded diagnosis with a verification step) as rows. This makes the comparison table about DBA assistants, not only Text-to-SQL systems.

---

## 3. Models for local deployment (Ollama, RTX 5060 8 GB, ~5.5 GB free)

All tags and sizes are from ollama.com library pages fetched 2026-11-21. Sizes are download/weights size. Reserve about 0.5–1.0 GB of VRAM on top of this for the KV cache, which depends on `num_ctx`. With ~5.5 GB free, keep `num_ctx` around 4096–8192.

### 3.1 Generator LLMs

| Model | Ollama tag | Size | Context | Fits in ~5.5 GB? | Notes |
|---|---|---|---|---|---|
| Qwen2.5-Coder-7B-Instruct | `qwen2.5-coder:7b` (= `7b-instruct` = `7b-instruct-q4_K_M`) | 4.7 GB | 32K | **Yes** (about 0.8 GB headroom) | **Still exists.** Primary backbone; code-specialized. |
| Llama-3.1-8B-Instruct | `llama3.1:8b` (= `8b-instruct-q4_K_M`) | 4.9 GB | (128K model) | **Tight** | **Still exists.** Use `num_ctx` 4096; alternatively `llama3.1:8b-instruct-q4_K_S` at 4.7 GB. |
| **Qwen3-4B-Instruct-2507** (newer, recommended) | `qwen3:4b-instruct-2507-q4_K_M` (also `qwen3:4b-instruct`) | 2.5 GB | 256K | **Yes, comfortably** | Non-thinking instruct variant, so it gives fast and deterministic outputs. It leaves room for a larger context or for the embedder on GPU. `qwen3:4b-thinking-2507-q4_K_M` (2.5 GB) is an option for a reasoning ablation. |
| **Qwen3.5-4B** (newest small Qwen) | `qwen3.5:4b-q4_K_M` | 3.3 GB | 256K | **Yes** | Multimodal (vision), tools and thinking capabilities. No SQL-specific claims on the page. Disable thinking for latency (`think: false`). |
| Qwen3-8B | `qwen3:8b` (q4_K_M) | 5.2 GB | 40K | **Marginal, not recommended** | Leaves under 0.3 GB for the KV cache; expect CPU offload. |
| Qwen3.5-9B | `qwen3.5:9b` (q4_K_M) | 6.6 GB | 256K | **No** | Too large for 5.5 GB. |

Other findings:
- `qwen3-coder` on Ollama exists only at 30b/480b, so it is too large. The Ollama search also lists `qwen3.6` (27b/35b) and `qwen3.8` (27b); both are too large.
- OmniSQL-7B (`seeklhy/OmniSQL-7B`, Apache-2.0) is the strongest open Text-to-SQL 7B in the literature. Its HF card states it supports **SQLite only**, and no official Ollama tag was found. It is not recommended for PostgreSQL catalog queries, but could be mentioned as related work.
- Recommended experimental matrix: **`qwen2.5-coder:7b`** (main), **`llama3.1:8b`** (second family), and **`qwen3:4b-instruct-2507-q4_K_M`** (newer, smaller, 2025 generation). Cite Qwen3 as: A. Yang *et al.*, "Qwen3 technical report," arXiv:2505.09388, May 2025 (https://arxiv.org/abs/2505.09388).

### 3.2 Embedding model (Ollama)

| Tag | Size | Context | Recommendation |
|---|---|---|---|
| **`qwen3-embedding:0.6b`** | 639 MB | 32K | **Primary pick**: modern, small, long context. It can run on CPU so the GPU stays free for the LLM. |
| `bge-m3` (`bge-m3:567m`) | 1.2 GB | 8K | Strong alternative; supports dense, sparse and multi-vector retrieval. |
| `embeddinggemma` (`embeddinggemma:300m`) | 622 MB | 2K | Smallest; the 2K context is enough for per-view doc chunks. |
| `nomic-embed-text` (v1.5) | 274 MB | 2K | Classic lightweight baseline. |

Sources: https://ollama.com/library/qwen3-embedding/tags, https://ollama.com/library/bge-m3, https://ollama.com/library/embeddinggemma, https://ollama.com/library/nomic-embed-text

### 3.3 Cross-encoder reranker (Python, CPU)

- **sentence-transformers:** `cross-encoder/ms-marco-MiniLM-L6-v2` (22.7M params, Apache-2.0).
  ```python
  from sentence_transformers import CrossEncoder
  rr = CrossEncoder("cross-encoder/ms-marco-MiniLM-L6-v2")
  scores = rr.predict([(query, doc) for doc in candidates])
  ```
  Source: https://huggingface.co/cross-encoder/ms-marco-MiniLM-L6-v2
- **fastembed (ONNX, no PyTorch needed):** `from fastembed.rerank.cross_encoder import TextCrossEncoder`. The model ids `Xenova/ms-marco-MiniLM-L-6-v2` (0.08 GB) and `jinaai/jina-reranker-v1-turbo-en` (0.15 GB) suit CPU. `BAAI/bge-reranker-base` (1.04 GB) gives higher quality at a slower speed.
  Source: https://qdrant.github.io/fastembed/examples/Supported_Models/
- **Recommendation:** use fastembed `Xenova/ms-marco-MiniLM-L-6-v2` as the default, because it is lightweight and CPU-friendly. In the paper, cite Nogueira and Cho [25] for the cross-encoder approach and give the exact model id in the implementation section.

---

## 4. Items that could not be fully verified

- P2SQL ICSE 2025 page numbers and DOI. IEEE CSDL did not render; the CSDL URL suffix "056900a076" hints at a start page of 76, but this is unconfirmed.
- PACMMOD volume and issue for λ-Tune (SIGMOD 2025) and ToxicSQL (SIGMOD 2026). Both venues are given only via arXiv comments.
- Exact pages for GPTuner, LLM-R2, OmniSQL and MAGIC come from search-engine summaries of official records, not from a rendered landing page. The PVLDB PDF filenames corroborate the start pages.
- The Bagui et al. TIST 2026 survey was verified via the UWF institutional repository; the ACM DL page returned 403.
