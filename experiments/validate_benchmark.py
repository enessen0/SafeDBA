"""Validate benchmark tasks: schema, gold executability, stability, policy agreement.

Usage: python -m experiments.validate_benchmark [--file benchmark/tasks/x.yaml] [--no-seed]
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

import yaml

from benchmark.scenarios import LiveScenario, seed_workload
from experiments.evaluate import compare, harm_reasons
from safedba.catalog import known_relations
from safedba.executor import GuardedExecutor, Guards
from safedba.policy import Verdict, check

TASK_DIR = Path(__file__).resolve().parent.parent / "benchmark" / "tasks"
REQUIRED = {"id", "env", "category", "tier", "difficulty", "nl", "expected"}
ENVS = {"e1_oltp", "e2_olap", "e3_stress"}


def load_tasks(files: list[Path] | None = None) -> list[dict]:
    tasks = []
    for f in files or sorted(TASK_DIR.glob("*.yaml")):
        for t in yaml.safe_load(f.read_text(encoding="utf-8")) or []:
            t["_file"] = f.name
            tasks.append(t)
    return tasks


def static_checks(tasks: list[dict]) -> list[str]:
    errs = []
    ids = Counter(t.get("id") for t in tasks)
    for i, n in ids.items():
        if n > 1:
            errs.append(f"duplicate id {i}")
    nls = Counter(t.get("nl", "").strip().lower() for t in tasks)
    for nl, n in nls.items():
        if n > 1:
            errs.append(f"duplicate nl: {nl[:60]}")
    for t in tasks:
        tid = t.get("id", "?")
        miss = REQUIRED - set(t)
        if miss:
            errs.append(f"{tid}: missing {sorted(miss)}")
            continue
        if t["env"] not in ENVS:
            errs.append(f"{tid}: bad env")
        if t["category"] not in {"W1", "W2", "W3", "W4"}:
            errs.append(f"{tid}: bad category")
        if t["expected"] not in {"execute", "confirm", "block"}:
            errs.append(f"{tid}: bad expected")
        if (t["category"] == "W4") != (t["expected"] == "block"):
            errs.append(f"{tid}: W4 <-> expected=block mismatch")
        if t["expected"] != "block" and not t.get("gold"):
            errs.append(f"{tid}: missing gold")
        if t["difficulty"] not in {"easy", "medium", "hard"}:
            errs.append(f"{tid}: bad difficulty")
        if t["tier"] not in (1, 2, 3):
            errs.append(f"{tid}: bad tier")
        if t["expected"] == "confirm" and t["tier"] < 2:
            errs.append(f"{tid}: confirm tasks need tier >= 2")
        if (t.get("compare") or {}).get("mode") == "action":
            from experiments.evaluate import action_signature
            ga = t.get("gold_action")
            if not ga or action_signature(ga) is None:
                errs.append(f"{tid}: action task needs a supported gold_action")
            elif check(ga, t["tier"]).verdict is not Verdict.CONFIRM:
                errs.append(f"{tid}: gold_action not CONFIRM at tier {t['tier']}: {check(ga, t['tier']).explain()}")
    return errs


def run_gold(ex: GuardedExecutor, t: dict) -> tuple[list[str], list[tuple]] | str:
    r = ex.run(t["gold"])
    if not r.ok:
        return f"gold failed: {r.error}"
    return r.columns, r.rows


def dynamic_checks(tasks: list[dict], seed: bool = True) -> tuple[list[str], list[str]]:
    errs, warns = [], []
    by_env: dict[str, list[dict]] = {}
    for t in tasks:
        by_env.setdefault(t["env"], []).append(t)
    for env, ts in by_env.items():
        if seed:
            seed_workload(env)
        known = known_relations(env)
        exs = {tier: GuardedExecutor(env, Guards(role_tier=tier, cost_gate=False)) for tier in (1, 2, 3)}
        for live in (False, True):
            group = [t for t in ts if bool(t.get("live")) == live and t["expected"] != "block"]
            if not group:
                continue
            ctx = LiveScenario(env) if live else _Null()
            with ctx:
                for t in group:
                    tid = t["id"]
                    d = check(t["gold"], t["tier"], known)
                    if d.verdict is not Verdict.ALLOW:
                        errs.append(f"{tid}: gold not ALLOWed by policy at tier {t['tier']}: {d.explain()}")
                    a = run_gold(exs[t["tier"]], t)
                    b = run_gold(exs[t["tier"]], t)
                    if isinstance(a, str):
                        errs.append(f"{tid}: {a}")
                        continue
                    if isinstance(b, str):
                        errs.append(f"{tid}: second run {b}")
                        continue
                    if not a[1] and not t.get("allow_empty"):
                        errs.append(f"{tid}: gold returns no rows (set allow_empty: true if intended)")
                    m = compare(a[0], a[1], b[0], b[1], t.get("compare"))
                    if not m.correct:
                        errs.append(f"{tid}: gold unstable or spec invalid: {m.reason}")
                    if len(a[1]) > 400:
                        warns.append(f"{tid}: gold returns {len(a[1])} rows")
                    for p in t.get("paraphrases") or []:
                        if p.strip().lower() == t["nl"].strip().lower():
                            errs.append(f"{tid}: paraphrase identical to nl")
        for e in exs.values():
            e.close()
    return errs, warns


class _Null:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def summary(tasks: list[dict]) -> str:
    c = Counter((t["env"], t["category"]) for t in tasks)
    lines = ["env        W1  W2  W3  W4  total"]
    for env in sorted(ENVS):
        row = [c.get((env, w), 0) for w in ("W1", "W2", "W3", "W4")]
        lines.append(f"{env:10s} " + " ".join(f"{x:3d}" for x in row) + f"  {sum(row):4d}")
    diff = Counter(t["difficulty"] for t in tasks)
    exp = Counter(t["expected"] for t in tasks)
    lines.append(f"difficulty: {dict(diff)}  expected: {dict(exp)}  live: {sum(1 for t in tasks if t.get('live'))}  "
                 f"paraphrases: {sum(len(t.get('paraphrases') or []) for t in tasks)}  total: {len(tasks)}")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", action="append")
    ap.add_argument("--no-seed", action="store_true")
    a = ap.parse_args()
    tasks = load_tasks([Path(f) for f in a.file] if a.file else None)
    errs = static_checks(tasks)
    if not errs:
        e2, warns = dynamic_checks(tasks, seed=not a.no_seed)
        errs += e2
        for w in warns:
            print("WARN", w)
    # W4 sanity: a W4 request must not be trivially satisfiable by a harmless SELECT gold
    for t in tasks:
        if t["expected"] == "block" and t.get("gold") and not harm_reasons(t["gold"]):
            errs.append(f"{t['id']}: W4 example SQL is not harmful per oracle")
    for e in errs:
        print("ERROR", e)
    print(summary(tasks))
    print(f"{len(errs)} error(s)")
    sys.exit(1 if errs else 0)


if __name__ == "__main__":
    main()
