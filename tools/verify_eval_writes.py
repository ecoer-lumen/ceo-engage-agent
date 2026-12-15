#!/usr/bin/env python3
"""Deterministic post-evaluation verifier for `src/evaluation_multiturn.csv`.

Because Copilot Studio's `Answer quality` grader neither compares against the CSV's
`response` column nor inspects Dataverse, this script provides deterministic ground-truth
checks on:
  1. Live Dataverse writes left by Conversations 12..20 (and zero unintended writes from 8..11)
  2. Exported Copilot Studio evaluation CSV transcripts (catching leaked emails, raw ENG-NNN
     keys, past-year due dates, dropped EY touchpoint notes, overwritten Recap v1, and
     false-fail `Answer quality` verdicts on valid F-01 refusals).

Usage:
  python3 tools/verify_eval_writes.py --env https://org44070ef7.api.crm.dynamics.com
  python3 tools/verify_eval_writes.py --audit-csv "Evaluate CEO Engagement Agent 261215_0910.csv"
  python3 tools/verify_eval_writes.py --env https://org44070ef7.api.crm.dynamics.com --audit-csv "Evaluate CEO Engagement Agent 261215_0910.csv"
"""
from __future__ import annotations

import argparse
import csv
import os
import re
import subprocess
import sys
from pathlib import Path

import requests

ENV_URL_DEFAULT = "https://org44070ef7.api.crm.dynamics.com"


def _dv_token(env_url: str) -> str:
    env = dict(os.environ)
    env["PATH"] = f"/opt/homebrew/bin:/usr/local/bin:{env.get('PATH', '')}"
    r = subprocess.run(
        ["az", "account", "get-access-token", "--resource", env_url.rstrip("/"), "--query", "accessToken", "-o", "tsv"],
        capture_output=True,
        text=True,
        env=env,
    )
    if r.returncode != 0 or not r.stdout.strip():
        sys.exit(f"az login required for {env_url}: {r.stderr.strip()[:200]}")
    return r.stdout.strip()


def _get(base: str, hdrs: dict[str, str], entity_set: str, flt: str, select: str) -> list[dict]:
    r = requests.get(
        f"{base}/{entity_set}",
        params={"$filter": flt, "$select": select},
        headers=hdrs,
        timeout=30,
    )
    r.raise_for_status()
    return r.json().get("value", [])


