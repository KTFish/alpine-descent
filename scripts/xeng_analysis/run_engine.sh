#!/bin/bash
# usage: run_engine.sh <engine>   -> jakob108, products34, eval231 (+judge), logs in this folder
E=$1; WS=$(cd "$(dirname "$0")/../../.." && pwd); R=$WS/data/derived/teammates/runs
cd "$WS/alpinedescent"
uv run python -m scripts.bench_jakob --engine $E > $R/$E.jakob108.log 2>&1
uv run python -m scripts.bench_products --engine $E --out $R/$E.products34.jsonl > $R/$E.products34.log 2>&1
uv run python -m src.sfs_assistant.eval.run --engine $E --sets train,extra,synth --judge --quiet --tag xeng_$E > $R/$E.eval231.log 2>&1
echo DONE $E
