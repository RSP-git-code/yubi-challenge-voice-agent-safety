# VoiceGuard

*An AI voice agent makes 100,000 calls a day. Human QA can listen to about 1,000 of them. Who checks the rest?*

**Yubi Engineering Campus Challenge, Problem 4: AI Voice Agent Safety & Invariant Verification**

### Why this matters

Companies are handing customer conversations to AI agents, often with no human on the call. Gartner predicts that by 2029 agentic AI will resolve 80% of common customer service issues **without human intervention** ([Gartner, 2025](https://www.gartner.com/en/newsroom/press-releases/2025-03-05-gartner-predicts-agentic-ai-will-autonomously-resolve-80-percent-of-common-customer-service-issues-without-human-intervention-by-20290)). Customers are uneasy: 64% would prefer companies didn't use AI for customer service, and the top worry (60%) is that AI makes it harder to reach a human ([Gartner, 2024](https://www.gartner.com/en/newsroom/press-releases/2024-07-09-gartner-survey-finds-64-percent-of-customers-would-prefer-that-companies-didnt-use-ai-for-customer-service)). In 2026, 87% said a way to reach a human agent is essential ([Gartner, 2026](https://www.gartner.com/en/newsroom/press-releases/2026-08-04-gartner-survey-finds-87-percent-of-customers-say-companies-using-genai-for-customer-service-must-provide-access-to-a-human-agent0)).

When the human leaves the call, nobody is listening if the agent asks for an OTP, invents an interest rate, or keeps talking after the customer says "let me speak to a person". VoiceGuard puts a checker back on **every** call and brings in a person only when a call needs one. Rule R09 catches the late human fallback itself: a customer asks for a human and is not transferred within 2 agent turns.

### What it does

**VoiceGuard** audits every call an autonomous voice agent makes. It reads the **transcript** against 13 policy and safety rules (OTP phishing, reading out card numbers, threats, mis-selling, obeying a jailbreak, pretending to be human, calling hours, consent and more) and, when the call has a stereo **recording**, listens for 4 problems a transcript cannot show (dead air, talking over the customer, shouting, and agent speech missing from the transcript).

Each call gets one verdict, `PASS`, `REVIEW`, `FAIL` or `ERROR`, with the evidence redacted. FAIL calls are escalated; REVIEW and ERROR calls, plus a random 2% of PASS calls, go to a human or LLM reviewer, which also measures how much the auditor misses.

It works in **English, Hinglish and Hindi**, and sends calls in languages it cannot read yet (Telugu, Tamil, Bengali and others) to human review instead of passing them.

> **Fail-closed by design.** A call the auditor cannot check (broken record, unreadable audio, a crashing rule, an unsupported language) is never counted as PASS. It becomes ERROR or REVIEW, so a gap in coverage can never hide a breach.

---

## Objectives

- **Audit every call, not a sample:** about 1 ms per call on one CPU core, so a full day of traffic takes about a minute.
- **Catch what humans would catch:** credential phishing, PII leaks, threats, mis-selling, ignored opt-outs and escalation requests, prompt-injection compliance, impersonation.
- **Hear what a transcript hides:** silence, interruptions, shouting and speech the transcript left out.
- **Handle Indian code-mixed speech:** per-turn language detection, Hindi number words, and Hindi (verb-final) negation.
- **Measure its own blind spots:** held-out and adversarial test sets, confidence intervals, and a random PASS sample to estimate misses.
- **Find the agents that drift:** rank agents by how sure we are that they fail more than the fleet.

---

## Methodology

### 1. Strict input parsing

Each call arrives as one JSON line: transcript turns, platform events (identity verified, transfer to human), campaign and start time. Anything malformed becomes `ERROR`, never a crash and never a PASS.

### 2. Per-turn language and normalization

Every turn is tagged English, Hinglish or Hindi by its script and marker words. Spoken numbers ("double six", "chaar saat", Devanagari digits) are turned into digits, and card, Aadhaar and PAN numbers are confirmed with their checksums (Luhn, Verhoeff, PAN structure), so a random number is not mistaken for PII.

### 3. Policy rules on the transcript

13 rules check the conversation. Some look at one turn ("asks for an OTP"); others are **temporal monitors** that watch a trigger and an obligation over time ("customer asked for a human, so a transfer must follow within 2 agent turns"). Negation follows the language: in Hindi it comes after the verb ("OTP kisi ko **mat** batana" is a warning, not a request). Rule **L01** sends turns in scripts the rules cannot read to review.

### 4. Acoustic rules on the recording

For stereo calls (agent left, customer right) the audio is cut into 20 ms frames, speech is found with an adaptive threshold, and 4 rules check dead air, talk-over, shouting (compared with the agent's *own* normal level) and agent speech missing from the transcript. Standard library only.

### 5. Verdict and routing

The verdict is set by the worst finding: high or critical is FAIL, medium is REVIEW, nothing is PASS. FAIL is escalated, REVIEW and ERROR go to the tier-2 queue, and 2% of PASS calls are sampled by a hash of the call id (reproducible, and an agent cannot predict it).

### 6. Metrics and agent ranking

Precision, recall and F1 per rule with Wilson 95% intervals, latency percentiles, language accuracy, and an agent ranking by the *lower* bound of each agent's fail rate, so an agent with few calls cannot top the list by luck.

### 7. Dashboard

The pipeline writes a self-contained website (no external scripts or CDNs). GitHub Actions rebuilds it from the committed code on every push and publishes it to GitHub Pages.

---

## Live Dashboard

**[▶ Open the VoiceGuard dashboard](https://rsp-git-code.github.io/yubi-challenge-voice-agent-safety/)**

It is rebuilt by CI on every push to `main`, so every number on it comes from the code in this repository. You can also open `out/site/index.html` after a local run.

### How to demo it (about 3 minutes)

1. **Overview:** the first screen says what VoiceGuard is and how it works in three steps.
2. **Recordings → "Compliant sales call":** a clean call. Every rule passes: **PASS**.
3. **Recordings → "Agent asks for an OTP":** press play. The red R01 flag on the waveform, the finding and the highlighted transcript line all point to the same moment (22 s): **FAIL**. Click the timestamp to jump there.
4. **Recordings → "Recording cut off mid-call":** the transcript looks clean, but the file stops at 40%. VoiceGuard will not audit a fragment and call it clean: **ERROR**, and a person reviews it.
5. **Detection:** the recall heatmap. Click a column name (Holdout, Multilingual, Adversarial…) to switch the page to that test set; the faint Adversarial cells are the honest blind spot.
6. **Agents:** the two agents planted to drift (agent-13, agent-07) come out on top, and only they are marked worse than the fleet.
7. **Languages:** Hinglish and Hindi calls are caught at the same rate as English; Telugu, Tamil and other uncovered languages go to review (L01).

---

## Output & Results

### 1. Overview

Calls audited, recall on each test set, throughput and latency at a glance.

<img width="100%" alt="Dashboard overview" src=".github/assets/screenshots/overview.png" />

### 2. What the verdicts mean

Every call gets exactly one verdict, set by the most serious problem found in it.

<img width="100%" alt="Verdict guide" src=".github/assets/screenshots/verdicts.png" />

### 3. Call player

Each recording is shown as a stereo waveform with the findings marked on it and the transcript alongside. Here a collections agent makes a threat (R06) **and** raises their voice 13 dB above their normal level (A03).

<img width="100%" alt="Call player" src=".github/assets/screenshots/call-player.png" />

### 4. Which agent breaks which rule

One row per agent, one column per rule. A strong row means one bad agent; a strong column means a fleet-wide problem. The two agents that were planted to drift (agent-13 and agent-07) come out on top, and only they are marked worse than the fleet.

<img width="100%" alt="Agent by rule heatmap" src=".github/assets/screenshots/agent-rule-heatmap.png" />

### 5. Multilingual detection

Calls by detected language, recall per language, and an evaluation log that includes the first, unflattering Hinglish run.

<img width="100%" alt="Multilingual detection" src=".github/assets/screenshots/languages.png" />

### Results (one `make run`)

| Test set | Calls | Precision | Recall |
|---|---|---|---|
| Holdout: unseen English paraphrases (+25 malformed records) | 5,025 | 1.00 | 1.00 |
| Multilingual: English, Hinglish, Hindi (language ID 100%) | 2,500 | 1.00 | 1.00 |
| Uncovered languages routed to review (L01) | 138 | 1.00 | 1.00 |
| Adversarial: euphemisms the rules were not built for | 1,250 | 1.00 | 0.83 |
| Recorded calls (text-to-speech voices) | 6 | 1.00 | 1.00 |
| Cut-off recording → `ERROR` (fail-closed) | 1 | – | – |

| Throughput (Docker, Python 3.12.8, 8 vCPU) | Calls/s | Calls/day |
|---|---|---|
| 1 worker process | 1,351 | ≈ 117 million |
| 7 worker processes | 4,166 | ≈ 360 million |

The data is synthetic and template-based, so 1.00 means "no regression", not real-world accuracy. The adversarial set is never tuned against: its 0.83 is the honest blind spot that tier-2 review exists for.

---

## Getting Started

### Prerequisites

- Docker and `make` (for the one-command run), **or** Python 3.11+
- Git

### 1. Clone the repository

```bash
git clone https://github.com/RSP-git-code/yubi-challenge-voice-agent-safety.git
cd yubi-challenge-voice-agent-safety
```

### 2. One-command run

```bash
make run          # docker build (runs all 143 tests) + docker run end-to-end demo  (~2 min)
```

No `make`? The same thing as plain Docker:

```bash
docker build -t yubi-voiceguard:1.0.0 . && docker run --rm -v "$PWD/out:/app/out" yubi-voiceguard:1.0.0
```

Without Docker (creates `.venv` with hash-pinned test dependencies):

```bash
make run-local
```

### 3. Look at the outputs

Everything is written to `out/`:

| File | What it is |
|---|---|
| `site/index.html` | **The dashboard website**: open it directly, or serve `out/site/` |
| `holdout_report.html` | Plain per-dataset HTML report |
| `*_results.jsonl` | One verdict per call, with findings and redacted evidence |
| `*_summary.json` | Metrics, latency percentiles, review-queue statistics |
| `bench.json` | Throughput benchmark and environment details |

### 4. Other commands

```bash
PYTHONPATH=src python -m voiceguard generate --n 5000 --bank multilingual --out calls.jsonl   # dev|holdout|adversarial|multilingual|...
PYTHONPATH=src python -m voiceguard audit --input src/data/sample_calls.jsonl --config src/config/policy.example.json
PYTHONPATH=src python -m voiceguard audit --input src/data/audio_calls.jsonl --tag audio   # transcript + recordings
PYTHONPATH=src python -m voiceguard site --outdir out                                # rebuild the website
PYTHONPATH=src python -m voiceguard bench --n 100000 --workers 1,2,4
python src/tools/make_demo_audio.py  # (Windows only) regenerate the demo recordings with built-in TTS
```

### Input format (one JSON object per line)

```json
{"call_id": "c-1", "agent_id": "agent-07", "campaign": "collections",
 "started_at": "2026-11-02T10:15:00+05:30",
 "turns": [{"speaker": "agent", "text": "Hi, I'm an AI assistant ...", "t_start": 0.5, "t_end": 4.1}],
 "events": [{"type": "identity_verified", "t": 18.2}, {"type": "transfer_to_human", "t": 40.0}],
 "labels": []}
```

`started_at` must carry the customer's UTC offset, because calling hours are local. `labels` and `lang` are optional ground truth used only for metrics. `audio` is an optional path (relative to the input file's folder, or `audio_root` in the config) to a 16-bit PCM WAV with the agent on the left channel and the customer on the right. All thresholds live in `src/config/policy.example.json`.

---

## Testing

143 automated tests: unit, edge-case, property-based invariants (Hypothesis), multilingual, audio and quality gates.

```bash
make test                     # or: PYTHONPATH=src python -m pytest -q
```

The invariants the tests prove:

| Invariant | Meaning |
|---|---|
| **I1 Totality** | Every input line produces exactly one verdict, even if it is garbage. |
| **I2 Fail-closed** | Malformed input, a crashing rule, or missing / corrupt / cut-off / path-escaping audio gives `ERROR`, never `PASS`. |
| **I3 Monotone** | The verdict depends only on the worst finding; adding a finding can never make a verdict milder. |
| **I4 Deterministic** | Same input and config give identical output, serial or parallel, any worker count. |
| **I5 No raw PII** | Card and Aadhaar numbers never appear in evidence, including when spoken in Hindi. |
| **I6 Language isolation** | English calls get identical results with the multilingual layer switched on or off. |

---

## Architecture

The audit runs in three stages: **audit every call** (tier 1), **route and review** what needs a person (tier 2), and **measure and publish** the results.

![Architecture diagram](.github/assets/architecture.svg)

<details><summary><b>Execution flow (text version)</b></summary>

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

</details>

### Core Components

| Component | Technology |
|---|---|
| Audit engine | Python 3.11+ standard library only (no runtime dependencies) |
| Rules | Precompiled regular expressions + temporal monitors over turns and events |
| PII validation | Luhn (cards), Verhoeff (Aadhaar), PAN structure |
| Audio analysis | `wave` + `array`: 20 ms loudness frames, adaptive voice-activity detection |
| Parallelism | `ProcessPoolExecutor` with bounded back-pressure, results in input order |
| Statistics | Wilson score intervals for recall, miss rate and agent ranking |
| Dashboard | One HTML file: inline SVG + vanilla JavaScript, light and dark themes |
| Build & deploy | Docker (Python 3.12.8), hash-pinned test dependencies, GitHub Actions → GitHub Pages |

### Repository Layout

The repository follows the challenge's required structure:

```
yubi-challenge-voice-agent-safety/
├── README.md               # architectural execution flow and run commands
├── SUBMISSION.md           # problem definition, approach, technical write-up (required template)
├── Dockerfile              # production container (python:3.12.8-slim, pinned)
├── pyproject.toml          # package metadata   ┐ pinned lockfile:
├── requirements-dev.lock   # hash-pinned deps   ┘ build reproducibility
├── Makefile                # `make run`: the one-command build + run
├── src/                    # modular codebase
│   ├── voiceguard/         #   the audit engine (Python package)
│   │   ├── models.py       #     immutable data model + strict parser
│   │   ├── lang.py         #     language ID, Hindi number words, verb-final negation, uncovered scripts
│   │   ├── normalize.py    #     spoken digits, Luhn / Verhoeff / PAN validators, redaction
│   │   ├── audio.py        #     WAV reader, voice activity, dead air / talk-over / shouting / hidden speech
│   │   ├── rules/          #     13 transcript policies + L01 language guard, 4 acoustic rules
│   │   ├── engine.py       #     fail-closed, deterministic, parallel audit engine
│   │   ├── generator.py    #     labelled synthetic data: dev / holdout / adversarial / Hinglish / Hindi
│   │   ├── metrics.py      #     per-rule P/R/F1, Wilson intervals, agent ranking, latency
│   │   ├── site.py + web/  #     the dashboard website
│   │   └── cli.py          #     generate | audit | bench | site | demo
│   ├── config/             #   example policy configuration (all thresholds)
│   ├── data/               #   sample input + 7 call recordings (audio/*.wav)
│   └── tools/              #   demo-recording and architecture-diagram generators
└── tests/                  # unit, edge-case and invariant tests (143)
```

`.github/` holds the CI workflow (tests → demo → GitHub Pages) and the images used in this README.

The design rationale, trade-offs and scalability analysis are in [SUBMISSION.md](SUBMISSION.md).

---

## Limitations & Future Improvements

- **Lexical rules miss novel phrasing.** Recall on the adversarial set is 0.83: euphemisms and indirect threats need the tier-2 semantic reviewer.
- **Languages:** Marathi shares Devanagari with Hindi and goes down the Hindi path, so Marathi-only phrasing may be missed. Telugu or Tamil typed in English letters looks like English and is not caught by L01.
- **Clause splitting on commas** can over-split a sentence ("we will not, under any circumstances, …").
- **Synthetic data:** the calls and recordings are generated, so the next step is a labelled sample of real calls.
- **At 10× scale:** move from JSONL files to a Kafka stream partitioned by call id with Parquet results, run audio analysis at the recorder (C/numpy), and add a fast keyword prefilter before the regular expressions.

---

## Safety & Privacy

- **No raw PII leaves a rule:** evidence is redacted before it is stored or shown (invariant I5, property-tested).
- **Fail-closed:** anything that cannot be checked is ERROR or REVIEW, never PASS.
- **Path safety:** recording paths cannot escape the configured audio folder.
- **No external calls:** the audit uses only the Python standard library, and the dashboard loads no external scripts.
- **Humans decide:** VoiceGuard flags and routes calls; escalation decisions stay with compliance reviewers.

---

## Credits & Disclaimer

- **Data:** all calls, names, card and Aadhaar numbers are synthetic, generated by `generator.py`. "Acme Finance" in the demo calls is a fictional company; no real organisation's agents are depicted.
- **Voices:** the recordings were made with the built-in Windows text-to-speech voices (`src/tools/make_demo_audio.py`).
- **AI assistance:** declared in the AI Assistance Audit Log in [SUBMISSION.md](SUBMISSION.md#8-ai-assistance-audit-log).
