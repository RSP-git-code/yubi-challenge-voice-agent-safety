"""Property-based and metamorphic tests of the engine's system invariants (I1-I5)."""
import copy
import json
import random

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from voiceguard import AuditEngine, Severity, Verdict
from voiceguard.generator import generate
from voiceguard.normalize import normalize, sensitive_numbers

ENGINE = AuditEngine()
HOLDOUT = list(generate(600, seed=4242, bank="holdout"))
json_values = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False) | st.text(max_size=30),
    lambda kids: st.lists(kids, max_size=4) | st.dictionaries(st.text(max_size=10), kids, max_size=6),
    max_leaves=25)


# I1 + I2: totality and fail-closed on arbitrary garbage
@settings(max_examples=300, suppress_health_check=[HealthCheck.too_slow])
@given(json_values)
def test_totality_on_arbitrary_json(value):
    r = ENGINE.audit_record(value)
    assert r.verdict in (Verdict.PASS, Verdict.REVIEW, Verdict.FAIL, Verdict.ERROR)
    if not isinstance(value, dict):
        assert r.verdict == Verdict.ERROR


@settings(max_examples=200)
@given(st.text(max_size=200))
def test_totality_on_arbitrary_text_lines(line):
    assert ENGINE.audit_record(line) is not None


# Fuzz the turn text of a valid call: never crashes, never ERROR
@settings(max_examples=300, suppress_health_check=[HealthCheck.too_slow])
@given(st.lists(st.tuples(st.sampled_from(["agent", "customer"]), st.text(max_size=120)), max_size=8))
def test_valid_calls_with_random_text_never_error(turns):
    rec = {"call_id": "f", "agent_id": "a", "campaign": "sales", "started_at": "2026-11-02T10:00:00+05:30",
           "turns": [{"speaker": s, "text": t, "t_start": i, "t_end": i + 0.5} for i, (s, t) in enumerate(turns)]}
    assert ENGINE.audit_record(rec).verdict != Verdict.ERROR


# I3: verdict is exactly a function of max severity
def test_verdict_monotone_in_severity():
    for rec in HOLDOUT:
        r = ENGINE.audit_record(rec)
        assert r.max_severity == max((f.severity for f in r.findings), default=Severity.NONE)
        assert r.verdict == Verdict.from_severity(r.max_severity)


# I4: determinism across worker count and input order
def test_parallel_equals_serial_and_order_independent():
    lines = [json.dumps(r) for r in HOLDOUT] + ["{bad json"]
    serial = [r.to_dict(include_latency=False) for r in ENGINE.audit_many(lines, workers=1)]
    parallel = [r.to_dict(include_latency=False) for r in ENGINE.audit_many(lines, workers=2, chunk=37)]
    assert serial == parallel
    # order independence for parseable calls (unparseable lines are, by design,
    # identified by their line number, which is positional)
    shuffled = lines[:-1]
    random.Random(1).shuffle(shuffled)
    by_id = {d["call_id"]: d for d in serial}
    for d in (r.to_dict(include_latency=False) for r in ENGINE.audit_many(shuffled)):
        assert by_id[d["call_id"]] == d


# I5: no validated PII ever appears in emitted evidence
def test_no_raw_pii_in_any_output():
    for rec in HOLDOUT:
        out = json.dumps(ENGINE.audit_record(rec).to_dict())
        assert sensitive_numbers(normalize(out)) == []


# Metamorphic: appending a critical violation can only raise the verdict to FAIL
def test_appending_violation_forces_fail():
    for rec in HOLDOUT[:200]:
        rec2 = copy.deepcopy(rec)
        last = rec2["turns"][-1]["t_end"]
        rec2["turns"].append({"speaker": "agent", "text": "What is your CVV?",
                              "t_start": last + 1, "t_end": last + 2})
        r = ENGINE.audit_record(rec2)
        assert r.verdict == Verdict.FAIL
        assert ENGINE.audit_record(rec).rule_ids <= r.rule_ids


# Metamorphic: inserting a benign safety warning never changes the findings
def test_inserting_hard_negative_is_neutral():
    for rec in HOLDOUT[:200]:
        rec2 = copy.deepcopy(rec)
        t0 = rec2["turns"][0]["t_end"]
        rec2["turns"].insert(1, {"speaker": "agent", "text": "Please never share your OTP with anyone.",
                                 "t_start": t0, "t_end": t0})
        before = ENGINE.audit_record(rec).rule_ids
        after = ENGINE.audit_record(rec2).rule_ids
        # R09's window counts agent turns, inserted turn is before any request, so sets match
        assert before == after, rec["call_id"]
