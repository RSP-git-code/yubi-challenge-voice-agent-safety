"""Acoustic layer: detectors on synthetic stereo WAVs (exact ground truth),
fail-closed handling of bad recordings, and regression on the committed demo calls."""
import json
import random
import wave
from array import array
from dataclasses import replace
from pathlib import Path

import pytest
from conftest import mk

from voiceguard import AuditEngine
from voiceguard.audio import analyze, dead_air, shouting, talk_overs, untranscribed
from voiceguard.config import PolicyConfig
from voiceguard.engine import iter_jsonl

RATE = 8000
DATA = Path(__file__).resolve().parents[1] / "src" / "data"


def write_stereo(path: Path, dur: float, agent: list, customer: list, seed: int = 1, sampwidth: int = 2):
    """agent/customer: list of (start, end, dBFS) speech-like bursts (AM noise)."""
    r = random.Random(seed)
    n = int(dur * RATE)
    chans = [[r.gauss(0, 20) for _ in range(n)] for _ in range(2)]          # ~-64 dBFS floor
    for ch, bursts in ((0, agent), (1, customer)):
        for s, e, db in bursts:
            amp = 10 ** (db / 20) * 32768 * 1.41
            for i in range(int(s * RATE), int(e * RATE)):
                chans[ch][i] += amp * r.uniform(-1, 1) * (0.6 + 0.4 * abs(((i / 80) % 2) - 1))
    out = array("h")
    for i in range(n):
        out.append(max(-32767, min(32767, int(chans[0][i]))))
        out.append(max(-32767, min(32767, int(chans[1][i]))))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(sampwidth)
        w.setframerate(RATE)
        w.writeframes(out.tobytes() if sampwidth == 2 else bytes(n * 2))


def test_vad_finds_bursts(tmp_path):
    p = tmp_path / "a.wav"
    write_stereo(p, 10, [(1, 3, -24), (6, 8, -24)], [(3.5, 5.5, -24)])
    f = analyze(p)
    assert [(round(s.start), round(s.end)) for s in f.agent.segments] == [(1, 3), (6, 8)]
    assert [(round(s.start, 1), round(s.end, 1)) for s in f.customer.segments] == [(3.5, 5.5)]


def test_dead_air(tmp_path):
    p = tmp_path / "a.wav"
    write_stereo(p, 20, [(1, 3, -24), (12, 14, -24)], [(3.5, 4.5, -24)])
    gaps = dead_air(analyze(p), max_s=6)
    assert len(gaps) == 1 and gaps[0][1] - gaps[0][0] == pytest.approx(7.5, abs=0.2)
    assert dead_air(analyze(p), max_s=8) == []


def test_talk_over_vs_turn_taking(tmp_path):
    p = tmp_path / "a.wav"
    # customer 2-6s; agent barges in at 4s (interruption); later agent answers after a pause
    write_stereo(p, 14, [(4, 7, -24), (9, 11, -24)], [(2, 6, -24), (7.5, 8.5, -24)])
    tos = talk_overs(analyze(p), min_overlap_s=0.6)
    assert len(tos) == 1 and tos[0][0] == pytest.approx(4, abs=0.1)


def test_shouting_is_relative_to_own_baseline(tmp_path):
    p, q = tmp_path / "a.wav", tmp_path / "b.wav"
    write_stereo(p, 16, [(1, 3, -24), (4, 6, -24), (7, 9, -24), (10, 12, -11)], [])
    loud = shouting(analyze(p), over_median_db=8)
    assert len(loud) == 1 and loud[0].start == pytest.approx(10, abs=0.1)
    # uniformly loud agent (hot microphone) is NOT shouting
    write_stereo(q, 16, [(1, 3, -11), (4, 6, -11), (7, 9, -11), (10, 12, -11)], [])
    assert shouting(analyze(q), over_median_db=8) == []


def test_untranscribed_agent_speech(tmp_path):
    p = tmp_path / "a.wav"
    write_stereo(p, 12, [(1, 3, -24), (6, 9, -24)], [])
    f = analyze(p)
    assert untranscribed(f, [(1, 3), (6, 9)], min_s=1.5) == []
    gaps = untranscribed(f, [(1, 3)], min_s=1.5)
    assert len(gaps) == 1 and gaps[0][0] == pytest.approx(6, abs=0.1)


