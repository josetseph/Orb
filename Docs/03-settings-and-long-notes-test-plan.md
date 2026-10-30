# Test plan: runtime settings and long documents (October 2026)

Branch `orb-testing-2`, cut from main `fc9bc31`, Gemma 4 12B extracting. Quality (answers, extraction) runs on cloud
GPUs (Modal L40S): it depends on the model and its settings, not the hardware. Memory and speed run on the owner's
24 GB Mac, as do the owner's own documents (private).
Goal: give every Local Runtime setting a measured default, then remove the setting from the app; and decide whether
chunking and the summary route for long documents can go, so lectures, PDFs and transcripts are extracted whole.

## Settings

| Setting | Read by | Plan |
| --- | --- | --- |
| Context size (`LLAMA_N_CTX`) | in-process runtime, extraction server | Phase B |
| Full sliding-window cache (`LLAMA_SWA_FULL`) | in-process runtime only; the extraction server never passes `--swa-full` | Phase A and B |
| Flash attention (`LLAMA_FLASH_ATTN`) | both | Phase A |
| Repeat penalty (`LLAMA_REPEAT_PENALTY`) | both | Phase A |
| CPU threads (`LLAMA_N_THREADS`) | in-process | Phase A |
| Extraction chunk (`EXTRACTION_CHUNK_TOKENS`) | extraction budget | Phase B |
| Summarize documents over (`LARGE_ATTACHMENT_TOKENS`) | attachment route | Phase B |
| Embedding context (`EMBED_N_CTX`), reranker context (`RERANK_N_CTX`) | in-process | Measure the longest embedded text and query-passage pair; set from that |
| Unload after idle (`MODEL_IDLE_SECONDS`) | in-process | Default 300 |
| Acceleration | nothing reads `LLAMA_ACCELERATION` | Remove |
| GPU layers (`LLAMA_N_GPU_LAYERS`) | in-process, catalogue | Default auto |
| Output cap (`LLAMA_MAX_TOKENS`) | in-process | Default auto (a fixed cap truncates extractions) |
| Prompt reserve (`LLAMA_PROMPT_RESERVE`) | in-process, only with an output cap | Remove |

## Phase A: runtime settings on ordinary notes (cloud: repeat penalty; Mac: speed and memory)

- Repeat penalty 1.12 against 1.0: 10-20 HotpotQA questions, extraction acceptance, F1, entities per note.
- Flash attention, sliding-window cache, CPU threads: a fixed 10-note sample; minutes per note, peak memory, and
  whether replies change. A full answering run only if they do.

## Phase B: long documents (cloud)

Data: MuSiQue passages packed into documents of about 16k, 32k and 64k tokens, about 25 questions; each document mixes
several questions' passages, with gold passages placed at the start, middle and end. Gold answers still apply.

| Variant | What it exercises |
| --- | --- |
| Main today at 32k | the owner's current settings: learned chunk budget, task split where the document fits, chunks otherwise |
| Main today at 16k | the default context |
| Chunks pinned at 8k | plain chunk-and-merge |
| Summary route | what recordings and documents over 20k tokens get today |
| Whole document | no chunking: every pass reads the whole document, outputs batched by entity, document-first prompts so llama-server reuses the cached document, `--swa-full` on |

Measures: answer F1 and EM by document length and by gold position; entities and relationships per 1,000 tokens;
truncations and fallbacks; minutes per document; peak memory (does 64k fit on 24 GB).
Plus 2-3 of the owner's real transcripts and lectures: counts, time and memory only (no gold answers).

## Phase C: embedders, and Claude Opus 5.5 end to end (Mac, no rented GPU)

Model-agnostic, so it runs on the Mac with Claude Opus 5.5 extracting and answering (`provider: anthropic`; effort is
the model's default, medium). Only the embedder varies; the base variant doubles as the frontier-model run, to set
beside Orb's local pipeline. Claude knows Wikipedia, so embedders are judged on the retrieval measures first.
Qwen3-Embedding 4B (a 24 GB Mac's default today) against Qwen3-Embedding 0.6B, EmbeddingGemma 1 (300M) and
EmbeddingGemma 2 (270M text), plus EmbeddingGemma 2 cut to 256 dimensions. 50 HotpotQA and 50 MuSiQue questions.
The reranker stays Qwen3-Reranker 4B for all: it scores query and passage text, so it is not tied to the embedder.
All five embed through llama-server (`EMBEDDING_SERVER`): llama-cpp-python does not know EmbeddingGemma 2's
architecture (`gemma-embedding2`); the pinned llama-server build b11617 does (checked on the Mac: 768 dims, relevant
passage first for both Gemma versions). EmbeddingGemma gets its task prompts (`task: search result | query:` and
`title: none | text:`). Measures: F1/EM, gold-in-candidates, embed time per note; memory on the Mac.

## Built (no GPU yet)

- Harness ported from `orb-testing` (`62f39df`): run.py, benchmark routes, sync chat, call cache, traces.
- Switches, all off by default (`config.py`): `EXTRACTION_WHOLE_DOCUMENT`, `EXTRACTION_CHUNKS_ONLY`,
  `EXTRACTION_SUMMARY_OVER` (a long note takes the attachment route: summary graphed, full text searchable),
  `EXTRACTION_CTX` / `EXTRACTION_SLOTS` / `EXTRACTION_SWA_FULL` (extraction server).
- `pack_long_notes.py`: `musique_long16k` (32 documents), `musique_long32k` (15), `musique_long64k` (7), 25 questions,
  gold positions recorded. `by_position.py` scores F1 by gold position.
- Specs in `backend/sweeps/`: `settings-repeat-penalty`, `long-16k`, `long-32k`, `long-64k` (11 index builds).
- Embedders: `EMBED_MODEL_ID` / `RERANK_MODEL_ID` pins, `EMBEDDING_SERVER` (a second llama-server, one slot,
  `--embedding`), `EMBEDDING_TRUNCATE`; both EmbeddingGemma versions in the catalogue; specs `embedders-hotpotqa`,
  `embedders-musique` (10 index builds; extraction replays from the call cache after the first).
- `mac_probe.py`: memory and minutes per document for each configuration on the Mac; `--own` adds the owner's files.

## How to run

Cloud (Modal): from `backend/`, `modal deploy tests/benchmark/modal_bench.py`, then
`python tests/benchmark/modal_bench.py sweeps/settings-repeat-penalty.json sweeps/long-32k.json sweeps/long-16k.json sweeps/long-64k.json sweeps/embedders-hotpotqa.json sweeps/embedders-musique.json`.
Mac: from `backend/`, `.venv/bin/python tests/benchmark/mac_probe.py --own <2-3 of your long notes>`.

## Where each part runs

| Part | Where | Size |
| --- | --- | --- |
| Repeat penalty 1.12 against 1.0 (HotpotQA) | cloud | 2 index builds |
| Main today (32k) and whole document, at 16k, 32k and 64k documents | cloud | 6 builds |
| Main at 16k context, chunks pinned at 8k, summary route, at 32k documents | cloud | 3 builds |
| Embedders, with Claude Opus 5.5 extracting and answering (base = the frontier run) | Mac + Claude API | 10 builds, one extraction per dataset |
| Memory and speed: context 16k/32k/64k, sliding-window cache, flash attention, CPU threads, whole document against today | Mac | about 5 long test documents plus 2-3 of the owner's own, one night |

Cloud estimate: about 11 builds plus answering, roughly $70-85 on Modal. Claude API: measured by a 5-question pilot first. A speed setting that changes replies on the Mac
gets a cloud quality run too.
