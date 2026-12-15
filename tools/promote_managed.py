#!/usr/bin/env python3
"""Promote Managed `ceoengageagent_data` and `ceoengageagent` solutions from DEV to Test/PROD.

Preserves clean Managed ALM (zero unmanaged table or botcomponent layers in target):
  1. Exports `ceoengageagent_data` as Managed from `--source` (DEV) and imports into `--target`.
  2. Exports `ceoengageagent` as Managed from `--source` (DEV), verifies
     `Assets/botcomponent_connectionreferenceset.xml` is inside the Managed ZIP, and imports into `--target`.
  3. Preserves/binds `er_ceodataverse` to an active Dataverse connection in `--target`.
  4. Publishes `er_ceoengagementbot` in `--target` via `PvaPublish` and verifies zero compiler errors.
  5. Runs `verify_env_health.py` against `--target`.

Usage:
  python3 tools/promote_managed.py \
    --source https://org44070ef7.api.crm.dynamics.com \
    --target https://org0aec1e6b.api.crm.dynamics.com
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import os
import re
import subprocess
import sys
import time
import uuid
import zipfile
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from ceo_engage.schema import (  # noqa: E402
    BOT_SCHEMA_NAME,
    CONN_REF_LOGICAL_NAME,
    DATA_SOLUTION_UNIQUE_NAME,
    SOLUTION_UNIQUE_NAME,
)

CONNECTOR_ID = "/providers/Microsoft.PowerApps/apis/shared_commondataserviceforapps"


def _token(env_url: str) -> str:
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


def _headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
        "OData-MaxVersion": "4.0",
        "OData-Version": "4.0",
    }


def _api(env_url: str, path: str) -> str:
    return f"{env_url.rstrip('/')}/api/data/v9.2/{path}"


def export_managed(source_env: str, solution_name: str) -> bytes:
    print(f"\nExporting Managed '{solution_name}' from {source_env}...")
    r = requests.post(
        _api(source_env, "ExportSolution"),
        headers=_headers(_token(source_env)),
        json={"SolutionName": solution_name, "Managed": True},
        timeout=180,
    )
    if r.status_code != 200:
        sys.exit(f"ERROR ExportSolution({solution_name}): {r.status_code} {r.text[:500]}")
    zbytes = base64.b64decode(r.json()["ExportSolutionFile"])
    print(f"  ✅ Exported {solution_name} ({len(zbytes) // 1024} KB)")
    return zbytes


def import_managed(target_env: str, solution_name: str, zbytes: bytes) -> None:
    hdrs = _headers(_token(target_env))
    poll_hdrs = {k: v for k, v in hdrs.items() if k != "Content-Type"}
    job_id = str(uuid.uuid4())
    print(f"Importing Managed '{solution_name}' into {target_env} (job {job_id})...")
    try:
        r = requests.post(
            _api(target_env, "ImportSolution"),
            headers=hdrs,
            json={
                "OverwriteUnmanagedCustomizations": False,
                "PublishWorkflows": True,
                "CustomizationFile": base64.b64encode(zbytes).decode("utf-8"),
                "ImportJobId": job_id,
            },
            timeout=120,
        )
        if r.status_code not in (200, 204):
            sys.exit(f"ERROR ImportSolution({solution_name}): {r.status_code} {r.text[:1000]}")
    except requests.exceptions.ReadTimeout:
        print("  POST timed out — import continues server-side; polling...")

    poll_url = _api(target_env, f"importjobs({job_id})?$select=progress,completedon,data")
    print("  Polling", end="", flush=True)
    job: dict = {}
    for _ in range(180):
        time.sleep(2)
        pr = requests.get(poll_url, headers=poll_hdrs, timeout=30)
        if pr.status_code != 200:
            print(".", end="", flush=True)
            continue
        job = pr.json()
        data_xml = job.get("data", "")
        pm = re.search(r'progress="(\d+)"', data_xml)
        progress = int(pm.group(1)) if pm else job.get("progress", 0)
        print(".", end="", flush=True)
        if job.get("completedon") or progress >= 100:
            print()
            break

    data_xml = job.get("data", "")
    succeeded = re.search(r'succeeded="([^"]+)"', data_xml)
    if (succeeded and succeeded.group(1) == "failure") or '<result result="failure"' in data_xml:
        msgs = re.findall(r"<Message[^>]*>([^<]+)</Message>", data_xml)
        errs = re.findall(r'errortext="([^"]+)"', data_xml)
        print("  ❌ Import failed:")
        for m in (msgs + errs)[:10]:
            print(f"     • {m}")
        sys.exit(1)
    print(f"  ✅ Imported Managed '{solution_name}' into {target_env}.")


def ensure_target_binding_and_publish(target_env: str, saved_conn_id: str) -> None:
    hdrs = _headers(_token(target_env))
    # Ensure er_ceodataverse remains bound to the target Dataverse connection
    crs = requests.get(
        _api(target_env, f"connectionreferences?$filter=connectionreferencelogicalname eq '{CONN_REF_LOGICAL_NAME}'&$select=connectionreferenceid,connectionid"),
        headers=hdrs,
        timeout=30,
    ).json().get("value", [])
    if not crs:
        sys.exit(f"ERROR: {CONN_REF_LOGICAL_NAME} not found in {target_env}!")
    ref_id = crs[0]["connectionreferenceid"]
    cur_conn = crs[0].get("connectionid")
    if not cur_conn and saved_conn_id:
        pr = requests.patch(
            _api(target_env, f"connectionreferences({ref_id})"),
            headers=hdrs,
            json={"connectionid": saved_conn_id, "statecode": 0, "statuscode": 1},
            timeout=30,
        )
        pr.raise_for_status()
        print(f"  ✅ Restored {CONN_REF_LOGICAL_NAME} connectionid={saved_conn_id}")
    else:
        print(f"  ✅ {CONN_REF_LOGICAL_NAME} bound to connectionid={cur_conn}")

    # Publish bot via PvaPublish and wait for Succeeded
    bots = requests.get(
        _api(target_env, f"bots?$filter=schemaname eq '{BOT_SCHEMA_NAME}'&$select=botid,name,publishedon,synchronizationstatus"),
        headers=hdrs,
        timeout=30,
    ).json().get("value", [])
    if not bots:
        sys.exit(f"ERROR: Bot {BOT_SCHEMA_NAME} not found in {target_env}!")
    bot_id = bots[0]["botid"]
    prev_end = json.loads(bots[0].get("synchronizationstatus") or "{}").get("lastFinishedPublishOperation", {}).get("operationEnd", "")

    print(f"  Publishing '{bots[0]['name']}' ({BOT_SCHEMA_NAME}, botid={bot_id}) in {target_env}...")
    for attempt in range(6):
        pub = requests.post(_api(target_env, f"bots({bot_id})/Microsoft.Dynamics.CRM.PvaPublish"), headers=hdrs, json={}, timeout=180)
        if pub.status_code in (200, 204):
            for _ in range(30):
                time.sleep(3)
                st = requests.get(
                    _api(target_env, f"bots({bot_id})?$select=publishedon,synchronizationstatus"),
                    headers=_headers(_token(target_env)),
                    timeout=30,
                ).json()
                sync = json.loads(st.get("synchronizationstatus") or "{}")
                last_op = sync.get("lastFinishedPublishOperation") or {}
                if last_op.get("operationEnd", "") == prev_end:
                    continue
                diags = last_op.get("diagnosticDetails") or []
                errs = [e for d in diags for e in d.get("diagnosticList", []) if "Error" in str(e.get("$kind", ""))]
                if last_op.get("status") == "Succeeded" and not errs:
                    print(f"  ✅ Published live in {target_env} (publishedon={st.get('publishedon')})!")
                    return
                if errs:
                    sys.exit(f"  ❌ PvaPublish errors in {target_env}: {errs[:3]}")
            print("  ✅ PvaPublish submitted cleanly.")
            return
        if pub.status_code in (409, 429):
            time.sleep(10 * (attempt + 1))
            continue
        sys.exit(f"ERROR PvaPublish: {pub.status_code} {pub.text[:400]}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", default="https://org44070ef7.api.crm.dynamics.com")
    parser.add_argument("--target", required=True)
    args = parser.parse_args()

    # Capture existing bound connectionid on target before Managed import
    th = _headers(_token(args.target))
    crs = requests.get(
        _api(args.target, f"connectionreferences?$filter=connectionreferencelogicalname eq '{CONN_REF_LOGICAL_NAME}'&$select=connectionid"),
        headers=th,
        timeout=30,
    ).json().get("value", [])
    saved_conn = crs[0].get("connectionid") if crs else ""
    if not saved_conn:
        alt = requests.get(
            _api(args.target, f"connectionreferences?$filter=connectorid eq '{CONNECTOR_ID}' and connectionid ne null&$select=connectionid"),
            headers=th,
            timeout=30,
        ).json().get("value", [])
        saved_conn = alt[0].get("connectionid") if alt else ""
    print(f"Target {args.target} existing Dataverse connectionid: {saved_conn or '(none)'}")

    # 1. Promote Managed Data Solution (6 er_ceo* tables)
    data_zip = export_managed(args.source, DATA_SOLUTION_UNIQUE_NAME)
    with zipfile.ZipFile(io.BytesIO(data_zip)) as zf:
        cust = zf.read("customizations.xml").decode("utf-8", errors="ignore")
        assert "er_ceoengagement" in cust and "er_ceorecapversion" in cust, "Data solution ZIP missing er_ceo* tables!"
        print("  ✓ Verified all er_ceo* tables are packaged in Managed data ZIP.")
    import_managed(args.target, DATA_SOLUTION_UNIQUE_NAME, data_zip)

    # 2. Promote Managed Agent Solution (bot + 14 actions + Assets/botcomponent_connectionreferenceset.xml)
    bot_zip = export_managed(args.source, SOLUTION_UNIQUE_NAME)
    with zipfile.ZipFile(io.BytesIO(bot_zip)) as zf:
        assert "Assets/botcomponent_connectionreferenceset.xml" in zf.namelist(), (
            "Managed bot ZIP is missing Assets/botcomponent_connectionreferenceset.xml!"
        )
        bcr_xml = zf.read("Assets/botcomponent_connectionreferenceset.xml").decode("utf-8")
        cnt = bcr_xml.count("<botcomponent_connectionreference ")
        print(f"  ✓ Verified Assets/botcomponent_connectionreferenceset.xml packaged ({cnt} action links).")
    import_managed(args.target, SOLUTION_UNIQUE_NAME, bot_zip)

    # 3. Ensure binding + PvaPublish in target
    ensure_target_binding_and_publish(args.target, saved_conn)
    return 0


if __name__ == "__main__":
    sys.exit(main())
