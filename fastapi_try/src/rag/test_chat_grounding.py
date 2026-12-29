from __future__ import annotations

import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from src.ai import gemini 


from src.chat import controller


class FakeGeminiModels:
    def __init__(self):
        self.contents = None

    def generate_content(self, *, model, contents, config=None):
        self.contents = contents
        return SimpleNamespace(text=f"answer from {model}")


class FakeRagSearch:
    _parents = {}

    def __init__(self):
        self.query = None
        self.mode = None

    def search(self, query, *, limit, mode):
        self.query = query
        self.mode = mode
        return [{"parent_id": "scheme-1"}]

    def format_context(self, results):
        return "myoj_2.pdf; printed p. 190\nScheme source evidence."


class ChatGroundingTests(unittest.TestCase):
    def test_chat_retrieval_returns_context_for_scheme_acronym(self):
        fake_search = FakeRagSearch()
        with patch.object(controller, "_get_rag_search", return_value=fake_search):
            with patch.dict(os.environ, {"RAG_ENABLED": "true", "RAG_RETRIEVAL_MODE": "hybrid"}):
                context, handbook_query = controller._retrieve_handbook_context(
                    "How can I apply for PMFBY?"
                )

        self.assertTrue(handbook_query)
        self.assertIn("printed p. 190", context)
        self.assertEqual(fake_search.query, "How can I apply for PMFBY?")
        self.assertEqual(fake_search.mode, "hybrid")

    def test_gemini_receives_source_context_and_citation_rules(self):
        fake_models = FakeGeminiModels()
        fake_client = SimpleNamespace(models=fake_models)
        with patch.object(gemini, "client", fake_client):
            answer = gemini.generate_response(
                "Krishi Saarthi system prompt",
                "PMFBY eligibility?",
                rag_context="myoj_2.pdf; printed p. 190\nEligibility evidence.",
                handbook_query=True,
            )

        self.assertEqual(answer, "answer from gemini-2.5-flash")
        self.assertIn("Eligibility evidence.", fake_models.contents)
        self.assertIn("printed page", fake_models.contents)
        self.assertIn("Never invent", fake_models.contents)

    def test_missing_handbook_context_is_explicit_in_prompt(self):
        fake_models = FakeGeminiModels()
        fake_client = SimpleNamespace(models=fake_models)
        with patch.object(gemini, "client", fake_client):
            gemini.generate_response(
                "Krishi Saarthi system prompt",
                "PMFBY eligibility?",
                handbook_query=True,
            )

        self.assertIn("No relevant handbook source was retrieved", fake_models.contents)


if __name__ == "__main__":
    unittest.main()
