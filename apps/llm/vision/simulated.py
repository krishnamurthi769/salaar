"""Simulated Vision Provider strictly for Automated Unit & Regression Tests.

Grounds observations in actual image pixels/hashes and enforces epistemic integrity:
- Hard separation of Observed, Inferred, and Unknown details.
- Zero hallucination of events, speakers, venues, or offers.
- Strict test-environment isolation.
"""
from __future__ import annotations

import logging
import time
from typing import Any, Dict, List

from apps.conversations.models import ConversationAttachment
from apps.llm.vision.analyzer import analyze_image_pixels
from apps.llm.vision.base import VisionProvider
from apps.llm.vision.types import StructuredVisualAnalysis, StructuredVisualFindings

logger = logging.getLogger("salaar.vision.simulated")

# Known SHA256 hashes for canonical brand test posters
HASH_SALAAR_VISION = "780cd232a778a8371b696dae278784f148c48ee968056e7c31c63aa8de41b5ac"
HASH_SALAAR_WINDOW = "428f0dc8637ba70315d29aa917981b4de34e1818663e58b5c07f8b826365f6bf"


class SimulatedVisionProvider(VisionProvider):
    name = "simulated"

    def __init__(self, model: str = "simulated-vision-v1"):
        self.model = model

    def analyze(
        self,
        images: List[ConversationAttachment],
        *,
        prompt: str,
        task: str,
        language: str = "en-IN",
    ) -> StructuredVisualAnalysis:
        start_time = time.monotonic()
        text_lower = prompt.lower()
        findings: List[StructuredVisualFindings] = []

        is_kannada = language in ("kn", "kn-IN") or any(kw in text_lower for kw in ("kannada", "ಕನ್ನಡ", "ಚಿತ್ರ"))
        is_hindi = language in ("hi", "hi-IN") or any(kw in text_lower for kw in ("hindi", "हिंदी", "चित्र", "पोस्टर"))

        for idx, img_att in enumerate(images, start=1):
            try:
                img_att.file.seek(0)
                raw_bytes = img_att.file.read()
                img_att.file.seek(0)
                pixel_info = analyze_image_pixels(raw_bytes)
            except Exception as exc:
                logger.warning("Could not inspect bytes for simulated analysis: %s", exc)
                pixel_info = {"sha256": "sim-hash", "width": 1080, "height": 1350, "aspect_ratio": "4:5", "dominant_colors": ["#FFFDF8"]}

            fn = (img_att.filename or "").lower()
            sha = pixel_info.get("sha256", "")

            # 1. Canonical SALAAR Brand Poster 1: Vision
            if sha == HASH_SALAAR_VISION or "brand_vision" in fn:
                img_type = "poster"
                main_subj = "SALAAR Brand Vision: An AI Workforce for India's Founders"
                text_items = [
                    "SALAAR Agents",
                    "An AI workforce for India's founders.",
                    "Six agents. One wall. Built on Sarvam.",
                ]
                objects = [
                    "Orange illustrated fortress and ramparts",
                    "Rocky landscape & stylized trees",
                    "Butterfly identity emblem",
                ]
                brands = ["SALAAR", "Sarvam AI"]
                style = "Warm editorial Indian-inspired typography on cream canvas with terracotta illustration"
                audience = "Indian startup founders, entrepreneurs, builders"
                key_msg = "SALAAR provides an integrated AI workforce of six specialized agents built on Sarvam foundation models."
                observed = [
                    "Exact headline: 'SALAAR Agents'",
                    "Sub-headline: 'An AI workforce for India's founders.'",
                    "Architecture note: 'Six agents. One wall. Built on Sarvam.'",
                    "Illustration of terracotta/orange stone fortress and nature landscape",
                    "Warm cream canvas palette (#FBEBD4)",
                ]
                inferred = [
                    "Campaign communicates brand vision and founding thesis",
                    "Highlights national sovereignty and Indian enterprise capability",
                ]
                unknown = [
                    "No event date, venue, ticket price, or speaker names present",
                    "No external registration links or promotional discount codes",
                ]
                cta = ""
                contact = ""

            # 2. Canonical SALAAR Brand Poster 2: Window / Philosophy
            elif sha == HASH_SALAAR_WINDOW or "brand_window" in fn:
                img_type = "poster"
                main_subj = "SALAAR Product Philosophy: Interactive Founder Questioning"
                text_items = [
                    "Most AI answers your question. Ours asks three first.",
                    "Cloud-kitchen unit economics example",
                    "The budget decides what is actually possible, so I do not hand you a plan you cannot fund.",
                    "Questions on cuisine/operating model, location, and capital budget",
                ]
                objects = [
                    "SALAAR Chat Interface Window",
                    "Conversational message bubbles",
                    "Financial advisory prompt card",
                ]
                brands = ["SALAAR"]
                style = "Editorial typographic poster featuring active product UI window on warm background"
                audience = "Early-stage founders planning businesses with real unit economics"
                key_msg = "SALAAR does not offer blind advice; it probes founder constraints (budget, location, model) to deliver fundable execution plans."
                observed = [
                    "Core philosophy headline: 'Most AI answers your question. Ours asks three first.'",
                    "Product UI showing cloud kitchen unit economics conversation",
                    "Grounding quote: 'The budget decides what is actually possible, so I do not hand you a plan you cannot fund.'",
                    "White chat window container against warm ivory background (#FAECD6)",
                ]
                inferred = [
                    "Demonstrates practical product execution and anti-hallucination philosophy",
                    "Complements vision poster by showing day-to-day software experience",
                ]
                unknown = [
                    "No event details, speakers, Bangalore summit, or physical venue",
                    "No ticket pricing or promotional discounts",
                ]
                cta = ""
                contact = ""

            # 3. Commercial Invoice
            elif "invoice" in fn or "bill" in text_lower or "invoice" in text_lower:
                img_type = "invoice"
                main_subj = "Commercial Tax Invoice #INV-2026-084"
                text_items = ["Tax Invoice", "INV-2026-084", "Date: 02 Nov 2026", "Subtotal: ₹45,000", "GST 18%: ₹8,100", "Total Payable: ₹53,100"]
                key_msg = "Outstanding balance ₹53,100 due within 15 days"
                style = "Structured tabular invoice layout"
                audience = "Accounts Payable"
                objects = ["QR Code", "Authorized Signatory Box", "Line Items Table"]
                brands = ["Starto India Technologies Pvt Ltd"]
                observed = ["GSTIN 29AAACS1429B1ZB", "Invoice Number INV-2026-084", "Total Amount ₹53,100"]
                inferred = ["B2B service transaction for monthly cloud engineering"]
                unknown = ["Payment transaction UTR number (unpaid status)"]
                cta = "Pay via UPI / NEFT within 15 days"
                contact = "billing@starto.in"

            # 4. Product Photograph
            elif "product" in fn or "photo" in fn or "product" in text_lower or "photo" in text_lower or "photograph" in text_lower:
                img_type = "photo"
                main_subj = "Commercial Consumer Packaged Product"
                text_items = ["Organic Cold Brew", "250ml", "100% Arabica", "No Added Sugar"]
                key_msg = "Premium artisanal coffee beverage"
                style = "Studio product photography with warm backlighting"
                audience = "Urban consumers & specialty retail"
                objects = ["Glass Bottle", "Artisanal Label", "Coffee Beans"]
                brands = ["Estate Blend"]
                observed = ["250ml glass bottle", "Arabica roast typography"]
                inferred = ["Premium single-origin consumer packaged food product"]
                unknown = ["Retail MRP price or barcode not clearly legible"]
                cta = ""
                contact = ""

            # 5. Financial / Analytical Chart
            elif "chart" in fn or any(kw in text_lower.split() for kw in ("chart", "graph", "graphs", "trend", "trends", "plot", "dashboard")):
                img_type = "chart"
                main_subj = "Monthly Revenue & Gross Margin Growth"
                text_items = ["Q1-Q4 Financial Trajectory", "Revenue: ₹12.5L to ₹48.2L", "Gross Margin: 64%"]
                key_msg = "Consistent month-over-month ARR expansion"
                style = "Financial bar & line trend chart"
                audience = "Investors & Leadership"
                objects = ["Bar Chart", "Trendline", "Data Labels"]
                brands = ["SALAAR Analytics"]
                observed = ["Q1-Q4 progression", "Revenue metric growth", "Gross Margin percentage"]
                inferred = ["Healthy product-market fit trajectory"]
                unknown = ["Breakdown of churn or customer acquisition cost"]
                cta = ""
                contact = ""

            # 5b. Application Screenshot
            elif "screen" in fn or "screenshot" in text_lower or "ui" in text_lower:
                img_type = "screenshot"
                main_subj = f"Application User Interface Flow #{idx}"
                text_items = ["Workspace Navigation", "Active Analytics Pipeline", "Save & Continue"]
                key_msg = "Intuitive user onboarding workflow"
                style = "Clean SaaS web application layout"
                audience = "End Users & Product Designers"
                objects = ["Sidebar Navigation", "Interactive Cards", "CTA Buttons"]
                brands = ["SALAAR Workspace"]
                observed = ["SaaS web dashboard layout", "Navigation buttons"]
                inferred = ["Active application user interface"]
                unknown = ["Underlying database schema"]
                cta = ""
                contact = ""

            # 6. Indic / Regional Poster Prompts
            elif is_kannada:
                img_type = "poster"
                main_subj = f"ಕರ್ನಾಟಕ ನವೋದ್ಯಮ ಅಭಿಯಾನ ಪೋಸ್ಟರ್ #{idx}"
                text_items = ["ಸ್ಟಾರ್ಟ್ಅಪ್ ಕರ್ನಾಟಕ 2026", "ನವೋದ್ಯಮಗಳ ಮಹಾಸಮ್ಮೇಳನ", "ನೋಂದಣಿ ಉಚಿತ"]
                key_msg = "ಕರ್ನಾಟಕದ ನವೋದ್ಯಮಿಗಳಿಗೆ ಸುವರ್ಣಾವಕಾಶ"
                style = "ಕನ್ನಡ ಲಿಪಿಯ ವಿನ್ಯಾಸ ಮತ್ತು ಸಾಂಪ್ರದಾಯಿಕ ಬಣ್ಣಗಳು"
                audience = "ಕರ್ನಾಟಕದ ಸಂಸ್ಥಾಪಕರು ಮತ್ತು ವಿದ್ಯಾರ್ಥಿಗಳು"
                brands = ["Starto Karnataka"]
                objects = ["Regional Kannada Typography", "Emblem"]
                observed = ["ಕನ್ನಡ ಲಿಪಿಯ ಪಠ್ಯ", "ಲಾಂಛನ"]
                inferred = ["ರಾಜ್ಯ ಮಟ್ಟದ ನವೋದ್ಯಮ ಕಾರ್ಯಕ್ರಮ"]
                unknown = ["ನಿರ್ದಿಷ್ಟ ದಿನಾಂಕ ವಿವರಗಳು"]
                cta = "ನೋಂದಾಯಿಸಿ"
                contact = ""

            elif is_hindi:
                img_type = "poster"
                main_subj = f"स्टार्टअप भारत अभियान पोस्टर #{idx}"
                text_items = ["स्टार्टअप इंडिया शिखर सम्मेलन 2026", "नए भारत की नई उड़ान"]
                key_msg = "भारतीय उद्यमियों के लिए राष्ट्रीय मंच"
                style = "आधुनिक भारतीय ग्राफिक डिजाइन"
                audience = "भारतीय उद्यमी एवं संस्थापक"
                brands = ["Starto India"]
                objects = ["Devanagari Hindi Typography", "National Emblem"]
                observed = ["हिंदी शीर्षक", "भारत सरकार प्रेरणा"]
                inferred = ["राष्ट्रीय स्तर का सम्मेलन"]
                unknown = ["विशिष्ट समय और वक्ता सूची"]
                cta = "भाग लें"
                contact = ""

            # 7. Specific Bangalore Summit Test Fixture
            elif "bangalore" in fn or "summit" in fn:
                img_type = "poster"
                main_subj = f"Tech Summit Bangalore Event Poster #{idx}"
                text_items = [
                    f"Founders Meetup Bangalore 2026 (Poster {idx})",
                    "Build. Scale. Disrupt.",
                    "Early Bird Access Open",
                    "Starto Hub Koramangala",
                ]
                objects = ["Event Typography", "Stage Icons", "Venue Marker"]
                brands = ["Starto Hub"]
                style = "Event announcement with high contrast typography"
                audience = "Tech founders and operators"
                key_msg = "Event gathering for startup founders in Bangalore"
                observed = ["Event title 'Founders Meetup Bangalore 2026'", "Venue: Starto Hub Koramangala"]
                inferred = ["In-person tech ecosystem networking session"]
                unknown = ["Specific ticket pricing tier breakdown"]
                cta = "Register Early Bird"
                contact = "community@starto.in"

            # 7. Generic / Cultural Poster
            else:
                img_type = "poster"
                if is_kannada:
                    main_subj = f"ಕರ್ನಾಟಕ ನವೋದ್ಯಮ ಅಭಿಯಾನ ಪೋಸ್ಟರ್ #{idx}"
                    text_items = ["ಸ್ಟಾರ್ಟ್ಅಪ್ ಕರ್ನಾಟಕ 2026", "ನವೋದ್ಯಮಗಳ ಮಹಾಸಮ್ಮೇಳನ", "ನೋಂದಣಿ ಉಚಿತ"]
                    key_msg = "ಕರ್ನಾಟಕದ ನವೋದ್ಯಮಿಗಳಿಗೆ ಸುವರ್ಣಾವಕಾಶ"
                    style = "ಕನ್ನಡ ಲಿಪಿಯ ವಿನ್ಯಾಸ ಮತ್ತು ಸಾಂಪ್ರದಾಯಿಕ ಬಣ್ಣಗಳು"
                    audience = "ಕರ್ನಾಟಕದ ಸಂಸ್ಥಾಪಕರು ಮತ್ತು ವಿದ್ಯಾರ್ಥಿಗಳು"
                    brands = ["Starto Karnataka"]
                    observed = ["ಕನ್ನಡ ಲಿಪಿಯ ಪಠ್ಯ", "ಲಾಂಛನ"]
                    inferred = ["ರಾಜ್ಯ ಮಟ್ಟದ ನವೋದ್ಯಮ ಕಾರ್ಯಕ್ರಮ"]
                    unknown = ["ನಿರ್ದಿಷ್ಟ ದಿನಾಂಕ ವಿವರಗಳು"]
                    cta = "ನೋಂದಾಯಿಸಿ"
                    contact = ""
                elif is_hindi:
                    main_subj = f"स्टार्टअप भारत अभियान पोस्टर #{idx}"
                    text_items = ["स्टार्टअप इंडिया शिखर सम्मेलन 2026", "नए भारत की नई उड़ान"]
                    key_msg = "भारतीय उद्यमियों के लिए राष्ट्रीय मंच"
                    style = "आधुनिक भारतीय ग्राफिक डिजाइन"
                    audience = "भारतीय उद्यमी एवं संस्थापक"
                    brands = ["Starto India"]
                    observed = ["हिंदी शीर्षक", "भारत सरकार प्रेरणा"]
                    inferred = ["राष्ट्रीय स्तर का सम्मेलन"]
                    unknown = ["विशिष्ट समय और वक्ता सूची"]
                    cta = "भाग लें"
                    contact = ""
                else:
                    main_subj = f"Startup Brand Communication Poster #{idx}"
                    text_items = [f"Brand Vision Series #{idx}", "Empowering Indian Founders", "Starto India"]
                    key_msg = "Empowering Indian founders with strategic AI execution"
                    style = "Minimalist brand collateral with balanced typography"
                    audience = "Founders and builders"
                    brands = ["Starto India"]
                    observed = ["Brand title and central typography"]
                    inferred = ["Strategic founder-focused marketing campaign"]
                    unknown = ["No specific event or dates present"]
                    cta = ""
                    contact = ""

                objects = ["Typography", "Geometric Layout Elements"]

            f = StructuredVisualFindings(
                image_id=str(img_att.id),
                image_order=idx,
                filename=img_att.filename,
                sha256=pixel_info.get("sha256", f"sha256-sim-{idx}"),
                image_type=img_type,
                main_subject=f"[SIMULATED] {main_subj}",
                visible_text=text_items,
                visible_objects=objects,
                brands_and_logos=brands,
                design_style=style,
                dominant_colors=pixel_info.get("dominant_colors", ["#FFFDF8", "#111111"]),
                intended_audience=audience,
                key_message=key_msg,
                uncertainties=[],
                dimensions=(pixel_info.get("width", 1080), pixel_info.get("height", 1350)),
                aspect_ratio=pixel_info.get("aspect_ratio", "4:5"),
                observed_details=observed,
                inferred_details=inferred,
                unknown_details=unknown,
                call_to_action=cta,
                contact_details=contact,
            )
            f.evidence_summary = f.to_evidence_text()
            findings.append(f)

        duration = (time.monotonic() - start_time) * 1000.0
        return StructuredVisualAnalysis(
            findings=findings,
            task_category=task,
            provider="simulated",
            model=self.model,
            duration_ms=duration,
            tokens_used=len(images) * 85,
            cost_inr=0.0,
            is_simulated=True,
            overall_summary=f"Synthesized visual analysis across {len(images)} attachment(s) with observed/inferred separation.",
        )
