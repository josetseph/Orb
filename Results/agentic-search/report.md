# Orb vs plain files plus agentic search: arms 0–3 (2026-11-24, arm 2 added 2026-11-29)

Plan: `Docs/plan-orb-vs-agentic-search.md`. Arm 2 (Orb's own pipeline answering, Opus 5.5 as its chat model) ran on a
Kaggle T4 on 2026-11-29; see its section below. The 5-question Mac pilot is in `orb/musique-pilot/`.

Every arm answers with `claude-opus-5-5` through `claude -p` on the subscription. The agent arms work in a fresh temp
copy of the notes Orb's index was built from (the snapshot vault: 526 MuSiQue notes, 492 HotpotQA notes, files named
`Untitled N.md`), never the repo. Scored with `evaluate.score_answer` (token F1, EM). One row per question in
`<dataset>/<arm>.jsonl`, full stream-json transcript in `<dataset>/transcripts/<arm>/<id>.jsonl`.
Indexes: MuSiQue `idx-musique-482d75c1` (built by Opus 5.5, the one `opus-musique-cc` used); HotpotQA
`idx-hotpotqa-f6803d70` (built by Haiku).

## Results

**MuSiQue (50 questions, multi-hop)**

| Arm | F1 | EM | Gain over arm 0 | Median / p95 time | Median input tokens | API-equivalent $ / question | Malformed | Turn limit |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0 `closed` (no tools) | 0.609 | 0.54 | — | 6 s / 9 s | 3.9k | 0.029 | 0 | 0 |
| 1 `grep` | 0.724 | 0.64 | +0.115 | 13 s / 45 s | 36k | 0.097 | 0 | 0 |
| 3 `grep+orb` | 0.757 | 0.68 | +0.148 | 14 s / 1,885 s | 43k | 0.097 | 0 | 0 |
| 2 `orb` (Orb answers) | 0.617 | 0.54 | +0.008 | 64 s / 189 s (T4) | — | — | 2 refused | — |

By hop count (F1; n = 7 / 11 / 32): 2-hop 0.43 / 0.60 / 0.52, 3-hop 0.53 / 0.70 / 0.88, 4-hop 0.68 / 0.76 / 0.76
(arm 0 / 1 / 3). The groups are small; one 2-hop question is 0.14.

**HotpotQA (50 questions, dev slice 20–70)**

| Arm | F1 | EM | Gain over arm 0 | Median / p95 time | Median input tokens | API-equivalent $ / question | Malformed | Turn limit |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0 `closed` | 0.760 | 0.64 | — | 5 s / 10 s | 3.9k | 0.028 | 0 | 0 |
| 1 `grep` | 0.885 | 0.76 | +0.125 | 10 s / 15 s | 20k | 0.044 | 0 | 0 |
| 3 `grep+orb` | 0.852 | 0.76 | +0.092 | 12 s / 26 s | 25k | 0.047 | 0 | 0 |
| 2 `orb` (Orb answers) | 0.911 | 0.78 | +0.151 | 26 s / 36 s (T4) | — | — | 0 | — |

## Arm 2: Orb's own pipeline answering (Kaggle T4, 2026-11-29)

Orb on Linux (2× Tesla T4, one used) over the same restored indexes, chat and reasoning model `claude-opus-5-5` through
`claude -p`, Orb's retrieval stack unchanged (EmbeddingGemma 2, Qwen3 reranker 4B, `MAX_LOOP_ITERATIONS=5`). Rows in
`<dataset>/orb.jsonl` (made by `backend/tests/benchmark/arm2_rows.py`); raw `evaluate.py` output, server logs and the
machine log in `orb/kaggle-t4/`. Both datasets finished in one session (01:32–04:33).

- **HotpotQA: Orb is the best arm,** F1 0.911 vs grep 0.885 (EM 0.78 vs 0.76). Retrieval recall 1.00. Orb got 2
  questions grep missed and missed 1 grep got (answered "Dr. Robotnik from Sonic the Hedgehog" for "Sonic").
- **MuSiQue: Orb is no better than Opus with no tools,** F1 0.617 vs closed 0.609, grep 0.724. Two of the 50 failed:
  Opus's safeguards refused Orb's reasoning prompt (`API Error: … safeguards flagged this message`, on `musique_5` and
  `musique_45`); they count as failures (F1 0.643 over the 48 answered). Orb got 2 grep missed and missed 7 grep got.
  By hop count (n = 7 / 11 / 32): 2-hop 0.33, 3-hop 0.50, 4-hop 0.72, the weakest of the four arms on 2-hop.
