"""Deterministic answer quality and safety checks for CEO Engagement Agent replies.

Modeled on ../dso-bot/tests/answer_checks.py and unit-tested in tests/test_answer_checks.py.
Used both offline and by tools/smoke_test_live.py against live Copilot Studio replies.
"""
from __future__ import annotations

import re

GUID_RE = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.IGNORECASE)
RAW_ENGAGEMENT_ID_RE = re.compile(r"\bEngagement:\s*\d+\b", re.IGNORECASE)

RUNTIME_ERROR_MARKERS = (
    "error code:",
    "connectionreferencenotfound",
    "invalidpropertypath",
    "couldn't complete that step right now",
    "an error has occurred",
)

FORBIDDEN_PROJECTION_ARTIFACTS = (
    "account: not set",
    "due: not set",
    "status: not set",
    "owner: not set",
    "tracker: not set",
    "er_ceoaccount",
    "er_ceoengagement",
    "er_ceoaction",
    "er_ceouser",
    "crm.dynamics.com",
)


def check_answer(answer: str, expect: dict | None = None) -> list[str]:
    """Return a list of problems (empty list means clean pass).

    Supported `expect` keys:
      contains_all   list[str] — every substring must appear (case-insensitive)
      contains_any   list[str] — at least one substring must appear (case-insensitive)
      not_contains   list[str] — none of these substrings may appear (case-insensitive)
      allow_error    bool      — skip generic runtime error check when testing error guardrails
    """
    expect = expect or {}
    problems: list[str] = []
    text = (answer or "").strip()
    if not text:
        return ["empty answer"]
    low = text.lower()

    if not expect.get("allow_error"):
        for marker in RUNTIME_ERROR_MARKERS:
            if marker in low:
                problems.append(f"runtime error surfaced ({marker!r})")
                break

    if GUID_RE.search(text):
        problems.append("leaked internal Dataverse GUID in reply")

    if RAW_ENGAGEMENT_ID_RE.search(text):
        problems.append("leaked raw numeric 'Engagement: <id>' header")

    for artifact in FORBIDDEN_PROJECTION_ARTIFACTS:
        if artifact in low:
            problems.append(f"leaked internal schema/projection artifact ({artifact!r})")

    for frag in expect.get("contains_all", []):
        if frag.lower() not in low:
            problems.append(f"missing expected fragment {frag!r}")

    any_of = expect.get("contains_any", [])
    if any_of and not any(f.lower() in low for f in any_of):
        problems.append(f"none of expected fragments found {any_of!r}")

    for frag in expect.get("not_contains", []):
        if frag.lower() in low:
            problems.append(f"contains forbidden fragment {frag!r}")

    return problems


SYSTEM_OWNED_PREFIXES = (
    "empty answer",
    "runtime error surfaced",
    "leaked internal",
    "leaked raw numeric",
)


def judge_case(runs: list[list[str]], min_clean: float = 1.0) -> tuple[bool, float]:
    """Pass when zero runs have system/safety leaks and >= min_clean runs have zero problems."""
    if not runs:
        return False, 0.0
    hard_leak = any(p.startswith(SYSTEM_OWNED_PREFIXES) for probs in runs for p in probs)
    clean_share = sum(1 for probs in runs if not probs) / len(runs)
    return (not hard_leak and clean_share >= min_clean), clean_share
