"""A small golden set for retrieval evaluation.

Deliberately includes a query that shares no vocabulary with its target, and a
stale document, so recall and freshness are actually exercised.
"""
from django.utils import timezone

NOW = timezone.now()

CORPUS = [
    {
        "title": "Hyderabad EV service market",
        "source_ref": "market_hyderabad_ev.md",
        "text": (
            "Demand for electric vehicle servicing in Hyderabad is rising faster than supply. "
            "Local searches for EV repair grew eighteen percent quarter on quarter. Seven operators "
            "serve the city and six of them sell vehicles rather than service. The customer gap is "
            "wide for doorstep servicing, and trained technicians are scarce."
        ),
        "age_days": 10,
    },
    {
        "title": "Food delivery unit economics",
        "source_ref": "food_delivery_economics.md",
        "text": (
            "A cloud kitchen food delivery business in India typically spends thirty percent of "
            "revenue on delivery and packaging, twenty five percent on ingredients, and fifteen "
            "percent on marketing. Contribution margin is thin until order density crosses roughly "
            "forty orders per kitchen per day. Average order value in tier two cities is between "
            "one hundred and eighty and two hundred and sixty rupees."
        ),
        "age_days": 20,
    },
    {
        "title": "Founder hiring and freelancers",
        "source_ref": "hiring_freelancers.md",
        "text": (
            "Early stage founders should hire freelancers for design, front end development and "
            "performance marketing before committing to full time staff. A typical freelance "
            "engagement runs four to eight weeks. Payment milestones tied to delivered work reduce "
            "risk, and a written scope prevents most disputes."
        ),
        "age_days": 40,
    },
    {
        "title": "Startup registration basics",
        "source_ref": "registration_basics.md",
        "text": (
            "Registering a private limited company in India requires a digital signature, director "
            "identification numbers, a name reservation and the incorporation forms. GST registration "
            "is required once turnover crosses the threshold. MSME registration is optional but "
            "unlocks certain benefits."
        ),
        "age_days": 90,
    },
    {
        "title": "Stale competitor note (2021)",
        "source_ref": "competitor_2021.md",
        "text": (
            "A 2021 note on the Hyderabad delivery market lists three competitors and estimates "
            "demand at four hundred orders per month across the city."
        ),
        "age_days": 1500,
    },
]

# query -> titles that should be retrieved
CASES = [
    ("How big is the EV servicing opportunity in Hyderabad?", ["Hyderabad EV service market"]),
    ("What are the unit economics of a food delivery kitchen?", ["Food delivery unit economics"]),
    ("Should I hire freelancers or full time staff first?", ["Founder hiring and freelancers"]),
    ("What is needed to register a private limited company?", ["Startup registration basics"]),
    ("delivery and packaging costs as a share of revenue", ["Food delivery unit economics"]),
    ("are trained technicians easy to find for EV repair", ["Hyderabad EV service market"]),
    ("how long does a typical freelance engagement run", ["Founder hiring and freelancers"]),
    ("marketing spend percentage for a cloud kitchen", ["Food delivery unit economics"]),
]

STALE_TITLE = "Stale competitor note (2021)"
