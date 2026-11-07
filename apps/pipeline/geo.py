"""SALAAR Geographic Intelligence Engine.

Provides robust, entity-aware geographic extraction for Indian cities, towns,
districts, industrial clusters, and states without relying on a static whitelist.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# Comprehensive gazetteer of Indian commercial hubs, industrial clusters, towns and cities
MAJOR_INDIAN_CENTRES: dict[str, str] = {
    # South India
    "tiruppur": "Tiruppur, Tamil Nadu",
    "tirupur": "Tiruppur, Tamil Nadu",
    "kanchipuram": "Kanchipuram, Tamil Nadu",
    "kancheepuram": "Kanchipuram, Tamil Nadu",
    "coimbatore": "Coimbatore, Tamil Nadu",
    "madurai": "Madurai, Tamil Nadu",
    "chennai": "Chennai, Tamil Nadu",
    "salem": "Salem, Tamil Nadu",
    "erode": "Erode, Tamil Nadu",
    "tiruchirappalli": "Tiruchirappalli, Tamil Nadu",
    "trichy": "Tiruchirappalli, Tamil Nadu",
    "tirunelveli": "Tirunelveli, Tamil Nadu",
    "vellore": "Vellore, Tamil Nadu",
    "thanjavur": "Thanjavur, Tamil Nadu",
    "sivakasi": "Sivakasi, Tamil Nadu",
    "dindigul": "Dindigul, Tamil Nadu",
    "hosur": "Hosur, Tamil Nadu",
    "karur": "Karur, Tamil Nadu",
    "nagapattinam": "Nagapattinam, Tamil Nadu",
    "puducherry": "Puducherry, UT",
    "pondicherry": "Puducherry, UT",
    
    # Telangana & Andhra Pradesh
    "hyderabad": "Hyderabad, Telangana",
    "secunderabad": "Secunderabad, Telangana",
    "warangal": "Warangal, Telangana",
    "karimnagar": "Karimnagar, Telangana",
    "nizamabad": "Nizamabad, Telangana",
    "khammam": "Khammam, Telangana",
    "ramagundam": "Ramagundam, Telangana",
    "mahbubnagar": "Mahbubnagar, Telangana",
    "nalgonda": "Nalgonda, Telangana",
    "siddipet": "Siddipet, Telangana",
    "visakhapatnam": "Visakhapatnam, Andhra Pradesh",
    "vizag": "Visakhapatnam, Andhra Pradesh",
    "vijayawada": "Vijayawada, Andhra Pradesh",
    "guntur": "Guntur, Andhra Pradesh",
    "nellore": "Nellore, Andhra Pradesh",
    "kurnool": "Kurnool, Andhra Pradesh",
    "kakinada": "Kakinada, Andhra Pradesh",
    "rajahmundry": "Rajahmundry, Andhra Pradesh",
    "kadapa": "Kadapa, Andhra Pradesh",
    "tirupati": "Tirupati, Andhra Pradesh",
    "anantapur": "Anantapur, Andhra Pradesh",
    "vizianagaram": "Vizianagaram, Andhra Pradesh",
    "eluru": "Eluru, Andhra Pradesh",
    "ongole": "Ongole, Andhra Pradesh",
    "bhimavaram": "Bhimavaram, Andhra Pradesh",
    "srikakulam": "Srikakulam, Andhra Pradesh",

    # Karnataka
    "bengaluru": "Bengaluru, Karnataka",
    "bangalore": "Bengaluru, Karnataka",
    "mysuru": "Mysuru, Karnataka",
    "mysore": "Mysuru, Karnataka",
    "hubli": "Hubballi-Dharwad, Karnataka",
    "hubballi": "Hubballi-Dharwad, Karnataka",
    "dharwad": "Hubballi-Dharwad, Karnataka",
    "mangaluru": "Mangaluru, Karnataka",
    "mangalore": "Mangaluru, Karnataka",
    "belagavi": "Belagavi, Karnataka",
    "belgaum": "Belagavi, Karnataka",
    "davangere": "Davangere, Karnataka",
    "ballari": "Ballari, Karnataka",
    "bellary": "Ballari, Karnataka",
    "tumakuru": "Tumakuru, Karnataka",
    "shivamogga": "Shivamogga, Karnataka",
    "shimoga": "Shivamogga, Karnataka",
    "raichur": "Raichur, Karnataka",
    "bidar": "Bidar, Karnataka",
    "hospet": "Hosapete, Karnataka",
    "udupi": "Udupi, Karnataka",

    # Kerala
    "kochi": "Kochi, Kerala",
    "cochin": "Kochi, Kerala",
    "thiruvananthapuram": "Thiruvananthapuram, Kerala",
    "trivandrum": "Thiruvananthapuram, Kerala",
    "kozhikode": "Kozhikode, Kerala",
    "calicut": "Kozhikode, Kerala",
    "thrissur": "Thrissur, Kerala",
    "kollam": "Kollam, Kerala",
    "palakkad": "Palakkad, Kerala",
    "alappuzha": "Alappuzha, Kerala",
    "kannur": "Kannur, Kerala",
    "kottayam": "Kottayam, Kerala",

    # Western India (Maharashtra & Gujarat)
    "mumbai": "Mumbai, Maharashtra",
    "pune": "Pune, Maharashtra",
    "nagpur": "Nagpur, Maharashtra",
    "nashik": "Nashik, Maharashtra",
    "aurangabad": "Chhatrapati Sambhajinagar, Maharashtra",
    "solapur": "Solapur, Maharashtra",
    "kolhapur": "Kolhapur, Maharashtra",
    "thane": "Thane, Maharashtra",
    "navi mumbai": "Navi Mumbai, Maharashtra",
    "sangli": "Sangli, Maharashtra",
    "amravati": "Amravati, Maharashtra",
    "nanded": "Nanded, Maharashtra",
    "jalgaon": "Jalgaon, Maharashtra",
    "akola": "Akola, Maharashtra",
    "latur": "Latur, Maharashtra",
    "ahmedabad": "Ahmedabad, Gujarat",
    "surat": "Surat, Gujarat",
    "vadodara": "Vadodara, Gujarat",
    "rajkot": "Rajkot, Gujarat",
    "bhavnagar": "Bhavnagar, Gujarat",
    "jamnagar": "Jamnagar, Gujarat",
    "junagadh": "Junagadh, Gujarat",
    "gandhinagar": "Gandhinagar, Gujarat",
    "anand": "Anand, Gujarat",
    "morbi": "Morbi, Gujarat",
    "vapi": "Vapi, Gujarat",

    # North & Central India
    "delhi": "Delhi NCR",
    "new delhi": "Delhi NCR",
    "noida": "Noida, Uttar Pradesh",
    "gurgaon": "Gurugram, Haryana",
    "gurugram": "Gurugram, Haryana",
    "faridabad": "Faridabad, Haryana",
    "ghaziabad": "Ghaziabad, Uttar Pradesh",
    "lucknow": "Lucknow, Uttar Pradesh",
    "kanpur": "Kanpur, Uttar Pradesh",
    "varanasi": "Varanasi, Uttar Pradesh",
    "agra": "Agra, Uttar Pradesh",
    "prayagraj": "Prayagraj, Uttar Pradesh",
    "allahabad": "Prayagraj, Uttar Pradesh",
    "meerut": "Meerut, Uttar Pradesh",
    "bareilly": "Bareilly, Uttar Pradesh",
    "aligarh": "Aligarh, Uttar Pradesh",
    "moradabad": "Moradabad, Uttar Pradesh",
    "gorakhpur": "Gorakhpur, Uttar Pradesh",
    "jaipur": "Jaipur, Rajasthan",
    "jodhpur": "Jodhpur, Rajasthan",
    "kota": "Kota, Rajasthan",
    "bikaner": "Bikaner, Rajasthan",
    "ajmer": "Ajmer, Rajasthan",
    "udaipur": "Udaipur, Rajasthan",
    "bhopal": "Bhopal, Madhya Pradesh",
    "indore": "Indore, Madhya Pradesh",
    "gwalior": "Gwalior, Madhya Pradesh",
    "jabalpur": "Jabalpur, Madhya Pradesh",
    "ujjain": "Ujjain, Madhya Pradesh",
    "chandigarh": "Chandigarh, UT",
    "ludhiana": "Ludhiana, Punjab",
    "amritsar": "Amritsar, Punjab",
    "jalandhar": "Jalandhar, Punjab",
    "patiala": "Patiala, Punjab",
    "panipat": "Panipat, Haryana",
    "dehradun": "Dehradun, Uttarakhand",
    "haridwar": "Haridwar, Uttarakhand",
    "shimla": "Shimla, Himachal Pradesh",
    "srinagar": "Srinagar, Jammu & Kashmir",
    "jammu": "Jammu, Jammu & Kashmir",

    # East & North East India
    "patna": "Patna, Bihar",
    "gaya": "Gaya, Bihar",
    "bhagalpur": "Bhagalpur, Bihar",
    "muzaffarpur": "Muzaffarpur, Bihar",
    "ranchi": "Ranchi, Jharkhand",
    "jamshedpur": "Jamshedpur, Jharkhand",
    "dhanbad": "Dhanbad, Jharkhand",
    "kolkata": "Kolkata, West Bengal",
    "howrah": "Howrah, West Bengal",
    "siliguri": "Siliguri, West Bengal",
    "asansol": "Asansol, West Bengal",
    "durgapur": "Durgapur, West Bengal",
    "bhubaneswar": "Bhubaneswar, Odisha",
    "cuttack": "Cuttack, Odisha",
    "rourkela": "Rourkela, Odisha",
    "raipur": "Raipur, Chhattisgarh",
    "bhilai": "Bhilai, Chhattisgarh",
    "guwahati": "Guwahati, Assam",
    "silchar": "Silchar, Assam",
    "dibrugarh": "Dibrugarh, Assam",
    "shillong": "Shillong, Meghalaya",
    "imphal": "Imphal, Manipur",
    "agartala": "Agartala, Tripura",
    "aizawl": "Aizawl, Mizoram",
    "kohima": "Kohima, Nagaland",
    "dimapur": "Dimapur, Nagaland",
    "gangtok": "Gangtok, Sikkim",
    "itanagar": "Itanagar, Arunachal Pradesh",
}

INDIAN_STATES: dict[str, str] = {
    "telangana": "Telangana",
    "andhra pradesh": "Andhra Pradesh",
    "tamil nadu": "Tamil Nadu",
    "karnataka": "Karnataka",
    "kerala": "Kerala",
    "maharashtra": "Maharashtra",
    "gujarat": "Gujarat",
    "rajasthan": "Rajasthan",
    "madhya pradesh": "Madhya Pradesh",
    "uttar pradesh": "Uttar Pradesh",
    "bihar": "Bihar",
    "west bengal": "West Bengal",
    "odisha": "Odisha",
    "punjab": "Punjab",
    "haryana": "Haryana",
    "jharkhand": "Jharkhand",
    "chhattisgarh": "Chhattisgarh",
    "assam": "Assam",
    "uttarakhand": "Uttarakhand",
    "himachal pradesh": "Himachal Pradesh",
    "jammu and kashmir": "Jammu & Kashmir",
    "goa": "Goa",
    "delhi": "Delhi NCR",
}

# Words that should NEVER be extracted as locations even if capitalized
LOCATION_BLOCKLIST = frozenset({
    "india", "indian", "biryani", "pizza", "burger", "saree", "stall", "tea", "chai",
    "unit", "brand", "d2c", "saas", "agency", "freelancer", "centre", "center", "garage",
    "kiosk", "bakery", "shop", "store", "plan", "budget", "lakh", "crore", "startup",
    "amazon", "swiggy", "zomato", "nykaa", "flipkart", "instagram", "facebook", "meta",
    "google", "whatsapp", "python", "django", "java", "react", "android", "cloud", "kitchen",
    "the", "a", "an", "this", "our", "my", "analyse", "analyze", "study", "explore", "target", "local", "whole", "entire", "current", "new", "global", "total", "market"
})


@dataclass
class GeographicEntity:
    raw_name: str
    normalized_name: str
    state_or_region: str | None
    is_state: bool
    confidence: float
    context: str = "operating_location"  # operating_location vs target_market


def extract_location(text: str) -> GeographicEntity | None:
    """Extract and normalize Indian geographic entities using gazetteer, operational context, and syntax."""
    if not text:
        return None

    cleaned = text.strip()
    lowered = cleaned.lower()

    candidates: list[tuple[int, int, GeographicEntity]] = []

    # 1. Match Indian Commercial Centres
    for key, full_label in MAJOR_INDIAN_CENTRES.items():
        pattern = rf"\b{re.escape(key)}\b"
        for m in re.finditer(pattern, lowered):
            start = m.start()
            prefix = lowered[max(0, start - 35):start]
            score = 0
            # Higher precedence for explicit change / selection verbs
            if re.search(r"(?:change\s+(?:the\s+city\s+)?to|switch\s+to|move\s+to)\s*$", prefix):
                score += 25
            # Heavy penalty for negated or replaced location
            elif re.search(r"(?:instead\s+of|rather\s+than|not\s+in|not)\s*$", prefix):
                score -= 50
            # Lower priority for destination / target market mentions
            elif re.search(r"(?:supply\s+to|deliver\s+to|sell\s+to|buyers\s+in|customers\s+in|shipping\s+to)\s*$", prefix):
                score -= 15
            # High priority for operational preposition
            elif re.search(r"(?:in|at|around|based\s+in|setup\s+in|setting\s+up\s+in|launch(?:ing)?\s+in|manufacturing\s+in|open(?:ing)?\s+in)\s*$", prefix):
                score += 15

            parts = [p.strip() for p in full_label.split(",")]
            norm_name = parts[0]
            state_name = parts[1] if len(parts) > 1 else None
            entity = GeographicEntity(
                raw_name=key.title(),
                normalized_name=norm_name,
                state_or_region=state_name,
                is_state=False,
                confidence=0.98 if score >= 0 else 0.50,
            )
            candidates.append((score, -start, entity))

    # 2. Match Indian States
    for st_key, st_name in INDIAN_STATES.items():
        pattern = rf"\b{re.escape(st_key)}\b"
        for m in re.finditer(pattern, lowered):
            start = m.start()
            prefix = lowered[max(0, start - 35):start]
            score = -2  # Slight discount vs specific cities
            if re.search(r"(?:change\s+(?:the\s+state\s+)?to|switch\s+to)\s*$", prefix):
                score += 25
            elif re.search(r"(?:instead\s+of|rather\s+than|not)\s*$", prefix):
                score -= 50
            elif re.search(r"(?:in|at|based\s+in)\s*$", prefix):
                score += 10

            entity = GeographicEntity(
                raw_name=st_name,
                normalized_name=st_name,
                state_or_region=st_name,
                is_state=True,
                confidence=0.92 if score >= 0 else 0.50,
            )
            candidates.append((score, -start, entity))

    if candidates:
        candidates.sort(key=lambda x: (x[0], x[1]), reverse=True)
        # Return top candidate
        return candidates[0][2]

    # 3. Syntactic Extraction: "in <City>", "at <City>", "based in <City>"
    syntactic_patterns = [
        r"(?i)\b(?:in|at|around|near|based in)\s+([A-Z][a-zA-Z]{2,}(?:\s+[A-Z][a-zA-Z]{2,})?)\b",
        r"(?i)\b([A-Z][a-zA-Z]{2,}(?:\s+[A-Z][a-zA-Z]{2,})?)\s+(?:branch|market|cluster|corridor|bypass|pocket)\b",
    ]

    for p in syntactic_patterns:
        match = re.search(p, cleaned)
        if match:
            candidate = match.group(1).strip()
            cand_lower = candidate.lower()
            if cand_lower in LOCATION_BLOCKLIST or any(w in LOCATION_BLOCKLIST for w in cand_lower.split()):
                continue
            if len(candidate) >= 3:
                return GeographicEntity(
                    raw_name=candidate,
                    normalized_name=candidate.title(),
                    state_or_region=None,
                    is_state=False,
                    confidence=0.75,
                )

    return None
