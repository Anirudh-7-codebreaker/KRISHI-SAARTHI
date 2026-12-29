from __future__ import annotations

import json
import logging
import os
import re
import shutil
import uuid
from collections import Counter, defaultdict
from pathlib import Path
from typing import Callable, Mapping, Sequence, TypedDict

import chromadb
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

DEFAULT_MODEL = os.getenv(
    "RAG_MODEL_NAME", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
)
DEFAULT_COLLECTION = os.getenv("RAG_COLLECTION", "krishi_knowledge_v2")


def _persist_directory_from_environment() -> Path:
    configured = os.getenv("RAG_PERSIST_DIRECTORY")
    if not configured:
        return Path(__file__).resolve().parent / "chroma_db"
    directory = Path(configured)
    if not directory.is_absolute():
        directory = Path(__file__).resolve().parents[2] / directory
    return directory


DEFAULT_PERSIST_DIRECTORY = _persist_directory_from_environment()
DEFAULT_TESSDATA_DIRECTORY = Path(__file__).resolve().parent / "tessdata"
DEFAULT_OCR_LANGUAGES = "eng+hin"
DEFAULT_MAX_TOKENS = 110
DEFAULT_OVERLAP_TOKENS = 12
HARD_MAX_TOKENS = 126  # safety ceiling below MiniLM's 128-token limit
RRF_K = 60
DENSE_WEIGHT = 1.0
BM25_WEIGHT = 0.35
SCHEMA_VERSION = 2
INGESTION_VERSION = "2.1.0"
ACTIVE_COLLECTION_FILE = "active_collection.json"
logger = logging.getLogger(__name__)

MetadataValue = str | int | float | bool

_XREF_RE = re.compile(r"(के समान|क्रमांक[\s\-–]?(\d+)\s*(?:में|की)\s*(?:उल्लिखित|प्रक्रिया))")
_INDEX_ITEM_RE = re.compile(r"(?<![\w\d])(?:\(\s*\d+\s*\)|\d+\s*[.)])")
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
    matched_fields: list[str]
    matched_chunk_ids: list[str]
    query_understanding: dict[str, object]


class QueryUnderstanding(TypedDict):
    language: str
    intent: str
    requested_field: str
    scheme_mentions: list[str]
    acronyms: list[str]
    department_hint: str | None
    has_numeric_condition: bool
    has_scheme_terms: bool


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


def stable_parent_id(department_serial: int, serial: str, occurrence: int, printed_page: int) -> str:
    suffix = f"_{occurrence}" if occurrence > 1 else ""
    return f"d{department_serial:02d}_s{serial}{suffix}_p{printed_page}"


def stable_child_id(parent_id: str, field: str, chunk_index: int) -> str:
    if not parent_id or not field or chunk_index < 0:
        raise ValueError("parent_id and field must be set and chunk_index must be non-negative")
    return f"{parent_id}:{field}:{chunk_index}"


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


def _source_quality(chars: Sequence[dict], text: str) -> str:
    if _is_corrupted_unicode(text):
        return "needs_review"
    if any(is_any_kruti_font(str(char.get("fontname", ""))) for char in chars):
        return "kruti_clean"
    return "unicode_verified"


def _printed_page_offset(filename: str) -> int:
    """myoj_2.pdf continues printed numbering from p. 160 (pdf p. 1 -> printed p. 160)."""
    return 159 if filename.lower().startswith("myoj_2") else 0


def _tokenize_bm25(text: str) -> list[str]:
    return _BM25_TOKEN_RE.findall(text.lower())


def _encode_token_ids(tokenizer, text: str, *, add_special_tokens: bool) -> list[int]:
    backend = getattr(tokenizer, "backend_tokenizer", None)
    if backend is not None:
        return backend.encode(text, add_special_tokens=add_special_tokens).ids
    return tokenizer.encode(
        text,
        add_special_tokens=add_special_tokens,
        truncation=False,
    )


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
    """Pack sentence chunks under the model limit, with a subword fallback for long tokens."""
    body = body.strip()
    if not body:
        return []

    def tlen(text: str) -> int:
        return len(_encode_token_ids(tokenizer, text, add_special_tokens=True))

    cap = min(max_tokens, HARD_MAX_TOKENS)
    if cap <= 0:
        raise ValueError("max_tokens must be greater than zero")
    p_clean = prefix.strip()
    p_sep = f"{p_clean} " if p_clean else ""
    if p_clean and tlen(p_clean) >= cap:
        raise ValueError("prefix leaves no room for child-chunk content")
    budget = cap - (tlen(p_clean) - 2 if p_clean else 0)

    sents = [x.strip() for x in re.split(r"(?<=[।\.!\?\n])\s+", body) if x.strip()]
    chunks: list[str] = []
    cur: list[str] = []

    def emit(text_body: str) -> None:
        chunk = f"{p_sep}{text_body}".strip()
        if tlen(chunk) <= cap:
            chunks.append(chunk)
            return
        word_buffer: list[str] = []

        def flush_words() -> None:
            if word_buffer:
                chunks.append(f"{p_sep}{' '.join(word_buffer)}".strip())
                word_buffer.clear()

        for word in text_body.split():
            candidate = f"{p_sep}{word}".strip()
            if tlen(candidate) <= cap:
                candidate = f"{p_sep}{' '.join(word_buffer + [word])}".strip()
                if word_buffer and tlen(candidate) > cap:
                    flush_words()
                word_buffer.append(word)
                continue

            flush_words()
            word_ids = _encode_token_ids(tokenizer, word, add_special_tokens=False)
            prefix_cost = tlen(p_clean) - 2 if p_clean else 0
            subword_budget = cap - prefix_cost - 3
            if subword_budget < 1:
                raise ValueError("prefix is too long to split an oversized word safely")
            step = max(1, subword_budget - overlap_tokens)
            for start in range(0, len(word_ids), step):
                fragment = tokenizer.decode(
                    word_ids[start : start + subword_budget],
                    skip_special_tokens=True,
                    clean_up_tokenization_spaces=False,
                ).strip()
                if not fragment:
                    continue
                fragment_chunk = f"{p_sep}{fragment}".strip()
                if tlen(fragment_chunk) > cap:
                    raise ValueError("tokenizer could not split a word below the hard token limit")
                chunks.append(fragment_chunk)
                if start + subword_budget >= len(word_ids):
                    break
        flush_words()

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
    if any(tlen(chunk) > cap for chunk in chunks):
        raise ValueError("chunk exceeded its configured token limit")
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
                sr, name, scheme_cell, pp = cells[0], cells[1], cells[2], cells[3]
                if re.match(r"^\d+\.?$", sr):
                    cur = {
                        "sr": int(sr.rstrip(".")),
                        "name": name,
                        "p_start": None,
                        "p_end": None,
                        "page_ranges": [],
                        "indexed_scheme_names": [],
                    }
                    depts.append(cur)
                elif cur is not None:
                    if name:
                        cur["name"] = (cur["name"] + " " + name).strip()
                if cur is not None:
                    for start, end in _parse_index_page_ranges(pp):
                        page_range = [start, end]
                        if page_range not in cur["page_ranges"]:
                            cur["page_ranges"].append(page_range)
                    if cur["page_ranges"]:
                        cur["p_start"] = min(page_range[0] for page_range in cur["page_ranges"])
                        cur["p_end"] = max(page_range[1] for page_range in cur["page_ranges"])
                    cur["indexed_scheme_names"].extend(_parse_index_scheme_names(scheme_cell))
    return depts


