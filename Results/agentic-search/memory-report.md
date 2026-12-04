# Orb as agent memory: LoCoMo and LongMemEval (Dec 3–4, 2026)

Set A and set B (report.md) asked whether Orb helps an agent answer questions about a folder of notes. This round
asks the same question about the shape agent memory actually has: many dated chat sessions, where facts change and
the same thing is said in different words. Two public benchmarks, four arms, Opus 5.5 answering in every arm.

## Setup

**Data** (`backend/tests/benchmark/memory_data.py`). One Orb knowledge base per memory, one note per chat session,
each note dated with its session's own date (`created_at`). Titles and file names are "Session NNN - date": the
datasets' session ids name the evidence sessions, so none appears anywhere an arm can see.

- **LoCoMo** (locomo10.json): all 10 conversations, 272 sessions; 200 questions, 50 from each of categories 1–4
  (multi-hop, temporal, open-domain, single-hop), seed 0. Category 5 (adversarial) left out, as in the Mem0 and Zep
  evaluations.
- **LongMemEval S** (longmemeval_s_cleaned.json): 60 questions, 10 of each type, seed 0, each with its own ~48-session
  history (2,871 sessions). Built in three parts (manifests `longmemeval` = memories 1–20, `longmemeval_c` = 21–40,
  `longmemeval_b` = 41–60). **Only 1–20 and 41–60 were run** (40 questions: knowledge-update, multi-session,
  single-session-user, temporal-reasoning). Memories 21–40 (single-session-assistant, single-session-preference) were
  cancelled mid-build to save Modal and subscription use.

**Index**: Haiku 5.5 extracts (through `claude -p`), the set B retrieval settings (EmbeddingGemma, Qwen3-Reranker-4B,
5 loop steps), on a Modal L4. Sessions that failed to ingest are left out of every arm (`--indexed-only`): LoCoMo
1 of 272, LongMemEval 1–20 4 of 937, 41–60 6 of 962.

**Arms** (`agent_arms.py`), all Opus 5.5 on the subscription:
- **full** — every session of the memory pasted into the prompt.
- **grep** — Claude Code with Grep/Glob/Read over the sessions as files.
- **grep+orb** — the same, plus `orb_tool.py search|ask` on the memory's knowledge base.
- **orb** — Orb answers alone (`/api/v1/chat`), Opus 5.5 its answering model, normal (non-benchmark) answer mode.

Every arm gets the same question text; LongMemEval questions carry "The question is asked on <date>", and Orb's query
analysis is given that date too (`POST /api/v1/benchmark/today`, one question at a time).

**Judge** (`judge.py`): Opus 5.5 with the benchmarks' own prompts (LongMemEval's evaluate_qa.py per question type;
the Mem0/Zep LoCoMo prompt), verdict through a JSON schema. Published numbers use GPT-4o / GPT-4o-mini judges and
weaker answering models, so these scores compare arms with each other, **not with Mem0's or Zep's published numbers**.
No verdict was unusable.

## Results

### LoCoMo (200 questions)

| Arm | Correct | Multi-hop | Temporal | Open-domain | Single-hop |
|---|---|---|---|---|---|
| full | **187 (94%)** | 49 | 45 | 45 | 48 |
| grep+orb | 186 (93%) | 50 | 44 | 44 | 48 |
| grep | 184 (92%) | 50 | 44 | 42 | 48 |
| orb | 176 (88%) | 49 | 44 | 37 | 46 |

### LongMemEval S (40 questions, 4 of 6 types)

| Arm | Correct | Knowledge-update | Multi-session | Single-session-user | Temporal |
|---|---|---|---|---|---|
| grep | **39/40** | 10/10 | 9/10 | 10/10 | 10/10 |
| grep+orb | 39/40 | 10/10 | 9/10 | 10/10 | 10/10 |
| orb | 36/40 | 10/10 | 8/10 | 9/10 | 9/10 |
| full (41–60 only) | 20/20 | — | — | 10/10 | 10/10 |

### How the agent used Orb, and what each arm cost

| | Questions where the agent called Orb | Median steps (grep / grep+orb) | Subscription cost per question (full / grep) |
|---|---|---|---|
| LoCoMo | 9 of 200 | 4 / 4 | $0.28 / $0.05 |
| LongMemEval | 1 of 40 | 4 / 3–4 | $1.37 / $0.05 |

