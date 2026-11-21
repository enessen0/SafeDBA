#!/usr/bin/env bash
# Sequential experiment queue (each run reseeds the benchmark databases, so runs must not overlap).
set -u
cd "$(dirname "$0")/.."
PY=.venv/Scripts/python
export PYTHONIOENCODING=utf-8 PYTHONUNBUFFERED=1
MODELS=qwen2.5-coder:7b,llama3.1:8b
while pgrep -f "experiments.run" >/dev/null 2>&1 || powershell -c "if (Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | Where-Object { \$_.CommandLine -like '*experiments.run*' }) { exit 0 } else { exit 1 }"; do sleep 30; done
echo "== full + ablations"; $PY -m experiments.run --configs full,ablations --models $MODELS --tag main
echo "== paraphrases";      $PY -m experiments.run --configs main --models $MODELS --tag para --paraphrases --only-paraphrased
echo "== stochastic";       $PY -m experiments.run --configs main --models $MODELS --tag stoch --seeds 1,2,3 --temperature 0.3
echo "== analysis";         $PY -m experiments.analyze --tags main,para,stoch && $PY -m experiments.figures && $PY -m experiments.make_numbers
echo "== ALL DONE"
