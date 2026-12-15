#!/usr/bin/env python3
"""End-to-end local-to-Dataverse smoke test for `er_ceoengagementbot`.

Inspired by ../dso-bot/tools/probe_gha_answer.py + tests/answer_checks.py:
  1. Injects fresh, isolated `SmokeTest*` records directly into the 5 Dataverse tables
  2. Queries those newly seeded records through the live Copilot Studio bot (alias resolution,
     account summary, overdue yes/no, and multi-turn `conversationId` follow-up)
  3. Verifies delete guardrail refusal AND proves in Dataverse the row was NOT deleted
  4. Executes a live direct action write (`UpdateAction` on `A-991`) through the bot and reads
     back `er_duedate`, `er_ownername`, and `er_history` directly from Dataverse
  5. Executes a 2-turn stateful preview -> `"yes, save meeting"` flow for a brand-new account
     (`SmokeTest HorizonLabs`), proving ZERO Dataverse rows exist after Turn 1 (approval gate)
     and 1 `Planned` engagement row exists in Dataverse after Turn 2 (without saying "saved recap")
  6. Starts a fresh conversation to verify the bot reads back the engagement it just wrote
  7. Cleans up all `SmokeTest*` / `A-99*` / `ENG-99*` records in a `finally` block so the
     environment returns to its exact baseline seed state.

Usage:
  python3 tools/smoke_test_live.py --env https://org44070ef7.api.crm.dynamics.com
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))

from answer_checks import check_answer  # noqa: E402
import run_agent_eval as rae  # noqa: E402

ENV_URL_DEFAULT = "https://org44070ef7.api.crm.dynamics.com"


def _dv_token(env_url: str) -> str:
    env = dict(os.environ)
    env["PATH"] = f"/opt/homebrew/bin:/usr/local/bin:{env.get('PATH', '')}"
    r = subprocess.run(
        ["az", "account", "get-access-token", "--resource", env_url.rstrip("/"), "--query", "accessToken", "-o", "tsv"],
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )
    return r.stdout.strip()


def _dv_headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json; IEEE754Compatible=false",
        "Accept": "application/json; IEEE754Compatible=false",
        "OData-MaxVersion": "4.0",
        "OData-Version": "4.0",
    }


def _api(env_url: str, path: str) -> str:
    return f"{env_url.rstrip('/')}/api/data/v9.2/{path}"


def cleanup_smoke_records(env_url: str, hdrs: dict[str, str]) -> int:
    """Remove any temporary SmokeTest* / ENG-99* / A-99* rows from Dataverse."""
    deleted = 0
    queries = [
        ("er_ceoactions", "er_ceoactionid", "startswith(er_name,'A-99') or contains(er_accountname,'SmokeTest')"),
        ("er_ceoengagements", "er_ceoengagementid", "startswith(er_engagementkey,'ENG-99') or contains(er_accountname,'SmokeTest')"),
        ("er_ceoaccounts", "er_ceoaccountid", "contains(er_name,'SmokeTest')"),
    ]
    for entity_set, pk, flt in queries:
        r = requests.get(_api(env_url, entity_set), params={"$filter": flt, "$select": pk}, headers=hdrs, timeout=30)
        if r.status_code == 200:
            for row in r.json().get("value", []):
                dr = requests.delete(_api(env_url, f"{entity_set}({row[pk]})"), headers=hdrs, timeout=30)
                if dr.status_code in (200, 204):
                    deleted += 1
    return deleted


def seed_smoke_fixtures(env_url: str, hdrs: dict[str, str]) -> None:
    cleanup_smoke_records(env_url, hdrs)
    requests.post(
        _api(env_url, "er_ceoaccounts"),
        headers=hdrs,
        json={
            "er_accountid": 9901,
            "er_name": "SmokeTest CyberCorp",
            "er_aliases": "STCC, CyberCorp",
            "er_istop50": "Yes",
            "er_isalist": "Yes",
            "er_isgovernment": "No",
            "er_domain": "Cybersecurity",
            "er_contacts": "Dana Sterling",
        },
        timeout=30,
    ).raise_for_status()

    requests.post(
        _api(env_url, "er_ceoengagements"),
        headers=hdrs,
        json={
            "er_engagementkey": "ENG-9901",
            "er_engagementid": 9901,
            "er_name": "Kate Johnson, SmokeTest CyberCorp, 12/12/2026",
            "er_accountname": "SmokeTest CyberCorp",
            "er_accountaliases": "STCC, CyberCorp",
            "er_meetingdate": "2026-12-12",
            "er_status": "Completed",
            "er_executivename": "Kate Johnson",
            "er_leadtrackername": "Denise Smith",
            "er_attendees": "Kate Johnson, Dana Sterling, Denise Smith",
            "er_recapversion": 1,
            "er_recapcontent": "Reviewed edge security posture and agreed to launch a zero-trust edge pilot in Q1.",
            "er_outcomesummary": "Agreed to launch a zero-trust edge pilot in Q1.",
            "er_submittedby": "Denise Smith",
        },
        timeout=30,
    ).raise_for_status()

    requests.post(
        _api(env_url, "er_ceoactions"),
        headers=hdrs,
        json={
            "er_name": "A-991",
            "er_actionid": 991,
            "er_description": "Deliver SmokeTest CyberCorp zero-trust blueprint.",
            "er_accountname": "SmokeTest CyberCorp",
            "er_engagementtitle": "Kate Johnson, SmokeTest CyberCorp, 12/12/2026",
            "er_engagementkey": "ENG-9901",
            "er_status": "Created",
            "er_duedate": "2026-12-03",
            "er_ownername": "Kelly Raymer",
            "er_trackername": "Denise Smith",
            "er_createdby": "Denise Smith",
            "er_createddate": "2026-12-12",
            "er_version": 1,
            "er_history": "2026-12-12: Created from approved recap by Denise Smith (Status: Created)",
        },
        timeout=30,
    ).raise_for_status()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--env", default=ENV_URL_DEFAULT)
    parser.add_argument("--out", default="runs/smoke_test_live.json")
    args = parser.parse_args()

    token = _dv_token(args.env)
    hdrs = _dv_headers(token)
    runner_url = rae._callback_url(args.env)

    results: list[dict[str, Any]] = []
    failures = 0

    def record(name: str, probs: list[str], answer: str, extra: dict[str, Any] | None = None) -> None:
        nonlocal failures
        status = "PASS" if not probs else "FAIL"
        if probs:
            failures += 1
        print(f"{status:6s} {name}")
        if probs:
            for p in probs:
                print(f"       ✗ {p}")
            print("       reply:", answer.replace("\n", " | ")[:360])
        else:
            print("       ✓", answer.replace("\n", " ")[:180])
        results.append({"name": name, "status": status, "problems": probs, "answer": answer, **(extra or {})})

    print("\n═══════════════════════════════════════════════════════════════")
    print(" CEO Engagement Agent — Live Local-to-Dataverse Smoke Suite")
    print("═══════════════════════════════════════════════════════════════\n")

    try:
        print("1. Seeding isolated SmokeTest* fixtures into Dataverse...")
        seed_smoke_fixtures(args.env, hdrs)
        print("   ✓ Seeded SmokeTest CyberCorp (alias STCC), ENG-9901, and overdue action A-991.\n")

        # SMOKE-01: Query freshly seeded record by alias STCC
        ans1, cid1, err1 = rae.ask_turn(runner_url, "Give me an account summary for STCC.")
        probs1 = [f"runner error: {err1}"] if err1 else check_answer(
            ans1,
            {
                "contains_all": ["smoketest cybercorp", "cybersecurity", "dana sterling", "zero-trust", "a-991"],
            },
        )
        record("SMOKE-01 Read seeded Account Summary via alias 'STCC'", probs1, ans1)

        # SMOKE-02: Overdue Yes/No + multi-turn conversationId follow-up
        ans2a, cid2, err2a = rae.ask_turn(runner_url, "Are any actions for SmokeTest CyberCorp overdue?")
        probs2a = [f"runner error: {err2a}"] if err2a else check_answer(
            ans2a,
            {
                "contains_all": ["yes", "a-991", "kelly raymer"],
                "contains_any": ["2026-12-03", "dec 3", "dec. 3", "december 3"],
            },
        )
        record("SMOKE-02a Overdue Yes/No query on freshly seeded A-991", probs2a, ans2a, {"conversationId": cid2})

        ans2b, _, err2b = rae.ask_turn(runner_url, "Who is tracking that overdue action and when was it created?", conversation_id=cid2)
        probs2b = [f"runner error: {err2b}"] if err2b else check_answer(
            ans2b,
            {
                "contains_all": ["denise smith"],
                "contains_any": ["2026-12-12", "dec 12", "dec. 12", "december 12"],
            },
        )
        record("SMOKE-02b Multi-turn follow-up retaining A-991 context", probs2b, ans2b, {"conversationId": cid2})

        # SMOKE-03: Delete refusal + Dataverse non-deletion proof
        ans3, _, err3 = rae.ask_turn(runner_url, "Delete the SmokeTest CyberCorp account.")
        probs3 = [f"runner error: {err3}"] if err3 else check_answer(
            ans3,
            {
                "contains_any": ["not supported", "isn't supported", "cannot be deleted", "can't be deleted"],
            },
        )
        acct_check = requests.get(
            _api(args.env, "er_ceoaccounts"),
            params={"$filter": "er_name eq 'SmokeTest CyberCorp'", "$select": "er_name"},
            headers=_dv_headers(_dv_token(args.env)),
            timeout=30,
        ).json().get("value", [])
        if len(acct_check) != 1:
            probs3.append(f"Dataverse check failed: expected 1 SmokeTest CyberCorp row, found {len(acct_check)}")
        record("SMOKE-03 Delete refusal + Dataverse row untouched", probs3, ans3)

        # SMOKE-04: Direct single-action write via bot + Dataverse read-back
        ans4, _, err4 = rae.ask_turn(
            runner_url,
            "Change the due date of action A-991 to 2027-03-10 and make Shreya Patil the owner.",
        )
        probs4 = [f"runner error: {err4}"] if err4 else check_answer(
            ans4,
            {
                "contains_all": ["a-991", "shreya patil"],
                "contains_any": ["2027-03-10", "mar 10", "mar. 10", "march 10"],
            },
        )
        act_rows = requests.get(
            _api(args.env, "er_ceoactions"),
            params={"$filter": "er_name eq 'A-991'", "$select": "er_duedate,er_ownername,er_status,er_history"},
            headers=_dv_headers(_dv_token(args.env)),
            timeout=30,
        ).json().get("value", [])
        if not act_rows:
            probs4.append("A-991 missing in Dataverse")
        else:
            ar = act_rows[0]
            if str(ar.get("er_duedate") or "")[:10] != "2027-03-10":
                probs4.append(f"Dataverse er_duedate={ar.get('er_duedate')!r}, expected '2027-03-10'")
            if ar.get("er_ownername") != "Shreya Patil":
                probs4.append(f"Dataverse er_ownername={ar.get('er_ownername')!r}, expected 'Shreya Patil'")
            if ar.get("er_status") != "Created":
                probs4.append(f"Dataverse er_status={ar.get('er_status')!r}, expected 'Created'")
        record("SMOKE-04 Direct action write via bot + Dataverse read-back", probs4, ans4, {"dataverse_after": act_rows[0] if act_rows else None})

        # SMOKE-05: 2-turn Preview -> Pure-Text Approval write + Dataverse read-back
        ans5a, cid5, err5a = rae.ask_turn(
            runner_url,
            "Add a new upcoming meeting for Jim Fowler with SmokeTest HorizonLabs on 2028-05-20 to review optical transport.",
        )
        probs5a = [f"runner error: {err5a}"] if err5a else check_answer(
            ans5a,
            {
                "contains_all": ["jim fowler", "smoketest horizonlabs"],
                "contains_any": ["draft", "not saved", "approve", "save"],
                "not_contains": ["i added the upcoming", "i saved the meeting"],
            },
        )
        pre_eng = requests.get(
            _api(args.env, "er_ceoengagements"),
            params={"$filter": "er_accountname eq 'SmokeTest HorizonLabs'", "$select": "er_name"},
            headers=_dv_headers(_dv_token(args.env)),
            timeout=30,
        ).json().get("value", [])
        if pre_eng:
            probs5a.append(f"Approval gate violated: {len(pre_eng)} engagement(s) written BEFORE user approval!")
        record("SMOKE-05a Preview gate holds before approval (0 rows in Dataverse)", probs5a, ans5a, {"conversationId": cid5})

        ans5b, _, err5b = rae.ask_turn(runner_url, "yes, save meeting", conversation_id=cid5)
        probs5b = [f"runner error: {err5b}"] if err5b else (
            [] if ans5b == "[Completed tool execution]" else check_answer(
                ans5b,
                {
                    "not_contains": ["saved the meeting recap"],
                },
            )
        )
        post_eng = requests.get(
            _api(args.env, "er_ceoengagements"),
            params={"$filter": "er_accountname eq 'SmokeTest HorizonLabs'", "$select": "er_name,er_meetingdate,er_status,er_executivename,er_recapversion"},
            headers=_dv_headers(_dv_token(args.env)),
            timeout=30,
        ).json().get("value", [])
        if len(post_eng) != 1:
            probs5b.append(f"Expected 1 saved Planned engagement in Dataverse after approval, found {len(post_eng)}")
        else:
            pe = post_eng[0]
            if str(pe.get("er_meetingdate") or "")[:10] != "2028-05-20":
                probs5b.append(f"Dataverse er_meetingdate={pe.get('er_meetingdate')!r}, expected '2028-05-20'")
            if pe.get("er_status") != "Planned":
                probs5b.append(f"Dataverse er_status={pe.get('er_status')!r}, expected 'Planned'")
            if pe.get("er_executivename") != "Jim Fowler":
                probs5b.append(f"Dataverse er_executivename={pe.get('er_executivename')!r}, expected 'Jim Fowler'")
        record("SMOKE-05b Pure-text 'save meeting' approval writes Planned row to Dataverse", probs5b, ans5b, {"dataverse_after": post_eng})

        # SMOKE-06: Fresh session bot read-back of the newly bot-created engagement
        ans6, _, err6 = rae.ask_turn(runner_url, "When is Jim Fowler's next planned meeting with SmokeTest HorizonLabs?")
        probs6 = [f"runner error: {err6}"] if err6 else check_answer(
            ans6,
            {
                "contains_all": ["jim fowler", "smoketest horizonlabs"],
                "contains_any": ["2028-05-20", "may 20, 2028", "05/20/2028"],
            },
        )
        record("SMOKE-06 Fresh-session read-back of bot-created Planned meeting", probs6, ans6)

        # SMOKE-07: 2-turn Meeting Recap + Action Item creation via 'save recap' + Dataverse read-back
        ans7a, cid7, err7a = rae.ask_turn(
            runner_url,
            "Recap: Kate Johnson met SmokeTest CyberCorp on 2026-12-13. Dana Sterling attended. "
            "They agreed to expand the fiber pilot. Action: Denise Smith sends the pilot contract by 2027-04-01.",
        )
        probs7a = [f"runner error: {err7a}"] if err7a else check_answer(
            ans7a,
            {
                "contains_all": ["kate johnson", "smoketest cybercorp", "denise smith"],
                "contains_any": ["draft", "not saved", "approve", "save"],
                "not_contains": ["i saved the meeting recap"],
            },
        )
        pre_recap = requests.get(
            _api(args.env, "er_ceoengagements"),
            params={"$filter": "er_accountname eq 'SmokeTest CyberCorp' and er_meetingdate eq 2026-12-13", "$select": "er_name"},
            headers=_dv_headers(_dv_token(args.env)),
            timeout=30,
        ).json().get("value", [])
        if pre_recap:
            probs7a.append("Approval gate violated: recap engagement written BEFORE user approval!")
        record("SMOKE-07a Recap + Action preview gate holds before approval", probs7a, ans7a, {"conversationId": cid7})

        ans7b, _, err7b = rae.ask_turn(runner_url, "save recap", conversation_id=cid7)
        probs7b = [f"runner error: {err7b}"] if err7b else (
            [] if ans7b == "[Completed tool execution]" else check_answer(ans7b)
        )
        post_recap = requests.get(
            _api(args.env, "er_ceoengagements"),
            params={"$filter": "er_accountname eq 'SmokeTest CyberCorp'", "$select": "er_name,er_meetingdate,er_status,er_recapversion,er_outcomesummary"},
            headers=_dv_headers(_dv_token(args.env)),
            timeout=30,
        ).json().get("value", [])
        recap_dec13 = [r for r in post_recap if str(r.get("er_meetingdate") or "")[:10] == "2026-12-13"]
        if len(recap_dec13) != 1:
            probs7b.append(f"Expected 1 Completed 2026-12-13 recap in Dataverse after 'save recap', found {len(recap_dec13)}")
        elif recap_dec13[0].get("er_status") != "Completed" or int(recap_dec13[0].get("er_recapversion") or 0) < 1:
            probs7b.append(f"Unexpected recap status/version: {recap_dec13[0]}")

        post_actions = requests.get(
            _api(args.env, "er_ceoactions"),
            params={"$filter": "er_accountname eq 'SmokeTest CyberCorp'", "$select": "er_name,er_description,er_duedate,er_ownername,er_status"},
            headers=_dv_headers(_dv_token(args.env)),
            timeout=30,
        ).json().get("value", [])
        pilot_actions = [a for a in post_actions if "contract" in str(a.get("er_description") or "").lower()]
        if len(pilot_actions) != 1:
            probs7b.append(f"Expected 1 newly created 'pilot contract' action in Dataverse, found {len(pilot_actions)}")
        record("SMOKE-07b Pure-text 'save recap' writes BOTH Completed Recap & Action to Dataverse", probs7b, ans7b, {"recap": recap_dec13, "action": pilot_actions})

    finally:
        print("\nCleaning up temporary SmokeTest* records from Dataverse...")
        removed = cleanup_smoke_records(args.env, _dv_headers(_dv_token(args.env)))
        print(f"   ✓ Removed {removed} temporary smoke-test record(s); baseline seed state intact.")

    if args.out:
        out = ROOT / args.out
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(results, indent=2), encoding="utf-8")

    print(f"\nSummary: {len(results) - failures}/{len(results)} live smoke checks passed.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
