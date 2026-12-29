from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from .sementic import (
    HARD_MAX_TOKENS,
    SemanticSearch,
    _detect_cross_refs,
    _printed_page_offset,
    _split_by_tokens,
    convert_kruti_chars_native,
    is_any_kruti_font,
    is_table_header_row,
    looks_like_serial,
    transliterate_hinglish_query,
)


class RagPipelineTests(unittest.TestCase):
    def test_kruti_font_detection_all_variants(self) -> None:
        self.assertTrue(is_any_kruti_font("AURPBT+Kruti Dev 010"))
        self.assertTrue(is_any_kruti_font("BCEAEE+Kruti Dev 016"))
        self.assertTrue(is_any_kruti_font("BCECEE+Kruti Dev 013"))
        self.assertFalse(is_any_kruti_font("BCDEEE+Calibri"))
        self.assertFalse(is_any_kruti_font("TimesNewRomanPSMT"))

    def test_kruti_016_dollar_to_plus(self) -> None:
        chars = [
            {"text": "k", "fontname": "AZWLIF+Kruti Dev 016", "top": 10},
            {"text": "[", "fontname": "AZWLIF+Kruti Dev 016", "top": 10},
            {"text": "k", "fontname": "AZWLIF+Kruti Dev 016", "top": 10},
            {"text": " ", "fontname": "AZWLIF+Kruti Dev 016", "top": 10},
            {"text": "$", "fontname": "AZWLIF+Kruti Dev 016", "top": 10},
            {"text": " ", "fontname": "AZWLIF+Kruti Dev 016", "top": 10},
        ]
        out = convert_kruti_chars_native(chars)
        self.assertIn("+", out)
        self.assertNotIn("$", out)

    def test_serial_and_header_detection(self) -> None:
        self.assertTrue(looks_like_serial("1."))
        self.assertTrue(looks_like_serial("1ण्"))
        self.assertTrue(looks_like_serial("(12)"))
        self.assertFalse(looks_like_serial("वृद्धावस्था"))
        # Must NOT drop real scheme rows mentioning आवेदन प्रक्रिया & चयन प्रक्रिया
        long_row = ["2.", "निराश्रित विधवा पेंशन", "रू0 1500/-", "विधवा महिला", "वृद्धावस्था पेंशन के समान आवेदन प्रक्रिया, चयन प्रक्रिया एवं दस्तावेज समान होंगे परंतु पति का मृत्यु प्रमाण पत्र भी देना होगा। " * 2]
        self.assertFalse(is_table_header_row(long_row))
        self.assertTrue(is_table_header_row(["क्र.", "योजना का नाम", "लाभ", "पात्रता/लाभार्थी", "आवेदन प्रक्रिया एवं चयन प्रक्रिया"]))

    def test_printed_page_offset(self) -> None:
        self.assertEqual(_printed_page_offset("myoj_1.pdf"), 0)
        self.assertEqual(_printed_page_offset("myoj_2.pdf"), 159)

    def test_cross_ref_detection(self) -> None:
        has_ref, refs = _detect_cross_refs("वृद्धावस्था पेंशन के समान आवेदन प्रक्रिया होगी।")
        self.assertTrue(has_ref)
        self.assertEqual(refs, [])
        has_ref2, refs2 = _detect_cross_refs("क्रमांक-12 में उल्लिखित आवेदन प्रक्रिया समान होगी।")
        self.assertTrue(has_ref2)
        self.assertEqual(refs2, ["12"])

    def test_transliterate_hinglish_preserves_acronyms_and_deva(self) -> None:
        self.assertEqual(transliterate_hinglish_query("वृद्धावस्था पेंशन"), "वृद्धावस्था पेंशन")
        out = transliterate_hinglish_query("CM helpline 1905 kisan yojana")
        self.assertIn("CM", out)
        self.assertIn("1905", out)
        self.assertTrue(any("\u0900" <= c <= "\u097F" for c in out))

    def test_hindi_token_limit_and_idempotency(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            db = SemanticSearch(persist_directory=Path(tmp) / "db", collection_name="test_v2")
            long_hindi = (
                "उत्तराखण्ड राज्य में निवासरत वरिष्ठ नागरिकों को प्रतिमाह पन्द्रह सौ रुपये की पेंशन "
                "सीधे आधार लिंक्ड बैंक खाते में भेजी जाती है तथा आवेदन हेतु स्थायी निवास प्रमाण पत्र "
                "आधार कार्ड आय प्रमाण पत्र एवं पासपोर्ट आकार फोटो अनिवार्य हैं। " * 8
            )
            chunks = _split_by_tokens(db.tokenizer, "वृद्धावस्था पेंशन (पात्रता):", long_hindi, max_tokens=110, overlap_tokens=12)
            self.assertGreater(len(chunks), 1)
            for ch in chunks:
                toks = len(db.tokenizer.encode(ch, add_special_tokens=True, truncation=False))
                self.assertLessEqual(toks, HARD_MAX_TOKENS)
                self.assertTrue(ch.startswith("वृद्धावस्था पेंशन (पात्रता):"))

            # Idempotent upsert + stale delete
            db.add_texts(["प्रथम योजना विवरण", "द्वितीय योजना विवरण"], metadatas=[{"source": "s1"}, {"source": "s1"}], ids=["a", "b"])
            self.assertEqual(db.count(), 2)
            db.add_texts(["प्रथम योजना अद्यतन"], metadatas=[{"source": "s1"}], ids=["a"])
            db._collection.delete(ids=["b"])
            self.assertEqual(db.count(), 1)
            res = db.search("प्रथम योजना", limit=1, hybrid=False)
            self.assertEqual(len(res), 1)
            self.assertIn("अद्यतन", res[0]["text"])


if __name__ == "__main__":
    unittest.main()