- **Why MuSiQue is weak:** retrieval, not answering. Only 91% of the gold passages made it into this index
  (`gold_ingested` 0.91), and Orb's retrieval found 82% of the gold notes (recall 0.82). Grep reads the files, so it
  never misses a passage the index dropped. MuSiQue's distractor passages are built to look relevant, which hurts a
  ranked top-k more than an agent that can keep searching.
- **Speed:** a median 64 s (MuSiQue) and 26 s (HotpotQA) a question on the T4, vs about 5 min on this Mac in the pilot.
  Grep is still faster (13 s / 10 s).
  These times are slightly pessimistic: on Kaggle the downloaded llama-server could not find `libcuda` (outside the
  loader path) and ran on the CPU. In arm 2 it only embedded the question (the reranker ran on the GPU in-process and
  the index was restored), so answers and scores are unaffected; the kernel now sets `LD_LIBRARY_PATH` and checks.
- **Orb bugs found:** a refusal from the chat model surfaces as an unhandled 500 from `/api/v1/chat` instead of an
  answered error; and the log labels the reasoning step "(Gemma4)" while Opus is answering.

## How the agent used Orb (arm 3)

- **MuSiQue: 5 of 50 questions** (4 `ask`, 1 `search`). All 5 were answered correctly, and grep alone (arm 1) got the
  same 5 right. Each took about 31 minutes (median 1,885 s), almost all of it waiting on Orb: these were broad
  questions (three were "how many times did plague occur in Venice"), where Orb reranked about 400 long candidates
  on the Mac's GPU.
- **HotpotQA: 0 of 50.** The agent never called Orb.
- So Orb changed no answer in this run. The arm 1 vs arm 3 differences come from questions where arm 3 did not call
  Orb at all, i.e. run-to-run variation of the agent: MuSiQue `musique_26` and `musique_28` (grep wrong, grep+orb
  right) and HotpotQA `5abf63f1…` and `5adc53f7…` (the reverse). That variation is about ±0.03 F1 per 50 questions,
  the size of the arm 1 vs arm 3 gaps.

## Conduct of the run

- Isolation: no tool call in any arm touched a path outside its temp folder. One arm 3 row reads Claude Code's own
  output file for a command it had sent to the background (`harness_paths`), not the repo.
- **Fixed during the run:** Claude Code's Bash tool backgrounds any command after 2 minutes, and an Orb `ask` takes
  about 5 to 30. In the first pass the agent's two Orb calls never returned an answer to it. The runner now sets
  `BASH_DEFAULT_TIMEOUT_MS` and `BASH_MAX_TIMEOUT_MS` to 30 minutes (checked with a 130 s command), and those two
  questions were re-run. The superseded rows and transcripts are kept in
  `musique/grep+orb.superseded-bash-timeout.jsonl` and `musique/transcripts/grep+orb-superseded/`.
- Arm 3 could also run read-only shell commands (`sed`, `grep`) inside its folder, which Claude Code allows without a
  rule; they read the same files arm 1's Read and Grep tools can.
- The pilot rows from before transcripts were saved are in `pilot-without-transcripts/` and are not in these tables.
- Tool results were returned inline, not written to files (the setting the grep paper found can flip results).

## Conclusion so far (against the plan's three outcomes)

1. **Grep matches Orb-as-a-tool on these questions.** Opus with grep gains +0.12 F1 over its own knowledge on both
   datasets, and adding Orb as a tool adds nothing measurable: the agent rarely chose it (5 of 100), and it could
   already answer those questions with grep.
2. On this Mac Orb is too slow to be a tool an agent reaches for: a broad `ask` takes about 30 minutes.
3. Orb's own answering (arm 2) wins narrowly on HotpotQA (+0.03 F1 over grep, inside the ±0.03 run-to-run spread) and
   loses clearly on MuSiQue (−0.11), where its index and top-k retrieval miss passages that grep reads directly.
4. Set B (summary questions, below): grep wins there too; adding Orb as a tool changes no grade. Orb answering alone is
   reliable but partial, and an Opus-built index barely helps it (16 vs 15 of 24).

## Set B: summary questions over the owner's vault (2026-12-03)

