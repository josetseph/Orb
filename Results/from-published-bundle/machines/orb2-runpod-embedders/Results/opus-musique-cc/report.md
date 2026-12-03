# Sweep opus-musique-cc

Dataset musique, dev questions 0 to 50, evaluator full, metric answer_f1.
Baseline: `{"provider": "anthropic", "chat_model": "claude-opus-5-5", "ingestion_model": "claude-opus-5-5", "MAX_LOOP_ITERATIONS": 5, "EMBEDDING_SERVER": true, "EMBED_MODEL_ID": "embeddinggemma-2-q8", "RERANK_MODEL_ID": "qwen3-rerank-4b-q4", "EXTRACTION_SLOTS": 8, "VECTOR_PRE_RERANK_THRESHOLD": 0.69, "ANTHROPIC_VIA_CLAUDE_CODE": true, "EMBED_N_CTX": 65536}`
Varied: `{}` (one-at-a-time)

## Rung: first 50 dev questions (1 variants)

| variant | answer_f1 | exact match | retrieval recall | gold in index | s / question | index build s (notes ingested) | unusable replies | vs base |
|---|---|---|---|---|---|---|---|---|
| base | 0.642 | 54% | 0.870 | 0.980 | 326 | 3941 (526/526 notes) | 0  |  |
