"""Intent analysis: turn a sanitised request into a structured task.

Deterministic extraction runs first — it is free, testable and covers the common
shapes. Anything it cannot resolve is reported as missing, and the clarify layer
asks rather than inventing an answer.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from apps.guardrails.domain import CLARIFY_MAX_QUESTIONS
from apps.pipeline.geo import extract_location
from apps.pipeline.business_context import extract_business_context, BusinessContext

DEFAULT_HORIZON_DAYS = 90

#: Places people actually build in, tier 1 through tier 3. The old list was metros plus
#: one exception, so a founder in Guntur was asked "which city?" after naming Guntur.
CITIES = [
    # tier 1
    "hyderabad", "bengaluru", "bangalore", "mumbai", "delhi", "new delhi", "chennai",
    "pune", "kolkata", "ahmedabad",
    # tier 2
    "jaipur", "kochi", "cochin", "coimbatore", "nagpur", "indore", "surat", "lucknow",
    "visakhapatnam", "vizag", "chandigarh", "bhopal", "patna", "kanpur", "nashik",
    "vadodara", "ludhiana", "agra", "varanasi", "meerut", "rajkot", "amritsar",
    "ranchi", "raipur", "bhubaneswar", "guwahati", "mysuru", "mysore", "mangaluru",
    "thiruvananthapuram", "trivandrum", "madurai", "tiruchirappalli", "trichy",
    "salem", "vijayawada", "guntur", "warangal", "nellore", "tirupati", "kakinada",
    "rajahmundry", "karimnagar", "nizamabad", "khammam", "raichur", "hubli",
    "belagavi", "davangere", "jodhpur", "udaipur", "kota", "ajmer", "jabalpur",
    "gwalior", "udaipur", "dehradun", "haridwar", "jammu", "srinagar", "shimla",
    "imphal", "shillong", "agartala", "aizawl", "kohima", "gangtok", "itanagar",
    # tier 3 and smaller towns founders name
    "hospet", "ballari", "bellary", "tumakuru", "shivamogga", "udupi", "kozhikode",
    "calicut", "thrissur", "kollam", "kottayam", "palakkad", "vellore", "erode",
    "tirunelveli", "thanjavur", "puducherry", "pondicherry", "ongole", "eluru",
    "anantapur", "kurnool", "kadapa", "srikakulam", "vizianagaram", "bhimavaram",
    "ambernath", "bhiwandi", "kolhapur", "sangli", "solapur", "aurangabad",
    "jalgaon", "akola", "amravati", "latur", "nanded",
]

#: What a question is asking for. Every pattern is plural- and inflection-tolerant on
#: purpose: `\bcompetitor\b` does not match "competitors", and the evals caught a whole
#: class of misses where a plain plural fell through to the default.
_DELIVERABLE_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("market_analysis", re.compile(
        r"(?i)\b(markets?|demand|size|tam|opportunit(y|ies)|segment)\b")),
    ("competitor_analysis", re.compile(
        r"(?i)\b(competitors?|competitions?|competitives?|rivals?|players?)\b")),
    ("cost_model", re.compile(
        r"(?i)\b(costs?|budgets?|unit economics|pricing|price[sd]?|expenses?|capital|"
        r"hiring|hire|salar(y|ies)|wages?|discounts?|margins?|profits?|"
        r"break[\s-]?even|afford|cheaper|expensive|runway|burn(ing)?)\b")),
    ("risk_assessment", re.compile(
        r"(?i)\b(risks?|threats?|challenges?|downsides?|wrong|fail(ure|s)?|"
        r"wise|worth (it|starting)|should i (open|start|buy|rent))\b")),
    ("ninety_day_plan", re.compile(
        r"(?i)\b(90[\s-]?day|roadmaps?|execution plans?|milestones?|plans?|"
        r"next steps?|this week|first (steps?|month))\b")),
    ("funding_plan", re.compile(
        r"(?i)\b(fund(s|ing|raise)?|raise|investors?|angels?|seeds?|pre-?seeds?|"
        r"term sheet|valuation)\b")),
    ("go_to_market", re.compile(
        r"(?i)\b(marketings?|go[\s-]?to[\s-]?market|gtm|customer acquisitions?|brand\s*names?|naming|taglines?|"
        r"acquire customers|growth channels?|positionings?|brandings?|launch campaigns?|"
        r"more (customers?|students?|clients?|sales)|"
        r"(find|get|win|acquire).{0,24}(customers?|students?|clients?)|"
        r"market(ing)? (my|our|the))\b")),
    ("legal_compliance", re.compile(
        r"(?i)\b(legal|compliances?|licenses?|licensing|permits?|fssai|gst(?:in)?|"
        r"ts-?bpass|regulatory|statutory|labor\s*laws?|contracts?)\b")),
    ("operations", re.compile(
        r"(?i)\b(operations?|operational|workflows?|sop|equipments?|sourcing|"
        r"suppliers?|vendors?|kitchen\s*setup|procurement|job\s*posts?|job\s*descriptions?|recruit(ing|ment)?)\b")),
    ("product_roadmap", re.compile(
        r"(?i)\b(products?|features?|mvp|tech\s*stack|user\s*journeys?|"
        r"wireframes?|specs?|product\s*roadmaps?)\b")),
    # DEF-CC-075 (SIGN-49): a pitch deck had no specialist; it fell to the Research Agent, which declined it.
    ("pitch_deck", re.compile(
        r"(?i)\b(pitch(ing)?\s*decks?|investor\s*decks?|\d+[\s-]*slides?|slide[\s-]by[\s-]slide|presentations?)\b")),
]

_BUDGET = re.compile(
    r"(?i)(?:₹|rs\.?|inr)?\s*([0-9][0-9,]*(?:\.[0-9]+)?)\s*"
    r"(lakh|lakhs|lac|lacs|crore|crores|cr|k|thousand)?\b"
)
_HORIZON = re.compile(r"(?i)\b(\d{1,3})\s*(day|days|week|weeks|month|months)\b")
_MULTIPLIERS = {
    "lakh": 100_000, "lakhs": 100_000, "lac": 100_000, "lacs": 100_000,
    "crore": 10_000_000, "crores": 10_000_000, "cr": 10_000_000,
    "k": 1_000, "thousand": 1_000,
}


@dataclass
class ClarifyQuestion:
    id: str
    text: str
    options: list[str] = field(default_factory=list)
    default: str | None = None


@dataclass
class Intent:
    goal: str
    location: str | None = None
    budget_inr: int | None = None
    horizon_days: int | None = None
    deliverables: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    needs_clarification: bool = False
    questions: list[ClarifyQuestion] = field(default_factory=list)
    #: A greeting, a thank-you, "what can you do". Answered socially, never interrogated.
    social: bool = False
    #: The language to answer in, resolved from the request or from the script typed.
    language: str = "en-IN"
    business_context: BusinessContext | None = None


#: Openers, thanks, and "what are you" — turns that carry no task. Answering these with
#: a menu of cities is the behaviour of a form, not of an assistant.
_SOCIAL = re.compile(
    r"(?i)^\s*(?:"
    r"hi+|hey+|hello+|yo|hola|namaste|namaskar|vanakkam|"
    r"good\s+(?:morning|afternoon|evening)|"
    r"thanks?|thank\s+you|thx|ok(?:ay)?|cool|great|nice|"
    r"bye|goodbye|see\s+you|"
    r"who\s+are\s+you|what\s+are\s+you|what\s+can\s+you\s+do|"
    r"what\s+do\s+you\s+do|help|start|get\s+started"
    r")\s*[!.?]*\s*$"
)


#: Verbs and openers that mean "I want help with something", even when the something is
#: unstated. Distinguishes a vague request from a greeting.
_REQUEST = re.compile(
    r"(?i)\b(help|need|want|looking for|how do i|how can i|advice|suggest|"
    r"guide|start|starting|launch|launching|build|building|grow|growing|"
    r"should i|is it worth|can i|idea|stuck|confused|planning)\b"
)


#: DEF-CC-072: words that mean the money really decides the answer, so the budget is worth asking for.
_BUDGET_DECIDES = re.compile(
    r"(?i)\b(costs?|budgets?|unit economics|pricing|break[\s-]?even|afford|runway|burn(ing)?|capital|expenses?|"
    r"how much|profits?|margins?|90[\s-]?day|roadmaps?|execution plans?)\b")
#: DEF-CC-079 (SIGN-49): the person's own operating figures - a price or cost per unit, or what they spend a month.
#: When they are given, the answer is worked from them, and no template launch plan is laid over them.
_OWN_FIGURES = re.compile(
    r"(?i)(?:rs\.?|₹|inr)\s*[\d,]+(?:\.\d+)?\s*(?:lakh|k)?\s+(?:per|a|an|each)\s+(?!lakh|crore)[a-z0-9]"
    r"|\bper\s+(?:cup|order|unit|pickup|item|plate|kg|kilo|litre|liter|piece|site|website|client|customer|hour|"
    r"session|class|student|night|room|month)\b"
    r"|\b(?:running|fixed|monthly|operating)\s+costs?\b|\bcosts?\s+me\b|\baverage\s+order\b|\border\s+value\b|\baov\b"
    r"|\d+\s*%\s*(?:gross\s+)?margin\b|\bmargin\s+of\b|\b(?:i|we)\s+charge\b|\bsells?\b[^.]{0,30}?\bat\s+(?:rs|₹|inr)")


def own_operating_figures(text: str) -> bool:
    """DEF-CC-079: True when the person stated their own prices, unit costs or monthly costs."""
    return bool(_OWN_FIGURES.search(text or ""))


#: DEF-CC-077: asking for a name, tagline, slogan or logo.
_NAMING_ASK = re.compile(r"(?i)\b(brand\s*names?|names?\s+for|naming|taglines?|slogans?|logos?)\b")

#: DEF-CC-072: a question that already says what it wants.
_SPECIFIC_ASK = re.compile(
    r"(?i)(\?|\b(what (are|is) the|which|how (can|do|does|should|to|much|many)|steps to|write|draft|suggest|list|"
    r"explain|compare|outline|structure)\b)")


def _looks_like_a_request(text: str) -> bool:
    """A genuine ask with nothing we can act on yet — worth one relevant question."""
    stripped = (text or "").strip()
    return len(stripped.split()) >= 2 and bool(_REQUEST.search(stripped))


def is_social(text: str) -> bool:
    """True for a greeting or courtesy with no task attached."""
    stripped = (text or "").strip()
    if not stripped or len(stripped) > 40:
        return False
    return bool(_SOCIAL.match(stripped))


#: The clarification options are themselves statements of intent. When someone picks one,
#: they have told us what they want — so it must resolve to work, not to another question.
CLARIFY_ANSWER_DELIVERABLES = {
    "whether this idea is worth pursuing": ["market_analysis", "risk_assessment"],
    "what it will cost to start": ["cost_model"],
    "how to find my first customers": ["go_to_market"],
    "how to raise money for it": ["funding_plan"],
}


def deliverables_from_clarify_answer(text: str) -> list[str]:
    """Deliverables implied by picking one of the options we offered."""
    lowered = (text or "").strip().lower().rstrip(".!? ")
    for option, deliverables in CLARIFY_ANSWER_DELIVERABLES.items():
        if lowered == option or option in lowered:
            return list(deliverables)
    return []


#: What kind of business is this, and what actually decides whether it works. Keyed on the
#: words people use, because they will not say "retail vertical".
_BUSINESS_KINDS = (
    ("food", re.compile(
        r"(?i)\b(restaurant|cafe|coffee|tea\s*shop|chai|bakery|cloud\s*kitchen|"
        r"tiffin|dhaba|catering|food|juice|snack|sweet|biryani|hotel|mess)(?:s|es)?\b"),
     ["What it will cost to open", "How many customers a day to break even",
      "Where to source supplies and raw material", "Licences, FSSAI and local permissions"]),
    ("retail", re.compile(
        r"(?i)\b(shop|store|retail|kirana|boutique|supermarket|outlet|"
        r"grocery|stationery|garment|mobile\s*shop|pharmacy)(?:s|es)?\b"),
     ["What stock to buy first", "Rent versus footfall — is this spot worth it",
      "Where to source at a good price", "What margin to expect"]),
    ("app", re.compile(
        r"(?i)\b(app|application|software|saas|platform|website|"
        r"web\s*app|tool|dashboard|ai\s*product|api)(?:s|es)?\b"),
     ["Will people actually use it", "What it costs to build a first version",
      "How to get the first hundred users", "Whether to charge, and how much"]),
    ("education", re.compile(
        r"(?i)\b(school|academy|institute|edtech|course|students|"
        r"teaching|exam|skill\s*centre|coaching|tuition|classes|"
        r"training\s*centre|learning\s*centre)(?:s|es)?\b"),
     ["How to price the course", "How to reach the first batch of students",
      "What makes parents or learners trust you", "Online, offline or both"]),
    ("service", re.compile(
        r"(?i)\b(service|consult\w*|agency|freelanc\w*|salon|repair|tuition|coaching|"
        r"classes|training|cleaning|design|marketing|content|photograph\w*)(?:s|es)?\b"),
     ["How to price the work", "How to get the first few clients",
      "Whether to hire or stay solo", "How to keep clients coming back"]),
    ("delivery", re.compile(
        r"(?i)\b(delivery|logistics|courier|transport|fleet|last\s*mile|"
        r"shipping|warehouse|3pl)(?:s|es)?\b"),
     ["What it costs per delivery", "How to get your first business clients",
      "Vehicle versus rider model", "Where the margin actually leaks"]),
    ("making", re.compile(
        r"(?i)\b(manufactur\w*|factory|produce|production|workshop|handmade|"
        r"craft|textile|garment\s*unit|assembly|unit)(?:s|es)?\b"),
     ["What the machine and setup cost", "Minimum order quantity to be viable",
      "Where to find buyers", "What certifications are needed"]),
    ("farm", re.compile(
        r"(?i)\b(farm|agri|dairy|poultry|nursery|organic|crop|"
        r"vegetable|milk|goat|fish\s*farm)(?:s|es)?\b"),
     ["What the first season costs", "Where to sell — mandi, direct or contract",
      "What the yield and loss risk looks like", "Subsidies or schemes you can use"]),
)


#: Cities people actually build in — tier 1 through tier 3. A menu of three metros told
#: everyone outside them that the product was not for them.
_CITY_SUGGESTIONS = (
    "Hyderabad", "Bengaluru", "Mumbai", "Delhi NCR", "Pune", "Chennai", "Kolkata",
    "Ahmedabad", "Jaipur", "Lucknow", "Coimbatore", "Indore", "Kochi", "Nagpur",
    "Warangal", "Guntur", "Vijayawada", "Visakhapatnam", "Madurai", "Patna",
    "Bhopal", "Guwahati", "Bhubaneswar", "Chandigarh", "Surat", "Nashik",
)


#: Kinds that depend on a physical place. A tea shop's viability is its footfall, so
#: "where" is the first question even when they did not ask for a market analysis.
LOCAL_KINDS = frozenset({"food", "retail", "service", "delivery", "making", "farm", "education"})


#: DEF-CC-045 (SIGN-36, D3 a): someone investing in or backing a startup is not its founder. Asked first, so
#: "backing an agri-tech startup" is not offered a farmer's questions. Only the investor's own role counts: a founder
#: who wants to "pitch to an angel investor" is still a founder.
_INVESTING = re.compile(
    r"(?i)\b(?:i\s*(?:am|'m)\s+an?\s+(?:angel\s+)?investor|as\s+an?\s+(?:angel\s+)?investor|venture\s+capitalist|"
    r"(?:should\s+i\s+)?invest(?:ing)?\s+in\s+(?:an?|this|the)\s+(?:[\w-]+\s+){0,3}?(?:startup|company|business)|"
    r"backing\s+(?:an?|this|the)\s+(?:[\w-]+\s+){0,3}?(?:startup|company|founder|business))")
_INVESTING_OPTIONS = ["What to check in the founders", "How big the market really is",
                      "The main risks", "What a fair deal looks like"]


def business_kind(text: str) -> str | None:
    """The kind of venture, if the person named one.

    DEF-CC-045 (SIGN-36, D1 a): the kind mentioned FIRST wins, because that is usually what they are starting -
    "a laundry pickup service for students" is a service, not education. It used to be the first kind in this list
    with any matching word, wherever it appeared. Ties keep the list's order.
    """
    text = text or ""
    if _INVESTING.search(text):
        return "investing"
    best: tuple[tuple[int, int], str] | None = None
    for order, (name, pattern, _options) in enumerate(_BUSINESS_KINDS):
        match = pattern.search(text)
        if match and (best is None or (match.start(), order) < best[0]):
            best = ((match.start(), order), name)
    return best[1] if best else None


def options_for_kind(kind: str | None) -> list[str]:
    if kind == "investing":
        return list(_INVESTING_OPTIONS)
    for name, _pattern, options in _BUSINESS_KINDS:
        if name == kind:
            return list(options)
    return [
        "Whether this idea is worth pursuing",
        "What it will cost to start",
        "How to find my first customers",
        "How to raise money for it",
    ]


def _phrase(text: str, limit: int = 60) -> str:
    """Their own words, trimmed, so the question sounds like a reply to them."""
    cleaned = " ".join((text or "").split())
    if not cleaned:
        return ""
    if len(cleaned) <= limit:
        return cleaned.rstrip(".!? ")
    return cleaned[:limit].rsplit(" ", 1)[0] + "…"


def parse_budget(text: str) -> int | None:
    """Parse Indian money phrasing into rupees: '₹5 lakh', '5,00,000', '5L', '2 crore'."""
    best: int | None = None
    for match in _BUDGET.finditer(text):
        raw, unit = match.group(1), (match.group(2) or "").lower()
        if not raw:
            continue
        digits = raw.replace(",", "")
        try:
            value = float(digits)
        except ValueError:  # pragma: no cover - regex guards this
            continue
        value *= _MULTIPLIERS.get(unit, 1)
        amount = int(round(value))
        if amount >= 1000 and (best is None or amount > best):
            best = amount
    return best


def parse_horizon(text: str) -> int | None:
    match = _HORIZON.search(text)
    if not match:
        return None
    value, unit = int(match.group(1)), match.group(2).lower()
    if unit.startswith("day"):
        return value
    if unit.startswith("week"):
        return value * 7
    return value * 30


def extract_deliverables(text: str) -> list[str]:
    found = [name for name, pattern in _DELIVERABLE_RULES if pattern.search(text)]
    # "I want to open a tea stall with 2 lakh" is a cost question without the word cost.
    # The budget is the tell, so it counts as one if not already a dedicated marketing or product ask.
    # DEF-CC-075 (SIGN-49): the tell is a stated budget, not any number. "10-slide pitch deck", "5 brand names", "15
    # hours a week" and "first 30 days" all made a question a cost question and sent it to the Finance Agent.
    if parse_budget(text) is not None and "cost_model" not in found:
        if not any(d in found for d in ("go_to_market", "product_roadmap", "legal_compliance")):
            found.append("cost_model")
    return found


def _find_city(text: str) -> str | None:
    if not text:
        return None
    geo = extract_location(text)
    if geo is not None:
        return geo.normalized_name
    lowered = text.lower()
    for city in CITIES:
        if re.search(rf"\b{re.escape(city)}\b", lowered):
            return city.title()
    return None


CUISINE_KEYWORDS = (
    "biryani", "burger", "salad", "pizza", "rolls", "cuisine", "chinese",
    "mandi", "thali", "meals", "tiffin", "wraps", "snacks", "dessert",
    "bakery", "beverage", "tea", "coffee", "south indian", "north indian",
    "fast food", "momos", "shawarma", "sandwich", "pasta"
)


def analyze(text: str, *, answered_clarification: bool = False,
            language: str | None = None,
            prior_turns: list[dict] | None = None) -> Intent:
    # A request with no explicit deliverable is still a market question by default.
    from_answer = deliverables_from_clarify_answer(text)
    deliverables = from_answer or extract_deliverables(text) or []
    location = _find_city(text)
    budget = parse_budget(text)
    horizon = parse_horizon(text)

    kind = business_kind(text)
    subject = _phrase(text)

    # Cross-turn context persistence: inherit previously supplied founder parameters
    prev_user_text = ""
    if prior_turns:
        user_msgs = [t.get("content", "") for t in prior_turns if t.get("role") == "user" and t.get("content")]
        if user_msgs:
            prev_user_text = user_msgs[-1]
            prev_loc = _find_city(prev_user_text)
            prev_bud = parse_budget(prev_user_text)
            prev_hor = parse_horizon(prev_user_text)
            prev_del = extract_deliverables(prev_user_text)
            prev_knd = business_kind(prev_user_text)

            if location is None and prev_loc:
                location = prev_loc
            if budget is None and prev_bud:
                budget = prev_bud
            if (horizon is None or horizon == DEFAULT_HORIZON_DAYS) and prev_hor:
                horizon = prev_hor
            if prev_del:
                for d in prev_del:
                    if d not in deliverables:
                        deliverables.append(d)
            if kind is None and prev_knd:
                kind = prev_knd

    combined_context = f"{prev_user_text} {text}".lower() if prev_user_text else text.lower()

    # Name what they told us, so the question reads as a reply to them rather than a form.
    if kind and subject:
        goal_prompt = f"About “{subject}” — what do you need to work out first?"
    elif kind:
        goal_prompt = "What do you need to work out first?"
    elif subject:
        goal_prompt = f"About “{subject}” — what would help most?"
    else:
        goal_prompt = "What are you trying to work out?"

    # Extract structured business context
    b_context = extract_business_context(text, budget=budget, horizon_days=horizon or DEFAULT_HORIZON_DAYS, prior_location=location)
    if location is None and b_context.geo:
        location = b_context.geo.normalized_name

    candidates: list[ClarifyQuestion] = []
    if "cloud kitchen" in combined_context:
        candidates.append(ClarifyQuestion(
            id="operating_model",
            text="What is your primary cuisine or operating model?",
            options=[
                "Biryani / Indian Bowls (High Volume)",
                "Rolls / Fast Food (Low Setup Cost)",
                "Healthy / Salads / Meal Bowls",
                "Multi-Brand Virtual Kitchen",
            ],
            default="Biryani / Indian Bowls (High Volume)",
        ))
    elif b_context.subtype == "digital_agency" or (("agency" in combined_context or "freelanc" in combined_context) and b_context.is_digital_remote):
        candidates.append(ClarifyQuestion(
            id="agency_niche",
            text="What is your primary service niche or agency offering?",
            options=[
                "Performance Marketing & Paid Ads (Meta/Google)",
                "Web Design & Full-Stack Development",
                "SEO & Content Marketing",
                "Brand Strategy & Creative Direction",
            ],
            default="Web Design & Full-Stack Development",
        ))
    if location is None and not b_context.is_digital_remote:
        # Asking a tea shop in Warangal to pick from three metros told them this product
        # was not for them. Ask in words, and let them type.
        candidates.append(ClarifyQuestion(
            id="location",
            text="Which city or area is this in? (type it — any town is fine)",
            options=[],          # no chips: their town will not be in a list of three
            default="",
        ))
    candidates.append(ClarifyQuestion(
        id="goal",
        text=goal_prompt,
        options=options_for_kind(kind),
        default=options_for_kind(kind)[0],
    ))
    if budget is None:
        candidates.append(ClarifyQuestion(
            id="budget", text="What budget are you working with?",
            options=["Under ₹1 lakh", "₹1–5 lakh", "₹5–20 lakh", "More than ₹20 lakh"],
            default="₹1–5 lakh",
        ))
    if horizon is None:
        # A horizon is useful but not worth blocking on: default it and say so.
        horizon = DEFAULT_HORIZON_DAYS

    # Only ask for details the answer genuinely depends on. A city matters for a
    # market read; a budget matters for a cost model. Everything else we default
    # and state the assumption rather than stalling the user.
    # `detected` is what the text actually asked for. `deliverables` may hold a default,
    # and a default must never trigger a question — that is how "Hi" became "which city?".
    detected = from_answer or extract_deliverables(text) or (extract_deliverables(prev_user_text) if prev_user_text else [])
    critical: list[str] = []
    if "cloud kitchen" in combined_context and not any(kw in combined_context for kw in CUISINE_KEYWORDS):
        critical.append("operating_model")
    elif (b_context.subtype == "digital_agency" or ("agency" in combined_context and b_context.is_digital_remote)) and not any(kw in combined_context for kw in ("marketing", "web", "design", "seo", "software", "content", "dev", "performance")):
        critical.append("agency_niche")
    # DEF-CC-077 (SIGN-49): a name, a tagline or a logo does not depend on the town, so "Suggest 5 brand names for my
    # snacks brand" is answered instead of being asked "Which city or area is this in?".
    naming_only = bool(_NAMING_ASK.search(text)) and set(detected) <= {"go_to_market"}
    if location is None and not b_context.is_digital_remote and not naming_only and (
        any(d in detected for d in ("market_analysis", "competitor_analysis"))
        or (kind in LOCAL_KINDS and b_context.requires_physical_locality)
    ):
        critical.append("location")
    # DEF-CC-072 (SIGN-49): the budget is asked for only when money decides the answer (a cost, a budget, a 90-day
    # plan). "hire" and any "plan" also count as a cost or a plan above, so a job post or an Instagram launch plan used
    # to be met with "What budget are you working with?".
    if budget is None and any(
        d in detected for d in ("cost_model", "ninety_day_plan")
    ) and _BUDGET_DECIDES.search(text):
        critical.append("budget")
    # A real attempt at a task that names nothing we can act on. "Help me start a
    # business" deserves a question; "Hi" does not. The test is whether they are asking
    # for something, not how many words they used. DEF-CC-072: a question that already asks for something specific
    # ("What are the steps to register a company?", "How can we sell curd in the city?") is answered, not met with a
    # menu that does not fit it.
    elif not detected and _looks_like_a_request(text) and not _SPECIFIC_ASK.search(text):
        critical.append("goal")

    questions = [q for q in candidates if q.id in critical][:CLARIFY_MAX_QUESTIONS]
    missing = critical
    # If we asked a question last turn, this turn is the reply to it. Asking again would
    # loop forever, which is exactly what happened: an option produced another question.
    needs_clarification = bool(questions) and not answered_clarification

    from apps.pipeline.language import resolve

    social = is_social(text)
    resolved = resolve(language, text)

    # Goal formulation: retain foundational task if this turn is an operating clarification
    if prev_user_text and (answered_clarification or location or budget):
        if prev_user_text.strip().lower() not in text.strip().lower():
            resolved_goal = f"{prev_user_text.strip()} (Operating Model / Focus: {text.strip()})"
        else:
            resolved_goal = text.strip()
    else:
        resolved_goal = text.strip()

    return Intent(
        goal=resolved_goal,
        location=location,
        budget_inr=budget,
        horizon_days=horizon,
        deliverables=deliverables or ["market_analysis"],
        missing=missing,
        needs_clarification=needs_clarification and not social,
        questions=questions if (needs_clarification and not social) else [],
        social=social,
        language=resolved.code,
        business_context=b_context,
    )