def _parse_index_page_ranges(text: str) -> list[tuple[int, int]]:
    ranges = [
        (int(start), int(end))
        for start, end in re.findall(r"(\d+)\s*[–\-]\s*(\d+)", text)
    ]
    if ranges:
        return ranges
    return [(int(page), int(page)) for page in re.findall(r"\d+", text)]


def _parse_index_scheme_names(text: str) -> list[str]:
    markers = list(_INDEX_ITEM_RE.finditer(text))
    names = []
    for index, marker in enumerate(markers):
        end = markers[index + 1].start() if index + 1 < len(markers) else len(text)
        name = text[marker.end():end].strip(" ,.;")
        if name:
            names.append(name)
    return names


def _audit_index_schemes(index_departments: Sequence[dict], scheme_parents: Sequence[dict]) -> dict:
    indexed_by_department = {
        int(department["sr"]): list(department.get("indexed_scheme_names", []))
        for department in index_departments
    }
    extracted_by_department: dict[int, list[str]] = defaultdict(list)
    unmapped = 0
    for parent in scheme_parents:
        dept_sr = parent.get("dept_sr")
        if dept_sr is None or int(dept_sr) not in indexed_by_department:
            unmapped += 1
            continue
        extracted_by_department[int(dept_sr)].append(str(parent.get("scheme_name", "")))

    def normalize(name: str) -> str:
        return re.sub(r"[^\w\u0900-\u097f]+", "", name.casefold())

    exact_matches = 0
    count_mismatches = []
    for dept_sr, indexed_names in indexed_by_department.items():
        extracted_names = extracted_by_department.get(dept_sr, [])
        indexed_counts = Counter(normalize(name) for name in indexed_names if normalize(name))
        extracted_counts = Counter(normalize(name) for name in extracted_names if normalize(name))
        exact_matches += sum((indexed_counts & extracted_counts).values())
        if len(indexed_names) != len(extracted_names):
            count_mismatches.append({
                "department_serial": dept_sr,
                "department": next(
                    str(department.get("name", ""))
                    for department in index_departments
                    if int(department["sr"]) == dept_sr
                ),
                "indexed": len(indexed_names),
                "extracted": len(extracted_names),
            })
    indexed_count = sum(len(names) for names in indexed_by_department.values())
    extracted_count = sum(len(names) for names in extracted_by_department.values())
    return {
        "indexed_scheme_names": indexed_count,
        "extracted_scheme_parents": len(scheme_parents),
        "mapped_extracted_scheme_parents": extracted_count,
        "exact_name_matches": exact_matches,
        "unmatched_index_names": indexed_count - exact_matches,
        "unmatched_extracted_names": extracted_count - exact_matches,
        "unmapped_extracted_scheme_parents": unmapped,
        "department_count_mismatches": count_mismatches,
    }


def _dept_for_printed_page(depts: Sequence[dict], printed_page: int) -> dict | None:
    for d in depts:
        page_ranges = d.get("page_ranges") or []
        if page_ranges and any(start <= printed_page <= end for start, end in page_ranges):
            return d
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


def _load_model(model_name: str, *, allow_download: bool = False) -> SentenceTransformer:
    try:
        return SentenceTransformer(model_name, local_files_only=not allow_download)
    except Exception as exc:
        if allow_download:
            raise
        raise RuntimeError(
            f"Embedding model {model_name!r} is not cached locally. "
            "Download it during ingestion or configure RAG_MODEL_NAME."
        ) from exc


