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
NODE=root@86.38.238.153

for port in 8009 8088; do
  curl -s -m 2 "http://127.0.0.1:$port/health" > /dev/null 2>&1 \
    || ssh -o BatchMode=yes -o ExitOnForwardFailure=yes -f -N -L "$port:127.0.0.1:$port" "$NODE"
done

(cd "$ROOT/wt-ghassen" && uv run --project . python "$SVC/ghassen_service.py" --port 8201 > "$RUNS/ghassen/service.log" 2>&1 &)
(cd "$ROOT/wt-jan" && uv run --project . python "$SVC/jan_service.py" --port 8202 --corpus ghassen > "$RUNS/jan/service-8202.log" 2>&1 &)
(cd "$ROOT/wt-jan" && uv run --project . python "$SVC/jan_service.py" --port 8212 --corpus fields > "$RUNS/jan/service-8212.log" 2>&1 &)
(cd "$RUNS/jakob/kit" && uv run --no-project --python 3.12 python "$SVC/jakob_service.py" --port 8203 > "$RUNS/jakob/service.log" 2>&1 &)

sleep 20
for p in 8201 8202 8212 8203; do printf '%s ' "$p"; curl -s -m 3 "http://127.0.0.1:$p/health" | head -c 90; echo; done
