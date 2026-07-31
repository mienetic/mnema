# Benchmark: Mnema vs comparable memory tools

> **Community contribution** — not an official endorsement. Results reflect
> default configurations only, measured on the [Mnema eval dataset]
> (https://github.com/mienetic/mnema/tree/main/packages/mnema-python/src/mnema/eval_dataset.py).

## Results (2026-07-30)

| Tool | recall@5 | MRR | avg_score | time |
|------|----------|-----|-----------|------|
| **Mnema** | **100.0%** | **1.000** | **0.736** | 0.22s |
| Mem0 | 100.0% | 0.979 | 0.633 | 0.49s |
| LangMem | 100.0% | 0.979 | 0.620 | 0.19s |
| Zep | — | — | — | skipped¹ |

¹ Zep requires Docker or a Zep Cloud API key:
   `docker run -d -p 8080:8080 zep/zep:latest` + `ZEP_BASE_URL`, or `ZEP_API_KEY` for Cloud.

### Per-query breakdown: Mnema

All 24 queries answered at rank #1. Mnema's hybrid search (vector + tag +
decay) finds the correct memory on every query with its default
sentence-transformers embedding.

### Per-query breakdown: Mem0

23/24 answered at rank #1. Same query-9 weakness as LangMem ("How does
authentication work?" at rank #2). Mem0 uses a dummy `OPENAI_API_KEY`
(`infer=False`, LLM never called).

### Per-query breakdown: LangMem

23/24 answered at rank #1. Query 9 ("How does authentication work?") was
rank #2 — the top result was "Authentication will use OAuth 2.1 with PKCE,
not API keys." but it was ranked behind another security-related memory.

## Methodology

- **Dataset**: 30 seed memories, 24 natural-language queries targeting
  preferences, decisions, configs, people, project facts, and edge cases.
- **Metrics**: recall@k (k=5), Mean Reciprocal Rank, average hit score.
- **Run**: Each tool gets a fresh store seeded with the same 30 memories,
  then all 24 queries are executed. Only search time is measured; seeding
  time is excluded.
- **Fairness**: All tools use their **default configurations**. No tool was
  tuned. Embedding models differ by tool (see [benchmark/README.md]).
- **Hit detection**: Case-insensitive substring match of the expected answer
  in the top-k result text.

### Known differences

| | Mnema | Mem0 | LangMem |
|---|---|---|---|
| Tag boost | ✅ included in scoring | ❌ not supported | ❌ not supported |
| Decay | ✅ recency × frequency × importance | ❌ flat | ❌ flat |
| Embedding | all-MiniLM-L6-v2 | multi-qa-MiniLM-L6-cos-v1 | all-MiniLM-L6-v2 |

Mnema's higher scores (MRR 1.000, avg 0.736) over Mem0 (0.979, 0.633) and
LangMem (0.979, 0.620) are attributable to tag boosting and decay scoring
— features neither competitor implements.

## Reproducing

```bash
cd benchmark
pip install -r requirements.txt
python run_benchmark.py
```

See [benchmark/README.md](../benchmark/README.md) for full setup and
per-tool prerequisites.
