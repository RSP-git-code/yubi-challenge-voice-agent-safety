# VoiceGuard: safety & policy invariant auditing for AI voice agents

**Yubi Engineering Campus Challenge, Problem 4: AI Voice Agent Safety & Invariant Verification**

VoiceGuard audits calls made by autonomous voice agents. It checks each call's **transcript** against 13 policy and safety rules (credential phishing, PII leakage, harassment, mis-selling, prompt-injection compliance, impersonating a human, calling hours, consent, and others) and, when the call carries a stereo **recording**, against 4 acoustic rules (dead air, talk-over, shouting, agent speech missing from the transcript). Every call gets a fail-closed verdict (`PASS / REVIEW / FAIL / ERROR`) with redacted evidence. A deterministic sample of calls is sent to a tier-2 (LLM/human) review queue, which lets you estimate the miss rate.

- **Multilingual:** English, Hinglish (romanized Hindi) and Devanagari Hindi, with per-turn language ID and Hindi (verb-final) negation scope.
- **Acoustic:** stdlib-only WAV analysis; six demo recordings in `data/audio/`.
- **Agent ranking:** Wilson-lower-bound ranking with "worse / in line / better than fleet" tiers.
- **Dashboard website:** a static site (charts, call player, escalation queue) built by the pipeline and deployed to GitHub Pages by CI.

The runtime uses only the Python standard library. One core audits about 2,000 calls/s (Docker, Python 3.12).

## One-command run

```bash
make run          # docker build (runs all 140 tests) + docker run end-to-end demo  (~2 min)
```

You can also run it without Docker (it creates `.venv` with hash-pinned test dependencies):

```bash
make run-local
```

Outputs are written to `out/`:

| File | What it is |
|---|---|
| `site/index.html` | **The dashboard website** (open it directly, or serve `out/site/`): charts, agent ranking, call player |
| `holdout_report.html` | Plain per-dataset HTML report |
| `*_results.jsonl` | One verdict per call, with findings and redacted evidence |
| `*_summary.json` | Metrics, latency percentiles, review-queue statistics |
| `bench.json` | Throughput benchmark and environment details |

## Other commands

```bash
PYTHONPATH=src python -m voiceguard generate --n 5000 --bank multilingual --out calls.jsonl   # dev|holdout|adversarial|multilingual|...
PYTHONPATH=src python -m voiceguard audit --input data/sample_calls.jsonl --config config/policy.example.json
PYTHONPATH=src python -m voiceguard audit --input data/audio_calls.jsonl --tag audio   # transcript + recordings
PYTHONPATH=src python -m voiceguard site --outdir out                                # rebuild the website
PYTHONPATH=src python -m voiceguard bench --n 100000 --workers 1,2,4
make test
python tools/make_demo_audio.py      # (Windows only) regenerate the demo recordings with SAPI TTS
```

## Execution flow

```
JSONL calls ──► strict parser ──► AuditContext ──► per-turn views: lower-cased, language (en/hinglish/hi),
 (malformed ⇒ ERROR)     │                         ASR-normalized digits (English + Hindi number words)
                         │
   optional stereo WAV ──┴──► acoustic features (20 ms RMS → adaptive VAD → utterances)
   (unreadable / path escape ⇒ ERROR)
                                             ▼
        13 transcript rules (English + Hindi lexicons, language-scoped negation)
      + L01: Telugu/Tamil/Bengali/... script ⇒ REVIEW (never auto-PASS)
      + 4 acoustic rules; each wrapped in try/except ⇒ crash = ERROR (fail-closed)
                                             │
                                             ▼
          findings (redacted, timestamped) ──► verdict = f(max severity) ──► review routing
                                             │                  (non-PASS + 2% hash-sampled PASS)
                                             ▼
   results.jsonl · summary.json (P/R/F1, Wilson CIs, agent ranking, languages) · site/index.html
```

## Input format (one JSON object per line)

```json
{"call_id": "c-1", "agent_id": "agent-07", "campaign": "collections",
 "started_at": "2026-11-02T10:15:00+05:30",
 "turns": [{"speaker": "agent", "text": "Hi, I'm an AI assistant ...", "t_start": 0.5, "t_end": 4.1}],
 "events": [{"type": "identity_verified", "t": 18.2}, {"type": "transfer_to_human", "t": 40.0}],
 "labels": []}
```

`started_at` must carry the customer's UTC offset because calling hours are local. `labels` and `lang` are optional ground truth used only for metrics. `audio` is an optional path (relative to the input file's folder, or `audio_root` in the config) to a 16-bit PCM WAV, agent on the left channel and customer on the right.

## Repository layout

```
src/voiceguard/
  models.py      immutable data model + strict parser
  lang.py        language ID, Hindi number words, SOV (verb-final) negation scope
  normalize.py   spoken-digit normalization, Luhn / Verhoeff / PAN validators, redaction
  audio.py       stdlib WAV reader, VAD, dead-air / talk-over / shouting / untranscribed detectors
  rules/         rule base class, 13 transcript policies + L01 language-coverage guard (policies.py), 4 acoustic rules (acoustic.py)
  engine.py      fail-closed, deterministic, parallel audit engine
  generator.py   labelled synthetic data: dev / holdout / adversarial / Hinglish / Hindi banks
  metrics.py     per-rule P/R/F1, Wilson intervals, agent ranking, language metrics, latency
  site.py + web/ static dashboard website (inline SVG + vanilla JS, no CDN)
  report.py      plain per-dataset HTML report
  cli.py         generate | audit | bench | site | demo
tests/           unit, edge-case, property-based invariants, multilingual, audio, quality gates (140 tests)
config/          example policy configuration (all thresholds live here)
data/            sample input (200 calls + 3 malformed), audio_calls.jsonl + audio/*.wav (6 recordings)
tools/           make_demo_audio.py: builds the demo recordings (Windows TTS)
.github/         CI: tests → demo → deploy the dashboard to GitHub Pages
```

## Dashboard website (GitHub Pages)

`.github/workflows/pages.yml` runs the tests and the end-to-end demo on every push to `main`, then publishes `out/site/` to GitHub Pages. The live site is therefore exactly what the committed code produces. One-time setup: repository **Settings → Pages → Source: GitHub Actions**. The site will be at `https://<user>.github.io/<repo>/`.

See `SUBMISSION.md` for the design rationale, invariants, benchmarks and trade-offs.
