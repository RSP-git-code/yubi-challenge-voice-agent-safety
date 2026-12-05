"""Acoustic analysis of call recordings (stdlib only: `wave` + `array`).

Contact-centre recorders store calls as *stereo* PCM: agent on the left
channel, customer on the right. That makes speaker separation exact and lets
us audit things a transcript cannot show:

  * dead air        - both parties silent for too long
  * talk-over       - the agent starts speaking while the customer is talking
  * shouting        - an agent segment far louder than the agent's own baseline
  * untranscribed   - agent speech in the audio that no transcript turn covers
                      (dropped by ASR, or a tampered transcript): speech the
                      text auditor never saw

Pipeline per channel: 20 ms frames -> RMS -> dBFS -> adaptive threshold
(noise floor + margin) -> hysteresis smoothing -> speech segments.
Everything is deterministic and O(samples).
"""
from __future__ import annotations

import math
import sys
import wave
from array import array
from dataclasses import dataclass, field
from pathlib import Path

FRAME_S = 0.02
_FULL_SCALE = 32768.0
_MIN_DB = -100.0


class AudioError(ValueError):
    """The recording is missing, unreadable or not 16-bit PCM."""


@dataclass(frozen=True)
class Segment:
    start: float
    end: float
    db: float                      # mean loudness (dBFS) over the segment's frames

    @property
    def dur(self) -> float:
        return self.end - self.start


@dataclass(frozen=True)
class ChannelFeatures:
    frames_db: tuple[float, ...]
    threshold_db: float
    segments: tuple[Segment, ...]

    def speaking(self, t: float) -> bool:
        return any(s.start <= t < s.end for s in self.segments)

    @property
    def speech_s(self) -> float:
        return sum(s.dur for s in self.segments)


@dataclass(frozen=True)
class AudioFeatures:
    path: str
    rate: int
    duration: float
    stereo: bool
    agent: ChannelFeatures
    customer: ChannelFeatures | None
    envelope: dict[str, list[float]] = field(default_factory=dict)   # for visualisation


def read_wav(path: str | Path) -> tuple[int, list[array]]:
    try:
        with wave.open(str(path), "rb") as w:
            if w.getsampwidth() != 2 or w.getcomptype() != "NONE":
                raise AudioError("only 16-bit PCM WAV is supported")
            n_ch, rate, n = w.getnchannels(), w.getframerate(), w.getnframes()
            if n_ch not in (1, 2):
                raise AudioError(f"unsupported channel count {n_ch}")
            data = w.readframes(n)
    except (OSError, EOFError, wave.Error) as e:
        raise AudioError(f"cannot read audio: {type(e).__name__}") from None
    # A cut-off upload keeps its original header: the wave module silently returns
    # fewer frames (or a half sample, which array() rejects). Never audit a partial file.
    if len(data) != n * n_ch * 2:
        raise AudioError(f"recording is truncated: header promises {n / rate:.1f}s, "
                         f"file holds {len(data) // (2 * n_ch) / rate:.1f}s")
    raw = array("h")
    raw.frombytes(data)
    if raw.itemsize != 2:                                   # pragma: no cover - exotic platforms
        raise AudioError("platform short is not 16-bit")
    if sys.byteorder == "big":                              # pragma: no cover
        raw.byteswap()
    return rate, [raw[c::n_ch] for c in range(n_ch)]


def frame_db(samples: array, rate: int) -> list[float]:
    """RMS level in dBFS of consecutive 20 ms frames."""
    step = max(1, int(rate * FRAME_S))
    out = []
    for i in range(0, len(samples) - step + 1, step):
        fr = samples[i:i + step]
        ms = sum(x * x for x in fr) / step
        out.append(_MIN_DB if ms <= 0 else max(_MIN_DB, 10 * math.log10(ms / _FULL_SCALE ** 2)))
    return out


def segment(db: list[float], margin_db: float = 15.0, floor_db: float = -55.0,
            min_gap_s: float = 0.35, min_seg_s: float = 0.12) -> ChannelFeatures:
    """Adaptive-threshold VAD with gap bridging (hysteresis) and minimum duration."""
    if not db:
        return ChannelFeatures((), floor_db, ())
    noise = sorted(db)[max(0, int(0.10 * len(db)) - 1)]           # 10th percentile = noise floor
    thr = max(floor_db, noise + margin_db)
    active = [x > thr for x in db]
    raw: list[list[int]] = []
    for i, a in enumerate(active):
        if a:
            if raw and i - raw[-1][1] <= int(min_gap_s / FRAME_S):
                raw[-1][1] = i + 1
            else:
                raw.append([i, i + 1])
    segs = []
    for s, e in raw:
        if (e - s) * FRAME_S >= min_seg_s:
            vals = [db[k] for k in range(s, e) if active[k]]
            mean_db = 10 * math.log10(sum(10 ** (v / 10) for v in vals) / len(vals))
            segs.append(Segment(round(s * FRAME_S, 2), round(e * FRAME_S, 2), round(mean_db, 2)))
    return ChannelFeatures(tuple(db), thr, tuple(segs))


