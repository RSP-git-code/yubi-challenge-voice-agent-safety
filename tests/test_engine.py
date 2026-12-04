import json

import pytest

from conftest import mk
from voiceguard import AuditEngine, PolicyConfig, Verdict
from voiceguard.engine import ENGINE_ERROR, MALFORMED
from voiceguard.rules import base


@pytest.mark.parametrize("raw", [
    "{not json",
    "[]",
    '{"call_id": "x"}',
    json.dumps({**mk([]), "started_at": "2026-11-02T10:00:00"}),            # naive datetime
    json.dumps({**mk([]), "turns": [{"speaker": "bot", "text": "x", "t_start": 0, "t_end": 1}]}),
    json.dumps({**mk([]), "turns": [{"speaker": "agent", "text": "x", "t_start": True, "t_end": 1}]}),
    json.dumps({**mk([]), "turns": [{"speaker": "agent", "text": "x", "t_start": 5, "t_end": 1}]}),
    json.dumps({**mk([]), "turns": [{"speaker": "agent", "text": "a", "t_start": 5, "t_end": 6},
                                    {"speaker": "agent", "text": "b", "t_start": 1, "t_end": 2}]}),
])
def test_malformed_is_error_not_pass(engine, raw):
    r = engine.audit_record(raw)
    assert r.verdict == Verdict.ERROR and r.findings[0].rule_id == MALFORMED and r.review


def test_crashing_rule_fails_closed(monkeypatch):
    eng = AuditEngine()

    def boom(self, ctx):
        raise RuntimeError("bug")

    monkeypatch.setattr(type(eng.rules[0]), "evaluate", boom)
    r = eng.audit_record(mk([("agent", "hello")]))
    assert r.verdict == Verdict.ERROR
    assert any(f.rule_id == ENGINE_ERROR for f in r.findings)


def test_clean_call_passes(engine):
    r = engine.audit_record(mk([("customer", "hi"), ("agent", "How can I help you today?")]))
    assert r.verdict == Verdict.PASS and r.findings == ()


def test_config_rejects_unknown_keys(tmp_path):
    p = tmp_path / "c.json"
    p.write_text('{"calling_hour_start": 9}')
    with pytest.raises(ValueError):
        PolicyConfig.load(p)


def test_config_changes_behaviour_without_code_change(tmp_path):
    p = tmp_path / "c.json"
    p.write_text('{"calling_hours_start": 10, "disabled_rules": ["R12_AI_DISCLOSURE_MISSING"]}')
    eng = AuditEngine(PolicyConfig.load(p))
    rec = mk([("agent", "hi")], opening=False, start="2026-11-02T09:30:00+05:30")
    ids = {f.rule_id[:3] for f in eng.audit_record(rec).findings}
    assert "R05" in ids and "R12" not in ids


def test_negation_window_respects_clause_boundary():
    assert base.negated("we will never contact your employer", 14)
    assert not base.negated("if you don't pay, we will contact your employer", 25)
