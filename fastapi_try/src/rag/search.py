from __future__ import annotations

import argparse

from .sementic import DEFAULT_COLLECTION, SemanticSearch


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Search indexed Krishi PDF documents by meaning."
    )
    parser.add_argument("query", help="Question or search phrase.")
    parser.add_argument(
        "--top-k",
        type=int,
        default=5,
        help="Maximum matching chunks to print (default: 5).",
    )
    parser.add_argument(
        "--collection",
        default=DEFAULT_COLLECTION,
        help=f"Chroma collection to search (default: {DEFAULT_COLLECTION}).",
    )
    args = parser.parse_args()
    if args.top_k <= 0:
        parser.error("--top-k must be greater than zero")

    search = SemanticSearch(collection_name=args.collection)
    results = search.search(args.query, limit=args.top_k)
    if not results:
        print("No matching documents found. Ingest PDFs into this collection first.")
        return

    for rank, result in enumerate(results, start=1):
        source = result["metadata"].get("source", "unknown source")
        page = result["metadata"].get("page")
        page_label = f", page {page}" if page is not None else ""
        print(f"[{rank}] similarity {result['score']:.3f} | {source}{page_label}")
        print(result["text"])
        print()


if __name__ == "__main__":
    main()
