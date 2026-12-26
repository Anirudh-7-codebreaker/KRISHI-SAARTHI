from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import uuid
from collections import defaultdict
from pathlib import Path
from typing import Mapping, Sequence, TypedDict

import chromadb
import numpy as np
import pdfplumber
import pypdfium2 as pdfium
import pytesseract
from krutidev_unicode import kruti_to_unicode
from rank_bm25 import BM25Okapi
from sentence_transformers import SentenceTransformer

try:
    from indic_transliteration import sanscript
    from indic_transliteration.sanscript import transliterate
except Exception:
    sanscript = None
    transliterate = None

DEFAULT_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
DEFAULT_COLLECTION = "krishi_knowledge_v2"
DEFAULT_PERSIST_DIRECTORY = Path(__file__).resolve().parent / "chroma_db"
DEFAULT_TESSDATA_DIRECTORY = Path(__file__).resolve().parent / "tessdata"
DEFAULT_OCR_LANGUAGES = "eng+hin"
DEFAULT_MAX_TOKENS = 110
DEFAULT_OVERLAP_TOKENS = 12
HARD_MAX_TOKENS = 126  # safety ceiling below MiniLM's 128-token limit

MetadataValue = str | int | float | bool

_XREF_RE = re.compile(r"(के समान|क्रमांक[\s\-–]?(\d+)\s*(?:में|की)\s*(?:उल्लिखित|प्रक्रिया))")
_LEADING_MATRA_RE = re.compile(r"^[\u0900-\u0903\u093A-\u094F\u0951-\u0957\s]+")
_CORRUPT_UNICODE_MARKERS = ("जिथौरा", "जवकास", "चंिावत", "िौडी", "जिहरी", "सम्पूणण")
_BM25_TOKEN_RE = re.compile(r"[\w\u0900-\u097F]+")


class SearchResult(TypedDict, total=False):
    id: str
    parent_id: str
    text: str
    parent_text: str
    metadata: dict[str, MetadataValue]
    score: float
    cross_refs: list[dict[str, str]]


def is_any_kruti_font(fontname: str | None) -> bool:
    """Match any legacy Kruti Dev font variant (010, 013, 016, etc.)."""
    fl = (fontname or "").lower()
    return "kruti" in fl or "krdev" in fl


def convert_kruti_chars_native(chars: Sequence[dict]) -> str:
    """Convert only Kruti Dev runs in native PDF character order (fixes 016 '$' -> '+')."""
    if not chars:
        return ""
    out: list[str] = []
    buf: list[str] = []
    buf_k: bool | None = None
    prev_y: float | None = None

    def flush() -> None:
        if not buf:
            return
        raw = "".join(buf)
        if buf_k:
            out.append(kruti_to_unicode(raw).replace("\uE000", "+"))
        else:
            out.append(raw)
        buf.clear()

    for c in chars:
        t = c.get("text", "")
        if not t:
            continue
        fn = c.get("fontname", "")
        k = is_any_kruti_font(fn)
        if k and t == "$" and "016" in fn:
            t = "\uE000"
        y = round(float(c.get("top", 0.0)), 1)
        if prev_y is not None and abs(y - prev_y) > 4.0:
            flush()
            out.append("\n")
            buf_k = k
        elif buf_k is not None and k != buf_k:
            flush()
            buf_k = k
        elif buf_k is None:
            buf_k = k
        buf.append(t)
        prev_y = y
    flush()
    text = "".join(out)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{2,}", "\n", text)
    return _LEADING_MATRA_RE.sub("", text).strip()


def looks_like_serial(s: str) -> bool:
    """Recognize serial numbers including Kruti Dev period ('1ण्' -> '1.')."""
    cleaned = re.sub(r"\s+", "", s)
    return bool(re.match(r"^\(?(\d{1,2})(?:[\.\)\-।]|ण्)?$", cleaned))


def normalize_serial(s: str) -> str:
    m = re.match(r"^\(?(\d{1,2})", re.sub(r"\s+", "", s))
    return m.group(1) if m else s.strip()


