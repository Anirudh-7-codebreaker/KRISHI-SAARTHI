# RAG Extraction, Chunking & Retrieval Plan — `myoj_1.pdf` & `myoj_2.pdf` ("मेरी योजना")

> **Status:** This plan records the earlier extraction analysis. Implementation is now underway in the existing RAG module. Ingestion builds a separate staging collection and switches the active manifest only after validation; an existing collection is never deleted.
>
> **Evaluation caveat:** The earlier 40-query benchmark table below has no corresponding query/ground-truth file or evaluation script in the repository, so those figures are historical and are not independently reproducible from the checked-in workspace.

---

## 1. Verification of Stated Assumptions

| Assumption | Status | Measured Finding |
|---|---|---|
| One book "मेरी योजना" (Uttarakhand govt. schemes), 159 + 158 landscape pages | **Confirmed** | `myoj_1.pdf`: 159 pages (`808.0 × 612.1 pt`), printed pp. **1–159**. `myoj_2.pdf`: 158 pages (`808.0 × 612.1 pt`), printed pp. **160–317** (`printed_page = pdf_page + 159`). Total: **317 pages**. |
| Most Hindi text is legacy Kruti Dev font; convert only Kruti Dev chars | **Confirmed (+ critical catch)** | Kruti Dev fonts appear on **all 317 pages**. English/Unicode fonts (`Calibri`, `Times`, `Arial`, `Helvetica`, `SymbolMT`, `Mangal`, `NirmalaUI`) are mixed in. **Critical bug found:** `krutidev_unicode.is_kruti_font()` only recognizes **`Kruti Dev 010`** and returns `False` for **`Kruti Dev 016`** (74+ pages) and **`Kruti Dev 013`** (11+ pages). We must match `'kruti' in fontname.lower() or 'krdev' in fontname.lower()`. |
| `krutidev-unicode` + `pdfplumber` in native order; check `"+"` → `"$"` | **Confirmed (refined)** | Native PDF char order avoids x-sort matra scrambling. **Confirmed `$`/`+` bug:** in **`Kruti Dev 016`** (e.g., `myoj_1.pdf` p. 158–159), the PDF stores **`+`** as ASCII **`$`** (`k[k $ :-` = `लाख + रु.`), while `kruti_to_unicode('+')` emits nukta (`़`). Fix: map `$` → literal `+` only inside `Kruti Dev 016` runs before conversion. |
| Mostly 5-column scheme tables; rows cross pages | **Confirmed** | 221/248 body pages have a clean 5-column rect-bordered grid (`क्र.`, `योजना का नाम`, `लाभ`, `पात्रता/लाभार्थी`, `आवेदन प्रक्रिया एवं चयन प्रक्रिया`). Rows split across pages with blank serial no./name (e.g., `myoj_1.pdf` p. 16→17, `myoj_2.pdf` p. 91). **Cross-scheme references** are common (e.g., rows 2–7 in Samaj Kalyan say *"वृद्धावस्था पेंशन के समान आवेदन प्रक्रिया..."*). |
| Policy prose, nested rate tables, index, dept dividers w/ photos, scanned messages, diagonal watermark | **Confirmed (refined)** | Index: `myoj_1.pdf` pp. 9–14 (**55 departments**). Nested rate tables exist (e.g., `myoj_1.pdf` pp. 158–159, `myoj_2.pdf` p. 1). Scanned messages: `myoj_1.pdf` pp. 5, 6, 8 and `myoj_2.pdf` p. 152. **Diagonal watermark** (`PROGRAMME IMPLEMENTATION DEPARTMENT`) is vector/image-based, **not text** (`rot=0` on all 317 pages), so it does **not** pollute text extraction. |

---

## 2. Full Page-Type Analysis (317 Pages)

