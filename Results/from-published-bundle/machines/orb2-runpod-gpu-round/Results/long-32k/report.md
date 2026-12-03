# Sweep long-32k

Dataset musique_long32k, dev questions 0 to 25, evaluator full, metric answer_f1.
Baseline: `{"chat_model": "qwen35-9b-q4", "ingestion_model": "gemma4-12b-q4", "MAX_LOOP_ITERATIONS": 5, "LLAMA_N_CTX": 32768, "EMBEDDING_SERVER": true, "EMBED_MODEL_ID": "embeddinggemma-2-q8", "RERANK_MODEL_ID": "qwen3-rerank-4b-q4", "VECTOR_PRE_RERANK_THRESHOLD": 0.69, "EXTRACTION_SLOTS": 6}`
Varied: `{}` (one-at-a-time)

## Rung: first 25 dev questions (5 variants)

| variant | answer_f1 | exact match | retrieval recall | gold in index | s / question | index build s (notes ingested) | unusable replies | vs base |
|---|---|---|---|---|---|---|---|---|
| base | 0.406 | 32% | 0.960 | 1.000 | 91 | 6872 (15/15 notes) | 2 {'research step': 2} |  |
| EXTRACTION_WHOLE_DOCUMENT=True,EXTRACTION_CTX=98304,EXTRACTION_SLOTS=6 | 0.470 | 40% | 0.537 | 0.550 | 90 | 15471 (7/15 notes) | 0  | +3/-1 EM, answer_f1 CI -0.076 to +0.219, within noise |
| LLAMA_N_CTX=16384 | 0.541 | 44% | 0.987 | 1.000 | 84 | 9215 (15/15 notes) | 0  | +4/-1 EM, answer_f1 CI -0.028 to +0.309, within noise |
| EXTRACTION_CHUNKS_ONLY=True,EXTRACTION_CHUNK_TOKENS=8000 | 0.537 | 36% | 0.927 | 0.960 | 164 | 6637 (15/15 notes) | 1 {'research step': 1} | +3/-2 EM, answer_f1 CI -0.035 to +0.310, within noise |
| EXTRACTION_SUMMARY_OVER=20000 | not run | | | | | | | |
