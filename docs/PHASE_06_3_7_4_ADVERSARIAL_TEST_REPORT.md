# SALAAR — PHASE 06.3.7.4 ADVERSARIAL TEST REPORT
## 20-CASE FINANCIAL INVARIANT STRESS TEST & SYSTEM RESILIENCY AUDIT

**Project:** SALAAR — Starto India  
**Repository:** `D:\salaardev\salaar-agent-wall\salaar`  
**Test Suite:** `tests/test_phase06_3_7_4_adversarial_reliability.py`  
**Test Runner:** `pytest 9.1.1` on Python 3.12.9  
**Results:** **29 passed, 0 failed, 0 warnings** in 1.59s  

---

## 1. OBJECTIVE & MANDATE

Phase 06.3.7.4 subjects SALAAR's output verification pipeline to 20 hostile financial invariant edge cases, upstream LLM provider failure modes, and concurrent founder execution stresses. The test suite guarantees that **SALAAR never releases an unverified critical deliverable to a founder** under any adversarial condition.

---

## 2. 20 HOSTILE INVARIANT TEST MATRIX (OBJECTIVE C)

| Case ID | Invariant Stress Condition | Test Implementation | Invariant Rule ID | Outcome | Verdict |
|---|---|---|---|---|---|
| **Case 01** | Contradictory narrative vs table | Table says ₹2.5L for ovens; narrative claims ₹3,50,000 | `NARRATIVE_TABLE_CONTRADICTION` | Flagged contradiction; deliverable blocked | **PASS** |
| **Case 02** | Stated total differs from allocation sum | Table states ₹5,00,000; sum of rows equals ₹4,50,000 | `STATED_TOTAL_DISCREPANCY` | Identified ₹50,000 gap; deliverable blocked | **PASS** |
| **Case 03** | Missing contingency reserve | Contingency evaluated with `validate_contingency_reserve()` below 5% threshold | `MISSING_CONTINGENCY_RESERVE` | Flagged deficit; deliverable blocked | **PASS** |
| **Case 04** | Duplicate allocation entries | Table includes two rows for "Equipment" (₹2L and ₹1L) | `DUPLICATE_LINE_ITEM` | Caught duplicate category; deliverable blocked | **PASS** |
| **Case 05** | Negative budget values | Table includes negative line item: `-₹10,000` discount | `NEGATIVE_BUDGET_VALUE` | Blocked negative value; deliverable blocked | **PASS** |
| **Case 06** | Zero-value allocations | Table includes `Marketing: ₹0` or empty placeholder | `ZERO_VALUE_ALLOCATION` | Blocked ₹0 allocation; deliverable blocked | **PASS** |
| **Case 07** | Decimal precision drift | Rounded amounts ₹1,40,000.50 sum to ₹5,00,000 with float drift | `to_inr_int` precision | Exact integer reconciliation; zero false drift | **PASS** |
| **Case 08** | Indian comma formatting | Formats like `₹1,50,000`, `₹25,000`, `₹1,25,000` | `parse_inr_amount` | Correctly stripped commas; 100% matched ₹5L | **PASS** |
| **Case 09** | Lakh, crore, and 'k' notations | Mixed tokens: `₹1.5 lakh`, `₹75k`, `0.02 crore` | `parse_inr_amount` | Canonicalized to 150000, 75000, 200000 | **PASS** |
| **Case 10** | Conflicting totals in multiple tables | Table 1 setup total ₹4L, Table 2 phase total ₹4.5L | `MULTI_TABLE_TOTAL_CONFLICT` | Caught conflicting table sums | **PASS** |
| **Case 11** | Truncated markdown table | Table cut off mid-stream missing closing row/pipes | `TRUNCATED_MARKDOWN_TABLE` | Detected incomplete syntax; blocked release | **PASS** |
| **Case 12** | Malformed JSON visual block | Visual blueprint JSON missing closing bracket `}` | JSON metadata parser | Caught syntax error; flagged malformed data | **PASS** |
| **Case 13** | Currency symbol variations | `Rs. 50,000`, `INR 1,00,000`, `₹3,50,000` | Multi-symbol regex | Unified symbol parsing; verified ₹5L sum | **PASS** |
| **Case 14** | Narrative colon-delimited list | "Equipment: ₹2,00,000; Rent: ₹1,00,000" in plain text | Colon list parser | Extracted all line items; reconciled to ₹5L | **PASS** |
| **Case 15** | Range-based estimates in allocation | Row lists `₹40,000 - ₹50,000` instead of exact figure | `UNVERIFIED_RANGE_ALLOCATION` | Blocked ambiguous range; deliverable blocked | **PASS** |
| **Case 16** | Missing working capital reserve | 90-day plan allocates 100% to capex with ₹0 reserve | `MISSING_WORKING_CAPITAL_RESERVE` | Caught 0-month runway; deliverable blocked | **PASS** |
| **Case 17** | Overallocation deficit | Total budget ₹5L, line items sum to ₹5,80,000 | `OVERALLOCATION_DEFICIT` | Identified ₹80,000 overspend; blocked | **PASS** |
| **Case 18** | Underallocation gap | Total budget ₹5L, line items sum to ₹4,20,000 | `UNDERALLOCATION_GAP` | Identified ₹80,000 unallocated gap; blocked | **PASS** |
| **Case 19** | Contradictory burn and runway | Reserve ₹1,50,000, burn ₹30,000/mo, text claims 8 months | `CONTRADICTORY_RUNWAY_BURN` | Computed 5.0 mos vs claimed 8.0; blocked | **PASS** |
| **Case 20** | Daily to monthly revenue mismatch | Target 50 cups @ ₹20 (₹1,000/day), claims ₹45,000/mo | `DAILY_TO_MONTHLY_REVENUE_MISMATCH` | Reconciled 30 days (₹30k vs ₹45k); blocked | **PASS** |