### `myoj_1.pdf` (159 pages, printed pp. 1–159)
| Page Type | Count | PDF (= Printed) Pages | Extraction Strategy |
|---|---:|---|---|
| Cover (Unicode Devanagari + photos) | 1 | `1` | Skip / minimal metadata |
| Front matter (Kruti Dev text + photos) | 4 | `2, 3, 4, 7` | Kruti Dev text |
| Scanned message pages (image-only, len < 20) | 3 | `5, 6, 8` | Tesseract `eng+hin` OCR (`chunk_type="ocr_message"`) |
| Index (`अनुक्रमणिका`, 55 depts) | 6 | `9–14` | Table extraction → dept map & count validation |
| Dept dividers (low text + photos) | 24 | `15, 22, 37, 41, 48, 51, 57, 62, 66, 71, 73, 79, 89, 98, 100, 102, 114, 117, 120, 123, 126, 144, 146, 148` | Track `current_department`; skip photos |
| Dept dividers w/ photo captions (100–240 chars) | 4 | `31, 83, 94, 107` | Track `current_department` (verified p. 31, 83 visually) |
| Scheme table pages (`rects ≥ 20`) | 114 | `16–21, 23–30, 32–36, 38–40, 42–47, 49–50, 52–56, 58–61, 63–65, 67–70, 72, 74–78, 80–82, 84–88, 90–93, 95–97, 99, 101, 103–106, 108–113, 115–116, 118–119, 121–122, 124–125, 127–143, 145, 147, 149–156` | Rect-grid 5-col extractor + cross-page stitch |
| Annexures / MSME policy & nested tables | 3 | `157` (corrupted Unicode), `158–159` (`Kruti Dev 016`) | **OCR fallback for p. 157**; nested table parser + `$`→`+` fix for pp. 158–159 |

### `myoj_2.pdf` (158 pages, printed pp. 160–317)
| Page Type | Count | PDF Pages | Printed Pages | Extraction Strategy |
|---|---:|---|---|---|
| Scheme table pages (incl. nested rate tables + directory pp. 312–314 + helplines p. 315) | 125 | `1–2, 4, 6–13, 15–16, 18, 20–21, 23–26, 28–30, 32–49, 51–63, 65–67, 69–73, 75–77, 79–80, 82–83, 85–89, 91–96, 98, 100, 102, 104–105, 107–109, 111–119, 121–128, 130, 132, 134–136, 138–139, 141, 143–150, 153–156` | `160–315` (subset) | Rect-grid 5-col extractor; directory & helpline tables tagged separately |
| Dept dividers (low text + photos) | 24 | `3, 14, 17, 19, 22, 27, 50, 64, 68, 74, 78, 81, 84, 97, 101, 103, 110, 120, 129, 131, 133, 137, 140, 151` | +159 | Track `current_department` |
| Dept dividers w/ photo captions / mixed | 6 | `5, 31, 90, 99, 106, 142` | +159 | Track `current_department` (verified p. 5) |
| Scanned closing note (image-only) | 1 | `152` | `311` | Tesseract `eng+hin` OCR (mentions ~400 schemes in book) |
| Back cover / full-page image | 2 | `157, 158` | `316, 317` | Skip (state symbols graphic) |

---

## 3. Extraction & Conversion Verification (19 Varied Pages + Full Index Check)