def active_collection_name(
    persist_directory: str | Path = DEFAULT_PERSIST_DIRECTORY,
    fallback: str = DEFAULT_COLLECTION,
) -> str:
    manifest = Path(persist_directory) / ACTIVE_COLLECTION_FILE
    if not manifest.is_file():
        return fallback
    try:
        name = json.loads(manifest.read_text(encoding="utf-8")).get("collection")
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Unable to read active RAG collection manifest: {manifest.name}") from exc
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,63}", name):
        raise ValueError("Active RAG collection manifest contains an invalid collection name")
    return name


def _language_for_text(text: str) -> str:
    has_devanagari = any("\u0900" <= char <= "\u097f" for char in text)
    has_latin = bool(re.search(r"[A-Za-z]", text))
    if has_devanagari and has_latin:
        return "mixed"
    if has_devanagari:
        return "hindi"
    if has_latin:
        return "english"
    return "unknown"


def _domain_for_department(department: str) -> str:
    if "कृषि" in department:
        return "agriculture"
    if "उद्यान" in department or "बागवानी" in department:
        return "horticulture"
    return "government_scheme"


def understand_query(query: str, parents: Mapping[str, dict] | None = None) -> QueryUnderstanding:
    text = query.strip()
    normalized = re.sub(r"[^\w\u0900-\u097f]+", " ", text.casefold()).strip()
    has_devanagari = any("\u0900" <= char <= "\u097f" for char in text)
    roman_hindi_words = {
        "kaise", "kya", "kaun", "kisan", "bima", "yojana", "milega", "milta",
        "labh", "patra", "aavedan", "kitna",
    }
    tokens = set(re.findall(r"[a-z]+", text.casefold()))
    if has_devanagari and re.search(r"[A-Za-z]", text):
        language = "hinglish"
    elif has_devanagari:
        language = "hindi"
    elif tokens & roman_hindi_words:
        language = "hinglish"
    else:
        language = "english"

    intent_terms = (
        ("scheme_comparison", r"\b(compare|comparison|difference|तुलना|अंतर)\b"),
        ("documents", r"\b(documents?|papers?|कागज़|दस्तावेज़|दस्तावेज)\b"),
        ("subsidy_amount", r"\b(subsidy|amount|rate|percentage|percent|अनुदान|राशि|कितना|कितनी)\b"),
        ("eligibility", r"\b(eligible|eligibility|पात्रता|कौन पात्र|कौन ले सकता)\b"),
        ("application", r"\b(apply|application|आवेदन|कैसे मिले|kaise mile|kaise milega|कैसे करें)\b"),
        ("related_scheme", r"\b(related|similar|समान|संबंधित|अन्य योजना)\b"),
        ("benefit", r"\b(benefit|benefits|लाभ|फायदा|क्या मिलता|क्या मिलेगा|milega)\b"),
    )
    intent = next(
        (name for name, pattern in intent_terms if re.search(pattern, text, re.IGNORECASE)),
        "scheme_identity",
    )
    requested_field = {
        "scheme_comparison": "scheme_identity",
        "documents": "documents_required",
        "subsidy_amount": "financial_assistance",
        "eligibility": "eligibility",
        "application": "application",
        "related_scheme": "related_scheme",
        "benefit": "benefit",
    }.get(intent, "scheme_identity")

    dept_terms = (
        ("कृषि विभाग", "agriculture department"),
        ("उद्यान विभाग", "horticulture department"),
        ("समाज कल्याण", "social welfare"),
        ("वन विभाग", "forest department"),
    )
    department_hint = next(
        (label for hindi, english in dept_terms if hindi in text or english in text.casefold()),
        None,
    )
    scheme_mentions: list[str] = []
    if parents:
        for parent in parents.values():
            name = str(parent.get("scheme_name", "")).strip()
            normalized_name = re.sub(r"[^\w\u0900-\u097f]+", " ", name.casefold()).strip()
            if len(normalized_name) >= 4 and normalized_name in normalized:
                scheme_mentions.append(name)
    acronyms = sorted(set(re.findall(r"\b[A-Z][A-Z0-9-]{1,}\b", text)))
    return {
        "language": language,
        "intent": intent,
        "requested_field": requested_field,
        "scheme_mentions": sorted(set(scheme_mentions)),
        "acronyms": acronyms,
        "department_hint": department_hint,
        "has_numeric_condition": bool(re.search(r"\d|%|₹|रू", text)),
        "has_scheme_terms": bool(
            re.search(
                r"\b(yojana|scheme|bima|kisan|pension|subsidy|portal|योजना|बीमा|पेंशन|अनुदान)\b",
                text,
                re.IGNORECASE,
            )
        ),
    }


def is_handbook_query(understanding: QueryUnderstanding) -> bool:
    return (
        understanding["intent"] != "scheme_identity"
        or bool(understanding["scheme_mentions"])
        or bool(understanding["acronyms"])
        or understanding["has_scheme_terms"]
    )


class CrossEncoderReranker:
    def __init__(
        self,
        model_name: str = "BAAI/bge-reranker-v2-m3",
        *,
        device: str = "cpu",
        allow_model_download: bool = False,
    ) -> None:
        from sentence_transformers import CrossEncoder

        try:
            self._model = CrossEncoder(
                model_name,
                device=device,
                local_files_only=not allow_model_download,
            )
        except Exception as exc:
            if allow_model_download:
                raise
            raise RuntimeError(
                f"Reranker {model_name!r} is not cached locally; reranking remains optional."
            ) from exc

    def __call__(
        self,
        query: str,
        results: Sequence[SearchResult],
    ) -> list[SearchResult]:
        pairs = [(query, str(result.get("text", ""))) for result in results]
        scores = self._model.predict(pairs, show_progress_bar=False)
        ranked = sorted(
            zip(results, scores),
            key=lambda pair: float(pair[1]),
            reverse=True,
        )
        return [{**result, "score": float(score)} for result, score in ranked]


