# Footprint measurement (paper Table 5), 2026-12-05

Measured on an Apple Silicon MacBook, Orb-testing-2 at the paper's commit.

**Memory.** `experiment.py ram-hotpot --dataset hotpotqa --offset 20 --questions 20 --restore idx-hotpotqa-f6803d70
--evaluator retrieval --provider anthropic --chat-model claude-opus-5-5` with the paper's retrieval settings
(EmbeddingGemma 2 Q8_0, Qwen3-Reranker-4B Q4_K_M, threshold 0.69, `ANTHROPIC_VIA_CLAUDE_CODE`). `memsample.py`
sampled the resident memory of the run's whole process tree once a second (`memory-timeline.csv`, MiB), leaving
out `claude` processes (the answering model's client, present in every arm). The run was stopped after 6 of the 20
questions (about 4.5 minutes each on the laptop): the reranker loads on the first question, so the plateau and peak
were reached. Orb in total: median 2,638 MiB (2.8 GB) after warm-up, peak 2,998 MiB (3.1 GB); the `run.py` column is
Orb's server (0.14-0.24 GB before the reranker loads at t = 53 s), `llama-server` the embedder.

**Grep.** `/usr/bin/time -l rg <pattern> <vault>` over the same 492 notes: peak 2.8-6.8 MiB (7 MB).

**Disk.** `du -sk` (allocated blocks) of `snapshots/idx-*` minus the `vaults/` folder (the notes), decimal units.
