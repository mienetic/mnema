# Benchmark — Mnema vs comparable memory tools

This directory contains a reproducible evaluation harness that compares
**Mnema** against other open-source memory tools on the same dataset and
metrics.

## Tools compared

| Tool | Version | Default embedding | Notes |
|------|---------|-------------------|-------|
| **Mnema** | 0.4.0 | `all-MiniLM-L6-v2` (sentence-transformers) | ChromaDB backend, hybrid search (vector + tag + decay) |
| **Mem0** | 2.0.14 | `multi-qa-MiniLM-L6-cos-v1` (huggingface) | Requires `OPENAI_API_KEY` for LLM (`infer=False` used for raw storage) |
| **Zep** | 2.0.2 Cloud SDK | configurable (jina default) | Requires `ZEP_API_KEY` (Cloud) or Docker (CE) |
| **LangMem** | 0.0.30 | `all-MiniLM-L6-v2` (sentence-transformers) | Uses LangGraph `InMemoryStore` with embedding index |

> **Note:** This is a community-contributed benchmark, not an official
> endorsement of any tool. Results reflect default configurations only.

## Dataset

The benchmark reuses the curated eval dataset from `mnema.eval_dataset`:

- **30 seed memories** across categories: preferences, decisions, configs,
  people, project facts, misc/edge cases.
- **24 queries** that test semantic retrieval (not keyword matching).

## Metrics

- **recall@k** — fraction of queries where the expected answer appears in the
  top-k results.
- **MRR** (Mean Reciprocal Rank) — average of `1/rank` over all queries.
- **avg_score** — average similarity score of the first hit across found queries.
- **elapsed** — wall-clock time to run all 24 queries (seed time excluded).

## How to run

```bash
# From the repo root
cd benchmark

# Install dependencies
pip install -r requirements.txt

# Run all tools
python run_benchmark.py

# Run with custom k (default 5)
BENCHMARK_K=3 python run_benchmark.py
```

### Prerequisites by tool

| Tool | Required |
|------|----------|
| Mnema | `chroma` + `local` extras (installed by default) |
| Mem0 | `OPENAI_API_KEY` environment variable |
| Zep (Cloud) | `ZEP_API_KEY` environment variable |
| Zep (CE) | Docker + `ZEP_BASE_URL` (default `http://localhost:8080`):
  `docker run -d -p 8080:8080 zep/zep:latest` |
| LangMem | None (runs entirely in-process) |

## Configuration document

Each adapter uses the tool's **default configuration**:

- **Mnema**: `backend=chroma`, `embedding_provider=local` (all-MiniLM-L6-v2).
  Uses `service.search()` which applies hybrid scoring:
  `0.7 × vector + 0.2 × tag_overlap + 0.1 × decay`.
- **Mem0**: `llm=openai(gpt-4o-mini)`, `embedder=huggingface`,
  `vector_store=qdrant`. Stored with `infer=False` to bypass LLM extraction.
- **Zep**: Connects via v2 Cloud SDK. Uses `MemoryClient.add()` /
  `search_sessions()` with a single session.
- **LangMem**: `InMemoryStore` with `all-MiniLM-L6-v2` embedding index.
  Stores text in `{"text": ...}` values. No decay or tag boost.

### Feature comparison

| Feature | Mnema | Mem0 | Zep | LangMem |
|---------|-------|------|-----|---------|
| Tag-filtered search | ✅ (native) | ❌ | ❌ | ❌ |
| Decay scoring | ✅ (recency × frequency × importance) | ❌ | ✅ (own) | ❌ |
| Local-only (no API keys, no server) | ✅ | ❌ (needs $OPENAI_API_KEY) | ❌ (needs Docker or Cloud) | ✅ |
| In-process | ✅ | ✅ | ❌ (client-server) | ✅ |
| Async API | ✅ | sync | sync | both |
| Type | SDK + MCP server | SDK | Cloud / Self-hosted | LangGraph store |

## Output

Results are written to `results.json` with per-query hit data plus aggregate
metrics. The console also prints a human-readable summary table.

## Previous results

See [docs/benchmark.md](../docs/benchmark.md) for the latest published results.

## License

The benchmark code in this directory is MIT (same as the Mnema project).
Each competitor tool is governed by its own license.
