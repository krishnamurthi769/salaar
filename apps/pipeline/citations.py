"""DEF-CC-056 (SIGN-44, CC_TONIGHT_SPEC.md B): an answer's [n] numbers point at a passage that supports the sentence.

Measured on the demo's answers (0717964): 13 of 39 cited sentences cited a passage that does not support them; for 5,
another passage does. In one verified answer the lock-in, the notice period and the fit-out - all on page 2 - were
cited [1], which was page 1.

Before the answer check, each sentence whose cited passages all fail the check's own support test, while another
passage passes it, gets that passage's number instead (the best by overlap). A sentence no passage supports keeps its
numbers: SALAAR does not guess. A correct citation is never touched.

The gate is unchanged and no verdict can move: `output.verify` strips the numbers before every support test, and its
citation score is only reported. Because this runs before the check, the text that is checked, released, hashed and
saved is the same text.
"""
from __future__ import annotations

import re

from apps.guardrails import output as _out

MIN_OVERLAP = 0.34          # the same default the answer check uses
_MARKER = re.compile(r"\[(\d{1,2})\]")


def _spans(text: str):
    """The answer check's sentences, with where each one sits in the text."""
    pos = 0
    for m in _out._SENTENCE.finditer(text):
        yield pos, m.start()
        pos = m.end()
    yield pos, len(text)


def correct_citations(answer: str, evidence) -> tuple[str, list[dict]]:
    """Return the answer with corrected [n] numbers, and the list of corrections made."""
    if not answer or not evidence or not _MARKER.search(answer):
        return answer, []
    sources = [f"{getattr(e, 'title', '')} {getattr(e, 'text', '')}".strip() for e in evidence]
    tokenised = [(_out._content_terms(s), _out._numbers(s)) for s in sources]
    out, last, fixes = [], 0, []
    for a, b in _spans(answer):
        sentence = answer[a:b]
        markers = list(_MARKER.finditer(sentence))
        if not markers:
            continue
        cited = [int(m.group(1)) - 1 for m in markers]
        body = _MARKER.sub(" ", sentence)
        terms, numbers = _out._content_terms(body), _out._numbers(body)
        supports = [i for i, (st, sn) in enumerate(tokenised) if _out._supports_pre(terms, numbers, st, sn, MIN_OVERLAP)]
        if not supports or any(i in supports for i in cited):
            continue                                    # nothing better to point at, or already right
        best = max(supports, key=lambda i: _out._overlap_pre(terms, tokenised[i][0]))
        first = markers[0]
        fixed = sentence[:first.start()] + f"[{best + 1}]" + re.sub(r"\s*\[\d{1,2}\]", "", sentence[first.end():])
        out.append(answer[last:a]); out.append(fixed); last = b
        fixes.append({"from": [c + 1 for c in cited], "to": best + 1})
    out.append(answer[last:])
    return "".join(out), fixes
