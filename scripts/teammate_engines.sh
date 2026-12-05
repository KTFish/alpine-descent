#!/bin/bash
# Start the teammates' pipelines as local engine services for the chat dropdown and the benchmark runners
# (src/sfs_assistant/engines/remote.py). Each runs untouched from its own worktree / kit, outside this repo.
#
#   bash scripts/teammate_engines.sh            # tunnels + all services, logs in $RUNS
#
# Needs: SSH access to the GPU node (Kev on :8009, BGE-M3 + reranker on :8088), the worktrees
#   ../wt-ghassen  (git worktree add ../wt-ghassen origin/ghassen/full-pipeline; uv sync)
#   ../wt-jan      (git worktree add ../wt-jan origin/feat/jev-binary-filter-design; uv sync)
# and the data copies (never in git) under ../data/derived/teammates/:
#   ghassen/index/  (sfs.sqlite + vectors, from the node's /srv/sfs-index)
#   jakob/kit/      (release team-benchmark-rev3-repaired-r1, incl. fields-repaired.sqlite)
set -u
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
SVC="$ROOT/alpinedescent/src/sfs_assistant/engines/services"
RUNS="$ROOT/data/derived/teammates"
NODE=${SFS_GPU_NODE:?set SFS_GPU_NODE=user@host of the GPU node (Kev :8009, embed/rerank :8088, Clef worker)}
export SFS_GPU_NODE

for port in 8009 8088; do
  curl -s -m 2 "http://127.0.0.1:$port/health" > /dev/null 2>&1 \
    || ssh -o BatchMode=yes -o ExitOnForwardFailure=yes -f -N -L "$port:127.0.0.1:$port" "$NODE"
done

(cd "$ROOT/wt-ghassen" && uv run --project . python "$SVC/ghassen_service.py" --port 8201 > "$RUNS/ghassen/service.log" 2>&1 &)
(cd "$ROOT/wt-ghassen" && LLM_NAME=apertus-v1-5-8b uv run --project . python "$SVC/ghassen_service.py" --port 8221 > "$RUNS/ghassen/service-8b.log" 2>&1 &)
(cd "$ROOT/wt-jan" && uv run --project . python "$SVC/jan_service.py" --port 8202 --corpus ghassen > "$RUNS/jan/service-8202.log" 2>&1 &)
(cd "$ROOT/wt-jan" && uv run --project . python "$SVC/jan_service.py" --port 8212 --corpus fields > "$RUNS/jan/service-8212.log" 2>&1 &)
# Jakob: his released runtime (wt-jakob = origin/jacob_dev/release/clef-hybrid-runtime); Clef worker on the GPU node,
# paths in wt-jakob/.env (see docs/clef-runtime.md there). jakob_service.py = the older kit-only typed-facts pipeline.
(cd "$ROOT/wt-jakob" && uv run --project . python "$SVC/jakob_runtime_service.py" --port 8203 --pipeline clef-retry > "$RUNS/jakob/service-clef.log" 2>&1 &)
(cd "$ROOT/wt-jakob" && uv run --project . python "$SVC/jakob_runtime_service.py" --port 8213 --pipeline baseline > "$RUNS/jakob/service-std8b.log" 2>&1 &)
# Amine = our pipeline before the constraint fixes (git worktree add ../wt-amine 84b8826; cp .env; uv sync)
(cd "$ROOT/wt-amine" && uv run --project . python "$SVC/alpine_service.py" --port 8204 > "$RUNS/runs/amine_service.log" 2>&1 &)

sleep 20
for p in 8201 8221 8202 8212 8203 8213 8204; do printf '%s ' "$p"; curl -s -m 3 "http://127.0.0.1:$p/health" | head -c 90; echo; done