def is_table_header_row(cells: Sequence[str]) -> bool:
    """Only treat short, non-numbered rows as repeated column headers."""
    if not cells or looks_like_serial(cells[0]):
        return False
    joined = " ".join(cells)
    return len(joined) < 150 and (
        ("योजना" in joined and ("लाभ" in joined or "पात्रता" in joined))
        or ("आवेदन प्रक्रिया" in joined and "चयन प्रक्रिया" in joined)
    )


def _cluster_vals(vals: Sequence[float], tol: float = 8.0) -> list[float]:
    out: list[float] = []
    for v in sorted(vals):
        if not out or v - out[-1] > tol:
            out.append(v)
    return out


def detect_rect_grid(page: pdfplumber.page.Page) -> tuple[list[float], list[float]]:
    """Detect outer table column/row borders from thin filled PDF rects."""
    v_spans: dict[float, float] = defaultdict(float)
    h_spans: dict[float, float] = defaultdict(float)
    for r in page.rects:
        w = r["x1"] - r["x0"]
        h = r["bottom"] - r["top"]
        if w < 3.0 and h > 15.0:
            v_spans[round(r["x0"] / 3.0) * 3.0] += h
        elif h < 3.0 and w > 15.0:
            h_spans[round(r["top"] / 3.0) * 3.0] += w
    v_lines = _cluster_vals([x for x, s in v_spans.items() if s > 150.0], tol=10.0)
    h_lines = _cluster_vals([y for y, s in h_spans.items() if s > 250.0], tol=8.0)
    return v_lines, h_lines


def _configure_tesseract(tessdata_directory: Path | None) -> None:
    executable = shutil.which(pytesseract.pytesseract.tesseract_cmd)
    if not executable:
        for candidate in (
            Path("C:/Program Files/Tesseract-OCR/tesseract.exe"),
            Path("C:/Program Files (x86)/Tesseract-OCR/tesseract.exe"),
        ):
            if candidate.is_file():
                executable = str(candidate)
                break
    if not executable:
        raise FileNotFoundError(
            "Tesseract OCR was not found on PATH or standard Windows install paths."
        )
    pytesseract.pytesseract.tesseract_cmd = executable
    if tessdata_directory is not None and tessdata_directory.is_dir():
        os.environ["TESSDATA_PREFIX"] = str(tessdata_directory.resolve())


def _is_corrupted_unicode(text: str) -> bool:
    return any(marker in text for marker in _CORRUPT_UNICODE_MARKERS)


def _printed_page_offset(filename: str) -> int:
    """myoj_2.pdf continues printed numbering from p. 160 (pdf p. 1 -> printed p. 160)."""
    return 159 if filename.lower().startswith("myoj_2") else 0


def _tokenize_bm25(text: str) -> list[str]:
    return _BM25_TOKEN_RE.findall(text.lower())


def transliterate_hinglish_query(query: str) -> str:
    """Best-effort offline Romanized-Hindi -> Devanagari transliteration."""
    if transliterate is None or sanscript is None:
        return query
    if any("\u0900" <= ch <= "\u097F" for ch in query):
        return query
    out: list[str] = []
    for tok in query.split():
        if tok.isupper() or any(ch.isdigit() for ch in tok) or "." in tok or "/" in tok:
            out.append(tok)
            continue
        t = tok.lower().replace("oo", "U").replace("ee", "I").replace("w", "v").replace("z", "j")
        try:
            dev = transliterate(t, sanscript.ITRANS, sanscript.DEVANAGARI)
            dev = re.sub(r"्$", "", dev)
            out.append(dev)
        except Exception:
            out.append(tok)
    return " ".join(out)


