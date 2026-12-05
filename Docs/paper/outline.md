# Paper outline (draft 1, 2026-12-05)

One paper, a negative result, arXiv first. Numbers are copied from the result files named in `Docs/paper-map.md`;
every number marked † still needs re-scoring with today's scorer before it goes in.

## Working title

**Files and grep are enough: a strong agent does not need a graph memory layer (yet)**

Alternatives: "Does an LLM agent need a memory layer? A negative result with a graph memory, grep, and four
benchmarks"; "Grep is a strong baseline for agent memory".

## Abstract (draft)

Memory layers for LLM agents (knowledge graphs plus vector search, built by an LLM from the agent's history) are
usually evaluated against weak baselines. We build one such system, Orb, and compare it with the simplest
alternative: the raw records as plain files, searched by the agent with grep. With the same answering model (Claude
Opus 5.5) in every arm, we test four settings: multi-hop question answering over notes (MuSiQue, HotpotQA), long
summary questions over a course-notes vault graded blind by a human, and two agent-memory benchmarks (LoCoMo,
LongMemEval S). Grep beats the graph memory in four of five comparisons: 92% vs 88% on LoCoMo, 39 vs 36 of 40 on
LongMemEval, 22 vs 14 of 24 points on the summary questions, and 0.72 vs 0.62 F1 on MuSiQue; the memory wins only on
HotpotQA (0.91 vs 0.89 F1). Given the memory as an extra tool, the agent calls it on 24 of 352 questions, most often
on the summary questions (9 of 12), and its score does not improve. Pasting the whole history into the prompt is 5–25× more expensive than grep
for at most two points. We report the defects the benchmarks exposed in the memory itself, an evaluation protocol
that never repairs malformed model output, and the conditions under which a memory layer could still pay off:
histories too large to read, weaker answering models, and cost.

## 1. Introduction
- The memory-layer pitch (Mem0, Zep, Letta, GraphRAG-style systems) and what it is usually compared with.
- The question: with a frontier agent, does a graph memory beat files plus grep?
- Contributions: (1) a controlled four-arm comparison across four settings, same answerer; (2) the negative result
  and where it holds; (3) usage evidence (the agent rarely chooses the memory); (4) defects and an honest-evaluation
  protocol; (5) released data, indexes and transcripts.

## 2. Related work
Agent memory systems and their benchmarks (LoCoMo, LongMemEval, Mem0/Zep evaluations); GraphRAG and KG-RAG;
agentic search and coding agents as retrievers; long-context vs retrieval; MeMo (trained memory, not run here,
discussed).

## 3. The system under test: Orb
Ingestion (LLM extraction to entities, relations, contexts; Kuzu graph, Qdrant vectors, Meilisearch), retrieval
(reranker, graph expansion, date filters), answering loop. Built before this study; not tuned for it.

## 4. Experimental setup
- **Arms**: no tools / full history in prompt; grep (Claude Code, Grep/Glob/Read); grep + Orb as a tool; Orb alone.
- **Same answerer**: Opus 5.5 everywhere. Index builders: Haiku 5.5, Opus 5.5, Gemma 4 12B (named per setting).
- **Settings**:
  - S1 multi-hop QA: MuSiQue 50 Q, HotpotQA 50 Q, F1/EM †.
  - S2 summary questions: 12 questions over the Intelligent Computing Systems vault (149 notes), graded blind 0–2 by
    the author.
  - S3 LoCoMo: 10 conversations, 200 questions (categories 1–4).
  - S4 LongMemEval S: 40 questions, 4 of 6 types.
- **Judging**: S1 scorer; S2 human blind; S3/S4 Opus 5.5 with each benchmark's own judge prompt.
- **Protocol**: malformed output is a counted failure, never repaired; no silent truncation; failed ingests excluded
  from every arm equally; every long run resumes from its last step.

## 5. Results
- Table 1, the headline: all four settings × four arms.

  | Setting | no tools / full | grep | grep + Orb | Orb alone |
  |---|---|---|---|---|
  | MuSiQue F1 † | 0.609 (no tools) | 0.724 | 0.757 | 0.617 |
  | HotpotQA F1 † | 0.760 (no tools) | 0.885 | 0.852 | 0.911 |
  | Summary points /24 | 0 (no tools) | 22 | 20 | 14 (Gemma index), 16 (Opus index) |
  | LoCoMo /200 | 187 (full) | 184 | 186 | 176 |
  | LongMemEval /40 | 20/20 (full, half the set) | 39 | 39 | 36 |

- Table 2, how often the agent called Orb: 5/100, 9/12, 9/200, 1/40.
- Table 3, cost and latency per question (full vs grep vs Orb).
- Per-category breakdowns (LoCoMo categories, LongMemEval types).
- Where Orb alone wins: HotpotQA (0.911). Say so plainly.

## 6. Analysis: why the memory loses
- Retrieval misses (MuSiQue recall 0.82; half of Orb's LoCoMo misses say "not in the record").
- Defects found and fixed: date filter never matched; 15th graph failed to open; finance router refused money
  questions; WAL disk cost.
- Extractor quality matters less than expected: Opus vs Gemma index, 16 vs 14–15 points.
- Latency decides tool use: 30 min per broad Orb call on a laptop.

## 7. When could a memory layer still win?
Histories larger than the context window (LongMemEval M, not run); weaker or local answering models (the earlier
extractor/answerer results, as supporting evidence †); cost at scale; privacy and offline use. Stated as hypotheses.

## 8. Limitations
Single runs; small n (40 of 500 LongMemEval questions); one model family answers and judges; one human grader for S2
(repeat grades matched 21/24); full-history arm on half of LongMemEval; Orb is one system, not all memory layers.

## 9. Conclusion

## Appendices
A. Evaluation protocol in full (no repair, no truncation, resume). B. Prompts. C. Per-question tables. D. The
earlier extractor-vs-answerer study †. E. Costs and compute (Modal, subscription). F. Data and code release.

## Open decisions
- Re-score the early numbers with today's scorer (no model calls)? Recommended.
- Authorship line, and how to disclose Claude's role (ran the experiments, judged S3/S4, helped write).
- LaTeX template (arXiv default `article`, or a venue style for later submission).
- Release the blind grades and grading keys with the paper?
- Licence for the Orb code.