class SemanticSearch:
    def __init__(
        self,
        persist_directory: str | Path = DEFAULT_PERSIST_DIRECTORY,
        collection_name: str | None = None,
        model_name: str = DEFAULT_MODEL,
        *,
        allow_model_download: bool = False,
        reranker: Callable[[str, Sequence[SearchResult]], Sequence[SearchResult]] | None = None,
    ) -> None:
        self.persist_directory = Path(persist_directory)
        collection_name = collection_name or active_collection_name(self.persist_directory)
        if not collection_name.strip():
            raise ValueError("collection_name must not be empty")

        self.collection_name = collection_name
        self.model_name = model_name
        self.reranker = reranker
        self._parents_path = self.persist_directory / f"{collection_name}_parents.json"
        self._parents: dict[str, dict] = self._load_parents()
        self._index_departments: list[dict] = []
        self._bm25: BM25Okapi | None = None
        self._bm25_ids: list[str] = []
        self._bm25_docs: list[str] = []
        self._bm25_metas: list[dict[str, MetadataValue]] = []

        self._model = _load_model(model_name, allow_download=allow_model_download)
        self.tokenizer = self._model.tokenizer
        dimension_getter = getattr(self._model, "get_embedding_dimension", None)
        if dimension_getter is None:
            dimension_getter = self._model.get_sentence_embedding_dimension
        self.embedding_dimension = dimension_getter()
        if not isinstance(self.embedding_dimension, int) or self.embedding_dimension <= 0:
            raise RuntimeError(f"Embedding model {model_name!r} did not report its output dimension")
        collection_metadata = {
            "hnsw:space": "cosine",
            "embedding_model": model_name,
            "embedding_dimensions": int(self.embedding_dimension),
            "schema_version": SCHEMA_VERSION,
            "ingestion_version": INGESTION_VERSION,
        }
        self._client = chromadb.PersistentClient(path=str(self.persist_directory))
        self._collection = self._client.get_or_create_collection(
            name=collection_name,
            metadata=collection_metadata,
        )
        stored_metadata = self._collection.metadata or {}
        stored_model = stored_metadata.get("embedding_model")
        if stored_model is not None and stored_model != model_name:
            raise ValueError(
                f"Collection {collection_name!r} uses embedding model "
                f"{stored_model!r}, not {model_name!r}"
            )
        stored_dimensions = stored_metadata.get("embedding_dimensions")
        if stored_dimensions is not None and stored_dimensions != self.embedding_dimension:
            raise ValueError(
                f"Collection {collection_name!r} has {stored_dimensions} dimensions, "
                f"but model {model_name!r} produces {self.embedding_dimension}"
            )
        if not stored_metadata.get("embedding_model") and self._collection.count() == 0:
            self._collection.modify(metadata=collection_metadata)

    def _load_parents(self) -> dict[str, dict]:
        if self._parents_path.is_file():
            try:
                return json.loads(self._parents_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise RuntimeError(
                    f"Unable to read parent records for collection {self.collection_name!r}"
                ) from exc
        return {}

    def _save_parents(self) -> None:
        self._parents_path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = self._parents_path.with_name(
            f"{self._parents_path.name}.{uuid.uuid4().hex}.tmp"
        )
        temporary_path.write_text(
            json.dumps(self._parents, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(temporary_path, self._parents_path)

    def activate(self) -> None:
        """Atomically publish this collection for runtime queries."""
        self.persist_directory.mkdir(parents=True, exist_ok=True)
        manifest = self.persist_directory / ACTIVE_COLLECTION_FILE
        temporary_path = manifest.with_name(f"{manifest.name}.{uuid.uuid4().hex}.tmp")
        temporary_path.write_text(
            json.dumps(
                {
                    "collection": self.collection_name,
                    "embedding_model": self.model_name,
                    "schema_version": SCHEMA_VERSION,
                    "ingestion_version": INGESTION_VERSION,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        os.replace(temporary_path, manifest)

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
        if batch_size <= 0:
            raise ValueError("batch_size must be greater than zero")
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
        source = fname
        offset = _printed_page_offset(fname)
        volume = 2 if offset else 1
        depts = list(departments) if departments else []
        if not depts and (path.parent / "myoj_1.pdf").is_file():
            depts = _extract_index_departments(path.parent / "myoj_1.pdf")
        if depts:
            self._index_departments = depts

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
                    if not d or d["sr"] != (cur_dept["sr"] if cur_dept else None):
                        cur_dept = d
                        cur_scheme = None

                    if len(chars) < 25 and page.images and ocr_images and pdfium_doc is not None:
                        img = pdfium_doc[pdf_p - 1].render(scale=1.5).to_pil()
                        ocr_text = pytesseract.image_to_string(img, lang=ocr_languages).strip()
                        if ocr_text:
                            ctype = "ocr_message" if printed_p in (5, 6, 8, 311) else "ocr_fallback"
                            pid = f"ocr_{fname}_p{printed_p}"
                            department = cur_dept["name"] if cur_dept else "front_matter"
                            new_parents[pid] = {
                                "parent_id": pid, "source": fname,
                                "department": department,
                                "scheme_name": f"OCR Page {printed_p}",
                                "pdf_pages": [pdf_p], "printed_pages": [printed_p],
                                "full_text": ocr_text,
                                "source_quality": "needs_review" if _is_corrupted_unicode(ocr_text) else "ocr_eng_hin",
                            }
                            for idx, ch in enumerate(_split_by_tokens(self.tokenizer, f"पृष्ठ {printed_p} (OCR):", ocr_text, max_tokens, overlap_tokens)):
                                texts.append(ch)
                                metadatas.append({
                                    "document_id": "meri_yojana", "volume": volume,
                                    "source": source, "file": fname, "parent_id": pid,
                                    "department": department, "domain": _domain_for_department(department),
                                    "dept_sr": cur_dept["sr"] if cur_dept else 0,
                                    "scheme_name": f"OCR Page {printed_p}", "field": "ocr",
                                    "chunk_type": ctype, "pdf_page": pdf_p, "printed_page": printed_p,
                                    "language": _language_for_text(ch),
                                    "source_quality": "needs_review" if _is_corrupted_unicode(ocr_text) else "ocr_eng_hin",
                                    "chunk_index": idx,
                                })
                                ids.append(stable_child_id(pid, "ocr", idx))
                        continue

                    if len(chars) < 100 and page.images:
                        cur_scheme = None
                        continue

                    v_lines, h_lines = detect_rect_grid(page)
                    grid_fallback_text = ""
                    if 15 <= printed_p <= 309 and len(v_lines) >= 5 and len(h_lines) >= 2:
                        if len(v_lines) > 6:
                            v_lines = v_lines[:6]
                        grid_rows: list[list[str]] = []
                        has_scheme_rows = False
                        for yi in range(len(h_lines) - 1):
                            y0, y1 = h_lines[yi], h_lines[yi + 1]
                            cells = []
                            row_chars = []
                            for xi in range(len(v_lines) - 1):
                                x0, x1 = v_lines[xi], v_lines[xi + 1]
                                cchars = [c for c in chars if x0 - 1.5 <= (c["x0"] + c["x1"]) / 2 <= x1 + 1.5 and y0 <= (c["top"] + c["bottom"]) / 2 <= y1]
                                row_chars.extend(cchars)
                                cells.append(convert_kruti_chars_native(cchars))
                            if not any(cells):
                                continue
                            grid_rows.append(cells)
                            if is_table_header_row(cells):
                                continue
                            sr = cells[0]
                            name = cells[1] if len(cells) > 1 else ""
                            benefit = cells[2] if len(cells) > 2 else ""
                            elig = cells[3] if len(cells) > 3 else ""
                            app = " ".join(cells[4:]) if len(cells) > 4 else ""
                            row_text = " ".join(cells)
                            row_quality = _source_quality(row_chars, row_text)
                            if looks_like_serial(sr):
                                has_scheme_rows = True
                                dept_sr = cur_dept["sr"] if cur_dept else 0
                                ser_num = normalize_serial(sr)
                                serial_seen[(dept_sr, ser_num)] += 1
                                occ = serial_seen[(dept_sr, ser_num)]
                                pid = stable_parent_id(dept_sr, ser_num, occ, printed_p)
                                scheme_name = re.sub(r"\s+", " ", name).strip()
                                if not scheme_name:
                                    row_quality = "needs_review"
                                cur_scheme = {
                                    "parent_id": pid, "dept_sr": dept_sr,
                                    "department": cur_dept["name"] if cur_dept else "",
                                    "serial": f"{ser_num}.",
                                    "scheme_name": scheme_name,
                                    "benefit": benefit.strip(), "eligibility": elig.strip(), "application": app.strip(),
                                    "file": fname, "source": source,
                                    "pdf_pages": [pdf_p], "printed_pages": [printed_p],
                                    "source_quality": row_quality,
                                }
                                schemes.append(cur_scheme)
                            elif cur_scheme is not None:
                                has_scheme_rows = True
                                if name.strip():
                                    cur_scheme["scheme_name"] += " " + re.sub(r"\s+", " ", name).strip()
                                if benefit:
                                    cur_scheme["benefit"] += ("\n" if cur_scheme["benefit"] else "") + benefit
                                if elig:
                                    cur_scheme["eligibility"] += ("\n" if cur_scheme["eligibility"] else "") + elig
                                if app:
                                    cur_scheme["application"] += ("\n" if cur_scheme["application"] else "") + app
                                if row_quality == "needs_review":
                                    cur_scheme["source_quality"] = "needs_review"
                                if pdf_p not in cur_scheme["pdf_pages"]:
                                    cur_scheme["pdf_pages"].append(pdf_p)
                                if printed_p not in cur_scheme["printed_pages"]:
                                    cur_scheme["printed_pages"].append(printed_p)
                        if has_scheme_rows:
                            continue
                        grid_fallback_text = "\n".join(
                            " | ".join(cell.strip() for cell in row if cell.strip())
                            for row in grid_rows
                        ).strip()

                    cur_scheme = None
                    page_text = grid_fallback_text or convert_kruti_chars_native(chars)
                    src_q = _source_quality(chars, page_text)
                    if _is_corrupted_unicode(page_text) and ocr_images and pdfium_doc is not None:
                        img = pdfium_doc[pdf_p - 1].render(scale=1.5).to_pil()
                        ocr_text = pytesseract.image_to_string(img, lang=ocr_languages).strip()
                        if ocr_text:
                            page_text = ocr_text
                            src_q = "needs_review" if _is_corrupted_unicode(ocr_text) else "ocr_eng_hin"
                    if not page_text.strip():
                        continue
                    is_index_page = fname.lower().startswith("myoj_1") and pdf_p in range(9, 15)
                    ctype = (
                        "helpline" if printed_p == 315
                        else "directory" if 312 <= printed_p <= 314 or is_index_page
                        else "nested_rate_table"
                        if grid_fallback_text and re.search(r"(%|प्रतिशत|लाख|करोड़|रू\.?|अनुदान|दर)", page_text)
                        else "policy_prose"
                    )
                    pid = f"{fname[:-4]}_p{printed_p}"
                    department = cur_dept["name"] if cur_dept else ctype
                    new_parents[pid] = {
                        "parent_id": pid, "source": fname,
                        "department": department,
                        "scheme_name": f"{ctype} (p.{printed_p})",
                        "pdf_pages": [pdf_p], "printed_pages": [printed_p],
                        "full_text": page_text, "source_quality": src_q,
                    }
                    prefix = f"{department} (पृष्ठ {printed_p}):"
                    for idx, ch in enumerate(_split_by_tokens(self.tokenizer, prefix, page_text, max_tokens, overlap_tokens)):
                        texts.append(ch)
                        metadatas.append({
                            "document_id": "meri_yojana", "volume": volume,
                            "source": source, "file": fname, "parent_id": pid,
                            "department": department, "domain": _domain_for_department(department),
                            "dept_sr": cur_dept["sr"] if cur_dept else 0,
                            "scheme_name": f"{ctype} (p.{printed_p})", "field": ctype,
                            "chunk_type": ctype, "pdf_page": pdf_p, "printed_page": printed_p,
                            "language": _language_for_text(ch),
                            "source_quality": src_q, "chunk_index": idx,
                        })
                        ids.append(stable_child_id(pid, ctype, idx))
        finally:
            if pdfium_doc is not None:
                pdfium_doc.close()

        for s in schemes:
            pid = s["parent_id"]
            display_name = s["scheme_name"] or (
                f"क्रमांक {s['serial'].rstrip('.')} (योजना का नाम स्रोत में रिक्त; समीक्षा आवश्यक)"
            )
            full_text = (
                f"विभाग: {s['department']}\nयोजना: {display_name}\n"
                f"लाभ: {s['benefit']}\nपात्रता: {s['eligibility']}\n"
                f"आवेदन एवं चयन: {s['application']}"
            ).strip()
            has_xref, ref_serials = _detect_cross_refs(s["application"] + " " + s["eligibility"])
            new_parents[pid] = {
                "parent_id": pid, "source": fname, "dept_sr": s["dept_sr"],
                "department": s["department"], "serial": s["serial"],
                "scheme_name": s["scheme_name"], "display_name": display_name,
                "benefit": s["benefit"],
                "eligibility": s["eligibility"], "application": s["application"],
                "pdf_pages": s["pdf_pages"], "printed_pages": s["printed_pages"],
                "has_cross_ref": has_xref, "cross_ref_serials": ref_serials,
                "full_text": full_text, "source_quality": s["source_quality"],
                "extraction_method": "pdf_table",
            }
            base_meta: dict[str, MetadataValue] = {
                "document_id": "meri_yojana", "volume": volume,
                "source": source, "file": fname, "parent_id": pid, "scheme_id": pid,
                "department": s["department"], "domain": _domain_for_department(s["department"]),
                "dept_sr": s["dept_sr"],
                "scheme_name": display_name, "serial": s["serial"],
                "chunk_type": "scheme_table",
                "pdf_page": s["pdf_pages"][0],
                "pdf_pages": ",".join(str(p) for p in s["pdf_pages"]),
                "printed_page": s["printed_pages"][0],
                "printed_pages": ",".join(str(p) for p in s["printed_pages"]),
                "has_cross_ref": has_xref, "source_quality": s["source_quality"],
            }
            identity = f"योजना: {s['department']} | {display_name}"
            for idx, ch in enumerate(_split_by_tokens(self.tokenizer, "", identity, max_tokens, overlap_tokens)):
                texts.append(ch)
                metadatas.append({
                    **base_meta,
                    "field": "scheme_identity",
                    "language": _language_for_text(ch),
                    "chunk_index": idx,
                })
                ids.append(stable_child_id(pid, "scheme_identity", idx))
            for field_key, field_label, val in (
                ("benefit", "लाभ", s["benefit"]),
                ("eligibility", "पात्रता", s["eligibility"]),
                ("application", "आवेदन", s["application"]),
            ):
                if not val.strip():
                    continue
                field_prefix = f"{display_name} ({field_label}):"
                if len(_encode_token_ids(self.tokenizer, field_prefix, add_special_tokens=True)) >= max_tokens:
                    field_prefix = f"योजना क्रमांक {s['serial']} ({field_label}):"
                for idx, ch in enumerate(_split_by_tokens(self.tokenizer, field_prefix, val, max_tokens, overlap_tokens)):
                    texts.append(ch)
                    metadatas.append({
                        **base_meta,
                        "field": field_key,
                        "language": _language_for_text(ch),
                        "chunk_index": idx,
                    })
                    ids.append(stable_child_id(pid, field_key, idx))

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
        if dept_sr is None:
            return []
        ref_serials = set(parent.get("cross_ref_serials") or [])
        source_text = " ".join(
            str(parent.get(field, "")) for field in ("application", "eligibility", "benefit")
        )
        normalized_source = re.sub(
            r"[^\w\u0900-\u097f]+", " ", source_text.casefold()
        ).strip()
        hits: list[dict[str, str]] = []
        for other in self._parents.values():
            if other.get("dept_sr") != dept_sr or other.get("parent_id") == parent.get("parent_id"):
                continue
            other_sr = normalize_serial(str(other.get("serial", "")))
            other_name = str(other.get("scheme_name", "")).strip()
            normalized_name = re.sub(
                r"[^\w\u0900-\u097f]+", " ", other_name.casefold()
            ).strip()
            serial_match = bool(ref_serials and other_sr in ref_serials)
            name_match = bool(
                len(normalized_name) >= 5 and normalized_name in normalized_source
            )
            if serial_match or name_match:
                hits.append({
                    "parent_id": str(other["parent_id"]),
                    "scheme_name": other_name,
                    "printed_pages": ",".join(str(p) for p in other.get("printed_pages", [])),
                    "full_text": str(other.get("full_text", "")),
                })
        return hits

    def reconstruct_parent(self, parent_id: str) -> dict | None:
        return self._parents.get(parent_id)

    def validate_index(
        self,
        expected_sources: Sequence[str] = (),
        *,
        max_tokens: int = DEFAULT_MAX_TOKENS,
    ) -> dict[str, object]:
        if self.count() == 0:
            raise ValueError("Cannot publish an empty RAG collection")
        token_limit = min(max_tokens, HARD_MAX_TOKENS)
        if token_limit <= 0:
            raise ValueError("max_tokens must be greater than zero")
        records = self._collection.get(include=["documents", "metadatas"])
        documents = records["documents"] or []
        metadatas = records["metadatas"] or []
        missing_parents = {
            str((metadata or {}).get("parent_id"))
            for metadata in metadatas
            if (metadata or {}).get("parent_id") not in self._parents
        }
        if missing_parents:
            raise ValueError(f"Indexed chunks reference missing parents: {len(missing_parents)}")
        if any(not text or not text.strip() for text in documents):
            raise ValueError("RAG collection contains an empty child chunk")
        oversized = [
            index
            for index, text in enumerate(documents)
            if len(self.tokenizer.encode(text, add_special_tokens=True, truncation=False))
            > token_limit
        ]
        if oversized:
            raise ValueError(
                f"RAG collection contains {len(oversized)} child chunks above "
                f"the configured {token_limit}-token limit"
            )
        indexed_sources = {str((metadata or {}).get("source")) for metadata in metadatas}
        missing_sources = set(expected_sources) - indexed_sources
        if missing_sources:
            raise ValueError(f"Expected source files were not indexed: {sorted(missing_sources)}")
        quality_counts: dict[str, int] = defaultdict(int)
        for parent in self._parents.values():
            quality_counts[str(parent.get("source_quality", "unknown"))] += 1
        scheme_parents = [
            parent for parent in self._parents.values()
            if parent.get("extraction_method") == "pdf_table"
        ]
        stats: dict[str, object] = {
            "chunks": len(documents),
            "parents": len(self._parents),
            "sources": len(indexed_sources),
            "scheme_parents": len(scheme_parents),
            "quality_counts": dict(quality_counts),
        }
        if self._index_departments:
            stats["index_audit"] = _audit_index_schemes(
                self._index_departments,
                scheme_parents,
            )
        return stats

    def format_context(
        self,
        results: Sequence[SearchResult],
        *,
        max_chars: int = 24000,
    ) -> str:
        """Assemble complete parent evidence with file, field, and printed-page citations."""
        sections: list[str] = []
        seen: set[str] = set()
        for result in results:
            parent_id = str(result.get("parent_id", ""))
            if not parent_id or parent_id in seen:
                continue
            seen.add(parent_id)
            parent = self._parents.get(parent_id, {})
            metadata = result.get("metadata", {})
            source = str(metadata.get("file") or metadata.get("source") or "unknown source")
            printed_pages = parent.get("printed_pages") or [metadata.get("printed_page", "unknown")]
            pdf_pages = parent.get("pdf_pages") or [metadata.get("pdf_page", "unknown")]
            fields = ", ".join(result.get("matched_fields", [])) or str(metadata.get("field", ""))
            quality = str(parent.get("source_quality") or metadata.get("source_quality") or "unknown")
            evidence = str(parent.get("full_text") or result.get("parent_text") or result.get("text", ""))
            if not evidence:
                continue
            section = (
                f"[{source}; PDF page(s) {', '.join(map(str, pdf_pages))}; "
                f"printed page(s) {', '.join(map(str, printed_pages))}; "
                f"matched field(s): {fields}; extraction quality: {quality}]\n"
                f"{evidence}"
            )
            if len("\n\n".join(sections + [section])) > max_chars:
                break
            sections.append(section)
            for related in result.get("cross_refs", []):
                related_id = related.get("parent_id", "")
                if not related_id or related_id in seen:
                    continue
                related_parent = self._parents.get(related_id, {})
                related_text = str(related.get("full_text") or related_parent.get("full_text", ""))
                if not related_text:
                    continue
                related_section = (
                    f"[Explicit cross-reference: {related.get('scheme_name', 'related scheme')}; "
                    f"printed page(s) {related.get('printed_pages', 'unknown')}]\n{related_text}"
                )
                if len("\n\n".join(sections + [related_section])) > max_chars:
                    break
                seen.add(related_id)
                sections.append(related_section)
        return "\n\n".join(sections)

    def search(
        self,
        query: str,
        *,
        limit: int = 5,
        where: Mapping[str, MetadataValue] | None = None,
        hybrid: bool = True,
        bm25_weight: float = BM25_WEIGHT,
        dense_weight: float = DENSE_WEIGHT,
        rrf_k: int = RRF_K,
        candidate_count: int = 40,
        mode: str | None = None,
        transliterate_hinglish: bool = True,
        dedupe_parents: bool = True,
    ) -> list[SearchResult]:
        if not query.strip():
            raise ValueError("query must not be empty")
        if limit <= 0:
            raise ValueError("limit must be greater than zero")
        retrieval_mode = mode or ("hybrid" if hybrid else "dense")
        if retrieval_mode not in {"dense", "bm25", "hybrid"}:
            raise ValueError("mode must be one of: dense, bm25, hybrid")
        if candidate_count <= 0 or rrf_k <= 0:
            raise ValueError("candidate_count and rrf_k must be greater than zero")
        if dense_weight < 0 or bm25_weight < 0:
            raise ValueError("retrieval weights must not be negative")

        q_clean = query.strip()
        q_deva = transliterate_hinglish_query(q_clean) if transliterate_hinglish else q_clean
        q_dense = f"{q_clean} | {q_deva}" if q_deva != q_clean else q_clean
        if self.count() == 0:
            return []
        understanding = understand_query(q_clean, self._parents)
        fetch_count = min(candidate_count, self.count())
        candidates: dict[str, dict] = {}
        channel_scores: dict[str, float] = defaultdict(float)

        def add_candidate(
            item_id: str,
            document: str,
            metadata: Mapping[str, MetadataValue] | None,
            *,
            channel: str,
            rank: int,
            score: float,
        ) -> None:
            meta = dict(metadata or {})
            parent_id = str(meta.get("parent_id", item_id)) if dedupe_parents else item_id
            item = candidates.setdefault(
                parent_id,
                {
                    "id": item_id,
                    "document": document,
                    "metadata": meta,
                    "fields": set(),
                    "chunk_ids": set(),
                    "dense_score": score if channel == "dense" else 0.0,
                },
            )
            field = meta.get("field")
            if isinstance(field, str) and field:
                item["fields"].add(field)
            item["chunk_ids"].add(item_id)
            if channel == "dense" and item["dense_score"] == 0.0:
                item["dense_score"] = score
            if channel == "dense":
                channel_key = f"dense:{parent_id}"
            elif channel == "bm25":
                channel_key = f"bm25:{parent_id}"
            else:
                channel_key = f"{channel}:{parent_id}"
            if channel_key not in channel_scores:
                channel_scores[channel_key] = score
                if retrieval_mode == "hybrid":
                    weight = dense_weight if channel == "dense" else bm25_weight
                    item["rrf_score"] = item.get("rrf_score", 0.0) + weight / (rrf_k + rank)
                else:
                    item["mode_score"] = score

        if retrieval_mode in {"dense", "hybrid"}:
            query_embedding = self._model.encode(
                q_dense, normalize_embeddings=True, show_progress_bar=False
            )
            query_arguments: dict = {
                "query_embeddings": [query_embedding.tolist()],
                "n_results": fetch_count,
                "include": ["documents", "metadatas", "distances"],
            }
            if where is not None:
                query_arguments["where"] = dict(where)
            dense_hits = self._collection.query(**query_arguments)
            dense_ids = dense_hits["ids"][0]
            dense_docs = dense_hits["documents"][0]
            dense_metas = dense_hits["metadatas"][0]
            dense_scores = dense_hits["distances"][0]
            for rank, (item_id, doc, meta, distance) in enumerate(
                zip(dense_ids, dense_docs, dense_metas, dense_scores), start=1
            ):
                add_candidate(
                    item_id,
                    doc,
                    meta,
                    channel="dense",
                    rank=rank,
                    score=1.0 - float(distance),
                )

        if retrieval_mode in {"bm25", "hybrid"}:
            self._ensure_bm25()
            if self._bm25 is not None:
                scores = self._bm25.get_scores(_tokenize_bm25(q_dense))
                eligible = [
                    idx
                    for idx, metadata in enumerate(self._bm25_metas)
                    if where is None or all(metadata.get(key) == value for key, value in where.items())
                ]
                order = sorted(eligible, key=lambda idx: scores[idx], reverse=True)
                seen_bm25: set[str] = set()
                rank = 0
                for idx in order:
                    if scores[idx] <= 0:
                        break
                    item_id = self._bm25_ids[idx]
                    meta = self._bm25_metas[idx]
                    key = str(meta.get("parent_id", item_id)) if dedupe_parents else item_id
                    if dedupe_parents and key in seen_bm25:
                        if key in candidates:
                            field = meta.get("field")
                            if isinstance(field, str) and field:
                                candidates[key]["fields"].add(field)
                            candidates[key]["chunk_ids"].add(item_id)
                        continue
                    seen_bm25.add(key)
                    rank += 1
                    add_candidate(
                        item_id,
                        self._bm25_docs[idx],
                        meta,
                        channel="bm25",
                        rank=rank,
                        score=float(scores[idx]),
                    )
                    if rank >= fetch_count:
                        break

        ranked = sorted(
            candidates.items(),
            key=lambda pair: pair[1].get(
                "rrf_score" if retrieval_mode == "hybrid" else "mode_score",
                0.0,
            ),
            reverse=True,
        )
        results: list[SearchResult] = []
        for parent_id, item in ranked:
            parent = self._parents.get(parent_id, {})
            results.append({
                "id": item["id"],
                "parent_id": parent_id,
                "text": item["document"],
                "parent_text": str(parent.get("full_text", item["document"])),
                "metadata": item["metadata"],
                "score": float(item.get("rrf_score" if retrieval_mode == "hybrid" else "mode_score", 0.0)),
                "dense_score": float(item.get("dense_score", 0.0)),
                "matched_fields": sorted(item["fields"]),
                "matched_chunk_ids": sorted(item["chunk_ids"]),
                "query_understanding": understanding,
                "cross_refs": self._resolve_cross_refs(parent) if parent else [],
            })

        if self.reranker is not None and results:
            rerank_count = min(20, len(results))
            reranked = list(self.reranker(q_clean, results[:rerank_count]))
            results = reranked + results[rerank_count:]
        return results[:limit]