def _split_by_tokens(
    tokenizer,
    prefix: str,
    body: str,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    overlap_tokens: int = DEFAULT_OVERLAP_TOKENS,
) -> list[str]:
    """Pack sentences under max_tokens (incl. prefix & special tokens) with word fallback."""
    body = body.strip()
    if not body:
        return []

    def tlen(text: str) -> int:
        return len(tokenizer.encode(text, add_special_tokens=True, truncation=False))

    cap = min(max_tokens, HARD_MAX_TOKENS)
    p_clean = prefix.strip()
    p_sep = f"{p_clean} " if p_clean else ""
    p_tok = tlen(p_clean) if p_clean else 2
    budget = max(16, cap - p_tok)

    sents = [x.strip() for x in re.split(r"(?<=[।\.!\?\n])\s+", body) if x.strip()]
    chunks: list[str] = []
    cur: list[str] = []

    def emit(text_body: str) -> None:
        chunk = f"{p_sep}{text_body}".strip()
        if tlen(chunk) <= HARD_MAX_TOKENS:
            chunks.append(chunk)
            return
        words = text_body.split()
        wbuf: list[str] = []
        for w in words:
            cand = f"{p_sep}{' '.join(wbuf + [w])}".strip()
            if wbuf and tlen(cand) > HARD_MAX_TOKENS:
                chunks.append(f"{p_sep}{' '.join(wbuf)}".strip())
                wbuf = [w]
            else:
                wbuf.append(w)
        if wbuf:
            chunks.append(f"{p_sep}{' '.join(wbuf)}".strip())

    for sent in sents:
        if tlen(sent) > budget:
            if cur:
                emit(" ".join(cur))
                cur = []
            words = sent.split()
            wbuf: list[str] = []
            for w in words:
                cand = f"{p_sep}{' '.join(wbuf + [w])}".strip()
                if wbuf and tlen(cand) > cap:
                    emit(" ".join(wbuf))
                    keep: list[str] = []
                    for pw in reversed(wbuf):
                        if tlen(" ".join([pw] + keep)) > overlap_tokens:
                            break
                        keep.insert(0, pw)
                    wbuf = keep + [w]
                else:
                    wbuf.append(w)
            if wbuf:
                emit(" ".join(wbuf))
            continue

        cand = f"{p_sep}{' '.join(cur + [sent])}".strip()
        if cur and tlen(cand) > cap:
            emit(" ".join(cur))
            cur = [cur[-1], sent] if tlen(cur[-1]) <= overlap_tokens * 2 else [sent]
        else:
            cur.append(sent)

    if cur:
        emit(" ".join(cur))
    return chunks


def _extract_index_departments(pdf_path: Path) -> list[dict]:
    """Extract department name + printed page ranges from myoj_1.pdf index (pp. 9-14)."""
    depts: list[dict] = []
    cur: dict | None = None
    with pdfplumber.open(str(pdf_path)) as pdf:
        if len(pdf.pages) < 14:
            return []
        for pno in range(9, 15):
            page = pdf.pages[pno - 1]
            tables = page.find_tables()
            if not tables:
                continue
            chars = page.chars
            for r_idx, row in enumerate(tables[0].rows):
                cells = []
                for bbox in row.cells:
                    if not bbox:
                        cells.append("")
                        continue
                    x0, y0, x1, y1 = bbox
                    cchars = [
                        c
                        for c in chars
                        if x0 - 1 <= (c["x0"] + c["x1"]) / 2 <= x1 + 1
                        and y0 - 1 <= (c["top"] + c["bottom"]) / 2 <= y1 + 1
                    ]
                    cells.append(re.sub(r"\s+", " ", convert_kruti_chars_native(cchars)).strip())
                if len(cells) < 4 or not any(cells) or (pno == 9 and r_idx == 0):
                    continue
                sr, name, _, pp = cells[0], cells[1], cells[2], cells[3]
                if re.match(r"^\d+\.?$", sr):
                    m = re.search(r"(\d+)\s*[–\-]\s*(\d+)", pp)
                    if m:
                        p_start, p_end = int(m.group(1)), int(m.group(2))
                    else:
                        m2 = re.search(r"(\d+)", pp)
                        p_start = p_end = int(m2.group(1)) if m2 else None
                    cur = {"sr": int(sr.rstrip(".")), "name": name, "p_start": p_start, "p_end": p_end}
                    depts.append(cur)
                elif cur is not None:
                    if name:
                        cur["name"] = (cur["name"] + " " + name).strip()
                    if pp and not cur["p_start"]:
                        m = re.search(r"(\d+)\s*[–\-]\s*(\d+)", pp)
                        if m:
                            cur["p_start"], cur["p_end"] = int(m.group(1)), int(m.group(2))
    return depts


def _dept_for_printed_page(depts: Sequence[dict], printed_page: int) -> dict | None:
    for d in depts:
        if d.get("p_start") and d.get("p_end") and d["p_start"] <= printed_page <= d["p_end"]:
            return d
    return None


