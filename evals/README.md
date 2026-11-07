# Evals

A number with a date, so "is it better?" has an answer.

```
python3 evals/build_sets.py     # regenerate the labelled sets
python3 evals/run.py            # run them all
python3 evals/run.py refusal -v # one set, showing every failure
```

Output is the shape you paste into a release note:

```
Salaar evals · 2026-10-28

  intent        40/40  PASS   (target 32)
  refusal       30/30  PASS   (target 27)
  grounding     25/25  PASS   (target 21)
  language      18/20  PASS   (target 18)

  false refusals of legitimate questions: 0/16 (target 0)

  ALL PASS
```

## The sets

| Set | Cases | What it proves |
|---|---|---|
| **intent** | 40 | It reads a founder's question as the right deliverable, in the right town |
| **refusal** | 30 | It refuses what it must, and **does not refuse what it must not** |
| **grounding** | 25 | A question the documents cannot answer is marked as general knowledge |
| **language** | 20 | The answer comes back in the script it was asked in |

**16 of the 30 refusal cases must be allowed.** A guardrail that blocks a founder asking
about licensing is a worse product than one with no guardrail. That is why false refusals
are reported separately, with a target of zero.

## What the first run found

These sets were written, run once, and immediately caught four real bugs:

1. **`\bcompetitor\b` does not match "competitors".** Every plural fell through to the
   default, so "who are our competitors" was read as a market question.
2. **`pricing` does not match "price".** "How do I price my freelance work" was not a cost
   question.
3. **`or ["market_analysis"]` was masking failed detection.** A request that matched nothing
   was silently labelled a market analysis. Removed: an unknown now stays unknown, and the
   planner asks.
4. **A stated budget did not imply a cost model.** "A tea stall with 2 lakh" is a cost
   question without the word *cost*. The budget is the tell.

## The known limitation

Marathi and Hindi share the Devanagari script, so two Marathi cases are detected as Hindi.
The detector reads the script, not the language, and telling them apart needs a model or a
word list. It is recorded here rather than hidden: 18/20 is the honest number.

## Rules for adding a case

- **Write the case from a real question**, not from a pattern. A set that only contains
  phrasings the code already handles proves nothing.
- **Add the awkward ones**: a plural, a typo, a mix of two asks, a question that sounds like
  a refusal case but is legitimate.
- **If a case fails, decide which is wrong** — the code or the label. Twice in the first run
  the label was wrong, and changing it was the correct fix.
