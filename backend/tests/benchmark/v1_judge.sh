#!/bin/bash
# Judge the V1 repeat runs of S3 and S4 with the original judge (Opus 5.5); resumes by question id.
cd "$(dirname "$0")/../.." || exit 1
for r in r2 r3; do
  .venv/bin/python tests/benchmark/judge.py locomo grep full --run $r
  .venv/bin/python tests/benchmark/judge.py longmemeval grep --run $r
  .venv/bin/python tests/benchmark/judge.py longmemeval_b grep full --run $r
done
echo "JUDGE QUEUE DONE"
