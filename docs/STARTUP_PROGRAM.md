# Sarvam Startup Program — what we have, and how to move up

## Where we actually are

We are **in**, at the **starter tier**. The acceptance email (21 Aug) granted:

| What | Detail |
|---|---|
| Credits | **₹1,000**, valid 3 months |
| APIs unlocked | STT, TTS, LLM, Translate, document digitisation |
| Access | Full docs + developer community |
| Limits | **Starter tier rate limits** |

The published programme terms are larger — **6–12 months of credits matched to scale,
priority support with direct access to Sarvam's engineering team, and co-branded case
studies with launch amplification.** Starter is the door, not the room.

## What that means practically

₹1,000 of credits is roughly **a few hundred real conversations**. That is enough to prove
the product works and not enough to run it. So the credits should be spent on **evidence**,
not on casual testing:

1. Run the verifier once (`make verify-sarvam`) — costs almost nothing, proves every
   capability answers.
2. Run a small, deliberate set of real conversations — the demo account's questions, in
   three languages. Capture the usage numbers.
3. Do not burn credits on development loops. Use the fake provider (`LLM_DEFAULT_PROVIDER=fake`)
   for that; it is what it is for.

## What earns the upgrade

The programme's own wording says what they want: **usage at scale, and a case study they
would be proud to co-publish.** So the case for an upgrade is:

- **Numbers.** Requests, tokens, languages, p95 latency — from `GET /v1/usage/public`.
  This is why that table exists.
- **A specific story.** Not "an AI assistant". "A tea-stall owner in Warangal asks in Telugu
  and gets a costed plan citing her own rent agreement."
- **Visible use of the stack.** We use LLM, TTS, STT and Translate — four of the five
  capabilities. Say so; it is unusual and it matters to them.
- **The badge.** "Powered by Sarvam" is a condition of the programme. It should be in the
  product now, not after the upgrade request.

## The ask, in one paragraph

When writing to them, lead with what we have already done, not what we want:

> We were accepted to the Startup Program in August and have built Salaar on your LLM, TTS,
> STT and Translate APIs. In [month] we served [N] requests across [M] Indian languages at
> [X]ms p95. Our users are small-business owners in tier-2 and tier-3 towns, and the
> language APIs are the product, not a feature. We are writing to ask about the next tier of
> credits and priority support as we move from pilot to production.

That is a different letter from "please partner with us", and it is the one that gets a reply.

## Second door: Sarvam Champions

Lower bar, faster answer. Open to *"anyone who has shipped something real on Sarvam"* —
proof of work plus presence in their Discord/X community. As a small team this is the
realistic way to get into direct contact with their product and engineering people, and a
Champion who ships becomes a Startup Program reference.

## What NOT to do

- **Do not overstate the relationship.** "Partnered with Sarvam" is not true yet. "Selected
  for the Sarvam Startup Program" is, and it is on the public LinkedIn post already.
- **Do not ask for marketing before showing usage.** The amplification offer exists, but it
  is earned with numbers.
- **Do not let the credits lapse.** Three months is short. Spend them on evidence early.
