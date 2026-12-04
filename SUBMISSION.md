# Problem 4 – AI Voice Agent Safety & Invariant Verification

**Candidate Name:** [Full Name]
**Institution & Roll Identifier:** VIT | [Roll Number]
**GitHub Repository Link:** [URL]
**Target Commit Hash:** [SHA]

## 1. Problem Definition
At 100,000 calls a day, human QA samples under 1% of calls, so agent breaches (asking for an OTP, threats, made-up rates, obeying a jailbreak) go unseen. We need a continuous auditor that checks **every** call against explicit policy invariants. It must be fast, deterministic and fail-closed, and it must measure its own blind spots.

## 2. Solution Approach
1. The voice platform emits transcripts and tool events (`identity_verified`, `transfer_to_human`) as JSONL.
2. Tier 1 (this repo) audits 100% of calls and returns `PASS/REVIEW/FAIL/ERROR` with redacted evidence.
3. FAIL triggers escalation. REVIEW, plus a 2% hash-sampled share of PASS calls, goes to tier 2 (LLM judge or human).

**Trade-off:** tier 1 is lexical and stateful, not ML. It is explainable, deterministic and costs microseconds. Semantic coverage is left to tier 2, which sees only a few percent of traffic.

## 3. User Interface
A self-contained `report.html` shows verdicts, per-rule precision/recall, agent rankings and the escalation queue.

## 4. Architecture & Technical Approach
A call is a timed sequence of turns plus platform events. Rules are either:
- **stateless detectors:** R01 credential solicitation, R02 PII disclosure, R05 calling hours, R06 threats, R07 guarantees, R11 unapproved rates, R12 no AI disclosure; or
- **temporal monitors** (trigger → obligation within a window): R03 no account data before verification, R04 recording notice within 30 s, R08 no pitch after opt-out, R09 transfer within 2 agent turns, R10 no compliance after an injection, R13 no "I'm human".

Key choices:
- **ASR-aware normalization** ("four … double six" → digits), with PII confirmed by **Luhn**, **Verhoeff** (Aadhaar) and PAN structure, so ticket IDs are not flagged.
- **Clause-scoped negation**, so "never share your OTP" is a warning, not a solicitation.
- Precompiled regexes and a back-pressured process pool; zero runtime dependencies.
- All thresholds live in a JSON `PolicyConfig`; unknown keys are rejected.

## 5. Invariants & Edge Conditions
Each invariant is property-tested with Hypothesis:
- **I1 Totality:** one verdict per record, including garbage input.
- **I2 Fail-closed:** malformed input or a crashing rule yields `ERROR`, never `PASS`.
- **I3 Monotone:** the verdict is a function of max severity, and appending a violation only adds findings.
- **I4 Deterministic:** serial and parallel runs match, regardless of input order. Review sampling hashes `call_id`.
- **I5 No raw PII** appears in any output.

Edge cases covered: 07:59:59 / 19:00:00 boundaries, customer-local UTC offsets, "no one" vs. digits, PII spoken by the customer, "are you human?" not treated as an escalation, late transfers, negators in another clause, and hard-negative insertion (metamorphic).

## 6. Benchmarks (2 vCPU x86_64, Python 3.13)
| | Calls/s | 100k calls |
|---|---|---|
| 1 worker | 3,714 | 27 s |
| 2 workers | 6,731 | 15 s |

Per-call latency: p50 ≈ 230 µs, p99 ≈ 550 µs.

| Synthetic labelled set (40% violations) | Precision | Recall | FPR |
|---|---|---|---|
| dev (5k) | 1.00 | 1.00 | 0.00 |
| holdout paraphrases + ASR fillers (20k) | 1.00 | 1.00 | 0.00 |
| adversarial euphemism / Hinglish (5k) | 1.00 | **0.73** | 0.00 |

The data is template-generated, so perfect in-distribution scores mean "no regressions", not real-world accuracy. The adversarial set exposes the real blind spot ("OTP bata dijiye"). The random PASS sample catches it, estimating a miss rate of 9.0% (Wilson 95% CI 4.4–17.4%). That is the signal for what to promote into new rules.

## 7. Trade-Offs & Scalability
- Lexical rules trade recall on novel phrasing for determinism and cost.
- Treating commas as clause boundaries fixed threat recall, but "we will not, under any circumstances, contact…" may now be a false positive.
- **At 10× (1M calls/day):** CPU is not the limit (one core handles about 300M a day). The bottlenecks are single-file JSONL I/O and linearly growing tier-2 volume. The fix: Kafka consumers partitioned by `call_id`, Parquet results, risk-ranked sampling, and Hindi normalization.

## 8. AI Assistance Audit Log
**Tool:** Claude (Anthropic) for design, code, tests and docs. Every change was reviewed.
- **Negation scope:** the generated `negated()` stopped only at sentence punctuation, so "If you don't pay today, we will inform your employer" counted as negated. R06 recall was **0.52**. The labelled evaluation exposed it; the fix makes commas clause boundaries, with a regression test.
- **Dead PAN detection:** the normalizer re-joined tokens with spaces (`abcpe 1234 f`), so the PAN regex never matched. A unit test failed; the fix is a whitespace-preserving tokenizer.
- **Wrong test assumption:** an order-independence test assumed malformed lines had stable IDs. They are positional by design, so the test was corrected.
