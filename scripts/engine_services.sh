#!/bin/bash
# Start the hybrid RAG + 70B and Clef pipelines as local engine services for the chat dropdown and the benchmark runners
# (src/sfs_assistant/engines/remote.py). Each runs untouched from its own worktree / kit, outside this repo.
#
#   bash scripts/engine_services.sh            # tunnels + all services, logs in $RUNS
#
# Needs: SSH access to the GPU node (Kev on :8009, BGE-M3 + reranker on :8088), the worktrees
#   ../wt-hybrid  (git worktree add ../wt-hybrid origin/engine/hybrid-rag-70b; uv sync)
#   ../wt-clef    (git worktree add ../wt-clef clef-hybrid-runtime-v1; uv sync)
# and the data copies (never in git) under ../data/derived/engines/:
#   hybrid70b/index/ (sfs.sqlite + vectors, from the node's /srv/sfs-index)
#   clef/kit/       (release team-benchmark-rev3-repaired-r1, incl. fields-repaired.sqlite)
set -u
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
SVC="$ROOT/alpinedescent/src/sfs_assistant/engines/services"
RUNS="$ROOT/data/derived/engines"
NODE=${SFS_GPU_NODE:?set SFS_GPU_NODE=user@host of the GPU node (Kev :8009, embed/rerank :8088, Clef worker)}
export SFS_GPU_NODE

for port in 8009 8088; do
  curl -s -m 2 "http://127.0.0.1:$port/health" > /dev/null 2>&1 \
    || ssh -o BatchMode=yes -o ExitOnForwardFailure=yes -f -N -L "$port:127.0.0.1:$port" "$NODE"
done

(cd "$ROOT/wt-hybrid" && uv run --project . python "$SVC/hybrid_service.py" --port 8201 > "$RUNS/hybrid70b/service.log" 2>&1 &)
# Clef: the released runtime; Clef worker on the GPU node, paths in wt-clef/.env (see docs/clef-runtime.md there)
(cd "$ROOT/wt-clef" && uv run --project . python "$SVC/clef_service.py" --port 8203 --pipeline clef-retry > "$RUNS/clef/service.log" 2>&1 &)

sleep 20
for p in 8201 8203; do printf '%s ' "$p"; curl -s -m 3 "http://127.0.0.1:$p/health" | head -c 90; echo; done
