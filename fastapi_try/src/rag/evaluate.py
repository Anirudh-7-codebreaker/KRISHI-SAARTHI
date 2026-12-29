from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import time
from collections import defaultdict
from pathlib import Path
from typing import Iterable
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

from .sementic import (
    DEFAULT_COLLECTION,
    CrossEncoderReranker,
    SemanticSearch,
)


def _load_cases(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".jsonl":
        cases = [json.loads(line) for line in text.splitlines() if line.strip()]
    else:
        payload = json.loads(text)
        cases = payload if isinstance(payload, list) else payload.get("cases", [])
    if not cases:
        raise ValueError("The evaluation file must contain at least one query case")
    for number, case in enumerate(cases, start=1):
        if not isinstance(case, dict) or not isinstance(case.get("query"), str):
            raise ValueError(f"Evaluation case {number} must contain a string 'query'")
        if not case.get("expected_parent_ids") and not case.get("expected_schemes"):
            raise ValueError(
                f"Evaluation case {number} must contain expected_parent_ids or expected_schemes"
            )
    return cases


def _relevance(result: dict, case: dict) -> bool:
    parent_id = str(result.get("parent_id", ""))
    metadata = result.get("metadata", {})
    scheme_name = str(metadata.get("scheme_name", "")).casefold()
    expected_ids = {str(value) for value in case.get("expected_parent_ids", [])}
    expected_names = [str(value).casefold() for value in case.get("expected_schemes", [])]
    return parent_id in expected_ids or any(name in scheme_name for name in expected_names)


def _metrics(rows: list[dict]) -> dict[str, float]:
    total = max(len(rows), 1)
    metrics = {
        f"recall@{cutoff}": sum(
            sum(row["relevance"][:cutoff]) / max(row["expected_count"], 1)
            for row in rows
        ) / total
        for cutoff in (1, 5, 10)
    }
    reciprocal_ranks = []
    ndcg = []
    for row in rows:
        ranks = [
            rank for rank, relevant in enumerate(row["relevance"], start=1)
            if relevant
        ]
        reciprocal_ranks.append(1 / ranks[0] if ranks else 0.0)
        dcg = sum(
            1 / math.log2(rank + 1)
            for rank in ranks
            if rank <= 5
        )
        ideal_count = min(row["expected_count"], 5)
        idcg = sum(1 / math.log2(rank + 1) for rank in range(1, ideal_count + 1))
        ndcg.append(dcg / idcg if idcg else 0.0)
    metrics["mrr"] = sum(reciprocal_ranks) / total
    metrics["ndcg@5"] = sum(ndcg) / total
    return metrics


def evaluate(search: SemanticSearch, cases: Iterable[dict], modes: tuple[str, ...]) -> dict:
    grouped: dict[str, dict[str, list]] = defaultdict(lambda: defaultdict(list))
    all_cases = list(cases)
    for mode in modes:
        for case in all_cases:
            start = time.perf_counter()
            results = search.search(case["query"], limit=10, mode=mode)
            latency_ms = (time.perf_counter() - start) * 1000
            relevance = [_relevance(result, case) for result in results]
            language = str(case.get("language") or "unlabeled")
            expected_count = len(
                case.get("expected_parent_ids") or case.get("expected_schemes") or []
            )
            grouped[mode][language].append({
                "relevance": relevance,
                "expected_count": expected_count,
                "latency_ms": latency_ms,
            })

    report: dict = {"queries": len(all_cases), "modes": {}}
    for mode, language_groups in grouped.items():
        mode_report = {}
        flattened = [row for rows in language_groups.values() for row in rows]
        for language, rows in language_groups.items():
            mode_report[language] = {
                **_metrics(rows),
                "median_latency_ms": statistics.median(row["latency_ms"] for row in rows),
            }
        mode_report["overall"] = {
            **_metrics(flattened),
            "median_latency_ms": statistics.median(row["latency_ms"] for row in flattened),
        }
        report["modes"][mode] = mode_report
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate retrieval against an existing labeled query set.")
    parser.add_argument("dataset", type=Path, help="Existing JSON or JSONL evaluation dataset.")
    parser.add_argument("--collection", default=None, help=f"Collection (default: active, then {DEFAULT_COLLECTION}).")
    parser.add_argument("--output", type=Path, help="Optional path for the JSON metrics report.")
    parser.add_argument(
        "--reranker",
        action="store_true",
        help="Also benchmark the cached multilingual cross-encoder on top-20 hybrid candidates.",
    )
    args = parser.parse_args()
    if not args.dataset.is_file():
        parser.error(f"Evaluation dataset not found: {args.dataset}")

    cases = _load_cases(args.dataset)
    search = SemanticSearch(collection_name=args.collection)
    report = evaluate(search, cases, ("dense", "bm25", "hybrid"))
    if args.reranker:
        reranker = CrossEncoderReranker(
            os.getenv("RAG_RERANKER_MODEL", "BAAI/bge-reranker-v2-m3"),
            device=os.getenv("RAG_RERANKER_DEVICE", "cpu"),
        )
        search.reranker = reranker
        report["modes"]["hybrid_reranked"] = evaluate(
            search,
            cases,
            ("hybrid",),
        )["modes"]["hybrid"]
    encoded = json.dumps(report, ensure_ascii=True, indent=2)
    if args.output:
        args.output.write_text(encoded, encoding="utf-8")
    print(encoded)


if __name__ == "__main__":
    main()
