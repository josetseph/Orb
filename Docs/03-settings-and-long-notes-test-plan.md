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

## Built (no GPU yet)

- Harness ported from `orb-testing` (`62f39df`): run.py, benchmark routes, sync chat, call cache, traces.
- Switches, all off by default (`config.py`): `EXTRACTION_WHOLE_DOCUMENT`, `EXTRACTION_CHUNKS_ONLY`,
  `EXTRACTION_SUMMARY_OVER` (a long note takes the attachment route: summary graphed, full text searchable),
  `EXTRACTION_CTX` / `EXTRACTION_SLOTS` / `EXTRACTION_SWA_FULL` (extraction server).
- `pack_long_notes.py`: `musique_long16k` (32 documents), `musique_long32k` (15), `musique_long64k` (7), 25 questions,
  gold positions recorded. `by_position.py` scores F1 by gold position.
- Specs in `backend/sweeps/`: `settings-repeat-penalty`, `long-16k`, `long-32k`, `long-64k` (11 index builds).
- `mac_probe.py`: memory and minutes per document for each configuration on the Mac; `--own` adds the owner's files.

## How to run

Cloud (Modal): from `backend/`, `modal deploy tests/benchmark/modal_bench.py`, then
`python tests/benchmark/modal_bench.py sweeps/settings-repeat-penalty.json sweeps/long-32k.json sweeps/long-16k.json sweeps/long-64k.json`.
Mac: from `backend/`, `.venv/bin/python tests/benchmark/mac_probe.py --own <2-3 of your long notes>`.

## Where each part runs

| Part | Where | Size |
| --- | --- | --- |
| Repeat penalty 1.12 against 1.0 (HotpotQA) | cloud | 2 index builds |
| Main today (32k) and whole document, at 16k, 32k and 64k documents | cloud | 6 builds |
| Main at 16k context, chunks pinned at 8k, summary route, at 32k documents | cloud | 3 builds |
| Memory and speed: context 16k/32k/64k, sliding-window cache, flash attention, CPU threads, whole document against today | Mac | about 5 long test documents plus 2-3 of the owner's own, one night |

Cloud estimate: about 11 builds plus answering, roughly $70-85 on Modal. A speed setting that changes replies on the Mac
gets a cloud quality run too.
