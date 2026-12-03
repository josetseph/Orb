# Sweep retrieval-ab-20

Dataset musique, dev questions 0 to 20, evaluator retrieval, metric context_recall.
Baseline: `{"provider": "anthropic", "chat_model": "claude-opus-5-5", "ingestion_model": "claude-opus-5-5", "MAX_LOOP_ITERATIONS": 5, "EMBEDDING_SERVER": true, "EMBED_MODEL_ID": "embeddinggemma-2-q8", "RERANK_MODEL_ID": "qwen3-rerank-4b-q4", "EXTRACTION_SLOTS": 8, "VECTOR_PRE_RERANK_THRESHOLD": 0.69, "EMBED_N_CTX": 8192, "ANTHROPIC_VIA_CLAUDE_CODE": true}`
Varied: `{}` (one-at-a-time)

## Rung: first 20 dev questions (1 variants)

| variant | context_recall | exact match | retrieval recall | gold in index | s / question | index build s (notes ingested) | unusable replies | vs base |
|---|---|---|---|---|---|---|---|---|
| base | 0.917 | n/a | 0.917 | 1.000 | 186 |  | 0  |  |
