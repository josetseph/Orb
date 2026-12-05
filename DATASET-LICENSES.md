# Dataset licences

The code in this repository is under the MIT License (`LICENSE`). Files derived from public benchmark datasets are
not: they keep their dataset's licence, and are shared here for research reproducibility with attribution.

| Dataset | Licence | Where it appears in this branch | Source |
| --- | --- | --- | --- |
| LoCoMo (Maharana et al., ACL 2024) | CC BY-NC 4.0: non-commercial use only | `backend/tests/benchmark/locomo_notes/`, `locomo_manifest.json`; questions, answers and model outputs in `Results/agentic-search/locomo/` | https://github.com/snap-research/locomo |
| LongMemEval (Wu et al., ICLR 2025) | MIT | `longmemeval*_manifest.json`; rows in `Results/agentic-search/longmemeval*/` | https://github.com/xiaowu0162/LongMemEval |
| MuSiQue (Trivedi et al., TACL 2022) | CC BY 4.0 | `musique*` notes and manifests; rows and transcripts in `Results/` | https://github.com/StonyBrookNLP/musique |
| HotpotQA (Yang et al., EMNLP 2018) | CC BY-SA 4.0 | `hotpotqa*` notes and manifests; rows and transcripts in `Results/` | https://hotpotqa.github.io |

Files derived from LoCoMo may not be used commercially. Files derived from HotpotQA, if adapted and shared, must be
shared under CC BY-SA 4.0. The Orb memory snapshots built from LoCoMo and LongMemEval are published separately, under
CC BY-NC 4.0, at https://huggingface.co/datasets/josetseph/orb-agent-memory.
