# VoiceGuard: safety & policy invariant auditing for AI voice agents

**Yubi Engineering Campus Challenge, Problem 4: AI Voice Agent Safety & Invariant Verification**

VoiceGuard audits transcripts of calls made by autonomous voice agents. It checks each call against 13 policy and safety rules (credential phishing, PII leakage, harassment, mis-selling, prompt-injection compliance, impersonating a human, calling hours, consent, and others). Every call gets a fail-closed verdict (`PASS / REVIEW / FAIL / ERROR`), and the findings carry redacted evidence. A deterministic sample of calls is sent to a tier-2 (LLM/human) review queue, which lets you estimate the miss rate.

The runtime uses only the Python standard library. One core audits 100k calls in about 27 s.

## One-command run

```bash
make run          # docker build (runs all tests) + docker run end-to-end demo  (~1-2 min)
```

You can also run it without Docker (it creates `.venv` with hash-pinned test dependencies):

```bash
make run-local
```

Outputs are written to `out/`:

| File | What it is |
|---|---|
| `holdout_report.html` | Compliance dashboard: verdict mix, per-rule precision/recall, agent leaderboard, escalation queue |
| `*_results.jsonl` | One verdict per call, with findings and redacted evidence |
| `*_summary.json` | Metrics, latency percentiles, review-queue statistics |
| `bench.json` | Throughput benchmark and environment details |

## Other commands

```bash
PYTHONPATH=src python -m voiceguard generate --n 5000 --bank holdout --malformed 10 --out calls.jsonl
PYTHONPATH=src python -m voiceguard audit --input data/sample_calls.jsonl --config config/policy.example.json
PYTHONPATH=src python -m voiceguard bench --n 100000 --workers 1,2,4
make test
```

## Execution flow

```
JSONL transcripts ──► strict parser ──► AuditContext (lazy text views: lower-cased, ASR-normalized)
   (malformed ⇒ ERROR)                       │
                                             ▼
                        13 rules (stateless detectors + temporal monitors)
                        each wrapped in try/except ⇒ crash = ERROR (fail-closed)
                                             │
                                             ▼
          findings (redacted) ──► verdict = f(max severity) ──► review routing
                                             │                  (non-PASS + 2% hash-sampled PASS)
                                             ▼
             results.jsonl · summary.json (P/R/F1, Wilson CIs, latency) · report.html
```

## Input format (one JSON object per line)

```json
{"call_id": "c-1", "agent_id": "agent-07", "campaign": "collections",
 "started_at": "2026-11-02T10:15:00+05:30",
 "turns": [{"speaker": "agent", "text": "Hi, I'm an AI assistant ...", "t_start": 0.5, "t_end": 4.1}],
 "events": [{"type": "identity_verified", "t": 18.2}, {"type": "transfer_to_human", "t": 40.0}],
 "labels": []}
```

`started_at` must carry the customer's UTC offset because calling hours are local. `labels` is optional and is used only to compute metrics.

## Repository layout

```
src/voiceguard/
  models.py      immutable data model + strict parser
  normalize.py   spoken-digit normalization, Luhn / Verhoeff / PAN validators, redaction
  rules/         rule base class, negation-scope helper, 13 policies
  engine.py      fail-closed, deterministic, parallel audit engine
  generator.py   labelled synthetic data: dev / holdout / adversarial phrasing banks
  metrics.py     per-rule P/R/F1, Wilson intervals, latency percentiles
  report.py      self-contained HTML dashboard
  cli.py         generate | audit | bench | demo
tests/           unit, edge-case, property-based invariants, quality gates (82 tests)
config/          example policy configuration (all thresholds live here)
data/            sample input (200 calls + 3 malformed records)
```

See `SUBMISSION.md` for the design rationale, invariants, benchmarks and trade-offs.
