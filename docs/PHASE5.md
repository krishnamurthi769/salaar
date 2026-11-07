# Phase 5 — Product

Phase 5 makes SALAAR something a person pays for: usage is metered honestly, plans and
subscriptions have real entitlements, and money moves exactly once.

## What shipped

### The token ledger (`apps/billing/services.py`)
Append-only, with `balance_after` stored on each row, so a statement is reconstructable and a
balance read is O(1). Appends lock the user row inside a transaction, so two concurrent
charges cannot both read the same opening balance. A zero or negative charge is a no-op and
can never become a credit.

### Entitlements and the exhaustion path
`resolve_entitlements` maps a user to their plan (falling back to Free), quota, features and
live subscription. The pipeline checks the entitlement **before retrieval and before any
agent runs**, so an exhausted account never spends money on work it cannot pay for. The
stream returns a `limit` event carrying `code: tokens_exhausted` and `upgrade_options` —
which is the upgrade path, delivered as data the UI can render as buttons.

### Subscriptions
`activate_subscription` closes whatever was live and opens the new one inside one
transaction. A partial unique index guarantees at most one live subscription per user, so a
double webhook cannot leave two.

### Payments (`gateway.py`, `checkout.py`, `webhooks.py`)
A `PaymentGateway` port with two implementations: Razorpay (primary, India-first) and a fake
gateway for tests that signs with the same HMAC scheme — so the verification code under test
is the real code. Checkout is idempotent by key; the webhook verifies the signature over the
**raw body**, dedupes by event id, and applies payment + subscription + token grant in one
transaction. Card data is never stored.

### API
`GET /v1/billing/plans` (public catalogue), `POST /v1/billing/checkout`,
`GET /v1/usage`, `POST /v1/webhooks/razorpay`.

## Exit criterion
> Payment idempotent & audited; upgrade path on exhaustion.

- `test_replaying_a_checkout_does_not_create_a_second_payment` — same key, one payment, one
  gateway order.
- `test_a_redelivered_webhook_is_applied_exactly_once` — the user is credited once, one
  subscription exists, one ledger row.
- `test_a_webhook_with_a_bad_signature_is_rejected` — 401, and nothing changes.
- `test_a_captured_payment_activates_the_subscription_and_grants_tokens` — asserts the three
  audit rows (payment captured, subscription activated, tokens granted).
- `test_an_exhausted_account_is_stopped_with_an_upgrade_path` — `limit` event with options,
  and no model call.

## Deliberate choices
- **The plan catalogue is data, not code.** Migration `0003_seed_plans` seeds Free/Pro/Scale;
  prices and quotas can be changed in the admin without a deployment.
- **A free plan cannot be checked out.** Asking to pay for something that costs nothing is a
  client error, not a payment.
- **Production refuses to boot** with a missing Razorpay key or webhook secret, because an
  unverifiable webhook is a webhook we must not trust.

## Deferred
| Deferred | Phase |
| --- | --- |
| Frontend: chat history, streaming UI, clarify chips, usage surface, visual answers | 6 |
| Output guardrail, prompt-injection adversarial suite, load testing | 7 |
| Deployment, CI/CD, monitoring, runbooks | 8 |
