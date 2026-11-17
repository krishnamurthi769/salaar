"""DEF-001 (spec v0.3 §9.1, SIGN-17): owner scoping is enforced by structure, not by convention.

1. Each private model has one owner-scoped query, `Model.objects.owned_by(user)`, which refuses a missing user.
2. Endpoints read those models only through `OwnerScopedView`; a view that forgets to declare its model gets nothing.
3. This test breaks the build if a view module looks a private model up any other way. An endpoint that forgets the
   owner filter cannot be merged.

The exceptions are listed below, each pinned to its exact source line with a reason. Changing a listed line fails
this test until the list is reviewed again.
"""
import importlib
import inspect
import re
from pathlib import Path

import pytest
from django.contrib.auth.models import AnonymousUser
from django.urls import get_resolver

from apps.agents.models import ActionApproval, AgentRun, MemoryEntry
from apps.conversations.models import Conversation, ConversationAttachment
from apps.missions.models import Mission

PRIVATE = ("Conversation", "ConversationAttachment", "Mission", "AgentRun", "ActionApproval", "MemoryEntry")
SCOPED_MODULES = ("apps.conversations.views", "apps.conversations.sharing", "apps.missions.views",
                  "apps.agents.views", "apps.pipeline.views")

#: Any lookup on a private model that is not the owner-scoped one, and any organisation-wide read of one.
UNSCOPED = re.compile(r"\b(" + "|".join(PRIVATE) + r")\.objects\.(?!owned_by\(|create\()")
ORG_WIDE = re.compile(r"\bfor_org\(\s*(" + "|".join(PRIVATE) + r")\b")

#: Reviewed exceptions: (module, exact stripped source line) -> reason.
EXCEPTIONS = {
    ("apps.pipeline.views",
     "qs = ConversationAttachment.objects.filter(id__in=attachment_ids, user=user)"):
        "chat: the request's attachments, already filtered by the requesting user in the query",
    ("apps.pipeline.views",
     "recent_atts = list(ConversationAttachment.objects.filter("):
        "chat: attachments carried over from the previous turn; the next line filters by conversation and user",
    ("apps.pipeline.views",
     "conv = Conversation.objects.filter(id=conversation_id, user=user).first()"):
        "chat replay: the conversation, already filtered by the requesting user in the query",
}

#: Views that read a private model without the mixin, on purpose.
VIEW_EXCEPTIONS = {
    "apps.conversations.sharing.SharedConversationView": "the public read-only link: the token is the credential",
    "apps.pipeline.views.ChatView": "the chat stream: its three lookups are listed in EXCEPTIONS above",
    "apps.agents.views.MemoryListView": (
        "Memories are shared team knowledge; conversations are private. The list (memory_service.recall) returns "
        "only business facts (profile, preference, constraint, fact) that a person stored through the memory endpoint, "
        "plus the requester's own user-scope ones; summaries of private runs (episodes) are never listed."),
}


def _source_lines(module_name):
    module = importlib.import_module(module_name)
    return Path(inspect.getsourcefile(module)).read_text(encoding="utf-8").splitlines()


@pytest.mark.parametrize("module_name", SCOPED_MODULES)
def test_no_view_module_looks_up_a_private_model_without_the_owner_filter(module_name):
    found = []
    for number, line in enumerate(_source_lines(module_name), 1):
        stripped = line.strip()
        if (UNSCOPED.search(stripped) or ORG_WIDE.search(stripped)) and (module_name, stripped) not in EXCEPTIONS:
            found.append(f"{module_name}:{number}: {stripped}")
    assert not found, "unscoped lookups (use Model.objects.owned_by(user) or OwnerScopedView):\n" + "\n".join(found)


def test_every_listed_exception_still_exists_exactly():
    for (module_name, line), reason in EXCEPTIONS.items():
        assert line in [l.strip() for l in _source_lines(module_name)], f"exception no longer matches: {line} ({reason})"


def _routed_views():
    def walk(patterns):
        for p in patterns:
            if hasattr(p, "url_patterns"):
                yield from walk(p.url_patterns)
            else:
                cls = getattr(p.callback, "view_class", None)
                if cls is not None:
                    yield cls
    return set(walk(get_resolver().url_patterns))


def test_every_routed_view_that_reads_a_private_model_uses_the_owner_scoped_mixin():
    from apps.core.owned import OwnerScopedView
    pattern = re.compile(r"\b(" + "|".join(PRIVATE) + r")\b")
    missing = []
    for cls in _routed_views():
        if not cls.__module__.startswith(("apps.conversations", "apps.missions", "apps.agents", "apps.pipeline")):
            continue
        qualified = f"{cls.__module__}.{cls.__qualname__}"
        if qualified in VIEW_EXCEPTIONS or issubclass(cls, OwnerScopedView):
            continue
        if pattern.search(inspect.getsource(cls)):
            missing.append(qualified)
    assert not missing, f"views reading a private model without OwnerScopedView: {sorted(missing)}"


@pytest.mark.parametrize("model", [Conversation, ConversationAttachment, Mission, AgentRun, ActionApproval,
                                   MemoryEntry])
def test_owned_by_refuses_a_missing_or_anonymous_user(model):
    for nobody in (None, AnonymousUser()):
        with pytest.raises(PermissionError):
            model.objects.owned_by(nobody)


@pytest.mark.django_db
def test_a_mixin_view_that_forgets_its_model_gets_nothing_not_everything():
    from django.contrib.auth import get_user_model
    from rest_framework.test import APIRequestFactory, force_authenticate
    from rest_framework.views import APIView

    from apps.core.owned import OwnerScopedView

    user = get_user_model().objects.create_user(email="forgot@example.com", password="x" * 12)
    Conversation.objects.create(user=user, title="mine")

    class Forgetful(OwnerScopedView, APIView):
        def get(self, request):
            from rest_framework.response import Response
            return Response({"count": self.owned_queryset().count()})

    request = APIRequestFactory().get("/")
    force_authenticate(request, user=user)
    assert Forgetful.as_view()(request).data == {"count": 0}


@pytest.mark.django_db
def test_the_owner_filter_survives_a_chained_query():
    """owned_by after filter(): the owner lookup belongs to the queryset class, so a clone keeps it (an approval is
    owned through its run's owner, not a `user` field it does not have)."""
    from django.contrib.auth import get_user_model

    User = get_user_model()
    owner = User.objects.create_user(email="chain-owner@example.com", password="x" * 12)
    other = User.objects.create_user(email="chain-other@example.com", password="x" * 12)
    run = AgentRun.objects.create(owner=owner, goal="g")
    approval = ActionApproval.objects.create(run=run, tool="t", action="a", risk="high")
    assert list(ActionApproval.objects.filter(status="pending").owned_by(owner)) == [approval]
    assert list(ActionApproval.objects.filter(status="pending").owned_by(other)) == []
