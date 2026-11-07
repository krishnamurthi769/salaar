"""Seed the starting plan catalogue.

Idempotent: re-running updates nothing that exists. Prices and quotas are data,
not code, so they can be changed in the admin without a deployment.
"""
from django.db import migrations

PLANS = [
    {
        "code": "free",
        "name": "Free",
        "price_inr": "0.00",
        "token_quota": 20_000,
        "rate_limit_per_min": 20,
        "sort_order": 0,
        "features": ["Ask Salaar", "Market signals", "1 active mission", "3 connections / month"],
    },
    {
        "code": "pro",
        "name": "Pro",
        "price_inr": "999.00",
        "token_quota": 500_000,
        "rate_limit_per_min": 120,
        "sort_order": 1,
        "features": [
            "Everything in Free",
            "Premium market reports",
            "Full risk and competitor analysis",
            "Unlimited missions and connections",
        ],
    },
    {
        "code": "scale",
        "name": "Scale",
        "price_inr": "4999.00",
        "token_quota": 3_000_000,
        "rate_limit_per_min": 600,
        "sort_order": 2,
        "features": [
            "Everything in Pro",
            "Investor access and warm intros",
            "Hiring and networking suite",
            "Team seats and shared missions",
        ],
    },
]


def seed(apps, schema_editor):
    Plan = apps.get_model("billing", "Plan")
    for entry in PLANS:
        Plan.objects.get_or_create(code=entry["code"], defaults=entry)


def unseed(apps, schema_editor):
    Plan = apps.get_model("billing", "Plan")
    Plan.objects.filter(code__in=[entry["code"] for entry in PLANS]).delete()


class Migration(migrations.Migration):
    dependencies = [("billing", "0002_processedwebhook_alter_plan_options_and_more")]

    operations = [migrations.RunPython(seed, unseed)]