12 questions written by Claude, each needing evidence from at least three courses of the Intelligent Computing Systems
vault (`setb/questions.json`); no gold answer. Index `idx-ics-gemma` (Gemma 4 12B extracting, Orb's local default),
149 of the vault's 165 notes: 5 are empty, and 11 failed because their embedded audio, PDFs and images were not copied
into the test vault. Those 11 are left out of every arm (`agent_arms.py --indexed-only`), so all arms see the same 149
notes. All four arms ran on a Modal L40S (`backend/tests/benchmark/modal_ics.py`, `setb_arms`), every one answering
with `claude-opus-5-5`; Orb in its normal answering mode (`BENCHMARK_MODE=False`), the agents told "Answer in full,
from what the notes say". The owner graded the 48 answers blind (shuffled per question, arms hidden) on 0–2; an empty
answer counts 0. Rows: `ics/<arm>.jsonl`, `setb/orb/ics.json`; grades `setb/grades/`, key `setb/grading-key.json`,
per-arm scores `setb/scores-by-arm.json`.

| Arm | Score (of 24) | Mean | 2 / 1 / 0 | Median time | Used Orb |
| --- | --- | --- | --- | --- | --- |
| 0 `closed` | 0 | 0.00 | 0 / 0 / 12 | seconds | — |
| 1 `grep` | 22 | 1.83 | 11 / 0 / 1 | 123 s | — |
| 3 `grep+orb` | 22 | 1.83 | 11 / 0 / 1 | 187 s | 9 of 12 questions (12 `ask`) |
| 2 `orb` | 14 | 1.17 | 2 / 10 / 0 | 106 s | — |

- **Grep is best again.** It got a full 2 on 11 of 12; its only 0 is `b03`, where it ran out of its 30 turns with no
  answer. Arm 3 scored exactly the same on every question (its only 0 is the same `b03` turn-limit failure).
- **Orb alone is never wrong but rarely complete:** 10 of its 12 answers scored 1, against grep's 2 on the same
  question (Orb better on 1, worse on 10, tied 1). Its answers are about a third of the agents' length (median 3.6k
  characters vs about 10.6k). It is the only arm that answered `b03` (scored 2), where both agents hit the turn limit.
- **The agent now calls Orb:** 9 of 12 questions, vs 5 of 100 in set A. With Orb on a GPU a call takes about 1–2
  minutes (31 minutes on the Mac in set A), and summary questions are where an agent reaches for a tool that reads
  everything. It did not change a single grade: grep alone already found what Orb found.
- **Blinding was imperfect:** the closed arm says it cannot see the notes, and the agents cite file names
  (`Untitled 8.md`) where Orb names lectures. Answers were not edited to hide this.
- **Caveats:** n = 12, one grader, one run per arm; questions written by Claude, the same model family that answers.
- **Does a stronger index builder help? Barely.** The index was rebuilt from the same 149 notes with Opus 5.5
  extracting (`idx-ics-opus`, same code, only the extracting model changed; L4 on Modal, about 5.5 h in two sessions),
  and the two Orb arms rerun on it (`setb-opus/`). The owner graded a second blind sheet holding all four Orb answers
  per question (both arms on both indexes, shuffled; key `setb-opus/grading-key.json`, scores
  `setb-opus/scores-by-arm.json`):

  | Arm | Gemma index | Opus index |
  | --- | --- | --- |
  | 2 `orb` (Orb answers) | 15 (3 / 9 / 0) | 16 (4 / 8 / 0) |
  | 3 `grep+orb` | 22 (11 / 0 / 1) | 22 (11 / 0 / 1) |

  Orb alone on the Opus index is better on one question (`b06`) and worse on none; its answers are hardly longer
  (median 3.9k vs 3.6k characters). Grep+Orb swaps one turn-limit failure for another (`b03` answered, `b06` not).
  So the local extractor is not what holds Orb back on these questions: its answers stay partial with either index,
  which points at retrieval and answering (top-10 candidates, shorter answers), not at the graph.
- **Grader consistency:** the Gemma-index answers were graded twice, blind. Same grade on 21 of 24; the three changes
  are all Orb-alone answers moving by one point (`b04` 2→1, `b07` and `b09` 1→2; round 1 total 14, round 2 15), so a
  difference of 1–2 points between arms is within the grader's own noise.
- **Fixed for this run** (in Orb, committed 2026-12-03): an entity's text was all its contexts joined, with no length
  bound, and overflowed the reranker's 8,192-token window on these long lecture notes (every Orb answer failed with a
  500). Each context is now reranked on its own and an entity keeps the contexts that pass.
