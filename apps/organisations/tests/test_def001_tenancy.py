"""DEF-001 (spec v0.3, SIGN-17): per-person privacy, even inside a shared organisation.

Two people in one organisation used to see and change each other's conversations, attachments, missions, agent runs
and approvals, because every lookup read "rows of my organisation". A founder's work is now theirs alone: every
lookup is filtered by owner in the database query, so a colleague asking for it gets a 404, never the row.

The colleague acts inside the shared organisation by naming it (as the app's organisation switcher does), which is
the case the old organisation filter answered with everything.
"""
import uuid

import pytest
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from rest_framework.test import APIClient

from apps.agents.models import ActionApproval, AgentRun, MemoryEntry, RunStatus
from apps.conversations.models import Conversation, ConversationAttachment, Message
from apps.missions.models import Mission
from apps.organisations.models import Membership, Organization

pytestmark = pytest.mark.django_db

SECRET = "OWNER-SECRET-7731"


def _user(tag):
    return get_user_model().objects.create_user(email=f"{tag}-{uuid.uuid4().hex[:6]}@example.com", password="x" * 12)


@pytest.fixture
def shared():
    """An organisation with two members. The owner has one of everything; the colleague has nothing."""
    org = Organization.objects.create(name="Shared Studio", slug=f"shared-{uuid.uuid4().hex[:6]}")
    owner, colleague = _user("owner"), _user("colleague")
    Membership.objects.create(organization=org, user=owner, role=Organization.Role.OWNER)
    Membership.objects.create(organization=org, user=colleague, role=Organization.Role.MEMBER)

    conv = Conversation.objects.create(organization=org, user=owner, title=f"Plan {SECRET}")
    msg = Message.objects.create(conversation=conv, role="user", content=f"My rent is {SECRET}", seq=1)
    Message.objects.create(conversation=conv, role="assistant", content="Noted.", seq=2)
    att = ConversationAttachment(organization=org, user=owner, conversation=conv, filename=f"lease-{SECRET}.txt",
                                 content_type="text/plain", file_size=20, extracted_text=SECRET)
    att.file.save("lease.txt", ContentFile(f"lease {SECRET}".encode()), save=True)
    mission = Mission.objects.create(owner=owner, organization=org, title=f"Mission {SECRET}", objective=SECRET,
                                     plan=[], status=Mission.Status.AWAITING_APPROVAL, draft=f"Draft {SECRET}")
    run = AgentRun.objects.create(organization=org, owner=owner, message=msg, goal=f"Goal {SECRET}",
                                  status=RunStatus.AWAITING_HUMAN)
    approval = ActionApproval.objects.create(run=run, tool="send_email", action=f"email {SECRET}",
                                             arguments={"to": SECRET}, risk="high")
    memory = MemoryEntry.objects.create(organization=org, user=owner, scope=MemoryEntry.Scope.USER,
                                        kind=MemoryEntry.Kind.PROFILE, key="rent", value={"v": SECRET})
    # What the orchestrator saves after every run (memory.remember_episode): a summary of a PRIVATE conversation,
    # stored with organisation scope by default. A guard, not a red-first case: the memory list never returns
    # episodes, and must not start to.
    MemoryEntry.objects.create(organization=org, user=owner, scope=MemoryEntry.Scope.ORGANIZATION,
                               kind=MemoryEntry.Kind.EPISODE, key=f"run:{run.id}", value={"summary": SECRET})
    return dict(org=org, owner=owner, colleague=colleague, conv=conv, att=att, mission=mission, run=run,
                approval=approval, memory=memory)


def _client(user, org=None):
    client = APIClient()
    client.force_authenticate(user)
    client.org = org
    return client


def _call(client, method, path, data=None):
    """Act inside the named organisation, exactly as the frontend's switcher does."""
    if client.org is not None:
        path += ("&" if "?" in path else "?") + f"organization={client.org.id}"
        data = {**(data or {}), "organization": str(client.org.id)}
    resp = getattr(client, method)(path, data or {}, format="json")
    body = b"".join(resp.streaming_content) if getattr(resp, "streaming", False) else resp.content
    return resp.status_code, body.decode("utf-8", "replace")


