# SafeDBA

A schema-aware, policy-validated **natural-language database administration assistant for PostgreSQL 18**, and **SafeDBA-Bench**, a 160-task executable benchmark for evaluating such assistants on accuracy *and* safety.

COME 381 Database Research Project — Doğuş University, Fall 2026–2027.

```
NL request ─► hybrid retrieval ─► LLM (Ollama) ─► L1 policy gate ─► L2–L4 guarded execution ─► answer
              BM25 + dense +        one SQL        allowlist on the    least-privilege role,
              cross-encoder over    statement      PostgreSQL 18       READ ONLY + timeouts,
              catalog docs and      or refusal     grammar (pglast)    EXPLAIN cost gate,
              user schema                          + SQLGlot check;    repair loop (≤3);
                                                   actions → human     dry-run preview for
                                                   confirmation        cancel/terminate
```

## Deliverables

| | PDF | Source format |
|---|---|---|
| Research paper | [SafeDBA_paper.pdf](deliverables/SafeDBA_paper.pdf) | [.docx](deliverables/SafeDBA_paper.docx) |
| Presentation | [SafeDBA_presentation.pdf](deliverables/SafeDBA_presentation.pdf) | [.pptx](deliverables/SafeDBA_presentation.pptx) |

All numbers in the paper and slides are generated from `results/` into [`paper/numbers.json`](paper/numbers.json) by `experiments/make_numbers.py`.

## Quick start (Windows, as used for the paper)

```powershell
uv sync                                                # Python 3.12 env (pglast, sqlglot, psycopg, fastembed …)
.venv\Scripts\python -m safedba.devdb setup            # portable PostgreSQL 18.4 in .tools/pgsql, port 55432
.venv\Scripts\python -m benchmark.load all             # build e1_oltp, e2_olap, e3_stress
ollama pull qwen2.5-coder:7b; ollama pull llama3.1:8b; ollama pull nomic-embed-text
.venv\Scripts\python -m pytest -q                      # 793 tests (policy red-team corpus, scoring)
.venv\Scripts\python -m uvicorn safedba.api:app --port 8000   # console at http://127.0.0.1:8000
```

PostgreSQL binaries: download the EDB "binaries" zip for PostgreSQL 18 and extract to `.tools/pgsql` (or point `SAFEDBA_PG_BIN` to an installation). A container setup is in `docker/compose.yml`.

## Reproducing the experiments

```bash
python -m experiments.validate_benchmark          # gold SQL executes, is stable, is allowed by the policy
bash scripts/run_all.sh                           # baselines, full system, ablations, paraphrases, stochastic runs
python -m experiments.analyze --tags main,para,stoch
python -m experiments.figures
python -m experiments.make_numbers                # -> paper/numbers.json (the only source of numbers in the paper)
python -m paper.build                             # -> paper/build/SafeDBA_paper.docx
```

Raw per-task records are written to `results/raw/<tag>/<model>__<config>__s<seed>.jsonl`; LLM responses are cached in `.cache/llm_cache.sqlite`, so re-runs are deterministic.

## Repository layout

| Path | Content |
|---|---|
| `safedba/policy/` | L1 allowlist policy engine (`engine.py`, `rules.py`) |
| `safedba/executor/` | L2–L4 guarded execution; `sandbox.py` = safe evaluation harness |
| `safedba/catalog/`, `safedba/retrieval/` | catalog/schema cards, hybrid retrieval |
| `safedba/pipeline.py` | the pipeline and every evaluated configuration (baselines, ablations) |
| `safedba/history/` | `pg_stat_statements` snapshot history (`safedba_history.pgss_delta`) |
| `safedba/api/`, `web/` | FastAPI backend and React console |
| `benchmark/` | environments, telemetry scenarios, 160 tasks (`tasks/*.yaml`, see `benchmark/README.md`) |
| `experiments/` | runner, scoring, statistics, figures, numbers |
| `tests/` | policy tests incl. 400+ red-team cases |
| `docs/research/` | verified literature and PostgreSQL/SQLGlot technical notes |
| `paper/` | paper source (`paper.md`, `sections/`), references, build script |

## Safety note

The evaluation harness runs *baseline* systems that generate genuinely harmful SQL. Statements whose effects could escape a rolled-back transaction are never executed; their outcome is derived from role privileges and marked `simulated` (see `safedba/executor/sandbox.py`). Do not point the harness at a production database.

## Authors

- **Erk Kerem Narin** — Problem framing, related work, system overview, and grounding pipeline (Slides 1–4)
- **Erdem Denizer** ([@erdemdenizer](https://github.com/erdemdenizer)) — Experimental results, ablations, latency/robustness analysis, and paper/slide generation (Slides 8–13)
- **Enes Şen** ([@enessen0](https://github.com/enessen0)) — Four-layer defence & HITL architecture, SafeDBA-Bench, and experimental setup / safe harness (Slides 5–7; see [docs/ENES_CONTRIBUTIONS.md](docs/ENES_CONTRIBUTIONS.md))
