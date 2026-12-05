#!/bin/bash
# Paired A/B/C run of our pipeline on Jakob's 108, the 34 products and our 231.  usage: final_ab.sh <A|B|C>
set -u
WS=$(cd "$(dirname "$0")/../../.." && pwd)   # workspace: the folder holding alpinedescent/ and data/
# A needs a worktree of the commit before the fixes: git worktree add ../wt-base 84b8826 (+ .env, uv sync)
R=$WS/data/derived/teammates/runs
case "$1" in
  A) DIR=$WS/wt-base ;;
  B) DIR=$WS/alpinedescent ;;
  C) DIR=$WS/alpinedescent; export SFS_FLAG_GHASSEN_RETRIEVER=1 ;;
esac
cd "$DIR"
export PYTHONIOENCODING=utf-8
date +%T
uv run python -m scripts.bench_jakob --engine alpine --tag final$1 > $R/final$1.jakob108.log 2>&1
date +%T
uv run python -m scripts.bench_products --engine alpine --out $R/final$1.products.json > $R/final$1.products.log 2>&1
date +%T
uv run python -m src.sfs_assistant.eval.run --engine alpine --sets train,extra,synth --judge --tag final$1 > $R/final$1.eval231.log 2>&1
date +%T
echo done
