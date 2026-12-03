# Paper map: every Orb experiment, and which paper it feeds (draft, 2026-12-03)

Orb is now framed as a **memory layer for AI agents**: ingest text into a knowledge graph plus vectors, and let an
agent (or Orb itself) answer from it. This map lists what has been measured since February 2026, groups it into
candidate papers, and says what each paper still needs. Numbers are copied from the result files named; nothing here
is re-run.

Repos: **T1** = `Orb-testing` (Feb–Oct 2026), **T2** = `Orb-testing-2` (Oct 2026–now). Unless stated, HotpotQA is
the dev slice with 2 gold and 8 distractor notes per question, and MuSiQue is 50 questions over about 525 notes.

## Before any paper: protect the data

Done 2026-12-03:
1. T2 `Results/` committed (T2 `c1ae79b`).
2. The early T1 runs deleted from `Results/` were exported from git into
   `T1/Results/Early runs (recovered from git)/` (65 files, T1 `69bf6a6`).
3. The bundle-only T2 results were copied into `T2/Results/from-published-bundle/` (T2 `affd663`).
4. Both repos' `Results/` were uploaded to the **private** HF dataset `josetseph/orb-agent-memory-results`
   (`orb-testing/Results`, `orb-testing-2/Results`). Zenodo gets one version per paper, at arXiv time.

Re-scored 2026-12-03 (`backend/tests/benchmark/rescore.py`, output `Results/rescored-all.csv`, 218 result files
from both repos): today's token F1 reproduces every recorded F1 to within 0.02 (e.g. the E3 2×2: 0.502 / 0.760 /
0.750 / 0.530; E6: 0.705 / 0.383 / 0.737). So **F1 is comparable from February on; only "fuzzy" is not**, and EM
moved slightly on the Feb 6 runs (0.0 recorded, 0.07 now). Questions with an error now count as 0 (Looping Gemini:
0.757 over 100, vs 0.765 over the 99 valid). Each row has a 95% bootstrap interval; paired intervals between the
runs a paper compares are still to do.

Original note:
5. **One scorer.** The scorer changed over time ("fuzzy" passes at F1 ≥ 0.5 from hop v4; retrieval recall by title
   substring until Oct 2). Per-question answers are saved for T1 E3–E7 and all of T2, so every number in a paper can
   be re-scored with today's `evaluate.score_answer`, with paired confidence intervals. Do this before quoting any
   early number.

## Paper 1 (flagship): Does an agent need a memory layer, or are files and grep enough?

**Question.** With the same answering model (Opus 5.5), how does a graph memory compare with no memory, with plain
files plus agentic search, and with a trained memory model, and on which kinds of questions does each one win?

**Have (T2 `Results/agentic-search/report.md`, set A, 2026-11-24/29):**

| Arm | MuSiQue F1 / EM | HotpotQA F1 / EM |
| --- | --- | --- |
| 0 no tools | 0.609 / 0.54 | 0.760 / 0.64 |
| 1 grep | 0.724 / 0.64 | 0.885 / 0.76 |
| 3 grep + Orb as a tool | 0.757 / 0.68 | 0.852 / 0.76 |
| 2 Orb answers | 0.617 / 0.54 | 0.911 / 0.78 |

- In arm 3 the agent called Orb on 5 of 100 questions (each about 31 min on the Mac); Orb changed no answer.
- Arm 2's MuSiQue loss traces to retrieval: 91% of gold passages made it into the index, retrieval recall 0.82.
- Full transcripts and per-question rows are saved.

**In progress:** set B, 12 summary questions across at least 3 courses of the Intelligent Computing Systems vault,
graded blind 0–2. Gemma 4 12B index being finished on Modal; an Opus-built index follows.

**Still needs:**
- Set B results (the one place graphs are claimed to win).
- **MeMo** (arXiv 2605.15156) as an arm; it also reports MuSiQue. Training cost per corpus goes in the cost table.
- A standard agent-memory benchmark, **LongMemEval** and/or **LoCoMo**, so results compare with Mem0, Zep and Letta.
- Repeats of each arm (the ±0.03 run-to-run spread is estimated from one pair of runs) and larger n.
- Fix a confound: the MuSiQue index was built by Opus, the HotpotQA one by Haiku.
- Ingest cost and time per index (the plan asked for it; not recorded).
- Orb's latency as a tool (30 min a broad query on the Mac) measured on a GPU, since it decides whether agents use it.

**Likely venue:** a main conference, or the NeurIPS Datasets and Benchmarks track if the benchmark is the contribution.

## Paper 2: Which model should build an agent's memory? Extraction vs answering, local vs cloud

**Question.** In a graph memory, how much does the model that *builds* the graph matter compared with the model that
*answers* from it, and can small local models do either job?

**Have (T1):**
- **E3, 2×2 ingest × answer** (Feb 25–Mar 2, HotpotQA 100 Q, `Results (Sub Questions Approach)/HotPotQA/`):

  | Ingest → Answer | EM | F1 | Recall |
  | --- | --- | --- | --- |
  | gemma3:4b → gemma3:4b | 0.40 | 0.502 | 0.55 |
  | gemma3:4b → gemini-3-flash | 0.65 | 0.760 | 0.62 |
  | gemini-3-flash → gemini-3-flash | 0.62 | 0.750 | 0.71 |
  | gemini-3-flash → gemma3:4b | 0.40 | 0.530 | 0.64 |

  Here the answering model dominated (gemma3 failed mostly on verbosity). The same picture held on MuSiQue
  (Gemini 0.558 vs gemma3 0.270).
