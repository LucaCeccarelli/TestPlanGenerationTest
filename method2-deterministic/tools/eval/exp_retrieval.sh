#!/usr/bin/env bash
# Judge retrieval experiment on an existing plan. Run from the method directory on the machine that
# serves the judge model:
#
#   tools/eval/exp_retrieval.sh DATA_DIR OUT_DIR
#
# DATA_DIR holds plan.json, ground_truth.json and judge_results.json (an earlier judge run on that plan).
# It waits until the GPU is free, then:
#   A. re-judges the first 100 official cases with the original (lexical) candidates and no reuse, to
#      see how reproducible the earlier verdicts are;
#   B. judges with hybrid candidates, reusing the earlier verdict where the 5 candidates are unchanged.
# Everything is logged to OUT_DIR/exp.log. The judge model is unloaded at the end.
set -uo pipefail
D=$1; O=$2
mkdir -p "$O"
exec >>"$O/exp.log" 2>&1
export PATH=$HOME/.local/bin:$PATH

echo "== $(date '+%F %T') waiting for the GPU"
free=0
for _ in $(seq 1 240); do
  free=$(nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits)
  if [ "$free" -ge 21000 ] && ! screen -ls | grep -q '\.smoke'; then break; fi
  sleep 60
done
if [ "$free" -lt 21000 ]; then echo "GPU still busy after 4 hours ($free MiB free): giving up"; exit 1; fi

export TPG_EVAL_MODEL=${TPG_EVAL_MODEL:-gemma4:31b} TPG_NUM_CTX=8192 OLLAMA_TIMEOUT=1800
echo "== $(date '+%F %T') A: lexical, first 100 cases, no reuse"
TPG_JUDGE_RETRIEVAL=lexical TPG_JUDGE_K=5 \
  uv run python tools/eval/judge.py "$D/plan.json" "$D/ground_truth.json" "$O/judge_lexical_100.json" 100
echo "== $(date '+%F %T') B: hybrid, reusing unchanged verdicts"
TPG_JUDGE_RETRIEVAL=hybrid TPG_JUDGE_K=5 TPG_JUDGE_REUSE="$D/judge_results.json" \
  uv run python tools/eval/judge.py "$D/plan.json" "$D/ground_truth.json" "$O/judge_hybrid.json"
echo "== $(date '+%F %T') done"
ollama stop "$TPG_EVAL_MODEL"
ollama stop nomic-embed-text
