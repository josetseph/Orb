# Sweep opus-hotpotqa

Dataset hotpotqa, dev questions 20 to 70, evaluator full, metric answer_f1.
Baseline: `{"provider": "anthropic", "chat_model": "claude-opus-5-5", "ingestion_model": "claude-opus-5-5", "MAX_LOOP_ITERATIONS": 5, "EMBEDDING_SERVER": true, "EMBED_MODEL_ID": "qwen3-embed-4b-q4", "RERANK_MODEL_ID": "qwen3-rerank-4b-q4", "EXTRACTION_SLOTS": 8}`
Varied: `{}` (one-at-a-time)

## Rung: first 50 dev questions (1 variants)

| variant | answer_f1 | exact match | retrieval recall | gold in index | s / question | index build s (notes ingested) | unusable replies | vs base |
|---|---|---|---|---|---|---|---|---|
| base | 0.884 | 80% | 1.000 | 1.000 | 18 | 3687 (492/492 notes) | 0  |  |
