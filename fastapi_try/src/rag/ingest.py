from __future__ import annotations

import argparse
from pathlib import Path

from .sementic import (
    DEFAULT_COLLECTION,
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
        "--chunk-size",
        type=int,
        default=1000,
        help="Maximum approximate characters per text chunk (default: 1000).",
    )
    parser.add_argument(
        "--overlap",
        type=int,
        default=150,
        help="Approximate characters shared between chunks (default: 150).",
    )
    parser.add_argument(
        "--ocr-language",
        default="eng",
        help="Installed Tesseract languages, e.g. eng or eng+hin (default: eng).",
    )
    parser.add_argument(
        "--no-ocr",
        action="store_true",
        help="Do not OCR embedded PDF images; only index selectable PDF text.",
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
            path
            for path in args.path.rglob("*")
            if path.is_file() and path.suffix.lower() == ".pdf"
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
            chunk_size=args.chunk_size,
            overlap=args.overlap,
            ocr_images=not args.no_ocr,
            ocr_languages=args.ocr_language,
        )
        total_chunks += chunks
        print(f"Indexed {chunks} chunks: {pdf_path}")

    print(
        f"Done: indexed {total_chunks} chunks from {len(pdf_paths)} PDF(s) "
        f"into collection {args.collection!r}."
    )
    print(f"Database directory: {DEFAULT_PERSIST_DIRECTORY}")


if __name__ == "__main__":
    main()
