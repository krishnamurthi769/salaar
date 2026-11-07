"""Grounding means attributing claims correctly — not staying silent.

A question about the cost of a chai shop was answered with "the sources do not mention
specific monetary amounts", because the prompt told the model to defer to documents and
never said what to do when they are silent. That made the product useless for anything
the user's own files did not happen to cover.
"""
from django.test import TestCase

from apps.pipeline.context import NO_EVIDENCE_NOTE, build_messages


class Grounding(TestCase):
    def _system(self, evidence=None):
        messages = build_messages(question="What does a chai shop cost to start?",
                                  evidence=evidence or [])
        return messages[0].content

    def test_silence_in_a_document_is_not_a_reason_to_refuse(self):
        system = self._system()
        assert "NOT a reason to refuse" in system

    def test_general_knowledge_is_an_explicitly_allowed_source(self):
        system = self._system()
        assert "general knowledge" in system.lower()
        assert "general knowledge" in NO_EVIDENCE_NOTE.lower()

    def test_with_no_documents_it_still_answers_fully(self):
        assert "answer it fully" in NO_EVIDENCE_NOTE.lower()
        assert "do not refuse" in NO_EVIDENCE_NOTE.lower()

    def test_it_still_forbids_inventing_sources(self):
        """Relaxing the refusal must not relax the honesty."""
        assert "invent" in NO_EVIDENCE_NOTE.lower()
        system = self._system()
        assert "Never claim a company source says something it does not" in system
        assert "Never invent a source" in system

    def test_documents_are_still_cited_where_they_speak(self):
        system = self._system()
        assert "cite" in system.lower()
        assert "bracketed number" in system.lower()

    def test_the_labels_are_still_required(self):
        system = self._system()
        assert "estimate" in system.lower()
        assert "recommendation" in system.lower()


class NoRepeatedDisclaimer(TestCase):
    """"No company sources were used" appeared as a bold headline on every single answer —
    including a greeting. The interface states the basis; the prose should not."""

    def test_the_model_is_told_not_to_mention_sources(self):
        from apps.pipeline.context import NO_EVIDENCE_NOTE
        flat = " ".join(NO_EVIDENCE_NOTE.split())
        assert "Do NOT mention sources" in flat
        assert "Open by saying no company sources were used" not in flat

    def test_it_is_still_told_to_answer_fully(self):
        from apps.pipeline.context import NO_EVIDENCE_NOTE
        assert "fully" in NO_EVIDENCE_NOTE.lower()
        assert "do not invent a source" in NO_EVIDENCE_NOTE.lower()

    def test_the_done_event_carries_the_basis(self):
        """The interface needs to know, so it can say it once and quietly."""
        from pathlib import Path

        source = Path("apps/pipeline/pipeline.py").read_text()
        assert '"provenance"' in source
        assert '"basis"' in source
