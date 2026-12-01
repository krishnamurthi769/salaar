"""LOOKUP-REACH-01 (SIGN-44, CC_TONIGHT_SPEC.md D): the short, sourced answer reaches all seven ways of asking.

The owner's seven-audience test (WHO_SALAAR_IS_FOR.md) asks one lease question seven ways. On 0717964, 5 of 7 got the
short answer: the student's 18-word sentence was over the 15-word limit, and the CEO's terse request had no question
word. The rule now allows 20 words and terse fact requests, and keeps out two traps found on the owner's own 142 saved
questions (marketing tactics; two questions in two sentences): none of those 142 changes. No model, no network.
"""
import pytest

from apps.pipeline.lookup import is_narrow_lookup

SEVEN = {
    "student": "how much is my room rent and by which date do i have to pay it every month?",
    "freelancer": "what's the monthly rent for my coworking desk and when is it due?",
    "village shop": "dukaan ka kiraya kitna hai aur kab tak dena hai?",
    "local business": "What rent do we pay each month for the shop, and what's the due date?",
    "investor": "What is the monthly rent in this lease and when is it payable?",
    "startup founder": "What's our monthly office rent and when is it due?",
    "tier-1 CEO": "Rent and due date from the attached lease, one line.",
}


@pytest.mark.parametrize("who", list(SEVEN))
def test_all_seven_audiences_get_the_short_answer(who):
    assert is_narrow_lookup(SEVEN[who]) is True, SEVEN[who]


@pytest.mark.parametrize("question", [
    # The owner's own saved questions that a looser rule would have taken as lookups.
    "What are 3 quick marketing tactics for a Hyderabad biryani cloud kitchen with 1 lakh budget?",
    "What are the unit economics of a cloud kitchen? Give me typical cost split per order",
    # Other ways of asking for ideas or for several things.
    "Give me some tips on negotiating this lease",
    "What strategy should I use to reduce the deposit in this lease",
    "Just the rent, the deposit, the notice period, and the lock-in from this lease",
    # Still over the limit.
    "Can you tell me what the monthly rent is in this lease agreement and also when exactly I am supposed to pay it",
])
def test_ideas_lists_and_long_questions_still_get_the_full_answer(question):
    assert is_narrow_lookup(question) is False, question
