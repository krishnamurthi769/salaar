import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.test")
import django
django.setup()

from apps.missions.models import Mission
from apps.missions.engine import generate_business_blueprint
import re

scenarios = [
    ("Scenario 1: Warangal Tea Stall", Mission(title="Tea Stall", objective="I want to start a tea stall in Warangal with a ₹80,000 budget.", location="Warangal")),
    ("Scenario 2: Tiruppur Tailoring Unit", Mission(title="Tailoring Unit", objective="I want to launch a tailoring unit in Tiruppur with a ₹3 lakh budget.", location="Tiruppur")),
    ("Scenario 3: D2C Skincare Brand", Mission(title="D2C Skincare", objective="I want to start a D2C skincare brand with a ₹15 lakh budget.", location="")),
    ("Scenario 4: Patna Tuition Centre", Mission(title="Tuition Centre", objective="I want to start a tuition centre in Patna with a ₹2 lakh budget.", location="Patna")),
    ("Scenario 5: Bengaluru Cloud Kitchen", Mission(title="Bengaluru Cloud Kitchen", objective="I want to open a cloud kitchen in Bengaluru with a ₹25 lakh budget.", location="Bengaluru")),
    ("Scenario 6: Bike Service Garage", Mission(title="Bike Service Garage", objective="I want to start a bike service garage with a ₹8 lakh budget.", location="")),
    ("Scenario 7: Kanchipuram Saree Shop", Mission(title="Saree Shop", objective="I want to open a saree shop in Kanchipuram with a ₹12 lakh budget.", location="Kanchipuram")),
    ("Scenario 8: Mobile Repair Kiosk", Mission(title="Mobile Repair", objective="I want to start a mobile repair kiosk with a ₹1.5 lakh budget.", location="")),
    ("Scenario 9: Kochi Bakery", Mission(title="Artisan Bakery", objective="I want to open a small bakery in Kochi with a ₹6 lakh budget.", location="Kochi")),
    ("Scenario 10: Freelancer to Agency", Mission(title="Digital Agency", objective="I want to transition from a freelancer to an agency with a ₹1 lakh budget.", location="")),
    ("Flagship: Hyderabad Cloud Kitchen", Mission(title="Cloud Kitchen", objective="I want to open a cloud kitchen in Hyderabad with a ₹5 lakh budget.", location="Hyderabad")),
]

print("=== SCENARIO EVIDENCE TIER AUDIT ===")
for name, m in scenarios:
    bp = generate_business_blueprint(m)
    v_count = len(re.findall(r'\[VERIFIED\]', bp))
    a_count = len(re.findall(r'\[ASSUMPTION\]', bp))
    c_count = len(re.findall(r'\[CALCULATED', bp))
    u_count = len(re.findall(r'\[UNKNOWN\]', bp))
    total_figs = v_count + a_count + c_count + u_count

    # Find disclaimer line
    disc_m = re.search(r'\*(?:All invariants verify.*?)\*', bp)
    disc_text = disc_m.group(0) if disc_m else "None"

    print(f"\n{name}:")
    print(f"  Verified: {v_count}")
    print(f"  Assumption: {a_count}")
    print(f"  Calculated: {c_count}")
    print(f"  Unknown: {u_count}")
    print(f"  Total Tiered Figures: {total_figs}")
    print(f"  Disclaimer: {disc_text}")