def _detect_cross_refs(text: str) -> tuple[bool, list[str]]:
    refs: list[str] = []
    has_ref = False
    for m in _XREF_RE.finditer(text):
        has_ref = True
        if m.group(2):
            refs.append(m.group(2))
    return has_ref, sorted(set(refs))


def _load_model(model_name: str) -> SentenceTransformer:
    try:
        return SentenceTransformer(model_name, local_files_only=True)
    except Exception:
        return SentenceTransformer(model_name)


class SemanticSearch:
    def __init__(
        self,
        persist_directory: str | Path = DEFAULT_PERSIST_DIRECTORY,
        collection_name: str = DEFAULT_COLLECTION,
        model_name: str = DEFAULT_MODEL,
    ) -> None:
        if not collection_name.strip():
            raise ValueError("collection_name must not be empty")

        self.persist_directory = Path(persist_directory)
        self.collection_name = collection_name
        self.model_name = model_name
        self._parents_path = self.persist_directory / f"{collection_name}_parents.json"
        self._parents: dict[str, dict] = self._load_parents()
        self._bm25: BM25Okapi | None = None
        self._bm25_ids: list[str] = []
        self._bm25_docs: list[str] = []
        self._bm25_metas: list[dict[str, MetadataValue]] = []

        self._model = _load_model(model_name)
        self.tokenizer = self._model.tokenizer
        self._client = chromadb.PersistentClient(path=str(self.persist_directory))
        self._collection = self._client.get_or_create_collection(
            name=collection_name,
            metadata={"hnsw:space": "cosine", "embedding_model": model_name},
        )
        stored_model = (self._collection.metadata or {}).get("embedding_model")
        if stored_model != model_name:
            raise ValueError(
                f"Collection {collection_name!r} uses embedding model "
                f"{stored_model!r}, not {model_name!r}"
            )

    def _load_parents(self) -> dict[str, dict]:
        if self._parents_path.is_file():
            try:
                return json.loads(self._parents_path.read_text(encoding="utf-8"))
            except Exception:
                return {}
        return {}

    def _save_parents(self) -> None:
        self._parents_path.parent.mkdir(parents=True, exist_ok=True)
        self._parents_path.write_text(
            json.dumps(self._parents, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _ensure_bm25(self) -> None:
        if self._bm25 is not None:
            return
        data = self._collection.get(include=["documents", "metadatas"])
        self._bm25_ids = data["ids"]
        self._bm25_docs = data["documents"] or []
        self._bm25_metas = [dict(m or {}) for m in (data["metadatas"] or [])]
        if self._bm25_docs:
            self._bm25 = BM25Okapi([_tokenize_bm25(doc) for doc in self._bm25_docs])

    def count(self) -> int:
        return self._collection.count()

    def add_text(
        self,
        text: str,
        metadata: Mapping[str, MetadataValue] | None = None,
        *,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        overlap_tokens: int = DEFAULT_OVERLAP_TOKENS,
    ) -> int:
        if not text.strip():
            raise ValueError("text must not be empty")
        chunks = _split_by_tokens(self.tokenizer, "", text, max_tokens, overlap_tokens)
        metadatas = [
            {**(dict(metadata) if metadata else {}), "chunk_index": idx}
            for idx in range(len(chunks))
        ]
        return self.add_texts(chunks, metadatas=metadatas)

    def add_texts(
        self,
        texts: Sequence[str],
        *,
        metadatas: Sequence[Mapping[str, MetadataValue]] | None = None,
        ids: Sequence[str] | None = None,
        batch_size: int = 64,
    ) -> int:
        if not texts:
            raise ValueError("texts must contain at least one item")
        norm = [t.strip() for t in texts]
        if any(not t for t in norm):
            raise ValueError("texts must not contain empty items")
        if metadatas is not None and len(metadatas) != len(norm):
            raise ValueError("metadatas must have the same length as texts")
        if ids is not None and len(ids) != len(norm):
            raise ValueError("ids must have the same length as texts")
        doc_ids = list(ids) if ids is not None else [uuid.uuid4().hex for _ in texts]
        if any(not i for i in doc_ids) or len(set(doc_ids)) != len(doc_ids):
            raise ValueError("ids must be non-empty and unique")

        for start in range(0, len(norm), batch_size):
            end = start + batch_size
            batch = norm[start:end]
            embs = self._model.encode(
                batch, batch_size=batch_size, normalize_embeddings=True, show_progress_bar=False
            )
            payload = {"ids": doc_ids[start:end], "documents": batch, "embeddings": embs.tolist()}
            if metadatas is not None:
                payload["metadatas"] = [dict(m) for m in metadatas[start:end]]
            self._collection.upsert(**payload)
        self._bm25 = None
        return len(norm)

    def add_pdf(
        self,
        pdf_path: str | Path,
        *,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        overlap_tokens: int = DEFAULT_OVERLAP_TOKENS,
        ocr_images: bool = True,
        ocr_languages: str = DEFAULT_OCR_LANGUAGES,
        tessdata_directory: str | Path | None = None,
        departments: Sequence[dict] | None = None,
        batch_size: int = 64,
    ) -> int:
        path = Path(pdf_path)
        if not path.is_file():
            raise FileNotFoundError(f"PDF not found: {path}")
        if path.suffix.lower() != ".pdf":
            raise ValueError(f"Expected a PDF file: {path}")

        fname = path.name
        source = str(path.resolve())
        offset = _printed_page_offset(fname)
        depts = list(departments) if departments else []
        if not depts and (path.parent / "myoj_1.pdf").is_file():
            depts = _extract_index_departments(path.parent / "myoj_1.pdf")

        tessdata_path = Path(tessdata_directory) if tessdata_directory else DEFAULT_TESSDATA_DIRECTORY
        if ocr_images:
            _configure_tesseract(tessdata_path if tessdata_path.is_dir() else None)

        texts: list[str] = []
        metadatas: list[dict[str, MetadataValue]] = []
        ids: list[str] = []
        new_parents: dict[str, dict] = {}
        schemes: list[dict] = []
        cur_dept: dict | None = None
        cur_scheme: dict | None = None
        serial_seen: dict[tuple[int, str], int] = defaultdict(int)

        pdfium_doc = pdfium.PdfDocument(str(path)) if ocr_images else None
        try:
            with pdfplumber.open(str(path)) as pdf:
                for pdf_p, page in enumerate(pdf.pages, start=1):
                    printed_p = pdf_p + offset
                    chars = page.chars
                    d = _dept_for_printed_page(depts, printed_p) if depts else None
                    if d and d["sr"] != (cur_dept["sr"] if cur_dept else None):
                        cur_dept = d
                        cur_scheme = None

                    if len(chars) < 25 and page.images and ocr_images and pdfium_doc is not None:
                        img = pdfium_doc[pdf_p - 1].render(scale=1.5).to_pil()
                        ocr_text = pytesseract.image_to_string(img, lang=ocr_languages).strip()
                        if ocr_text:
                            ctype = "ocr_message" if printed_p in (5, 6, 8, 311) else "ocr_page"
                            pid = f"ocr_{fname}_p{printed_p}"
                            new_parents[pid] = {
                                "parent_id": pid, "source": fname,
                                "department": cur_dept["name"] if cur_dept else "front_matter",
                                "scheme_name": f"OCR Page {printed_p}",
                                "pdf_pages": [pdf_p], "printed_pages": [printed_p],
                                "full_text": ocr_text, "source_quality": "ocr_eng_hin",
                            }
                            for idx, ch in enumerate(_split_by_tokens(self.tokenizer, f"पृष्ठ {printed_p} (OCR):", ocr_text, max_tokens, overlap_tokens)):
                                texts.append(ch)
                                metadatas.append({
                                    "source": source, "file": fname, "parent_id": pid,
                                    "department": cur_dept["name"] if cur_dept else "front_matter",
                                    "dept_sr": cur_dept["sr"] if cur_dept else 0,
                                    "scheme_name": f"OCR Page {printed_p}", "field": "ocr",
                                    "chunk_type": ctype, "pdf_page": pdf_p, "printed_page": printed_p,
                                    "source_quality": "ocr_eng_hin", "chunk_index": idx,
                                })
                                ids.append(hashlib.sha256(f"{source}:{pdf_p}:ocr:{idx}".encode("utf-8")).hexdigest())
                        continue

                    if len(chars) < 100 and page.images:
                        continue

                    v_lines, h_lines = detect_rect_grid(page)
                    if 15 <= printed_p <= 309 and len(v_lines) >= 5 and len(h_lines) >= 2:
                        if len(v_lines) > 6:
                            v_lines = v_lines[:6]
                        for yi in range(len(h_lines) - 1):
                            y0, y1 = h_lines[yi], h_lines[yi + 1]
                            cells = []
                            for xi in range(len(v_lines) - 1):
                                x0, x1 = v_lines[xi], v_lines[xi + 1]
                                cchars = [c for c in chars if x0 - 1.5 <= (c["x0"] + c["x1"]) / 2 <= x1 + 1.5 and y0 <= (c["top"] + c["bottom"]) / 2 <= y1]
                                cells.append(convert_kruti_chars_native(cchars))
                            if not any(cells) or is_table_header_row(cells):
                                continue
                            sr = cells[0]
                            name = cells[1] if len(cells) > 1 else ""
                            benefit = cells[2] if len(cells) > 2 else ""
                            elig = cells[3] if len(cells) > 3 else ""
                            app = " ".join(cells[4:]) if len(cells) > 4 else ""
                            if looks_like_serial(sr) and name.strip():
                                dept_sr = cur_dept["sr"] if cur_dept else 0
                                ser_num = normalize_serial(sr)
                                serial_seen[(dept_sr, ser_num)] += 1
                                occ = serial_seen[(dept_sr, ser_num)]
                                pid = f"d{dept_sr:02d}_s{ser_num}{'_' + str(occ) if occ > 1 else ''}_p{printed_p}"
                                cur_scheme = {
                                    "parent_id": pid, "dept_sr": dept_sr,
                                    "department": cur_dept["name"] if cur_dept else "",
                                    "serial": f"{ser_num}.",
                                    "scheme_name": re.sub(r"\s+", " ", name).strip(),
                                    "benefit": benefit.strip(), "eligibility": elig.strip(), "application": app.strip(),
                                    "file": fname, "source": source,
                                    "pdf_pages": [pdf_p], "printed_pages": [printed_p],
                                }
                                schemes.append(cur_scheme)
                            elif cur_scheme is not None:
                                if name.strip():
                                    cur_scheme["scheme_name"] += " " + re.sub(r"\s+", " ", name).strip()
                                if benefit:
                                    cur_scheme["benefit"] += ("\n" if cur_scheme["benefit"] else "") + benefit
                                if elig:
                                    cur_scheme["eligibility"] += ("\n" if cur_scheme["eligibility"] else "") + elig
                                if app:
                                    cur_scheme["application"] += ("\n" if cur_scheme["application"] else "") + app
                                if pdf_p not in cur_scheme["pdf_pages"]:
                                    cur_scheme["pdf_pages"].append(pdf_p)
                                if printed_p not in cur_scheme["printed_pages"]:
                                    cur_scheme["printed_pages"].append(printed_p)
                        continue

                    page_text = convert_kruti_chars_native(chars)
                    src_q = "kruti_clean"
                    if _is_corrupted_unicode(page_text) and ocr_images and pdfium_doc is not None:
                        img = pdfium_doc[pdf_p - 1].render(scale=1.5).to_pil()
                        ocr_text = pytesseract.image_to_string(img, lang=ocr_languages).strip()
                        if ocr_text:
                            page_text = ocr_text
                            src_q = "ocr_eng_hin"
                    if not page_text.strip() or (fname.lower().startswith("myoj_1") and pdf_p in range(9, 15)):
                        continue
                    ctype = "helpline" if printed_p == 315 else "directory" if 312 <= printed_p <= 314 else "policy_prose"
                    pid = f"{fname[:-4]}_p{printed_p}"
                    new_parents[pid] = {
                        "parent_id": pid, "source": fname,
                        "department": cur_dept["name"] if cur_dept else ctype,
                        "scheme_name": f"{ctype} (p.{printed_p})",
                        "pdf_pages": [pdf_p], "printed_pages": [printed_p],
                        "full_text": page_text, "source_quality": src_q,
                    }
                    prefix = f"{cur_dept['name']} (पृष्ठ {printed_p}):" if cur_dept else f"पृष्ठ {printed_p}:"
                    for idx, ch in enumerate(_split_by_tokens(self.tokenizer, prefix, page_text, max_tokens, overlap_tokens)):
                        texts.append(ch)
                        metadatas.append({
                            "source": source, "file": fname, "parent_id": pid,
                            "department": cur_dept["name"] if cur_dept else ctype,
                            "dept_sr": cur_dept["sr"] if cur_dept else 0,
                            "scheme_name": f"{ctype} (p.{printed_p})", "field": ctype,
                            "chunk_type": ctype, "pdf_page": pdf_p, "printed_page": printed_p,
                            "source_quality": src_q, "chunk_index": idx,
                        })
                        ids.append(f"{pid}:{ctype}:{idx}")
        finally:
            if pdfium_doc is not None:
                pdfium_doc.close()

        for s in schemes:
            pid = s["parent_id"]
            full_text = (
                f"विभाग: {s['department']}\nयोजना: {s['scheme_name']}\n"
                f"लाभ: {s['benefit']}\nपात्रता: {s['eligibility']}\n"
                f"आवेदन एवं चयन: {s['application']}"
            ).strip()
            has_xref, ref_serials = _detect_cross_refs(s["application"] + " " + s["eligibility"])
            new_parents[pid] = {
                "parent_id": pid, "source": fname, "dept_sr": s["dept_sr"],
                "department": s["department"], "serial": s["serial"],
                "scheme_name": s["scheme_name"], "benefit": s["benefit"],
                "eligibility": s["eligibility"], "application": s["application"],
                "pdf_pages": s["pdf_pages"], "printed_pages": s["printed_pages"],
                "has_cross_ref": has_xref, "cross_ref_serials": ref_serials,
                "full_text": full_text, "source_quality": "kruti_clean",
            }
            base_meta: dict[str, MetadataValue] = {
                "source": source, "file": fname, "parent_id": pid,
                "department": s["department"], "dept_sr": s["dept_sr"],
                "scheme_name": s["scheme_name"], "serial": s["serial"],
                "chunk_type": "scheme_table",
                "pdf_page": s["pdf_pages"][0],
                "pdf_pages": ",".join(str(p) for p in s["pdf_pages"]),
                "printed_page": s["printed_pages"][0],
                "printed_pages": ",".join(str(p) for p in s["printed_pages"]),
                "has_cross_ref": has_xref, "source_quality": "kruti_clean",
            }
            for idx, ch in enumerate(_split_by_tokens(self.tokenizer, "", f"योजना: {s['department']} | {s['scheme_name']}", max_tokens, overlap_tokens)):
                texts.append(ch)
                metadatas.append({**base_meta, "field": "title", "chunk_index": idx})
                ids.append(f"{pid}:title:{idx}")
            for field_key, field_label, val in (
                ("benefit", "लाभ", s["benefit"]),
                ("eligibility", "पात्रता", s["eligibility"]),
                ("application", "आवेदन", s["application"]),
            ):
                if not val.strip():
                    continue
                for idx, ch in enumerate(_split_by_tokens(self.tokenizer, f"{s['scheme_name']} ({field_label}):", val, max_tokens, overlap_tokens)):
                    texts.append(ch)
                    metadatas.append({**base_meta, "field": field_key, "chunk_index": idx})
                    ids.append(f"{pid}:{field_key}:{idx}")

        if not texts:
            raise ValueError(f"No extractable text found in PDF: {path}")

        existing_ids = set(self._collection.get(where={"source": source}, include=[])["ids"])
        self.add_texts(texts, metadatas=metadatas, ids=ids, batch_size=batch_size)
        stale_ids = existing_ids - set(ids)
        if stale_ids:
            self._collection.delete(ids=list(stale_ids))

        self._parents = {k: v for k, v in self._parents.items() if v.get("source") != fname}
        self._parents.update(new_parents)
        self._save_parents()
        return len(texts)

    def _resolve_cross_refs(self, parent: dict) -> list[dict[str, str]]:
        if not parent.get("has_cross_ref"):
            return []
        dept_sr = parent.get("dept_sr")
        if not dept_sr:
            return []
        ref_serials = set(parent.get("cross_ref_serials") or [])
        hits: list[dict[str, str]] = []
        for other in self._parents.values():
            if other.get("dept_sr") != dept_sr or other.get("parent_id") == parent.get("parent_id"):
                continue
            other_sr = normalize_serial(str(other.get("serial", "")))
            if (ref_serials and other_sr in ref_serials) or (not ref_serials and other_sr == "1"):
                hits.append({
                    "parent_id": str(other["parent_id"]),
                    "scheme_name": str(other.get("scheme_name", "")),
                    "printed_pages": ",".join(str(p) for p in other.get("printed_pages", [])),
                })
        return hits[:2]

    def search(
        self,
        query: str,
        *,
        limit: int = 5,
        where: Mapping[str, MetadataValue] | None = None,
        hybrid: bool = True,
        bm25_weight: float = 0.35,
        transliterate_hinglish: bool = True,
        dedupe_parents: bool = True,
    ) -> list[SearchResult]:
        if not query.strip():
            raise ValueError("query must not be empty")
        if limit <= 0:
            raise ValueError("limit must be greater than zero")

        q_clean = query.strip()
        q_deva = transliterate_hinglish_query(q_clean) if transliterate_hinglish else q_clean
        q_dense = f"{q_clean} | {q_deva}" if q_deva != q_clean else q_clean

        q_emb = self._model.encode(q_dense, normalize_embeddings=True, show_progress_bar=False)
        n_fetch = min(max(limit * 8, 40), max(self._collection.count(), 1))
        q_kwargs: dict = {
            "query_embeddings": [q_emb.tolist()],
            "n_results": n_fetch,
            "include": ["documents", "metadatas", "distances"],
        }
        if where is not None:
            q_kwargs["where"] = dict(where)
        raw = self._collection.query(**q_kwargs)

        d_ids = raw["ids"][0]
        d_docs = raw["documents"][0]
        d_metas = raw["metadatas"][0]
        d_scores = [1.0 - float(dist) for dist in raw["distances"][0]]

        if not hybrid or bm25_weight <= 0:
            ranked_items = [(i, d_docs[k], d_metas[k] or {}, d_scores[k]) for k, i in enumerate(d_ids)]
        else:
            self._ensure_bm25()
            rrf: dict[str, float] = defaultdict(float)
            item_lookup: dict[str, tuple[str, dict[str, MetadataValue]]] = {}

            for rank, (item_id, doc, meta) in enumerate(zip(d_ids, d_docs, d_metas), start=1):
                key = str((meta or {}).get("parent_id", item_id)) if dedupe_parents else item_id
                if key not in item_lookup:
                    item_lookup[key] = (doc, dict(meta or {}))
                rrf[key] += 1.0 / (60.0 + rank)

            if self._bm25 is not None:
                b_scores = self._bm25.get_scores(_tokenize_bm25(q_dense))
                b_order = np.argsort(-b_scores)[:n_fetch]
                seen_b: set[str] = set()
                b_rank = 0
                for idx in b_order:
                    if b_scores[idx] <= 0:
                        break
                    meta = self._bm25_metas[idx]
                    if where and any(meta.get(k) != v for k, v in where.items()):
                        continue
                    item_id = self._bm25_ids[idx]
                    key = str(meta.get("parent_id", item_id)) if dedupe_parents else item_id
                    if dedupe_parents and key in seen_b:
                        continue
                    seen_b.add(key)
                    b_rank += 1
                    if key not in item_lookup:
                        item_lookup[key] = (self._bm25_docs[idx], meta)
                    rrf[key] += bm25_weight / (60.0 + b_rank)

            ranked_items = [
                (key, item_lookup[key][0], item_lookup[key][1], score)
                for key, score in sorted(rrf.items(), key=lambda x: -x[1])
            ]

        results: list[SearchResult] = []
        seen_parents: set[str] = set()
        for item_id, doc, meta, score in ranked_items:
            pid = str(meta.get("parent_id", item_id))
            if dedupe_parents:
                if pid in seen_parents:
                    continue
                seen_parents.add(pid)
            parent = self._parents.get(pid, {})
            results.append({
                "id": item_id,
                "parent_id": pid,
                "text": doc,
                "parent_text": str(parent.get("full_text", doc)),
                "metadata": meta,
                "score": float(score),
                "cross_refs": self._resolve_cross_refs(parent) if parent else [],
            })
            if len(results) >= limit:
                break
        return results
