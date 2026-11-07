"""Share the answer: a document you can print, text you can paste into a chat.

A founder does not act on a plan alone — they send it to a partner or paste it into a
family group. Until now the answer lived only on the screen.
"""
from django.test import TestCase

from apps.export.document import render
from apps.export.share import for_whatsapp

ANSWER = """# Cloud kitchen in Hyderabad

The idea is viable, with one caveat: ₹1 lakh is tight.

## Where the money goes

- **Rent** — ₹60,000 a month
- **Staff** — ₹45,000 for two
- *Roughly* two people

## Unit economics

| Item | Amount |
| --- | --- |
| Price | ₹180 |
| Contribution | ₹85 |

```chart
{"series": [{"label": "Rent", "value": 60000}]}
```

**Do this next:** sign one restaurant partner this week.
"""


class Pdf(TestCase):
    def test_it_produces_a_real_pdf(self):
        pdf = render(title="Cloud kitchen plan", markdown=ANSWER)
        assert pdf[:4] == b"%PDF"
        assert len(pdf) > 2000

    def test_a_chart_block_is_not_dumped_into_the_document(self):
        """The machine part of a visual is noise in print."""
        pdf = render(title="t", markdown=ANSWER)
        assert b'"series"' not in pdf

    def test_it_survives_an_empty_answer(self):
        assert render(title="t", markdown="")[:4] == b"%PDF"

    def test_it_survives_awkward_markdown(self):
        awkward = "#### \n\n- \n\n| | |\n\n**\n\n```\nunclosed"
        assert render(title="t", markdown=awkward)[:4] == b"%PDF"


class WhatsApp(TestCase):
    def test_markdown_bold_becomes_whatsapp_bold(self):
        """WhatsApp bold is *one* asterisk; markdown bold is two."""
        out = for_whatsapp("**Do this next:** sign one partner.")
        assert "*Do this next:*" in out
        assert "**" not in out

    def test_markdown_italic_becomes_whatsapp_italic(self):
        out = for_whatsapp("*Roughly* two people")
        assert "_Roughly_" in out

    def test_a_heading_becomes_a_bold_line(self):
        out = for_whatsapp("## Where the money goes")
        assert out.strip() == "*Where the money goes*"

    def test_a_table_becomes_readable_lines(self):
        """A table pasted into a chat is unreadable."""
        out = for_whatsapp(ANSWER)
        assert "|" not in out
        assert "• Price — ₹180" in out

    def test_a_chart_block_is_dropped(self):
        assert "series" not in for_whatsapp(ANSWER)

    def test_the_rupee_sign_survives(self):
        assert "₹" in for_whatsapp(ANSWER)

    def test_a_link_keeps_its_text(self):
        assert "the guide" in for_whatsapp("See [the guide](https://x.com/a) now.")

    def test_it_does_not_leave_great_gaps(self):
        assert "\n\n\n" not in for_whatsapp(ANSWER)
