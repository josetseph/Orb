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
4. Still untested: the summary questions (set B), where graphs are claimed to win. Its index (Gemma 4 12B over the
   Intelligent Computing Systems vault) is being built on Kaggle.
