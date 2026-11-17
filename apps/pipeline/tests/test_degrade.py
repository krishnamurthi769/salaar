"""A failed search must degrade the answer, never abort it.

Sarvam serves no embeddings endpoint, so a misconfigured EMBEDDING_PROVIDER made every
request die at retrieval — which took chat, uploads and connectors down together. The
design fault was letting an optional step be fatal.
"""
from unittest.mock import patch

from django.test import TestCase

from apps.accounts.models import User
from apps.billing.services import TokenService
from apps.llm.errors import ProviderUnavailable
from apps.pipeline.pipeline import ChatPipeline


class BrokenEmbedder(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="d@example.com", password="Battery-Horse-42!")
        TokenService.ensure_signup_grant(self.user)

    def _run(self, text):
        return list(ChatPipeline().run(text, owner=self.user))

    def test_a_dead_embedder_still_produces_an_answer(self):
        with patch("apps.knowledge.retrieval.get_embedder",
                   side_effect=ProviderUnavailable("no embeddings endpoint")):
            events = self._run("Analyse the market for a food delivery startup in Hyderabad")
        kinds = [k for k, _ in events]
        self.assertIn("warning", kinds, "the failure must be disclosed")
        warn = dict(events)["warning"]
        self.assertEqual(warn["code"], "retrieval_unavailable")
        self.assertIn("done", kinds, "the run must complete, not abort")
        self.assertNotIn("error", kinds, "a search failure is not a request failure")

    def test_the_answer_still_comes_from_the_model(self):
        with patch("apps.knowledge.retrieval.get_embedder",
                   side_effect=ProviderUnavailable("no embeddings endpoint")):
            events = self._run("Analyse the market for a food delivery startup in Hyderabad")
        tokens = "".join(d.get("text", "") for k, d in events if k == "token")
        self.assertTrue(tokens.strip(), "the user still gets a real answer")

    def test_a_chat_only_provider_is_refused_by_name(self):
        from apps.knowledge.embeddings import get_embedder
        with self.settings(EMBEDDING_PROVIDER="sarvam"):
            with self.assertRaises(ProviderUnavailable) as ctx:
                get_embedder()
        self.assertIn("sarvam", str(ctx.exception))
        # PROD-EMBED-01: the advice names a real embeddings provider, never the fake one.
        self.assertIn("OPENAI_API_KEY", str(ctx.exception))
        self.assertNotIn("EMBEDDING_PROVIDER=fake", str(ctx.exception))