Orb's own Opus calls run inside its server and are not priced by this harness. Orb answers in about 1 minute
(LongMemEval) to 4 minutes (LoCoMo, sharing the subscription with the builds) per question.

## What the numbers say

1. **Opus with grep is at the ceiling on both benchmarks.** 92% on LoCoMo, 39/40 on LongMemEval, in a median of four
   steps and about five cents a question. Knowledge-update and multi-session questions, the types a memory graph was
   expected to win, are 19/20 for grep.
2. **Given Orb as a tool, the agent almost never uses it** (10 of 240 questions), and its score is grep's. This is
   set A's finding again (5 of 100); set B's long summary questions were the one place the agent reached for Orb.
3. **Orb alone is close but behind**: 88% vs 92–94% on LoCoMo, 36 vs 39 of 40 on LongMemEval. Much closer than set B
   (15 vs 22 of 24).
   - LoCoMo: the gap is open-domain questions (37 vs 42–45 of 50). About half of Orb's 24 misses say the record does
     not contain the answer: retrieval missed the evidence.
   - LongMemEval: three of Orb's four misses are not retrieval at all: two money questions refused by Orb's finance
     router ("I can't answer finance questions yet because Firefly base URL is not configured"), one Opus safety
     block on a reasoning step inside Orb ("Opus 5.5's safeguards flagged this message"; the server returned 500 and
     the question counts as wrong). One is a wrong answer (which of two people became a parent first).
4. **Full context costs 5–25× more than grep for no gain**: $0.28 vs $0.05 a question on LoCoMo, $1.37 vs $0.05 on
   LongMemEval S, for 94% vs 92% and 20/20 vs 20/20. At this history size (LongMemEval S fits Opus's context), memory
   is not needed for accuracy; it can only win on cost or on histories too big to read (LongMemEval M, not run).

## Orb defects found by this round

| Defect | Effect | State |
|---|---|---|
| Day/month filter compared a bare date with full stored timestamps | Any question Orb read as about a specific day or month retrieved nothing | Fixed (`note_date_filter`, Qdrant datetime range) with `test_note_date_filter.py` |
| Each knowledge base's Kuzu database reserved 8 TB of address space | The ~15th knowledge base in one process failed to open (500 on ingest) | Fixed (`max_db_size` 256 GB) with `test_graph_many_kbs.py` |
| Every knowledge base has finance on by default, and with Firefly not running a money question was refused | Memory questions about spending are refused | Fixed after the run: money questions go to Firefly only while it is running (`test_chat_finance_route.py`) |
| Qdrant defaults: one segment per CPU core, 32 MB WAL segment, 5 collections per KB | Pre-sized segment files are sparse (little real disk on a laptop) but tar and the Modal volume copied them as zeros, 1.5–2 GB per knowledge base; the WAL is 160–320 MB of real disk per knowledge base | Fixed after the run for new collections: 2 segments, 4 MB WAL (measured: WAL settles at 8–17 MB) |
| Opus safety classifier inside Orb's reasoning loop | Occasional refusal surfaces as a 500 or as the answer | Not Orb's bug; counted as wrong |

All four fixes are in to the main Orb repo (uncommitted there).

## Caveats

- 40 of LongMemEval's 500 questions, 4 of its 6 types; full context run on 20 of them. LongMemEval M (histories too
  big for context, where memory should matter) not run.
- One judge model, no human check of the judge on these benchmarks.
- Orb answered in its normal answer mode; its answers are long, which the judges accept.
- Runs were interrupted twice by the subscription's 5-hour limit and once by a Modal time limit; every arm resumed
  from its last finished question, and every answer counted here is a complete run.

## Files

- Rows, verdicts: `Results/agentic-search/{locomo,longmemeval,longmemeval_b}/<arm>.jsonl` and `<arm>.judged.jsonl`.
- Code version shipped to Modal: `Results/agentic-search/memory-code/` (HEAD + working-tree diff).
- Harness: `backend/tests/benchmark/{memory_data,judge,modal_memory,agent_arms,experiment}.py`.
- Memories (snapshots) on the Modal volume `orb-bench`: `/mem/idx-locomo.tar`, `/mem/idx-longmemeval.tar`,
  `/mem/idx-longmemeval_b.tar`.
