#!/bin/bash
# V1 repeat runs that need no GPU and no Orb server, run from the Mac on the Claude subscription.
# Each job resumes by question id (agent_arms.py), so rerunning this script skips finished work.
# The Orb arms (grep+orb, orb) need a GPU and run on Kaggle instead.
#
# Tags: r2, r3 = second and third runs (the original is run 1). MuSiQue grep runs eq1-eq3 on the equal vault
# (--indexed-only: the 9 notes Orb failed to index are left out, as in S2-S4), which is experiment C1.
cd "$(dirname "$0")/../.." || exit 1
PY=.venv/bin/python
A=tests/benchmark/agent_arms.py
run() { echo "=== $(date '+%F %T') $*"; $PY $A "$@" || echo "!!! job failed: $*"; }

for r in r2 r3; do
  run --dataset musique  --snapshot idx-musique-482d75c1  --arm closed --questions 50 --workers 4 --run $r
  run --dataset hotpotqa --snapshot idx-hotpotqa-f6803d70 --arm closed --offset 20 --questions 50 --workers 4 --run $r
  run --dataset hotpotqa --snapshot idx-hotpotqa-f6803d70 --arm grep   --offset 20 --questions 50 --workers 4 --run $r
done
for r in eq1 eq2 eq3; do
  run --dataset musique --snapshot idx-musique-482d75c1 --arm grep --questions 50 --workers 4 --indexed-only --run $r
done
for r in r2 r3; do
  run --dataset longmemeval   --snapshot idx-longmemeval   --arm grep --questions 20 --workers 4 --indexed-only --run $r
  run --dataset longmemeval_b --snapshot idx-longmemeval_b --arm grep --questions 20 --workers 4 --indexed-only --run $r
  run --dataset longmemeval_b --snapshot idx-longmemeval_b --arm full --questions 20 --workers 4 --indexed-only --run $r
  run --dataset locomo        --snapshot idx-locomo        --arm grep --questions 200 --workers 4 --indexed-only --run $r
  run --dataset locomo        --snapshot idx-locomo        --arm full --questions 200 --workers 4 --indexed-only --run $r
done
echo "=== $(date '+%F %T') QUEUE DONE"
