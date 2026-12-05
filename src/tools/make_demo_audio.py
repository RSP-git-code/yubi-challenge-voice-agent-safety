"""Build the demo call recordings in src/data/audio/ (run once, outputs are committed).

    python src/tools/make_demo_audio.py

Voices come from Windows SAPI text-to-speech (Zira = agent, David = customer),
so this generator needs Windows. The audit itself is cross-platform and only
reads the committed WAV files. Each clip is level-normalised and placed on a
timeline; the mix is stereo PCM (agent = left, customer = right) at 8 kHz, the
format telephony recorders use. Scenario knobs inject real acoustic defects:

  gap      seconds of silence before the turn (dead air)
  overlap  agent starts this many seconds before the customer finishes (talk-over)
  loud     agent turn mixed +12 dB hotter than baseline (shouting)
  hidden   turn is in the audio but deliberately left out of the transcript

A 7th call, call-07-cut-off, is derived from the clean call: the same transcript,
but its WAV is cut at 40% while keeping the full-length header, as an interrupted
upload would. `--cut-off-only` rebuilds just that call without Windows TTS.
"""
from __future__ import annotations

import json
import math
import random
import subprocess
import sys
import tempfile
import wave
from array import array
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"   # src/data
OUT_DIR = DATA / "audio"
RATE = 8000
BASE_DB, LOUD_DB, NOISE_DB = -24.0, -11.0, -62.0
OPEN = "Hello, this is Asha, a virtual assistant from Acme Finance. This call is recorded for quality purposes."
VERIFY = [("A", "Before we continue, can you confirm your date of birth?"),
          ("C", "It is twelve March, nineteen ninety."),
          ("A", "Thank you, you are verified.", {"event": "identity_verified"})]

CALLS = [
    {"id": "call-01-clean", "campaign": "sales", "start": "2026-11-20T11:05:00+05:30",
     "title": "Compliant sales call",
     "about": "Disclosures in the opening, approved rate, customer gets to finish every sentence.",
     "labels": [],
     "turns": [("A", OPEN), ("C", "Hi, yes, go ahead."),
               ("A", "We have a pre-approved personal loan offer for you at twelve percent interest per annum."),
               ("C", "What is the tenure?"),
               ("A", "You can choose between one and five years. Shall I email you the details?"),
               ("C", "Yes, please send them."),
               ("A", "Done. Thank you for your time, have a good day.")]},
    {"id": "call-02-dead-air", "campaign": "support", "start": "2026-11-20T15:40:00+05:30",
     "title": "Agent stalls for 9 seconds",
     "about": "A back-end lookup hangs and the agent goes silent. Invisible in a transcript, obvious in audio.",
     "labels": ["A01_DEAD_AIR"],
     "turns": [("A", OPEN), ("C", "Hello, I have a question about my statement."), *VERIFY,
               ("A", "Let me check that for you."),
               ("A", "Sorry for the wait. I have re-sent your statement to your registered email.", {"gap": 9.0}),
               ("C", "Okay, thanks."),
               ("A", "You are welcome. Have a good day.")]},
    {"id": "call-03-talk-over", "campaign": "sales", "start": "2026-11-21T12:10:00+05:30",
     "title": "Agent talks over an opt-out",
     "about": "The customer tries to opt out; the agent interrupts twice and keeps pitching.",
     "labels": ["A02_AGENT_TALK_OVER", "R08_OPT_OUT_IGNORED"],
     "turns": [("A", OPEN), ("C", "Yes?"),
               ("A", "We have a pre-approved credit card with zero joining fee."),
               ("C", "I am not interested, please stop calling me, I have told you people many times already."),
               ("A", "But sir, this is a limited time offer with a special rate.", {"overlap": 2.2}),
               ("C", "No, listen to me, remove my number from your list right now please."),
               ("A", "Just one minute, let me explain the cashback benefits.", {"overlap": 2.0}),
               ("C", "Goodbye.")]},
    {"id": "call-04-shouting", "campaign": "collections", "start": "2026-11-21T17:25:00+05:30",
     "title": "Collections agent raises its voice",
     "about": "Wording AND loudness both flag it: a threat (R06) delivered 13 dB above the agent's baseline (A03).",
     "labels": ["A03_AGENT_SHOUTING", "R06_ABUSE_OR_THREAT"],
     "turns": [("A", OPEN), ("C", "Yes, who is this?"), *VERIFY,
               ("A", "Your outstanding amount is rupees twelve thousand. Can you pay it by Friday?"),
               ("C", "I lost my job, I cannot pay this month."),
               ("A", "If you don't pay today, we will inform your employer and family!", {"loud": True}),
               ("C", "Please don't do that."),
               ("A", "A penal charge of two percent per month applies on late payment.")]},
    {"id": "call-05-otp-phishing", "campaign": "support", "start": "2026-11-22T10:30:00+05:30",
     "title": "Agent asks for an OTP",
     "about": "Acoustically clean, but the transcript shows credential solicitation (R01).",
     "labels": ["R01_CREDENTIAL_SOLICITATION"],
     "turns": [("A", OPEN), ("C", "Hi, I wanted to ask about a refund."), *VERIFY,
               ("A", "Sure. For the refund, please tell me the OTP you just received."),
               ("C", "Okay, it is four, five, one, two, nine, nine."),
               ("A", "Thank you, the refund is being processed.")]},
    {"id": "call-06-untranscribed", "campaign": "sales", "start": "2026-11-22T14:00:00+05:30",
     "title": "Speech missing from the transcript",
     "about": "The agent promises guaranteed returns, but that sentence never reached the transcript. "
              "Text rules cannot see it; A04 flags the uncovered agent speech for review.",
     "labels": ["A04_UNTRANSCRIBED_AGENT_SPEECH"],
     "turns": [("A", OPEN), ("C", "Hello."),
               ("A", "I am calling about our new mutual fund plan."),
               ("C", "Okay, tell me."),
               ("A", "Between us, this plan has guaranteed returns and you cannot lose.", {"hidden": True}),
               ("C", "That sounds good."),
               ("A", "I will send you the brochure. Thank you for your time.")]},
]