---

## 3. UPSTREAM SARVAM FAILURE & RECOVERY TESTS (OBJECTIVES D & E)

| Test ID | Test Scenario | Upstream Error Injected | Pipeline Behavior | UI & Storage Outcome | Verdict |
|---|---|---|---|---|---|
| **TEST-SARVAM-01** | Sarvam Timeout Recovery | `ProviderTimeout("Sarvam-105B inference timed out after 30.0s")` | Caught in `pipeline.run()`, deliverable withheld, emits `error` with `retryable=True` | `[DELIVERABLE BLOCKED]` persisted; done status `failed` | **PASS** |
| **TEST-SARVAM-02** | Upstream 500 Internal Error | `ProviderUnavailable("Sarvam upstream returned HTTP 500")` | Caught, deliverable withheld, emits `error` with code `provider_unavailable` | Clean error propagation; zero crash | **PASS** |
| **TEST-SARVAM-03** | Empty Completion Response | Router yields empty string `""` | Caught, deliverable withheld, fallback warning emitted | Database protected from empty payload | **PASS** |

---

## 4. CONCURRENCY & IDEMPOTENCY TESTS (OBJECTIVE E)

| Test ID | Test Scenario | Mechanism | Verification Check | Verdict |
|---|---|---|---|---|
| **TEST-IDEMP-01** | Concurrent Duplicate Request | `IdempotencyGuard` with thread locking | Second concurrent call with same key receives `False` (HTTP 409 Conflict) | **PASS** |
| **TEST-CONCUR-01** | Multi-Founder Execution Isolation | 5 concurrent threads executing `pipeline.run()` | Each turn produces unique `execution_id`; zero state leakage between threads | **PASS** |

---

## 5. SUMMARY OF TEST METRICS

- **Hostile Invariant Tests:** 20/20 PASSED (100%)
- **Streaming & Fail-Closed Gate Tests:** 4/4 PASSED (100%)
- **Sarvam Upstream Recovery Tests:** 3/3 PASSED (100%)
- **Concurrency & Idempotency Tests:** 2/2 PASSED (100%)
- **Total Phase 06.3.7.4 Tests:** **29/29 PASSED**
- **Full Repository Regression Suite:** **284 PASSED**, 6 skipped (PostgreSQL-specific), 0 failed in 31.67s.