- **Tested 19 varied pages directly** across both files (`myoj_1.pdf`: 1, 3, 9, 12, 14, 15, 16, 17, 55, 157, 158; `myoj_2.pdf`: 1, 2, 14, 40, 80, 120, 153, 156) and **visually inspected rendered PNGs** for `myoj_1` pp. 1, 5, 6, 8, 9, 15, 16, 17, 31, 157, 158 and `myoj_2` pp. 1, 152, 158.
- **Why default `pdfplumber.find_tables()` failed on scheme tables:** On `myoj_1.pdf` p. 16, default `find_tables()` split the 5-column table into **12 columns across 6 sub-tables** (`[(645.6, 35, 12), ...]`), yielding only 3/18 Samaj Kalyan schemes.
- **Fix verified:** Detect thin filled `page.rects` (`w<3` & summed `h>150` for vertical column borders; `h<3` & summed `w>250` for horizontal row borders), and never filter a row as a header if it starts with a serial number or has `len ≥ 150` (fixes dropping rows 2–7 whose text repeats `"आवेदन प्रक्रिया"` and `"चयन प्रक्रिया"`).
- **Index verification (55 departments, printed pp. 15–309):**
  - Sum of numbered items in index (`myoj_1.pdf` pp. 9–14): **357**
  - Extracted schemes (rect-grid v3): **385** (consistent with secretary's note on p. 311: *"लगभग 400 योजनाओं/नीतियों/कार्यक्रमों"*)
  - **Exact dept count match: 40 / 55 departments**
  - Remaining 15 mismatches are mostly sub-schemes/numbered course rows (e.g., `d12` 16 vs 11, `d14` 11 vs 5) or **missing/blank names in source PDF** (e.g., `d01` row 4 *तीलू रौतेली पेंशन योजना* has a blank name cell in `myoj_1.pdf` pp. 16–17 and merged into row 3).
- **Corrupted Unicode Devanagari caught on `myoj_1.pdf` p. 157 (`अनुलग्नक-1`):**
  - Native `Mangal`/`NirmalaUI` text extraction produces corrupted glyphs (`पिथौरागढ़` → `जिथौरागढ़`, `चम्पावत` → `चंिावत`, `पौड़ी` → `िौडी`, `टिहरी` → `जिहरी`).
  - **Tesseract `eng+hin` OCR** on the rendered page recovered correct place names (`पिथौरागढ़`, `चंपावत`, `अल्मोड़ा`, `पौड़ी गढ़वाल`, `टिहरी गढ़वाल`, `कोटद्वार`, `ढालवाला`, `मुनि की रेती`, `तपोवन`), though with occasional noise (`Gigi fonds` for `दुगड्डा विकासखंड`).
- **Tesseract `eng+hin` OCR on scanned message `myoj_1.pdf` p. 5:** Extracted 1,735 chars; readable gist but noticeable OCR errors (`सुष्ययमंजी`, `swrrares`, `waft`). Tag as `ocr_message` and keep out of scheme-table scoring or down-weight.

---

## 4. Chunking Strategy Comparison & 40-Query Retrieval Benchmark

**Reproduced baseline smoke check (current workspace):** The existing pipeline extracted 5,342 chunks from both PDFs in 322.4 seconds. Of the three language examples in the user-provided task (all targeting PMFBY), the old hybrid retrieval returned PMFBY at ranks 4, 1, and outside the top five for Hindi, English, and Hinglish respectively: smoke Recall@5 **66.7%**, MRR **0.417**. This is a three-query smoke check, not a replacement for the missing 40-query benchmark. The run also emitted a 163-token MiniLM sequence warning, confirming that some chunks exceeded the model limit.

Evaluated on all **385 extracted schemes** with **40 verified queries** (**15 Hindi**, **13 English**, **12 Hinglish**), each mapped to ground-truth scheme IDs (40/40 targets verified present).
Embedding model tested: `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` (cached locally; **`max_seq_length = 128` tokens**).
BM25 tested: `rank-bm25` (`BM25Okapi`, Devanagari + Latin word regex `[\w\u0900-\u097F]+`).
Hybrid tested: Reciprocal Rank Fusion (RRF, `k=60`, equal weight) mapped to deduplicated parent scheme IDs.

| Strategy | Chunks | Median tok | p95 tok | >128 tok (truncated!) | Dense R@5 / MRR | BM25 R@5 / MRR | Hybrid RRF R@5 / MRR |
|---|---:|---:|---:|---:|---|---|---|
| **A: Fixed 1000 chars / 150 overlap** *(current `sementic.py` baseline)* | 745 | 248 | 313 | **81.5%** | 65.0% / 0.553 | 50.0% / 0.372 | 75.0% / 0.570 |
| **B: Scheme-level** (1 chunk/scheme, cross-page merged) | 385 | 302 | 826 | **92.5%** | 72.5% / 0.605 | 55.0% / 0.373 | **82.5%** / 0.614 |
| **C: Parent-child (raw fields)** (dept+scheme header + 1 chunk per field) | 1,535 | 77 | 367 | **31.8%** | 75.0% / 0.667 | 55.0% / 0.446 | 77.5% / 0.638 |
| **D: Parent-child (token-aware ≤110 tok)** (sentence-split, ~12-tok overlap, prefix repeated) | 2,692 | 77 | 135 | **6.1%** | **80.0% / 0.709** | 60.0% / 0.421 | **82.5%** / 0.621 |

### Breakdown by Language — Strategy D (best overall) vs Baseline A

| Mode | Overall R@5 / MRR | Hindi (15) R@5 / MRR | English (13) R@5 / MRR | Hinglish (12) R@5 / MRR |
|---|---|---|---|---|
| **A — Dense** (baseline) | 65.0% / 0.553 | 73.3% / 0.569 | 76.9% / 0.723 | 41.7% / 0.352 |
| **D — Dense** | **80.0% / 0.709** | **93.3% / 0.856** | **92.3% / 0.821** | 50.0% / 0.404 |
| **D — BM25** | 60.0% / 0.421 | 86.7% / 0.744 | 30.8% / 0.173 | 58.3% / 0.284 |
| **D — Hybrid RRF (1:1)** | **82.5% / 0.621** | **93.3% / 0.817** | 84.6% / 0.549 | **66.7% / 0.456** |

**Key measured insights:**
1. **Token-aware parent-child (D) beats baseline (A) massively**: **+15.0 pts R@5** and **+0.156 MRR** overall; **+20.0 pts R@5 / +0.287 MRR on Hindi**; **+15.4 pts R@5 on English**.
2. **81.5% of baseline chunks and 92.5% of scheme-level chunks exceed MiniLM's 128-token cap** and are silently truncated (losing eligibility, amounts, and application portals!).
3. **Why Hybrid RRF (equal weight) hurt English MRR** (`0.821 → 0.549`): BM25 gets only **30.8% R@5** on English queries against Hindi text. Equal-weight RRF lets noisy BM25 ranks drag down strong dense English hits. **Fix:** use **weighted RRF** (e.g., `w_dense = 1.0, w_bm25 = 0.35`) — especially helpful for **Hinglish** where BM25 lifted R@5 from **50.0% → 66.7%** via shared acronyms/numbers (`1905`, `CM`, `SC`, `PM`, `UKPSC`).
4. **Remaining 6.1% >128-tok chunks in D** occurred on unpunctuated bullet lists. Adding a hard word-level fallback inside `split_tokens()` brings `>128 tok` to **0.0%**.

---

## 5. Embedding Models, Hybrid Search & Reranking

| Component | Tested? | Result / Notes |
|---|---|---|
| `paraphrase-multilingual-MiniLM-L12-v2` (384-dim, 128 tok max) | **Tested** | Cached locally; loaded in 7.8s; **93.3% Hindi / 92.3% English R@5** with Strategy D, weak on Romanized Hinglish (**50.0% R@5**). |
| `BM25Okapi` (`rank-bm25`) | **Tested** | Strong on Hindi (**86.7% R@5**) and exact acronyms/numbers in Hinglish (**58.3%**); weak on pure English (**30.8%**). |
| Equal-weight Hybrid RRF (`k=60`) | **Tested** | Best overall R@5 (**82.5%**) and best Hinglish (**66.7%**), but hurts English MRR unless down-weighted (`w_bm25=0.3–0.4`). |
| `BAAI/bge-m3` (1024-dim, 8192 tok max, dense+sparse) | **Untested** | Not cached locally (~2.2 GB download; much slower CPU indexing than MiniLM). Recommended next test once approved, because it removes the 128-token truncation limit and typically improves cross-lingual/Hinglish recall. |
| Cross-encoder reranker (e.g., `BAAI/bge-reranker-v2-m3`) | **Untested** | Not cached locally (~2.2 GB). Test on top-20 candidates only if MRR stays below target after weighted RRF + `bge-m3`. |

---

## 6. Recommended Chunk ID & Metadata Schema

**Architecture:** Parent-child retrieval.
- **Child chunks** are embedded & stored in ChromaDB (`krishi_knowledge_v2`).
- **Parent schemes** (full stitched record: all fields + cross-page ranges + cross-reference note) are stored in a companion JSON/SQLite store keyed by `parent_id` so the LLM always receives the **complete scheme details and exact page number(s)** upon retrieval.

**Stable IDs (idempotent re-ingestion):**
- Parent ID: `d{dept_sr:02d}_s{serial_num}_p{first_printed_page}` (e.g., `d01_s1_p16`)
- Child ID: `{parent_id}:{field}:{part_idx}` (e.g., `d01_s1_p16:eligibility:0`) — hash fallback only for non-table prose/OCR chunks (`sha256(f"{file}:{pdf_page}:{chunk_type}:{part_idx}")`).

**ChromaDB Metadata per Child Chunk:**
```json
{
  "parent_id": "d01_s1_p16",
  "source": "myoj_1.pdf",
  "department": "समाज कल्याण विभाग",
  "dept_sr": 1,
  "scheme_name": "वृद्धावस्था पेंशन",
  "serial": "1.",
  "field": "eligibility",
  "chunk_type": "scheme_table",
  "pdf_page": 16,
  "pdf_pages": "16",
  "printed_page": 16,
  "printed_pages": "16",
  "has_cross_ref": false,
  "source_quality": "kruti_clean"
}
```
Allowed `chunk_type` values: `scheme_table`, `nested_rate_table`, `policy_prose`, `directory`, `helpline`, `ocr_message`, `ocr_fallback`.
Allowed `source_quality` values: `kruti_clean`, `ocr_eng_hin`, `unicode_verified`, `needs_review`.

---

## 7. 3 Sample Chunks (Verbatim Extracted Hindi)

### Sample 1 — Complete scheme field chunk (`myoj_1.pdf`, PDF p. 16, Printed p. 16)
```text
[d01_s1_p16:eligibility:0]
योजना: समाज कल्याण विभाग | वृद्धावस्था पेंशन (पात्रता):
60 वर्ष या उससे अधिक आयु के ऐसे बुजुर्ग (पति-पत्नी दोनों) जिनके परिवार की मासिक आय रू. 4000/- से कम अथवा बी0पी0एल0 श्रेणी के हों। कोई अन्य पेंशन मिलने पर आवेदक को इस पेंशन का लाभ अनुमन्य नहीं है।
```
*(Benefit field on same parent: `प्रतिमाह रू0 1,500/- पेंशन प्रदान की जाती है।` Portals: `ssp.uk.gov.in`, `https://eservices.uk.gov.in/`.)*

### Sample 2 — Cross-scheme reference (`myoj_1.pdf`, PDF p. 17, Printed p. 17)
```text
[d01_s6_p17:application:0]
योजना: समाज कल्याण विभाग | किसान पेंशन (आवेदन):
वृद्धावस्था पेंशन के समान आवेदन प्रक्रिया, चयन प्रक्रिया एवं दस्तावेज समान होंगे परंतु उक्त दस्तावेजों के साथ खतौनी की नकल की प्रमाणित प्रति, स्थायी निवास प्रमाण पत्र, रू0 10/- के स्टॉम्प पेपर पर स्वयं की भूमि पर खेती करने तथा 02 हे0 अथवा 02 हे0 से कम...
```
*(Note: `has_cross_ref: true` — signals the retriever/UI to also attach parent `d01_s1_p16`.)*

### Sample 3 — `myoj_2.pdf` offset mapping (`myoj_2.pdf`, PDF p. 91, Printed p. 250)
```text
[d39_s1_p250:benefit:0]
योजना: वन विभाग | महिला नर्सरी (लाभ):
महिला समूह को नर्सरी स्थापित करने हेतु प्रजातिवार बीज सिल्वाहिल अथवा सिल्वासाल से उच्च गुणवत्ता के बीज प्राप्त कर सम्बन्धित महिला समूहों को उपलब्ध कराये जाते हैं तथा नर्सरी में उपयोग में आने वाले संसाधनों को भी निर्धारित अनुदान धनराशि देकर उपलब्ध...
```
*(Metadata preserves both `pdf_page: 91` and `printed_page: 250`.)*

---

## 8. Known Failures & Limitations (Honest Report)

1. **Missing scheme name in original PDF (`myoj_1.pdf` pp. 16–17, row 4):** *तीलू रौतेली पेंशन योजना* has a blank name cell in the source PDF itself, causing it to merge into row 3 (*दिव्यांग पेंशन*). **Do not invent it silently**; flag `needs_review` or cross-link explicitly from the index.
2. **15/55 department count mismatches** (mostly sub-schemes/numbered courses inside `d12`, `d14`, or multi-row headers/merged cells). Needs per-department spot-checking before final production sign-off.
3. **Corrupted ToUnicode font on `myoj_1.pdf` p. 157** (`अनुलग्नक-1`): requires OCR fallback (`eng+hin`); OCR itself still had minor noise (`Gigi fonds` for `दुगड्डा विकासखंड`).
4. **Scanned message OCR noise** (`myoj_1.pdf` pp. 5, 6, 8; `myoj_2.pdf` p. 152): Tesseract `eng+hin` gives usable gist with Devanagari typos; no visual interpretation of photos/diagrams.
5. **Stray matra artifacts** in occasional cells (e.g., lone leading `ं` in `d39_s1_p250` application cell).
6. **Hinglish gap with MiniLM (50.0% dense R@5 / 66.7% hybrid R@5):** Romanized Hindi is weakly aligned with Devanagari in MiniLM.
7. **27 non-grid body pages** (e.g., nested/unusual layouts) still need a dedicated fallback parser so nothing is dropped.
8. **Git & repo hygiene:** `fastapi_try\src\chat\prompt.py` currently has an **existing merge conflict** (untouched). `fastapi_try\.gitignore` already excludes `src/rag/chroma_db/`, `src/rag/documents/`, and `src/rag/tessdata/`.

---

## 9. Implementation Status

The user has authorized implementation. The previous “awaiting approval” checklist is superseded. See `docs/implementation_report.md` for the final implementation status, reproducible commands, measurements, deployment notes, and remaining evaluation limitations.