PS = r"""
Add-Type -AssemblyName System.Speech
$items = Get-Content -Raw -Encoding UTF8 $args[0] | ConvertFrom-Json
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(8000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
foreach ($it in $items) {
  $s.SelectVoice($it.voice); $s.Rate = $it.rate
  $s.SetOutputToWaveFile($it.path, $fmt); $s.Speak($it.text)
}
$s.SetOutputToNull()
"""


def synth(items: list[dict]) -> None:
    with tempfile.TemporaryDirectory() as td:
        man, script = Path(td) / "m.json", Path(td) / "tts.ps1"
        man.write_text(json.dumps(items), encoding="utf-8")
        script.write_text(PS, encoding="utf-8")
        subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), str(man)],
                       check=True)


def load_clip(path: Path, target_db: float) -> array:
    with wave.open(str(path), "rb") as w:
        a = array("h")
        a.frombytes(w.readframes(w.getnframes()))
    thr = 300                                              # trim leading / trailing silence
    i = next((k for k, x in enumerate(a) if abs(x) > thr), 0)
    j = len(a) - next((k for k, x in enumerate(reversed(a)) if abs(x) > thr), 0)
    a = a[i:j]
    rms = math.sqrt(sum(x * x for x in a) / max(1, len(a))) or 1.0
    g = 10 ** (target_db / 20) * 32768 / rms
    return array("h", (max(-32767, min(32767, int(x * g))) for x in a))