def _envelope(db: list[float], points: int = 600) -> list[float]:
    """Down-sampled loudness envelope (0..1) for the dashboard waveform.

    Mean power per bucket on a -55..0 dBFS scale, so a +12 dB shout is visibly
    taller than normal speech (a peak-based envelope flattens that difference).
    """
    if not db:
        return []
    k = max(1, len(db) // points)
    out = []
    for i in range(0, len(db), k):
        chunk = db[i:i + k]
        mean_db = 10 * math.log10(sum(10 ** (v / 10) for v in chunk) / len(chunk))
        out.append(round(min(1.0, max(0.0, (mean_db + 55) / 55)), 3))
    return out


def analyze(path: str | Path) -> AudioFeatures:
    rate, chans = read_wav(path)
    a_db = frame_db(chans[0], rate)
    agent = segment(a_db)
    customer = None
    env = {"agent": _envelope(a_db)}
    if len(chans) == 2:
        c_db = frame_db(chans[1], rate)
        customer = segment(c_db)
        env["customer"] = _envelope(c_db)
    return AudioFeatures(str(path), rate, round(len(chans[0]) / rate, 2), len(chans) == 2,
                         agent, customer, env)


# ------------------------------------------------------------------ detectors
def dead_air(f: AudioFeatures, max_s: float) -> list[tuple[float, float]]:
    """Silences (no party speaking) longer than `max_s`, between first and last speech."""
    segs = sorted(list(f.agent.segments) + list(f.customer.segments if f.customer else ()),
                  key=lambda s: s.start)
    out, end = [], None
    for s in segs:
        if end is not None and s.start - end > max_s:
            out.append((end, s.start))
        end = s.end if end is None else max(end, s.end)
    return out


def utterances(segs: tuple[Segment, ...], max_gap_s: float = 0.6) -> list[tuple[float, float]]:
    """Merge VAD segments separated by short pauses (between words) into utterances."""
    out: list[list[float]] = []
    for s in segs:
        if out and s.start - out[-1][1] <= max_gap_s:
            out[-1][1] = s.end
        else:
            out.append([s.start, s.end])
    return [(a, b) for a, b in out]


def talk_overs(f: AudioFeatures, min_overlap_s: float) -> list[tuple[float, float]]:
    """Agent utterances that start while the customer is mid-utterance and overlap
    it by >= min_overlap_s. Overlaps that start together (< 0.2 s apart) are
    turn-taking collisions, not interruptions."""
    if not f.customer:
        return []
    cust = utterances(f.customer.segments)
    out = []
    for a_start, a_end in utterances(f.agent.segments):
        for c_start, c_end in cust:
            if c_start + 0.2 < a_start < c_end:
                ov = min(a_end, c_end) - a_start
                if ov >= min_overlap_s:
                    out.append((a_start, round(ov, 2)))
                break
    return out


def shouting(f: AudioFeatures, over_median_db: float, min_s: float = 0.8) -> list[Segment]:
    """Agent segments >= `over_median_db` louder than the agent's median segment."""
    segs = [s for s in f.agent.segments if s.dur >= min_s]
    if len(segs) < 3:                                       # no baseline -> no claim
        return []
    med = sorted(s.db for s in segs)[len(segs) // 2]
    return [s for s in segs if s.db - med >= over_median_db]


def untranscribed(f: AudioFeatures, turns: list[tuple[float, float]], min_s: float,
                  pad_s: float = 0.6) -> list[tuple[float, float]]:
    """Agent speech spans >= min_s that no agent transcript turn covers."""
    out = []
    for s in f.agent.segments:
        cur = None
        t = s.start
        while t < s.end:
            covered = any(ts - pad_s <= t <= te + pad_s for ts, te in turns)
            if not covered and cur is None:
                cur = t
            elif covered and cur is not None:
                if t - cur >= min_s:
                    out.append((round(cur, 2), round(t, 2)))
                cur = None
            t += FRAME_S
        if cur is not None and s.end - cur >= min_s:
            out.append((round(cur, 2), round(s.end, 2)))
    return out
