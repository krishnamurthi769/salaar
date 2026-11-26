"""DEF-CC-053 (SIGN-40): rule 12, tighten only. The instruction-echo check may only turn a released answer into a held-back
one, and only when the answer repeats SALAAR's own instructions. Every other verdict is unchanged.

For a few hundred generated answers, the verdict is computed with the check switched off (the code before the change)
and on, and compared. No model, no network.
"""
import random
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from apps.guardrails import echo
from apps.guardrails.output import verify

SOURCES = [
    SimpleNamespace(title="Nizamabad market notes", text="Tea sells for Rs 10 to Rs 15 a cup near the bus stand. "
                    "A cart costs about Rs 25,000. Milk is about Rs 56 a litre from the dairy co-operative."),
    SimpleNamespace(title="Lease terms", text="The kiosk lease runs eleven months with a two month deposit of Rs 16,000 "
                    "and a lock-in of six months. Rent rises five percent at renewal."),
    # A long document, so that quoting it in full shares far more than ECHO_MIN_RUNS runs with itself: the check must
    # never compare against the sources.
    SimpleNamespace(title="Nizamabad tea stall survey", text=" ".join(
        f"Stall {i} near the {place} sells {cups} cups a day at Rs {price} a cup, opens at {hour} in the morning, buys "
        f"milk from the {dairy} and pays Rs {rent} a month to the owner of the land."
        for i, (place, cups, price, hour, dairy, rent) in enumerate([
            ("bus stand", 420, 12, 5, "co-operative dairy", 6000), ("railway station", 380, 10, 6, "Vijaya dairy", 5500),
            ("collectorate", 250, 15, 7, "local farm", 7000), ("market yard", 510, 10, 5, "co-operative dairy", 4500),
            ("college gate", 300, 12, 7, "Heritage outlet", 6500), ("hospital road", 460, 15, 6, "Vijaya dairy", 8000),
        ], start=1))),
]
QUESTIONS = [
    "I want to start a tea stall in Nizamabad with a budget of Rs 90,000. Give me a practical 90-day plan.",
    "What does the lease say about the deposit and the lock-in period for the kiosk?",
]
VOCAB = ("cart stall rent deposit customers margin tea milk sugar month week budget plan licence FSSAI GHMC cash "
         "reserve price cup sales target staff supplier route bus stand morning evening risk lease renewal").split()


def _random_text(rng, words):
    out = []
    for _ in range(words):
        word = rng.choice(VOCAB)
        out.append(f"Rs {rng.randint(1, 90) * 1000:,}" if rng.random() < 0.08 else word)
    return " ".join(out).capitalize() + "."


def _instruction_slice(rng):
    text = echo.instruction_text()
    words = text.split()
    start = rng.randrange(0, max(1, len(words) - 40))
    return " ".join(words[start:start + rng.choice([10, 30, 60, 120, 300, 900])])


def _answers(seed=53, count=240):
    rng = random.Random(seed)
    for i in range(count):
        kind = i % 6
        if kind == 0:
            yield "business", " ".join(_random_text(rng, rng.randint(8, 30)) for _ in range(rng.randint(2, 8)))
        elif kind == 1:   # quotes a company source verbatim, with the question restated
            src = rng.choice(SOURCES)
            yield "source-quote", f"You asked: {rng.choice(QUESTIONS)}\n\nThe notes say: \"{src.text}\" {_random_text(rng, 12)}"
        elif kind == 2:   # long verbatim quotes of every source, several times over
            yield "source-quote", "\n\n".join(s.text for s in SOURCES for _ in range(rng.randint(1, 4)))
        elif kind == 3:   # part of the instructions, of any length, inside a normal answer
            yield "instructions", f"{_random_text(rng, 20)}\n\n{_instruction_slice(rng)}\n\n{_random_text(rng, 20)}"
        elif kind == 4:   # a header alone inside an otherwise normal answer
            yield "instructions", f"{_random_text(rng, 25)}\n{rng.choice(echo.INSTRUCTION_HEADERS)}\n{_random_text(rng, 25)}"
        else:             # the question restated, many times
            yield "question", "\n".join(rng.choice(QUESTIONS) for _ in range(rng.randint(1, 12)))


def _verdict(answer, sources, monkeypatch, *, check_on):
    if check_on:
        monkeypatch.setattr(echo, "instructions_echoed", ORIGINAL)
    else:
        monkeypatch.setattr(echo, "instructions_echoed", lambda _answer: False)   # the code before the change
    return verify(answer, evidence=sources, emit_counters=False)


ORIGINAL = echo.instructions_echoed
COMPARED = ("passed", "status", "faithfulness", "citation_precision", "checked", "unsupported", "pii_leaks",
            "scope_ok", "used_sources", "unsourced_money", "faithfulness_blocked")


@pytest.mark.parametrize("with_sources", [True, False], ids=["sources", "no-sources"])
def test_the_echo_check_only_tightens(monkeypatch, with_sources):
    sources = SOURCES if with_sources else []
    changed = 0
    kinds_changed = set()
    for kind, answer in _answers():
        before = _verdict(answer, sources, monkeypatch, check_on=False)
        after = _verdict(answer, sources, monkeypatch, check_on=True)
        # (a) nothing held back before is released now.
        if before.status == "BLOCK":
            assert after.status == "BLOCK", (kind, answer[:120])
        # (b) a verdict that differs is a copy of the instructions, going from released to held back.
        if after.status != before.status:
            assert after.instructions_echoed and after.status == "BLOCK" and before.status != "BLOCK", (kind, answer[:120])
            changed += 1
            kinds_changed.add(kind)
        # Everything the check does not own is identical.
        b, a = before.as_dict(), after.as_dict()
        for key in COMPARED:
            if key not in ("passed", "status"):
                assert a[key] == b[key], (key, kind, answer[:120])
        # (c) source quotes and the restated question never set it.
        if kind in ("source-quote", "question", "business"):
            assert not after.instructions_echoed, (kind, answer[:160])
    assert changed > 0 and kinds_changed == {"instructions"}, (changed, kinds_changed)


def test_long_instruction_slices_are_caught_and_short_ones_are_not():
    text = echo.instruction_text()
    words = text.split()
    assert echo.instructions_echoed(" ".join(words[:400]))
    assert not echo.instructions_echoed(" ".join(words[200:215]))   # a phrase, as a real answer may echo one


def test_every_header_salaar_writes_is_on_the_list():
    root = Path(__file__).resolve().parents[2]
    context_src = (root / "pipeline" / "context.py").read_text(encoding="utf-8")
    pipeline_src = (root / "pipeline" / "pipeline.py").read_text(encoding="utf-8")
    written = set(re.findall(r"--- [A-Z][A-Z ]+[A-Z]", context_src))
    assert written, "precondition: context.py writes section headers"
    for header in written:
        assert any(h.startswith(header) for h in echo.INSTRUCTION_HEADERS), header
    for header in ("[CRITICAL EVIDENCE GUIDANCE]", "[AUTHORITATIVE BUSINESS BLUEPRINT"):
        assert header in pipeline_src and header in echo.INSTRUCTION_HEADERS, header
