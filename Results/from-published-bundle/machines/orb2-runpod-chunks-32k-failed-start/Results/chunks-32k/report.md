# Sweep chunks-32k

Dataset musique_long32k_q50, dev questions 0 to 50, evaluator full, metric answer_f1.
Baseline: `{"chat_model": "qwen35-9b-q4", "ingestion_model": "gemma4-12b-q4", "MAX_LOOP_ITERATIONS": 5, "LLAMA_N_CTX": 16384, "LLAMA_FLASH_ATTN": true, "EMBEDDING_SERVER": true, "EMBED_MODEL_ID": "embeddinggemma-2-q8", "RERANK_MODEL_ID": "qwen3-rerank-4b-q4", "VECTOR_PRE_RERANK_THRESHOLD": 0.69, "EXTRACTION_SLOTS": 6, "EXTRACTION_CHUNKS_ONLY": true, "EXTRACTION_CHUNK_TOKENS": 1500}`
Varied: `{}` (one-at-a-time)

## Rung: first 50 dev questions (3 variants)

| variant | answer_f1 | exact match | retrieval recall | gold in index | s / question | index build s (notes ingested) | unusable replies | vs base |
|---|---|---|---|---|---|---|---|---|
| base | not run | | | | | | | |
| EXTRACTION_CHUNK_TOKENS=800 | not run | | | | | | | |
| EXTRACTION_CHUNK_TOKENS=3000 | not run | | | | | | | |
