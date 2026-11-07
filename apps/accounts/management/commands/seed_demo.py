"""Seed a demo account so every screen has something in it.

Testing a product on an empty database means every screen looks broken and you cannot tell a
bug from an empty state. This creates one account with a real-ish Indian business, three
indexed documents, a conversation and a check-in card, so you can click through the whole
thing in two minutes.

    python manage.py seed_demo
    python manage.py seed_demo --email me@example.com --password "my-password-12"

It is safe to run twice: it reuses the account and skips documents that already exist.
"""
from __future__ import annotations

from django.core.management.base import BaseCommand
from django.db import transaction

DOCUMENTS = [
    (
        "Rent agreement — Warangal shop",
        """RENT AGREEMENT

Shop at 12-3-45, Station Road, Warangal, Telangana 506002.
Monthly rent: Rs 18,000, payable on the 5th.
Security deposit: Rs 54,000, refundable with 30 days notice.
Lease term: 24 months from 1 April 2026.
Electricity and water are paid by the tenant.
The landlord permits signage up to 4 feet.
Escalation: 8% per year after the first 12 months.
Licence renewal for the shop is due on {soon}.""",
    ),
    (
        "Cost sheet — tea counter",
        """MONTHLY COSTS (current, one counter)

Rent                 18000
Staff (1 person)     12000
Milk and tea leaves  22000
Gas and electricity   4500
Cups and packaging    3000
Miscellaneous         2500
----------------------------
Total                62000

Average price per cup: Rs 15
Cups sold per day: 180
Days open per month: 30
Monthly revenue: Rs 81,000
Gross margin per cup: Rs 7.4""",
    ),
    (
        "Notes — second counter idea",
        """SECOND COUNTER — WORKING NOTES

Idea: open a second counter near the bus stand, 2.5 km away.
Capital available: Rs 2,00,000.
Estimated fit-out: Rs 1,20,000. Deposit: Rs 54,000.
Staff needed: one more person, Rs 12,000 a month.

Open questions
- Is footfall at the bus stand really higher in the morning?
- Can one person manage the second counter alone?
- Will the current counter lose customers to it?

Decision: not yet. Test with a cart for two weeks first.""",
    ),
]

CONVERSATION = [
    ("user", "Is a second tea counter worth opening in Warangal?"),
    ("assistant",
     "## What the numbers say\n\n"
     "Your current counter takes about **Rs 81,000 a month** against **Rs 62,000** of cost, "
     "so roughly Rs 19,000 of margin. A second counter needs Rs 1,74,000 to open "
     "(Rs 1,20,000 fit-out plus Rs 54,000 deposit) and adds Rs 12,000 a month of staff.\n\n"
     "## The number that decides it\n\n"
     "| Item | Amount |\n| --- | --- |\n"
     "| Capital to open | Rs 1,74,000 |\n"
     "| Extra monthly cost | Rs 12,000 |\n"
     "| Cups per day to cover that | 49 |\n\n"
     "You sell 180 a day now. The second counter needs about **a quarter** of your current "
     "footfall to pay for itself.\n\n"
     "**Do this next:** your own notes say test with a cart for two weeks first. Do that "
     "before signing anything."),
]


class Command(BaseCommand):
    help = "Create a demo account with documents, a conversation and a check-in card."

    def add_arguments(self, parser):
        parser.add_argument("--email", default="demo@salaar.local")
        parser.add_argument("--password", default="demo-password-123")
        parser.add_argument("--name", default="Krishna Murthi")

    @transaction.atomic
    def handle(self, *args, **options):
        from apps.accounts.models import User
        from apps.billing.services import TokenService
        from apps.conversations.models import Conversation, Message
        from apps.knowledge.ingestion import ingest_document
        from apps.knowledge.models import Document
        from apps.routines.engine import run as run_routine
        from apps.routines.models import Routine

        email = options["email"]
        user, created = User.objects.get_or_create(
            email=email, defaults={"full_name": options["name"]})
        if created:
            user.set_password(options["password"])
            user.save()
            self.stdout.write(f"created account {email}")
        else:
            self.stdout.write(f"reusing account {email}")

        TokenService.ensure_signup_grant(user)
        # Top up so a limit never masks a real bug while testing.
        TokenService.grant(user, tokens=500_000, reason="adjustment",
                           note="demo seeding")

        # A date a fortnight out, so the check-in has something real to notice.
        import datetime as _dt

        soon = (_dt.date.today() + _dt.timedelta(days=14)).strftime("%d %B %Y")
        documents = [(t, x.replace("{soon}", soon)) for t, x in DOCUMENTS]

        for title, text in documents:
            if Document.objects.filter(owner=user, title=title).exists():
                continue
            document = ingest_document(owner=user, title=title, text=text)
            self.stdout.write(f"  indexed “{title}” — {document.chunks.count()} chunks")

        if not Conversation.objects.filter(user=user, title="Second tea counter").exists():
            conversation = Conversation.objects.create(user=user, title="Second tea counter")
            for seq, (role, content) in enumerate(CONVERSATION, start=1):
                Message.objects.create(conversation=conversation, role=role,
                                       seq=seq, content=content)
            self.stdout.write("  created a conversation with one answer")

        routine, _ = Routine.objects.get_or_create(
            owner=user, kind=Routine.Kind.DEADLINES, defaults={"enabled": True})
        if not routine.enabled:
            routine.enabled = True
            routine.save(update_fields=["enabled", "updated_at"])
        routine.last_success_at = None
        routine.save(update_fields=["last_success_at", "updated_at"])
        result = run_routine(routine)
        self.stdout.write(f"  check-in produced {result['findings']} card(s)")

        from apps.missions.models import Mission
        from apps.organisations.models import ensure_personal_organization

        if not Mission.objects.filter(owner=user).exists():
            organization = ensure_personal_organization(user)
            Mission.objects.create(
                owner=user, organization=organization,
                title="Open a second tea counter",
                objective=("I want to open a second counter near the bus stand in Warangal. "
                           "I have about 1.5 lakh and I sell 80 cups a day at 15 rupees."),
                location="Warangal, Telangana", business_type="Tea counter",
                plan=[{"agent": "analysis", "purpose": "Where the business stands today",
                       "status": "pending"},
                      {"agent": "strategy", "purpose": "What to do about it",
                       "status": "pending"}],
                status=Mission.Status.PLANNING,
            )
            self.stdout.write("  created a mission to try")

        self.stdout.write(self.style.SUCCESS(
            f"\nReady. Sign in as {email} / {options['password']}"
        ))
        self.stdout.write(
            "Then try: the chat, Documents, Share, Export chat, and the Check-ins block."
        )
