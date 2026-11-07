"""A harness that drives whole conversations, not units.

Every bug reported from real use lived in a seam: the language that never reached the
server, the `done` event that repainted an empty answer over a greeting, the agent panel
that vanished on restore. Each part was correct; the *sequence* was not.

So this harness talks to the real API — real auth, real pipeline, real database, real SSE —
with only the model replaced by a deterministic fake. A scenario is then a conversation,
and what it asserts is the shape of the whole run and the state left behind.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.pipeline.streaming import EVENTS as KNOWN_EVENTS

STRONG_PASSWORD = "correct-horse-battery-staple-42"

#: Taken from the server's own allow-list, never hand-written — a guessed list is a list
#: that drifts. `streaming.EVENTS` is what the endpoint will actually put on the wire.

#: The order stages must arrive in. A client that renders a progress line depends on it.
STAGE_ORDER = [
    "screening", "planning", "retrieval", "agents", "verification", "compose",
]


@dataclass
class Turn:
    """One request/response exchange, fully materialised."""

    events: list[tuple[str, dict]] = field(default_factory=list)
    status: int = 0

    # ---- lookups -------------------------------------------------------
    def names(self) -> list[str]:
        return [name for name, _ in self.events]

    def first(self, name: str) -> dict | None:
        return next((data for event, data in self.events if event == name), None)

    def all_of(self, name: str) -> list[dict]:
        return [data for event, data in self.events if event == name]

    def text(self) -> str:
        """The answer as the browser assembles it."""
        return "".join(d.get("text", "") for d in self.all_of("token"))

    def done(self) -> dict:
        payload = self.first("done")
        assert payload is not None, f"no done event; got {self.names()}"
        return payload

    def clarify(self) -> dict | None:
        return self.first("clarify")


class Conversation:
    """A signed-in person talking to Salaar, over HTTP."""

    def __init__(self, client: APIClient, email: str):
        self.client = client
        self.email = email
        self.conversation_id: str | None = None
        self.turns: list[Turn] = []

    # ---- driving -------------------------------------------------------
    def answer(self, message: str, *, reply: str | None = None, rounds: int = 3,
               **extra) -> Turn:
        """Ask, and answer any clarification — the way a person actually does.

        A scenario should be able to ask a vague question and still end up at an answer,
        because that is the flow the product promises.
        """
        turn = self.say(message, **extra)
        for _ in range(rounds):
            clarify = turn.clarify()
            if clarify is None or clarify.get("type") == "greet":
                return turn
            questions = clarify.get("questions") or []
            if not questions:
                return turn
            options = questions[0].get("options") or []
            turn = self.say(reply or (options[0] if options else "Hyderabad"))
        return turn

    def say(self, message: str, **extra) -> Turn:
        body = {"message": message, "conversation_id": self.conversation_id, **extra}
        response = self.client.post(
            "/v1/chat", body, format="json", HTTP_ACCEPT="text/event-stream"
        )
        turn = Turn(status=response.status_code)
        assert response.status_code == 200, (
            f"chat returned {response.status_code}: {response.content[:300]!r}"
        )
        for raw in response.streaming_content:
            line = raw.decode() if isinstance(raw, bytes) else raw
            for block in line.split("\n\n"):
                event, data = _parse(block)
                if event:
                    assert event in KNOWN_EVENTS, (
                        f"the server emitted '{event}', which is not in streaming.EVENTS"
                    )
                    turn.events.append((event, data))
                    if event == "conversation" and data.get("conversation_id"):
                        self.conversation_id = data["conversation_id"]
        self.turns.append(turn)
        return turn

    # ---- inspection ----------------------------------------------------
    def history(self) -> list[dict]:
        response = self.client.get(f"/v1/conversations/{self.conversation_id}")
        assert response.status_code == 200
        return response.json()["messages"]

    def last(self) -> Turn:
        return self.turns[-1]


def _parse(block: str) -> tuple[str | None, dict]:
    event, data = None, {}
    for line in block.splitlines():
        if line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            raw = line[5:].strip()
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                data = {"raw": raw}
    return event, data


def sign_up(email: str = "scenario@example.com", full_name: str = "Krishna Murthi") -> Conversation:
    """Sign up, log in, and return a conversation that is already authenticated."""
    client = APIClient()
    created = client.post(
        "/v1/auth/signup",
        {"email": email, "full_name": full_name, "password": STRONG_PASSWORD},
        format="json",
    )
    assert created.status_code == 201, created.content[:300]
    login = client.post(
        "/v1/auth/login", {"email": email, "password": STRONG_PASSWORD}, format="json"
    )
    assert login.status_code == 200, login.content[:300]
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {login.json()['access']}")
    return Conversation(client, email)


def give_tokens(conversation: Conversation, amount: int = 100_000) -> None:
    """A new account starts with a welcome grant; top it up so a limit never masks a bug."""
    from apps.billing.models import TokenLedger
    from apps.billing.services import TokenService

    user = User.objects.get(email=conversation.email)
    TokenService.grant(user, tokens=amount, reason=TokenLedger.Reason.SIGNUP_GRANT,
                       note="scenario top-up")