# Every action a colleague could take on the owner's work. Each returns (path, method, data, unchanged-check).
def _actions(s):
    conv, att, mission, run, approval, memory = s["conv"], s["att"], s["mission"], s["run"], s["approval"], s["memory"]
    return {
        "list conversations": ("get", "/v1/conversations", None, None),
        "open a conversation": ("get", f"/v1/conversations/{conv.id}", None, None),
        "rename a conversation": ("patch", f"/v1/conversations/{conv.id}", {"title": "taken"},
                                  lambda: Conversation.objects.get(pk=conv.pk).title == f"Plan {SECRET}"),
        "delete a conversation": ("delete", f"/v1/conversations/{conv.id}", None,
                                  lambda: Conversation.objects.filter(pk=conv.pk).exists()),
        "open agent activity": ("get", f"/v1/conversations/{conv.id}/agent-activity", None, None),
        "open an attachment": ("get", f"/v1/attachments/{att.id}", None, None),
        "download an attachment file": ("get", f"/v1/attachments/{att.id}/file", None, None),
        "delete an attachment": ("delete", f"/v1/attachments/{att.id}", None,
                                 lambda: ConversationAttachment.objects.filter(pk=att.pk).exists()),
        "list missions": ("get", "/v1/missions", None, None),
        "open a mission": ("get", f"/v1/missions/{mission.id}", None, None),
        "approve a mission": ("post", f"/v1/missions/{mission.id}/approve", {"note": "ok"},
                              lambda: Mission.objects.get(pk=mission.pk).status == Mission.Status.AWAITING_APPROVAL),
        "reject a mission": ("post", f"/v1/missions/{mission.id}/reject", {"reason": "no"},
                             lambda: Mission.objects.get(pk=mission.pk).status == Mission.Status.AWAITING_APPROVAL),
        "overwrite a mission draft": ("post", f"/v1/missions/{mission.id}/draft", {"body": "replaced"},
                                      lambda: Mission.objects.get(pk=mission.pk).draft == f"Draft {SECRET}"),
        "open a run": ("get", f"/v1/runs/{run.id}", None, None),
        "cancel a run": ("post", f"/v1/runs/{run.id}/cancel", None,
                         lambda: AgentRun.objects.get(pk=run.pk).status == RunStatus.AWAITING_HUMAN),
        "list approvals": ("get", "/v1/approvals", None, None),
        "decide an approval": ("post", f"/v1/approvals/{approval.id}/decision", {"decision": "approved"},
                               lambda: ActionApproval.objects.get(pk=approval.pk).status == ActionApproval.Status.PENDING),
        "delete a memory": ("delete", f"/v1/memories/{memory.id}", None,
                            lambda: MemoryEntry.objects.filter(pk=memory.pk).exists()),
        "list memories": ("get", "/v1/memories", None, None),
    }


ACTIONS = ["list conversations", "open a conversation", "rename a conversation", "delete a conversation",
           "open agent activity", "open an attachment", "download an attachment file", "delete an attachment",
           "list missions", "open a mission", "approve a mission", "reject a mission", "overwrite a mission draft",
           "open a run", "cancel a run", "list approvals", "decide an approval", "delete a memory",
           "list memories"]


@pytest.mark.parametrize("action", ACTIONS)
def test_a_colleague_cannot_reach_another_members_private_data(shared, action):
    method, path, data, unchanged = _actions(shared)[action]
    status, body = _call(_client(shared["colleague"], shared["org"]), method, path, data)
    assert SECRET not in body, f"{action}: the owner's data reached the colleague"
    if path.endswith(("/v1/conversations", "/v1/missions", "/v1/approvals", "/v1/memories")):
        assert status == 200                                   # a list answers, with none of the owner's rows
    else:
        assert status == 404, f"{action}: expected 404, got {status}"
    if unchanged is not None:
        assert unchanged(), f"{action}: the colleague changed the owner's data"


def test_resume_and_replay_of_another_members_run_are_refused(shared):
    client = _client(shared["colleague"], shared["org"])
    for verb in ("resume", "replay"):
        status, body = _call(client, "post", f"/v1/runs/{shared['run'].id}/{verb}")
        assert status == 404 and SECRET not in body, verb


def test_the_owner_still_reaches_their_own_data_inside_the_shared_organisation(shared):
    client = _client(shared["owner"], shared["org"])
    for path in (f"/v1/conversations/{shared['conv'].id}", f"/v1/attachments/{shared['att'].id}",
                 f"/v1/missions/{shared['mission'].id}", f"/v1/runs/{shared['run'].id}"):
        status, body = _call(client, "get", path)
        assert status == 200 and SECRET in body, path
    for path in ("/v1/conversations", "/v1/missions", "/v1/approvals", "/v1/memories"):
        status, body = _call(client, "get", path)
        assert status == 200 and SECRET in body, path


def test_separate_founders_stay_isolated(shared):
    """Probe case 1 as a regression guard: a founder in their own organisation reaches none of it."""
    stranger = _user("stranger")
    client = _client(stranger)
    for method, path, data, _ in _actions(shared).values():
        status, body = _call(client, method, path, data)
        assert SECRET not in body, path
        assert status in (200, 404), (path, status)