- **E6, one graph, three answerers** (May, `Results (Final Implementation)/`): gemini-3.1-flash-lite 0.705,
  gemma3:4b 0.383, gemma4 E4B 0.737 F1. A local 4B-class model matched the cloud model, at 12× the time.
- **E2 hop pipeline** gemma3 vs gemini-2.0/2.5-flash, and **E4/E5** (looping, joint) as further pairs.
- **E8 strict rounds 1–9** (Sept–Oct, RunPod/AWS/Modal, `T1/Docs/00-testing-notes.md` §8): with answering fixed,
  the *extractor* mattered a lot (Gemma 4 12B F1 0.767 vs E4B 0.429; Qwen 3.5 4B ingested nothing). Also oracle
  ceilings (HotpotQA gold 0.718, MuSiQue 0.357), an extraction-failure taxonomy, and MuSiQue 12B 0.414.

**Have (T2):**
- Claude tier pilot (n=5, all F1 0.771).
- Embedder sweep (HotpotQA 50 Q): EmbeddingGemma 2 0.882 vs Qwen3 4B 0.884, all within noise.
- Opus extractor baselines: HotpotQA 0.884, MuSiQue 0.642.

**The story:** the early 2×2 says "the answerer dominates"; the strict rounds say "the extractor dominates once
answering is fixed and output is not repaired". Reconciling the two is the paper.

**Still needs:**
- Re-score everything with one scorer.
- A clean, small factorial (2–3 extractors × 2–3 answerers) on one pipeline version, with paired CIs.
- Hardware and quantisation recorded.
- The T1 pipeline changed between runs, so only within-run comparisons are valid. Early runs have no saved configs
  or indexes.

**Likely venue:** a workshop (efficient or local LLMs, knowledge graphs plus LLMs), or TMLR.

## Paper 3: Entity resolution in an LLM-built memory with small local judges

**Question.** When a graph memory has many names for one thing, how well do embeddings find candidate pairs, and can
a small local model decide merges as well as a frontier model?

**Have (T2 `Results/entity-merge/`, Nov 9–29):**
- Candidate recall: HotpotQA name similarity ≥ 0.85 finds 76 of 84 known pairs (7,821 candidates); MuSiQue 427 of
  741.
- Judges on 50 hand labels:

  | Judge | Accuracy | Wrong merges | Agrees with Opus (381 pairs) | Median per call |
  | --- | --- | --- | --- | --- |
  | Opus 5.5 | 96% | 2 | — | — |
  | Jev (hosted) | 98% | 0 | 98.2% | 0.30 s |
  | Kev-4B at 0.85 | 94% | 1 | 96.9% | 0.83 s |
  | AnyJev | 90% | 3 | 98.2% | 6.5 s |
  | Gemma 4 12B | 86% | 5 | 97.6% | 4.0 s |

- Round 2, 49 fresh pairs: Kev 94% with 1 wrong merge, Jev 96%.

**Still needs:**
- A larger label set labelled independently. The round 2 labeller (Claude) is the same model as the Opus judge, and
  the 0.85 threshold and Gemma's v2 prompt were tuned on the round 1 labels.
- A held-out split.
- Kev-9B.
- Downstream effect: does merging change QA scores?

**Likely venue:** a workshop paper. It is a small, clean study.

## Paper 4 (needs data): Whole-document extraction vs chunking for long inputs

**Question.** Can a graph memory extract whole long documents instead of chunks, and what breaks?

**Have:** T2 `Docs/03-settings-and-long-notes-test-plan.md`; long-32k ran (16k context best). Whole-document
extraction "ran away on 4 of the first 6 documents (55–60k generated tokens)". KV-cache memory table. Result files
(long-32k, retrieval-ab-20, and the base arm of chunks-32k and chunks-32k-extras) are now in
`T2/Results/from-published-bundle/`.
**Missing:** the other chunks-32k arms (800/3,000 tokens, overlap, global pass) stopped or never started; the
extractor, answerer and merge sweeps were never run.
**Verdict:** park it, or fold its findings into Paper 2, unless the sweeps get run.

## Paper 5 (optional): Evaluating LLM-built memory honestly

The project's rules make a methods or negative-results paper:
- Malformed model output is counted as failure, never repaired (the T1 strict rounds have `invalid_model_output.jsonl`
  and a failure taxonomy).
- Silent input truncation in embedding libraries: llama-cpp-python cut Orb's entity text, and llama-server refused it
  (11 notes failed).
- How repair and truncation flatter benchmark numbers.

Venue: an evaluation or reproducibility workshop. Only worth writing if the before and after numbers can be shown
(scored with and without repair).

## Not a paper on its own

- Embedder sweep: an ablation inside Paper 1 or 2.
- Pipeline evolution (summary mode → hop → sub-questions → looping → joint → final): a "design history" appendix.
- The MuSiQue embedder sweep was abandoned with no results.

## Suggested order

1. Data protection steps above (a day).
2. Finish set B, then MeMo and LongMemEval: **Paper 1**.
3. Re-score T1 and T2 with one scorer, then **Paper 2**. Mostly writing; a small factorial run if needed.
4. **Paper 3** in parallel: it needs about 200 independently labelled pairs and little GPU.
5. Decide on Papers 4 and 5 after that.
6. Post each to arXiv (first-time cs.CL/cs.AI submitters need an endorsement), then submit to a venue.