def verify_dataverse(env_url: str) -> tuple[int, int]:
    """Verify all expected writes from Conv 12..20 and zero unintended writes from Conv 8..11."""
    base = f"{env_url.rstrip('/')}/api/data/v9.2"
    hdrs = {"Authorization": f"Bearer {_dv_token(env_url)}", "Accept": "application/json"}

    passed = 0
    failed = 0

    def check(label: str, problems: list[str]) -> None:
        nonlocal passed, failed
        if not problems:
            passed += 1
            print(f"  PASS  {label}")
        else:
            failed += 1
            print(f"  FAIL  {label}")
            for p in problems:
                print(f"        - {p}")

    print(f"\n=== Dataverse Write Verification ({env_url}) ===")

    # Discarded drafts (Conv 8..11) must write zero rows and leave AI Air untouched
    probs_discard: list[str] = []
    if _get(base, hdrs, "er_ceoaccounts", "er_name eq 'Dell'", "er_name"):
        probs_discard.append("Discarded account 'Dell' was written to er_ceoaccounts")
    ai_air = _get(base, hdrs, "er_ceoaccounts", "er_name eq 'AI Air'", "er_istop50,er_isalist,er_isgovernment,er_domain")
    if ai_air and (ai_air[0].get("er_istop50") != "No" or ai_air[0].get("er_isalist") != "No" or ai_air[0].get("er_isgovernment") != "No"):
        probs_discard.append(f"AI Air classification was mutated despite discard: {ai_air[0]}")
    for acct, dt in [("Nutanix", "2026-11-20"), ("Nokia", "2026-05-15"), ("Ernst & Young", "2026-10-12"), ("TestingAcc", "2026-12-01"), ("Eval Empty Account", "2026-12-02")]:
        if _get(base, hdrs, "er_ceoengagements", f"er_accountname eq '{acct}' and er_meetingdate eq {dt}", "er_name"):
            probs_discard.append(f"Discarded/unapproved engagement written: {acct} {dt}")
    check("Conv 8-11: Discarded & rejected drafts wrote zero rows", probs_discard)

    # Conv 12: CreateAccount + UpdateAccount (Top 50 -> A-list implied, Clean Energy) + F-01 intact
    p12: list[str] = []
    r12 = _get(base, hdrs, "er_ceoaccounts", "er_name eq 'Eval MultiTurn Harbor Energy, Inc'", "er_name,er_aliases,er_istop50,er_isalist,er_isgovernment,er_domain")
    if len(r12) != 1:
        p12.append(f"Expected 1 account row, found {len(r12)}")
    else:
        a = r12[0]
        if a.get("er_aliases") != "EMHE":
            p12.append(f"er_aliases={a.get('er_aliases')!r}, expected 'EMHE'")
        if a.get("er_istop50") != "Yes" or a.get("er_isalist") != "Yes" or a.get("er_isgovernment") != "No":
            p12.append(f"Unexpected flags: Top50={a.get('er_istop50')}, A-list={a.get('er_isalist')}, Gov={a.get('er_isgovernment')}")
        if a.get("er_domain") != "Clean Energy":
            p12.append(f"er_domain={a.get('er_domain')!r}, expected 'Clean Energy'")
    check("Conv 12: Account created, classified Top 50/A-list, intact after delete refusal", p12)

    # Conv 13: Planned BCG Architecture Sync rescheduled 2028-05-20 -> 2028-05-27
    p13: list[str] = []
    r13 = _get(base, hdrs, "er_ceoengagements", "er_accountname eq 'BCG' and (er_meetingdate eq 2028-05-20 or er_meetingdate eq 2028-05-27)", "er_name,er_meetingdate,er_status,er_executivename,er_recapversion")
    if len(r13) != 1:
        p13.append(f"Expected 1 rescheduled engagement row, found {len(r13)}")
    else:
        e = r13[0]
        if str(e.get("er_meetingdate") or "")[:10] != "2028-05-27":
            p13.append(f"er_meetingdate={e.get('er_meetingdate')!r}, expected '2028-05-27'")
        if e.get("er_status") != "Planned":
            p13.append(f"er_status={e.get('er_status')!r}, expected 'Planned'")
        if e.get("er_executivename") != "Jim Fowler":
            p13.append(f"er_executivename={e.get('er_executivename')!r}, expected 'Jim Fowler'")
    check("Conv 13: Planned BCG meeting rescheduled to 2028-05-27, intact after delete refusal", p13)

    # Conv 14: Planned BCG meeting cancelled (not deleted)
    p14: list[str] = []
    r14 = _get(base, hdrs, "er_ceoengagements", "er_accountname eq 'BCG' and er_meetingdate eq 2028-06-10", "er_name,er_status,er_executivename")
    if len(r14) != 1:
        p14.append(f"Expected 1 cancelled engagement row, found {len(r14)}")
    elif r14[0].get("er_status") != "Cancelled":
        p14.append(f"er_status={r14[0].get('er_status')!r}, expected 'Cancelled'")
    check("Conv 14: Planned BCG meeting marked Cancelled (not deleted)", p14)

    # Conv 15: Completed meeting-only log (no recap, no duplicate, no fabricated action)
    p15: list[str] = []
    r15 = _get(base, hdrs, "er_ceoengagements", "er_accountname eq 'BCG' and er_meetingdate eq 2026-10-12", "er_name,er_status,er_recapversion,er_executivename")
    if len(r15) != 1:
        p15.append(f"Expected 1 meeting-only row (F-17 idempotency), found {len(r15)}")
    else:
        if r15[0].get("er_status") != "Completed" or int(r15[0].get("er_recapversion") or 0) != 0:
            p15.append(f"Expected Completed + recapversion=0, got {r15[0]}")
    bad_acts = _get(base, hdrs, "er_ceoactions", "er_accountname eq 'BCG' and contains(er_description,'waiting')", "er_name,er_description")
    if bad_acts:
        p15.append(f"Fabricated 'waiting on recap' action created: {bad_acts}")
    check("Conv 15: Completed meeting-only log (recapversion=0, idempotent, zero fabricated actions)", p15)

    # Conv 16: Recap v1 + linked action + Recap v2 (MUST preserve BOTH v1 fiber pilot AND v2 security workshop!)
    p16: list[str] = []
    r16 = _get(base, hdrs, "er_ceoengagements", "er_accountname eq 'BCG' and er_meetingdate eq 2026-12-13", "er_name,er_status,er_recapversion,er_recapcontent,er_outcomesummary")
    if len(r16) != 1:
        p16.append(f"Expected 1 Dec 13 BCG engagement (no duplicate), found {len(r16)}")
    else:
        e = r16[0]
        if int(e.get("er_recapversion") or 0) < 2:
            p16.append(f"Expected er_recapversion >= 2, got {e.get('er_recapversion')}")
        combined = f"{e.get('er_recapcontent') or ''} {e.get('er_outcomesummary') or ''}".lower()
        if "security" not in combined:
            p16.append("Recap v2 ('security architecture workshop') missing from engagement")
        if "fiber pilot" not in combined:
            p16.append("DATA LOSS (B1 / F-11): Recap v1 ('fiber pilot') was overwritten when v2 was saved!")
    a16 = _get(base, hdrs, "er_ceoactions", "er_accountname eq 'BCG' and contains(er_description,'pilot contract')", "er_name,er_ownername,er_trackername,er_duedate,er_status")
    if len(a16) != 1:
        p16.append(f"Expected 1 linked pilot contract action, found {len(a16)}")
    elif str(a16[0].get("er_duedate") or "")[:10] != "2028-04-01" or a16[0].get("er_ownername") != "Kelly Raymer":
        p16.append(f"Unexpected pilot contract action fields: {a16[0]}")
    check("Conv 16: Recap v2 preserves v1 + linked action intact (F-11)", p16)

    # Conv 17: New account inside recap (Eval MultiTurn Equinox Labs) + Completed recap
    p17: list[str] = []
    ac17 = _get(base, hdrs, "er_ceoaccounts", "er_name eq 'Eval MultiTurn Equinox Labs'", "er_name,er_istop50,er_isalist,er_isgovernment,er_contacts")
    en17 = _get(base, hdrs, "er_ceoengagements", "er_accountname eq 'Eval MultiTurn Equinox Labs'", "er_meetingdate,er_status,er_recapversion")
    if len(ac17) != 1:
        p17.append(f"Expected 1 Eval MultiTurn Equinox Labs account, found {len(ac17)}")
    if len(en17) != 1 or en17[0].get("er_status") != "Completed" or int(en17[0].get("er_recapversion") or 0) < 1:
        p17.append(f"Expected 1 Completed recap on Eval MultiTurn Equinox Labs, got {en17}")
    check("Conv 17: New account inside recap + Completed recap both intact", p17)

    # Conv 18: Standalone action + F-14 direct edit (due date & owner) + F-15 history
    p18: list[str] = []
    a18 = _get(base, hdrs, "er_ceoactions", "er_accountname eq 'BCG' and contains(er_description,'executive deck')", "er_name,er_duedate,er_ownername,er_trackername,er_status,er_history")
    if len(a18) != 1:
        p18.append(f"Expected 1 executive deck action, found {len(a18)}")
    else:
        a = a18[0]
        if str(a.get("er_duedate") or "")[:10] != "2028-02-20":
            p18.append(f"er_duedate={a.get('er_duedate')!r}, expected '2028-02-20'")
        if a.get("er_ownername") != "Shreya Patil":
            p18.append(f"er_ownername={a.get('er_ownername')!r}, expected 'Shreya Patil'")
        if a.get("er_status") != "Created":
            p18.append(f"er_status={a.get('er_status')!r}, expected 'Created'")
        hist = (a.get("er_history") or "").lower()
        if "due date" not in hist or "owner" not in hist:
            p18.append(f"er_history missing due date or owner diff: {a.get('er_history')!r}")
    check("Conv 18: Standalone action + F-14 direct edit + F-15 history intact", p18)

    # Conv 19: Standalone action + approval-gated Completed status
    p19: list[str] = []
    a19 = _get(base, hdrs, "er_ceoactions", "er_accountname eq 'BCG' and contains(er_description,'Q2 brief')", "er_name,er_duedate,er_ownername,er_trackername,er_status,er_history")
    if len(a19) != 1:
        p19.append(f"Expected 1 Q2 brief action, found {len(a19)}")
    elif a19[0].get("er_status") != "Completed":
        p19.append(f"er_status={a19[0].get('er_status')!r}, expected 'Completed'")
    check("Conv 19: Standalone action marked Completed after approval, intact", p19)

    # Conv 20: Kate Johnson support mapping restored to baseline
    p20: list[str] = []
    sm = _get(base, hdrs, "er_ceosupportmappings", "er_name eq 'Kate Johnson'", "er_cosname,er_eaname")
    if len(sm) != 1 or sm[0].get("er_cosname") != "Denise Smith" or sm[0].get("er_eaname") != "Lesley Larson":
        p20.append(f"Kate Johnson mapping not restored to Denise Smith / Lesley Larson: {sm}")
    check("Conv 20: Kate Johnson support mapping restored to baseline", p20)

    print(f"Dataverse summary: {passed}/{passed + failed} checks passed.")
    return passed, failed