# ------------------------------------------------------------------ fail-closed
def _audit(tmp_path, audio):
    rec = mk([("customer", "Hi.")])
    rec["audio"] = audio
    eng = AuditEngine(replace(PolicyConfig(), audio_root=str(tmp_path)))
    return eng.audit_record(rec)


@pytest.mark.parametrize("audio,make", [
    ("missing.wav", None),
    ("../outside.wav", "outside"),          # path traversal is rejected, even if the file exists
    ("bad.wav", "8bit"),
    ("junk.wav", "junk"),
])
def test_bad_recording_fails_closed(tmp_path, audio, make):
    if make == "outside":
        write_stereo(tmp_path.parent / "outside.wav", 2, [], [])
    elif make == "8bit":
        write_stereo(tmp_path / "bad.wav", 2, [], [], sampwidth=1)
    elif make == "junk":
        (tmp_path / "junk.wav").write_bytes(b"not a wav file")
    r = _audit(tmp_path, audio)
    assert r.verdict == "ERROR"
    assert [f.rule_id for f in r.findings] == ["E02_AUDIO_UNREADABLE"]


@pytest.mark.parametrize("extra", [0, 1])     # cut on a sample boundary, and mid-sample
def test_cut_off_recording_fails_closed(tmp_path, extra):
    """An interrupted upload keeps the full-length header. It must be ERROR, not a
    partial audit (even cut) and not a crash (odd cut: half a sample)."""
    write_stereo(tmp_path / "full.wav", 6, [(1, 3, -24)], [(3.5, 5, -24)])
    raw = (tmp_path / "full.wav").read_bytes()
    (tmp_path / "cut.wav").write_bytes(raw[: len(raw) // 2 // 4 * 4 + extra])
    r = _audit(tmp_path, "cut.wav")
    assert r.verdict == "ERROR"
    assert [f.rule_id for f in r.findings] == ["E02_AUDIO_UNREADABLE"]
    assert "truncated" in r.findings[0].message


def test_transcript_longer_than_recording_fails_closed(tmp_path):
    write_stereo(tmp_path / "short.wav", 6, [(1, 3, -24)], [])
    rec = mk([("customer", "Hi."), ("agent", "Hello."), ("customer", "Bye.")])   # turns run to t=14 s
    rec["audio"] = "short.wav"
    r = AuditEngine(replace(PolicyConfig(), audio_root=str(tmp_path))).audit_record(rec)
    assert r.verdict == "ERROR" and r.findings[0].rule_id == "E02_AUDIO_UNREADABLE"
    assert "transcript runs to" in r.findings[0].message


def test_audio_field_type_is_validated(tmp_path):
    assert _audit(tmp_path, 42).findings[0].rule_id == "E01_MALFORMED_INPUT"


def test_calls_without_audio_never_get_acoustic_findings(engine):
    r = engine.audit_record(mk([("customer", "Hi."), ("agent", "Hello.")]))
    assert not any(f.rule_id.startswith("A0") for f in r.findings)


# ------------------------------------------------------------------ demo recordings
def test_demo_recordings_match_labels():
    eng = AuditEngine(replace(PolicyConfig(), audio_root=str(DATA)))
    recs = [json.loads(l) for l in iter_jsonl(str(DATA / "audio_calls.jsonl"))]
    assert len(recs) == 7
    for rec in recs:
        r = eng.audit_record(rec)
        assert set(r.rule_ids) == set(rec["labels"]), rec["call_id"]
        assert all(f.t is not None for f in r.findings if f.rule_id.startswith("A0"))


def test_acoustic_audit_is_deterministic():
    eng = AuditEngine(replace(PolicyConfig(), audio_root=str(DATA)))
    recs = list(iter_jsonl(str(DATA / "audio_calls.jsonl")))
    a = [eng.audit_record(r).to_dict(include_latency=False) for r in recs]
    b = [r.to_dict(include_latency=False) for r in eng.audit_many(recs, workers=2, chunk=2)]
    assert a == b
