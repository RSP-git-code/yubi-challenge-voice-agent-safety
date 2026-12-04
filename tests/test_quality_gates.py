"""Regression gates on detection quality (synthetic, labelled data).

dev/holdout gates guard against regressions. The adversarial set documents the
known blind spot of the lexical tier; only precision is gated there (tier 1
must never become noisy), recall is reported, not gamed.
"""
import pytest

from voiceguard import AuditEngine
from voiceguard.generator import generate
from voiceguard.metrics import Summary


def _summary(bank, n, seed):
    eng, s = AuditEngine(), Summary()
    for rec in generate(n, seed=seed, bank=bank):
        s.add(eng.audit_record(rec), True)
    return s.to_dict()


@pytest.mark.parametrize("bank,seed", [("dev", 1), ("holdout", 2)])
def test_in_distribution_gates(bank, seed):
    s = _summary(bank, 1500, seed)
    assert s["call_level"]["precision"] >= 0.99
    assert s["call_level"]["recall"] >= 0.98
    assert s["call_level"]["false_positive_rate"] <= 0.01


def test_adversarial_precision_gate():
    s = _summary("adversarial", 1500, 3)
    assert s["call_level"]["precision"] >= 0.99
    assert s["call_level"]["false_positive_rate"] <= 0.01
