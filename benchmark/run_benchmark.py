from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from dataclasses import dataclass, field

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "packages", "mnema-python", "src"))

from mnema.eval_dataset import EVAL_QUESTIONS, SEED_MEMORIES

from adapters.mnema_adapter import MnemaAdapter
from adapters.mem0_adapter import Mem0Adapter
from adapters.zep_adapter import ZepAdapter
from adapters.langmem_adapter import LangMemAdapter


TOOLS = [MnemaAdapter, Mem0Adapter, ZepAdapter, LangMemAdapter]


@dataclass
class PerQuery:
    query: str
    expected: str
    found: bool
    rank: int | None
    score: float
    top_text: str


@dataclass
class ToolResult:
    name: str
    ok: bool
    skipped_reason: str | None
    recall_at_k: float
    mrr: float
    avg_score: float
    elapsed: float
    per_query: list[PerQuery] = field(default_factory=list)


def evaluate_tool(tool, k: int) -> ToolResult:
    report = ToolResult(name=tool.name, ok=True, skipped_reason=None,
                        recall_at_k=0.0, mrr=0.0, avg_score=0.0, elapsed=0.0)

    if hasattr(tool, "_reason") and tool._reason:
        report.ok = False
        report.skipped_reason = tool._reason
        return report

    start = time.perf_counter()
    total = len(EVAL_QUESTIONS)
    found_count = 0
    reciprocal_sum = 0.0
    score_sum = 0.0
    scored_count = 0

    for query, expected, tags in EVAL_QUESTIONS:
        results = asyncio.run(tool.search(query, tags or None, k))
        found = False
        rank = None
        score = 0.0
        top_text = ""
        for i, (text, s) in enumerate(results, 1):
            if expected.lower() in text.lower():
                found = True
                rank = i
                score = s
                top_text = text
                break
        if not found and results:
            score = results[0][1]
            top_text = results[0][0]
        report.per_query.append(PerQuery(
            query=query, expected=expected,
            found=found, rank=rank, score=score, top_text=top_text,
        ))
        if found:
            found_count += 1
            reciprocal_sum += 1.0 / rank
            score_sum += score
            scored_count += 1

    report.elapsed = time.perf_counter() - start
    report.recall_at_k = found_count / total if total else 0.0
    report.mrr = reciprocal_sum / total if total else 0.0
    report.avg_score = score_sum / scored_count if scored_count else 0.0
    return report


def fmt_pct(v: float) -> str:
    return f"{v:.1%}"


def main():
    k = int(os.environ.get("BENCHMARK_K", "5"))
    results: list[ToolResult] = []

    for tool_cls in TOOLS:
        tool = tool_cls()
        print(f"\n=== {tool.name} ===")
        try:
            asyncio.run(tool.setup())
        except Exception as exc:
            print(f"  SETUP FAILED: {exc}")
            results.append(ToolResult(
                name=tool.name, ok=False, skipped_reason=str(exc),
                recall_at_k=0.0, mrr=0.0, avg_score=0.0, elapsed=0.0,
            ))
            continue

        if hasattr(tool, "_reason") and tool._reason:
            print(f"  {tool._reason}")
            results.append(ToolResult(
                name=tool.name, ok=False, skipped_reason=tool._reason,
                recall_at_k=0.0, mrr=0.0, avg_score=0.0, elapsed=0.0,
            ))
            continue

        try:
            asyncio.run(tool.seed_many(SEED_MEMORIES))
        except Exception as exc:
            print(f"  SEED FAILED: {exc}")
            results.append(ToolResult(
                name=tool.name, ok=False, skipped_reason=f"seed failed: {exc}",
                recall_at_k=0.0, mrr=0.0, avg_score=0.0, elapsed=0.0,
            ))
            continue

        report = evaluate_tool(tool, k)

        print(f"  recall@{k}: {fmt_pct(report.recall_at_k)} ({sum(1 for q in report.per_query if q.found)}/{len(report.per_query)})")
        print(f"  MRR:        {report.mrr:.3f}")
        print(f"  avg_score:  {report.avg_score:.3f}")
        print(f"  elapsed:    {report.elapsed:.2f}s")

        for i, q in enumerate(report.per_query, 1):
            mark = "+" if q.found else " "
            rank = f"#{q.rank}" if q.rank else " -"
            print(f"    {i:2d}. [{mark}] rank={rank:>3} score={q.score:.3f}  q={q.query[:45]}")
            if q.found:
                print(f"         got: {q.top_text[:70]}")

        results.append(report)

        asyncio.run(tool.teardown())

    # --- summary table ---
    print("\n" + "=" * 60)
    print("SUMMARY")
    print("=" * 60)
    print(f"{'Tool':<12} {'Status':<12} {'recall@' + str(k):<12} {'MRR':<8} {'avg_score':<10} {'time':<8}")
    print("-" * 60)
    for r in results:
        status = r.skipped_reason or ("ok" if r.ok else "FAILED")
        recall_s = fmt_pct(r.recall_at_k) if r.ok else "—"
        mrr_s = f"{r.mrr:.3f}" if r.ok else "—"
        sc_s = f"{r.avg_score:.3f}" if r.ok else "—"
        t_s = f"{r.elapsed:.2f}s" if r.ok else "—"
        print(f"{r.name:<12} {status:<12} {recall_s:<12} {mrr_s:<8} {sc_s:<10} {t_s:<8}")

    # --- write results.json ---
    out = {
        "k": k,
        "tools": [],
    }
    for r in results:
        out["tools"].append({
            "name": r.name,
            "ok": r.ok,
            "skipped_reason": r.skipped_reason,
            "recall_at_k": r.recall_at_k,
            "mrr": r.mrr,
            "avg_score": r.avg_score,
            "elapsed_seconds": r.elapsed,
            "per_query": [
                {"query": q.query, "expected": q.expected, "found": q.found,
                 "rank": q.rank, "score": q.score}
                for q in r.per_query
            ],
        })

    out_path = os.path.join(os.path.dirname(__file__), "results.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2, ensure_ascii=False)
    print(f"\nResults written to {out_path}")


if __name__ == "__main__":
    main()
