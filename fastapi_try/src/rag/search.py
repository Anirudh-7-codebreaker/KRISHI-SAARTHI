from __future__ import annotations

import argparse
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from src.rag.sementic import DEFAULT_COLLECTION, SemanticSearch
else:
    from .sementic import DEFAULT_COLLECTION, SemanticSearch

# Edit this query directly and run the file to test semantic search.
QUERY = "किसान पेंशन योजना के लिए पात्रता और राशि"
TOP_K = 5


def print_results(results: list[dict], *, child_only: bool = False) -> None:
    if not results:
        print("No matching documents found. Ingest PDFs into this collection first.")
        return

    for rank, result in enumerate(results, start=1):
        meta = result["metadata"]
        fname = meta.get("file", meta.get("source", "unknown"))
        printed_p = meta.get("printed_pages", meta.get("printed_page", "?"))
        pdf_p = meta.get("pdf_pages", meta.get("pdf_page", "?"))
        dept = meta.get("department", "")
        scheme = meta.get("scheme_name", "")
        ctype = meta.get("chunk_type", "")
        field = meta.get("field", "")
        print(
            f"[{rank}] score={result['score']:.4f} | {fname} | printed p.{printed_p} (pdf p.{pdf_p}) "
            f"| {ctype}/{field}"
        )
        if dept or scheme:
            print(f"    {dept} — {scheme}")
        body = result["text"] if child_only else result.get("parent_text", result["text"])
        print(body)
        xrefs = result.get("cross_refs") or []
        if xrefs:
            refs_str = "; ".join(f"{r['scheme_name']} (p.{r['printed_pages']})" for r in xrefs)
            print(f"    [See also / cross-ref]: {refs_str}")
        print()


def run_query(
    query: str = QUERY,
    *,
    top_k: int = TOP_K,
    collection: str = DEFAULT_COLLECTION,
    hybrid: bool = True,
    bm25_weight: float = 0.35,
    transliterate_hinglish: bool = True,
    child_only: bool = False,
) -> list[dict]:
    """Embed `query` and search the ChromaDB vector store, returning and printing matches."""
    if not query.strip():
        raise ValueError("query must not be empty")
    if top_k <= 0:
        raise ValueError("top_k must be greater than zero")

    search = SemanticSearch(collection_name=collection)
    results = search.search(
        query,
        limit=top_k,
        hybrid=hybrid,
        bm25_weight=bm25_weight,
        transliterate_hinglish=transliterate_hinglish,
        dedupe_parents=not child_only,
    )
    print(f"Query: {query}\n")
    print_results(results, child_only=child_only)
    return results


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Search indexed Krishi/Uttarakhand scheme PDFs (parent-child + weighted hybrid RRF)."
    )
    parser.add_argument(
        "query",
        nargs="?",
        default=QUERY,
        help="Question in Hindi, English, or Hinglish (defaults to QUERY in this file).",
    )
    parser.add_argument(
        "--top-k",
        type=int,
        default=TOP_K,
        help=f"Maximum matching schemes/chunks to print (default: {TOP_K}).",
    )
    parser.add_argument(
        "--collection",
        default=DEFAULT_COLLECTION,
        help=f"Chroma collection to search (default: {DEFAULT_COLLECTION}).",
    )
    parser.add_argument(
        "--dense-only",
        action="store_true",
        help="Disable BM25 hybrid fusion (use dense vector similarity only).",
    )
    parser.add_argument(
        "--bm25-weight",
        type=float,
        default=0.35,
        help="Weight for BM25 rank inside weighted RRF (default: 0.35).",
    )
    parser.add_argument(
        "--no-translit",
        action="store_true",
        help="Disable offline Hinglish -> Devanagari query expansion.",
    )
    parser.add_argument(
        "--child-only",
        action="store_true",
        help="Print only the matched child chunk instead of the full parent scheme.",
    )
    args = parser.parse_args()
    if args.top_k <= 0:
        parser.error("--top-k must be greater than zero")

    run_query(
        args.query,
        top_k=args.top_k,
        collection=args.collection,
        hybrid=not args.dense_only,
        bm25_weight=args.bm25_weight,
        transliterate_hinglish=not args.no_translit,
        child_only=args.child_only,
    )


if __name__ == "__main__":
    main()