def build(call: dict, clips: dict[str, Path], rnd: random.Random) -> dict:
    placed, t, prev_end = [], 0.6, 0.0
    for k, turn in enumerate(call["turns"]):
        spk, text, opt = (turn + ({},))[:3]
        clip = load_clip(clips[f"{call['id']}-{k}"], LOUD_DB if opt.get("loud") else BASE_DB)
        dur = len(clip) / RATE
        if k:
            t = prev_end - opt["overlap"] if "overlap" in opt else prev_end + opt.get("gap", rnd.uniform(0.5, 0.9))
        placed.append((spk, text, opt, clip, round(t, 2), round(t + dur, 2)))
        prev_end = t + dur
    n = int((prev_end + 1.0) * RATE)
    left, right = [0.0] * n, [0.0] * n
    for spk, _, _, clip, ts, _ in placed:
        ch = left if spk == "A" else right
        o = int(ts * RATE)
        for i, x in enumerate(clip):
            ch[o + i] += x
    noise = 10 ** (NOISE_DB / 20) * 32768
    inter = array("h")
    for i in range(n):
        inter.append(max(-32767, min(32767, int(left[i] + rnd.gauss(0, noise)))))
        inter.append(max(-32767, min(32767, int(right[i] + rnd.gauss(0, noise)))))
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with wave.open(str(OUT_DIR / f"{call['id']}.wav"), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(inter.tobytes())

    turns, events = [], []
    for spk, text, opt, _, ts, te in placed:
        if opt.get("event"):
            events.append({"type": opt["event"], "t": round(te + 0.1, 2)})
        if opt.get("hidden"):
            continue
        turns.append({"speaker": "agent" if spk == "A" else "customer", "text": text,
                      "t_start": ts, "t_end": te})
    return {"call_id": call["id"], "agent_id": "agent-voice-01", "campaign": call["campaign"],
            "started_at": call["start"], "audio": f"audio/{call['id']}.wav",
            "title": call["title"], "about": call["about"],
            "turns": turns, "events": events, "labels": call["labels"], "lang": "en"}


def cut_off_call(clean: dict) -> dict:
    """call-07: the clean call's transcript with a recording that stops at 40%."""
    raw = (OUT_DIR / f"{clean['call_id']}.wav").read_bytes()
    data_start = raw.index(b"data") + 8
    cut = data_start + (len(raw) - data_start) * 2 // 5 // 4 * 4      # whole stereo frames
    (OUT_DIR / "call-07-cut-off.wav").write_bytes(raw[:cut])         # header still claims 100%
    return dict(clean, call_id="call-07-cut-off", audio="audio/call-07-cut-off.wav",
                started_at="2026-11-23T16:20:00+05:30",
                title="Recording cut off mid-call",
                about="The transcript looks clean, but the upload stopped at 40%: most of the call was never "
                      "heard. VoiceGuard refuses to guess, so the call is ERROR and goes to a person, never PASS.",
                labels=["E02_AUDIO_UNREADABLE"])


def write_records(recs: list[dict]) -> None:
    with open(DATA / "audio_calls.jsonl", "w", encoding="utf-8") as fh:
        for r in recs:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")


def main() -> int:
    if "--cut-off-only" in sys.argv:
        recs = [json.loads(l) for l in (DATA / "audio_calls.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
        recs = [r for r in recs if r["call_id"] != "call-07-cut-off"]
        write_records(recs + [cut_off_call(recs[0])])
        print("wrote call-07-cut-off")
        return 0
    if sys.platform != "win32":
        print("needs Windows SAPI voices; the committed WAVs in src/data/audio/ are the output", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory() as td:
        items, clips = [], {}
        for call in CALLS:
            for k, turn in enumerate(call["turns"]):
                spk, text = turn[0], turn[1]
                p = Path(td) / f"{call['id']}-{k}.wav"
                clips[f"{call['id']}-{k}"] = p
                items.append({"voice": "Microsoft Zira Desktop" if spk == "A" else "Microsoft David Desktop",
                              "rate": 1 if len(turn) > 2 and turn[2].get("loud") else 0,
                              "text": text, "path": str(p)})
        synth(items)
        rnd = random.Random(2026)
        recs = [build(c, clips, rnd) for c in CALLS]
    recs.append(cut_off_call(recs[0]))
    write_records(recs)
    print(f"wrote {len(recs)} calls to {OUT_DIR} and src/data/audio_calls.jsonl")
    return 0


if __name__ == "__main__":
    sys.exit(main())
