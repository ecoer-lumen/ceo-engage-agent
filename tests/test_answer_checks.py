"""Unit tests for tests/answer_checks.py (modeled on ../dso-bot/tests/test_answer_checks.py)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from answer_checks import check_answer, judge_case  # noqa: E402


def test_clean_answer_passes():
    ans = "**Yes.** Action A-125 ('Send the brief.') for Nutanix is overdue (due Dec 1, 2026, owner Kelly Raymer)."
    probs = check_answer(
        ans,
        {
            "contains_all": ["yes", "a-125", "nutanix", "kelly raymer"],
            "not_contains": ["account: not set", "saved"],
        },
    )
    assert probs == []


def test_catches_guid_and_projection_leaks():
    ans = "Engagement: 74 · Account: not set · row e8c933e7-e673-4cce-8def-51dac8d30b88 in er_ceoactions"
    probs = check_answer(ans)
    assert any("GUID" in p for p in probs)
    assert any("Engagement: <id>" in p for p in probs)
    assert any("account: not set" in p for p in probs)
    assert any("er_ceoaction" in p for p in probs)


def test_catches_runtime_error_and_judge_case():
    bad = check_answer("I couldn't complete that step right now. (Error code: ConnectionReferenceNotFound)")
    assert any("runtime error" in p for p in bad)
    passed, share = judge_case([bad, []], min_clean=0.5)
    assert not passed  # hard runtime error never passes even at min_clean=0.5
    passed2, share2 = judge_case([["missing expected fragment 'foo'"], []], min_clean=0.5)
    assert passed2 and share2 == 0.5
