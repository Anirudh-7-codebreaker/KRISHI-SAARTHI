from __future__ import annotations

import argparse
from pathlib import Path

from .sementic import (
    DEFAULT_COLLECTION,
    DEFAULT_MAX_TOKENS,
    DEFAULT_OCR_LANGUAGES,
    DEFAULT_OVERLAP_TOKENS,
    DEFAULT_PERSIST_DIRECTORY,
    SemanticSearch,
)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Ingest PDF documents into the persistent Krishi ChromaDB."
    )
    parser.add_argument(
        "path",
        type=Path,
        help="A PDF file or a directory of PDFs (searched recursively).",
    )
    parser.add_argument(
        "--collection",
        default=DEFAULT_COLLECTION,
        help=f"Chroma collection to add documents to (default: {DEFAULT_COLLECTION}).",
    )
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=DEFAULT_MAX_TOKENS,
        help=f"Maximum MiniLM tokens per child chunk incl. header (default: {DEFAULT_MAX_TOKENS}).",
    )
    parser.add_argument(
        "--overlap-tokens",
        type=int,
        default=DEFAULT_OVERLAP_TOKENS,
        help=f"Sentence-aligned overlap in tokens (default: {DEFAULT_OVERLAP_TOKENS}).",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=64,
        help="Embedding/upsert batch size (default: 64).",
    )
    parser.add_argument(
        "--ocr-language",
        default=DEFAULT_OCR_LANGUAGES,
        help=f"Installed Tesseract languages (default: {DEFAULT_OCR_LANGUAGES}).",
    )
    parser.add_argument(
        "--no-ocr",
        action="store_true",
        help="Do not OCR scanned/corrupted-Unicode pages.",
    )
    args = parser.parse_args()

    if not args.path.exists():
        parser.error(f"Path does not exist: {args.path}")
    if args.path.is_file():
        if args.path.suffix.lower() != ".pdf":
            parser.error(f"Expected a PDF file: {args.path}")
        pdf_paths = [args.path]
    elif args.path.is_dir():
        pdf_paths = sorted(
            p for p in args.path.rglob("*") if p.is_file() and p.suffix.lower() == ".pdf"
        )
    else:
        parser.error(f"Path is not a file or directory: {args.path}")

    if not pdf_paths:
        parser.error(f"No PDF files found at: {args.path}")

    search = SemanticSearch(collection_name=args.collection)
    total_chunks = 0
    for pdf_path in pdf_paths:
        chunks = search.add_pdf(
            pdf_path,
            max_tokens=args.max_tokens,
            overlap_tokens=args.overlap_tokens,
            ocr_images=not args.no_ocr,
            ocr_languages=args.ocr_language,
            batch_size=args.batch_size,
        )
        total_chunks += chunks
        print(f"Indexed {chunks} chunks: {pdf_path}")

    print(
        f"Done: indexed {total_chunks} chunks from {len(pdf_paths)} PDF(s) "
        f"into collection {args.collection!r} (total in collection: {search.count()})."
    )
    print(f"Database directory: {DEFAULT_PERSIST_DIRECTORY}")


if __name__ == "__main__":
    main()
