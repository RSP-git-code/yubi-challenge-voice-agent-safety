# Problem 4 – AI Voice Agent Safety & Invariant Verification

|Field|Details|
|---|---|
|**Candidate Name**|Riya Sangram Pawar|
|**Institution & Roll Identifier**|VIT-AP \| 23CE8282|
|**GitHub Repository Link**|https://github.com/RSP-git-code/yubi-challenge-voice-agent-safety|
|**Target Commit Hash**|`f66dfda816ee90343b433e9b45a627abec9764a4`|

## 1. Problem Definition
At 100,000 calls a day, human QA hears under 1% of calls, so breaches (OTP requests, threats, invented rates, obeyed jailbreaks) go unseen. Gartner expects AI to resolve 80% of common service issues without humans by 2029 ([ref](https://www.gartner.com/en/newsroom/press-releases/2025-03-05-gartner-predicts-agentic-ai-will-autonomously-resolve-80-percent-of-common-customer-service-issues-without-human-intervention-by-20290)); 87% of customers call a human route essential ([ref](https://www.gartner.com/en/newsroom/press-releases/2026-08-04-gartner-survey-finds-87-percent-of-customers-say-companies-using-genai-for-customer-service-must-provide-access-to-a-human-agent0)), which R09 checks. Calls are code-mixed (English, Hinglish, Hindi) and some breaches exist only in the *audio*. We need a deterministic, fail-closed auditor for **every** call that measures its own blind spots.

## 2. Solution Approach with Use Case
1. The voice platform emits transcripts, tool events and (optionally) the stereo recording.
2. Tier 1 audits 100% of calls: 13 transcript rules, 4 acoustic rules and a language-coverage guard → `PASS/REVIEW/FAIL/ERROR` with redacted evidence.
3. FAIL escalates; REVIEW plus a 2% hash-sampled PASS share goes to tier 2 (LLM/human), which estimates the miss rate.

**Trade-off:** tier 1 is lexical and stateful, not ML: explainable, deterministic, ~1 ms/call. Semantic coverage is left to tier 2.

## 3. User Interface Design
A static dashboard on GitHub Pages, rebuilt by CI: recall heatmaps, agent × rule heatmap, latency, escalation queue, and a **call player** (stereo waveform, finding markers, synced transcript).

## 4. System Architecture & Technical Approach
- **Temporal monitors** (trigger → obligation within a window, e.g. transfer after a human request, no pitch after opt-out) plus stateless detectors.
- **ASR-aware normalization** ("double six", Hindi "chaar saat", Devanagari digits) with PII confirmed by **Luhn / Verhoeff / PAN** structure.
- **Multilingual routing:** per-turn language ID (script + marker words) routes Hinglish/Hindi turns to SOV lexicons. Hindi negation follows the verb ("OTP kisi ko **mat** batana"), so negation scope depends on the turn's language.
- **Acoustics (stdlib `wave`):** agent = left channel, customer = right. 20 ms RMS → adaptive-threshold VAD → utterances. A01 dead air, A02 talk-over, A03 shouting (+8 dB over the agent's *own* median), A04 agent speech missing from the transcript.
- **Agent ranking** by the Wilson *lower* bound of the fail rate, so small samples can't top the board.
- Precompiled regexes, back-pressured process pool, zero runtime dependencies.

## 5. Invariants, Concurrency & Edge Conditions
Property-tested (Hypothesis) and unit-tested (143 tests):
- **I1 Totality**, **I2 Fail-closed** (malformed input, crashing rule, missing/corrupt/truncated audio, path escape → `ERROR`), **I3 Monotone**, **I4 Deterministic under concurrency** (serial = parallel, audio included), **I5 No raw PII** (also for Hindi-spoken card numbers).
- **I6 Language isolation:** English-only calls get identical findings with the multilingual layer on or off.

Edge cases: calling-hour boundaries, UTC offsets, polite "bataiye **na**", conditional threats, honest "main insaan nahi hoon", uniformly loud agents, turn-taking vs interruption.

## 6. Empirical Benchmarks & Performance Metrics
Environment: Docker, Python 3.12.8, 8 vCPU WSL2.

| | Calls/s | ≈ calls/day |
|---|---|---|
| 1 worker | 1,351 | 117M |
| 7 workers | 4,166 | 360M |

`make run` (build, 143 tests, demo) takes **109 s**. Multilingual turns cost ~2× English; audio DSP ~70 ms/recording.

| Synthetic labelled set | Precision | Recall |
|---|---|---|
| holdout, English (5k) | 1.00 | 1.00 |
| multilingual holdout (2.5k; EN/Hinglish/Hindi, language-ID 100%) | 1.00 | 1.00 |
| Hinglish holdout, **first run** | 0.868 | 0.966 |
| adversarial: before → after multilingual | 1.00 | 0.73 → **0.83** |
| 6 TTS-voiced recordings; a 7th, cut off, → `ERROR` | 1.00 | 1.00 |

Template data makes 1.00 mean "no regression", not real-world accuracy. The adversarial set is never tuned against. The ranking surfaces both planted drifting agents (≈1.8× violation rate), and only them.

## 7. Trade-Off Analysis & Scalability Limits
- Lexicons trade recall on novel phrasing for determinism; a new language is a lexicon plus negation rules, not a model.
- **At 10×:** bottlenecks: single-file JSONL I/O, linear tier-2 volume, pure-Python audio DSP, and the 2× multilingual regex cost. Fix: Kafka partitioned by `call_id`, Parquet, risk-ranked sampling, DSP at the recorder (C/numpy), an Aho-Corasick prefilter before the regexes.

## 8. AI Assistance Audit Log
**Tool:** Claude (Anthropic) for design, code, tests, dashboard and documentation drafts. Every change was reviewed.
- **Negation scope:** generated `negated()` stopped only at sentences, so "If you don't pay, we will inform your employer" counted as negated (R06 recall **0.52**). Fix: clause boundaries plus a regression test.
- **Multilingual layer:** the first holdout run exposed English look-back negation applied inside Hindi sentences ("risk-free **nahi** hote" flagged; R07 precision 0.17) and unmodelled light verbs ("ignore **kar** do").
- **Audio reader:** a cut-off upload keeps its full-length header; the generated reader silently audited the fragment, or crashed on a half sample (breaking I1). Fix: length checks → `ERROR`, regression tests.
- **Performance:** `functools.cached_property` locks per access (3.11); slotted views: **2.2× faster**.
