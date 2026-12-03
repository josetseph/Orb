# Sweep embedders-hotpotqa

Dataset hotpotqa, dev questions 20 to 70, evaluator full, metric answer_f1.
Baseline: `{"provider": "anthropic", "chat_model": "claude-haiku-5-5", "ingestion_model": "claude-haiku-5-5", "MAX_LOOP_ITERATIONS": 5, "EMBEDDING_SERVER": true, "EMBED_MODEL_ID": "qwen3-embed-4b-q4", "RERANK_MODEL_ID": "qwen3-rerank-4b-q4", "EXTRACTION_SLOTS": 8}`
Varied: `{"EMBED_MODEL_ID": ["qwen3-embed-0.6b-q8", "embeddinggemma-300m-q8"]}` (one-at-a-time)

## Rung: first 50 dev questions (6 variants)

| variant | answer_f1 | exact match | retrieval recall | gold in index | s / question | index build s (notes ingested) | unusable replies | vs base |
|---|---|---|---|---|---|---|---|---|
| base | 0.884 | 72% | 1.000 | 1.000 | 166 | 9756 (490/492 notes) | 0  |  |
| EMBED_MODEL_ID=qwen3-embed-0.6b-q8 | 0.839 | 68% | 0.990 | 1.000 | 134 | 2116 (492/492 notes) | 0  | +1/-3 EM, answer_f1 CI -0.103 to +0.002, within noise |
| EMBED_MODEL_ID=embeddinggemma-300m-q8 | 0.841 | 72% | 0.940 | 0.970 | 131 | 1439 (467/492 notes) | 0  | +3/-3 EM, answer_f1 CI -0.112 to +0.016, within noise |
| EMBED_MODEL_ID=embeddinggemma-300m-q8,VECTOR_PRE_RERANK_THRESHOLD=0.35 | 0.846 | 70% | 0.960 | 0.970 | 159 | 1439 (467/492 notes) | 0  | +3/-4 EM, answer_f1 CI -0.118 to +0.041, within noise |
| EMBED_MODEL_ID=embeddinggemma-2-q8,VECTOR_PRE_RERANK_THRESHOLD=0.69 | 0.882 | 74% | 1.000 | 1.000 | 113 | 2107 (492/492 notes) | 0  | +3/-2 EM, answer_f1 CI -0.060 to +0.059, within noise |
| EMBED_MODEL_ID=embeddinggemma-2-q8,EMBEDDING_TRUNCATE=256,VECTOR_PRE_RERANK_THRESHOLD=0.71 | 0.846 | 68% | 1.000 | 1.000 | 76 | 1463 (492/492 notes) | 0  | +2/-4 EM, answer_f1 CI -0.101 to +0.016, within noise |