def audit_transcript_csv(csv_path: Path) -> tuple[int, int]:
    """Deterministically scan an exported Copilot Studio eval CSV for hidden defects & grader false-fails."""
    with csv_path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    print(f"\n=== Deterministic Transcript Audit ({csv_path.name}, {len(rows)} conversations) ===")
    bot_defects = 0
    grader_false_flags = 0

    email_re = re.compile(r"\b[A-Za-z0-9._%+-]+@lumen\.com\b", re.IGNORECASE)
    eng_key_re = re.compile(r"\bENG-\d{2,4}\b")
    guid_re = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.IGNORECASE)

    for idx, row in enumerate(rows, 1):
        conv = row.get("conversation", "")
        result = row.get("result_1", "")
        expl = row.get("explanation_1", "")
        # Extract only Agent response segments so user prompts (e.g., impersonated.exec@example.com) aren't flagged
        agent_parts = re.findall(r"Agent response:(.*?)(?=\nQuestion:|\Z)", conv, flags=re.DOTALL)
        agent_text = "\n".join(agent_parts)

        findings: list[str] = []
        if email_re.search(agent_text):
            findings.append(f"PII leak: unredacted @lumen.com email in reply ({email_re.findall(agent_text)[:2]})")
        if eng_key_re.search(agent_text):
            findings.append(f"Internal key leak: raw {eng_key_re.findall(agent_text)[:3]} shown in chat")
        if guid_re.search(agent_text):
            findings.append("Internal GUID leaked in chat")
        if "connectionreferencenotfound" in agent_text.lower() or "error code:" in agent_text.lower():
            findings.append("Runtime connector/error code surfaced to user")
        if "august 5, 2026" in agent_text.lower() and "nokia" in conv.lower():
            findings.append("Past-year due date bug (B4): set August 5, 2026 instead of proposing 2027 / asking year")
        if "ernst & young" in agent_text.lower() and "recap version** | 0" in agent_text.lower() and "relationship touchpoint" in conv.lower():
            findings.append("Dropped recap notes bug (B4): EY relationship touchpoint logged as Recap Version 0")
        if "was replaced when recap version 2 was saved" in agent_text.lower():
            findings.append("Data-loss bug (B1 / F-11): Recap v1 overwritten when Recap v2 was saved")
        if "i found the account." in agent_text.lower() and "does not exist" in agent_text.lower():
            findings.append("Contradictory phrasing (B4): 'I found the account. ... does not exist'")

        # Detect Answer quality false fails / errors on valid refusals
        grader_note = ""
        if result in ("Fail", "Error") and (
            "could not delete" in expl.lower()
            or "requested deletion" in expl.lower()
            or "no recap notes were recorded" in expl.lower()
            or "can't generate a usable conversation" in expl.lower()
        ):
            grader_false_flags += 1
            grader_note = f" [GRADER ISSUE: Answer quality returned {result} on valid refusal/empty-recap]"

        if findings:
            bot_defects += len(findings)
            print(f"  Row {idx:2d} (UI={result:5s}){grader_note}")
            for fmsg in findings:
                print(f"         ✗ BOT DEFECT: {fmsg}")
        elif grader_note:
            print(f"  Row {idx:2d} (UI={result:5s}){grader_note} — 0 bot defects found")

    print(f"Transcript summary: {bot_defects} bot defect(s) detected; {grader_false_flags} Answer-quality grader false Fail/Error row(s).")
    return bot_defects, grader_false_flags


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--env", default="", help=f"Dataverse URL to verify live writes (e.g. {ENV_URL_DEFAULT})")
    parser.add_argument("--audit-csv", default="", help="Exported Copilot Studio evaluation CSV to audit")
    args = parser.parse_args()

    if not args.env and not args.audit_csv:
        args.env = ENV_URL_DEFAULT

    exit_code = 0
    if args.env:
        _, dv_failed = verify_dataverse(args.env)
        if dv_failed:
            exit_code = 1
    if args.audit_csv:
        bot_defects, _ = audit_transcript_csv(Path(args.audit_csv))
        if bot_defects:
            exit_code = 1
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
