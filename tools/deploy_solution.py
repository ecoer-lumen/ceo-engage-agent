#!/usr/bin/env python3
"""Build, validate, import, bind connection references, and publish ceoengageagent in Dataverse.

Adapted from ../dso-bot/tools/deploy_solution.py.
Uses `az account get-access-token` for auth (no secrets stored on disk).

Usage:
    python3 tools/deploy_solution.py --env https://org44070ef7.api.crm.dynamics.com
"""
from __future__ import annotations

import argparse
import base64
import glob
import os
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _http as http  # noqa: E402
from ceo_engage.schema import BOT_SCHEMA_NAME, CONN_REF_LOGICAL_NAME  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent
SOL_XML = REPO_ROOT / "solutions" / "ceo-engage-agent" / "solution.xml"
ENV_URL_DEFAULT = "https://org44070ef7.api.crm.dynamics.com"
CONNECTOR_ID = "/providers/Microsoft.PowerApps/apis/shared_commondataserviceforapps"


def _get_token(env_url: str) -> str:
    env = dict(os.environ)
    env["PATH"] = f"/opt/homebrew/bin:/usr/local/bin:{env.get('PATH', '')}"
    result = subprocess.run(
        ["az", "account", "get-access-token", "--resource", env_url.rstrip("/"), "--query", "accessToken", "-o", "tsv"],
        capture_output=True,
        text=True,
        env=env,
    )
    if result.returncode != 0 or not result.stdout.strip():
        print("ERROR: az account get-access-token failed. Run `az login` first.")
        print(result.stderr.strip())
        sys.exit(1)
    return result.stdout.strip()


def _headers(token: str) -> dict:
    return {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
        "OData-MaxVersion": "4.0",
        "OData-Version": "4.0",
    }


def _api(env_url: str, path: str) -> str:
    return f"{env_url.rstrip('/')}/api/data/v9.2/{path}"


def bump_version() -> str:
    data = SOL_XML.read_text(encoding="utf-8")
    m = re.search(r"<Version>(\d+\.\d+\.)(\d+)(\.\d+)</Version>", data)
    if not m:
        print(f"ERROR: Could not parse <Version> in {SOL_XML}")
        sys.exit(1)
    prefix, patch, suffix = m.group(1), int(m.group(2)), m.group(3)
    new_ver = f"{prefix}{patch + 1}.0"
    SOL_XML.write_text(data.replace(m.group(0), f"<Version>{new_ver}</Version>"), encoding="utf-8")
    print(f"  Version bumped: {prefix}{patch}{suffix} → {new_ver}")
    return new_ver


def build_and_validate_zip() -> Path:
    build_sh = REPO_ROOT / "tools" / "build_solution.sh"
    val_sh = REPO_ROOT / "tools" / "validate_solution.sh"
    r = subprocess.run(["bash", str(build_sh)], cwd=REPO_ROOT, capture_output=True, text=True)
    if r.returncode != 0:
        print("ERROR: build_solution.sh failed:")
        print(r.stdout[-2000:])
        print(r.stderr[-500:])
        sys.exit(1)
    candidates = sorted(
        glob.glob(str(REPO_ROOT / "ceoengageagent_*.zip")),
        key=lambda p: Path(p).stat().st_mtime,
    )
    if not candidates:
        print("ERROR: No ceoengageagent_*.zip found after build.")
        sys.exit(1)
    zip_path = Path(candidates[-1])
    vr = subprocess.run(["bash", str(val_sh), str(zip_path)], cwd=REPO_ROOT, capture_output=True, text=True)
    print(vr.stdout)
    if vr.returncode != 0:
        print(vr.stderr)
        sys.exit(1)
    return zip_path


def import_solution(env_url: str, zip_path: Path) -> None:
    token = _get_token(env_url)
    hdrs = _headers(token)
    poll_hdrs = {k: v for k, v in hdrs.items() if k != "Content-Type"}

    encoded = base64.b64encode(zip_path.read_bytes()).decode("utf-8")
    import_job_id = str(uuid.uuid4())
    print(f"Submitting ImportSolution job {import_job_id} ({zip_path.name})...")

    try:
        r = http.post(
            _api(env_url, "ImportSolution"),
            headers=hdrs,
            json_body={
                "OverwriteUnmanagedCustomizations": True,
                "PublishWorkflows": True,
                "CustomizationFile": encoded,
                "ImportJobId": import_job_id,
            },
            timeout=60,
        )
        if r.status_code not in (200, 204):
            print(f"ERROR: ImportSolution returned {r.status_code}")
            print(r.text[:1500])
            sys.exit(1)
    except (TimeoutError, OSError):
        print("  POST timed out — import job still running on server; polling...")

    poll_url = _api(env_url, f"importjobs({import_job_id})?$select=progress,completedon,data")
    print("Polling", end="", flush=True)
    job: dict = {}
    for _ in range(150):
        time.sleep(2)
        pr = http.get(poll_url, headers=poll_hdrs, timeout=30)
        if pr.status_code == 404:
            print(".", end="", flush=True)
            continue
        if pr.status_code != 200:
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
        messages = re.findall(r"<Message[^>]*>([^<]+)</Message>", data_xml)
        errors = re.findall(r'errortext="([^"]+)"', data_xml)
        print("  ❌ Import failed:")
        for m in (messages + errors)[:8]:
            print(f"    • {m}")
        sys.exit(1)
    print("  ✅ Solution import succeeded.")


def bind_and_publish_bot(env_url: str) -> str:
    token = _get_token(env_url)
    hdrs = _headers(token)

    # 1. Ensure er_ceodataverse has an active connectionid bound
    conns = http.get(
        _api(env_url, "connectionreferences"),
        params={"$filter": f"connectorid eq '{CONNECTOR_ID}' and connectionid ne null", "$select": "connectionid"},
        headers=hdrs,
        timeout=30,
    ).json().get("value", [])
    active_conn_id = conns[0]["connectionid"] if conns else ""

    target = http.get(
        _api(env_url, "connectionreferences"),
        params={"$filter": f"connectionreferencelogicalname eq '{CONN_REF_LOGICAL_NAME}'", "$select": "connectionreferenceid,connectionid"},
        headers=hdrs,
        timeout=30,
    ).json().get("value", [])
    ref_id = target[0]["connectionreferenceid"] if target else ""
    if target and active_conn_id and not target[0].get("connectionid"):
        http.patch(
            _api(env_url, f"connectionreferences({ref_id})"),
            headers=hdrs,
            json_body={"connectionid": active_conn_id, "statecode": 0, "statuscode": 1},
            timeout=30,
        )
        print(f"  ✅ Bound {CONN_REF_LOGICAL_NAME} to connection {active_conn_id[:20]}...")

    # 2. Look up botid, link all .action.* botcomponents to er_ceodataverse via botcomponent_connectionreference, and invoke PvaPublish
    bots = http.get(
        _api(env_url, "bots"),
        params={"$filter": f"schemaname eq '{BOT_SCHEMA_NAME}'", "$select": "botid,name,schemaname"},
        headers=hdrs,
        timeout=30,
    ).json().get("value", [])
    if not bots:
        print(f"ERROR: Bot '{BOT_SCHEMA_NAME}' not found after import!")
        sys.exit(1)
    bot_id = bots[0]["botid"]

    if ref_id:
        comps = http.get(
            _api(env_url, "botcomponents"),
            params={"$filter": f"_parentbotid_value eq {bot_id}", "$select": "botcomponentid,schemaname"},
            headers=hdrs,
            timeout=30,
        ).json().get("value", [])
        action_comps = [c for c in comps if ".action." in (c.get("schemaname") or "")]
        linked = 0
        ref_uri = _api(env_url, f"connectionreferences({ref_id})")
        for comp in action_comps:
            cid = comp["botcomponentid"]
            lr = http.post(
                _api(env_url, f"botcomponents({cid})/botcomponent_connectionreference/$ref"),
                headers=hdrs,
                json_body={"@odata.id": ref_uri},
                timeout=30,
            )
            if lr.status_code in (200, 204) or "duplicate" in lr.text.lower() or "already exists" in lr.text.lower():
                linked += 1
            else:
                print(f"  WARN linking {comp['schemaname']} -> {CONN_REF_LOGICAL_NAME}: {lr.status_code} {lr.text[:200]}")
        print(f"  ✅ Linked {linked}/{len(action_comps)} Dataverse connector actions to '{CONN_REF_LOGICAL_NAME}'.")

        # Register every botcomponent_connectionreference row (ComponentType=10220) in the unmanaged
        # solution so ExportSolution / Power Platform Pipelines natively emits
        # Assets/botcomponent_connectionreferenceset.xml on Managed promotions!
        sol_check = http.get(
            _api(env_url, "solutions"),
            params={"$filter": "uniquename eq 'ceoengageagent'", "$select": "ismanaged"},
            headers=hdrs,
            timeout=30,
        ).json().get("value", [])
        if sol_check and not sol_check[0].get("ismanaged"):
            bcr_rows = http.get(
                _api(env_url, "botcomponent_connectionreferenceset"),
                params={"$filter": f"connectionreferenceid eq {ref_id}", "$select": "botcomponent_connectionreferenceid"},
                headers=hdrs,
                timeout=30,
            ).json().get("value", [])
            reg = 0
            for brow in bcr_rows:
                ar = http.post(
                    _api(env_url, "AddSolutionComponent"),
                    headers=hdrs,
                    json_body={
                        "ComponentId": brow["botcomponent_connectionreferenceid"],
                        "ComponentType": 10220,
                        "SolutionUniqueName": "ceoengageagent",
                        "AddRequiredComponents": False,
                    },
                    timeout=30,
                )
                if ar.status_code in (200, 204):
                    reg += 1
            print(f"  ✅ Registered {reg}/{len(bcr_rows)} botcomponent_connectionreference links (type 10220) in solution.")

    prev_state = http.get(
        _api(env_url, f"bots({bot_id})"),
        params={"$select": "publishedon,synchronizationstatus"},
        headers=hdrs,
        timeout=30,
    ).json()
    import json as _json
    prev_end = _json.loads(prev_state.get("synchronizationstatus") or "{}").get("lastFinishedPublishOperation", {}).get("operationEnd", "")

    print(f"  Found bot '{bots[0]['name']}' ({BOT_SCHEMA_NAME}, botid={bot_id}). Publishing via PvaPublish...")
    for attempt in range(8):
        pub_r = http.post(
            _api(env_url, f"bots({bot_id})/Microsoft.Dynamics.CRM.PvaPublish"),
            headers=hdrs,
            json_body={},
            timeout=180,
        )
        if pub_r.status_code in (200, 204):
            # Poll synchronizationstatus until a NEW publish operation finishes and verify zero PropertyErrors
            for _ in range(30):
                time.sleep(3)
                st_r = http.get(
                    _api(env_url, f"bots({bot_id})"),
                    params={"$select": "publishedon,synchronizationstatus"},
                    headers=hdrs,
                    timeout=30,
                ).json()
                sync = _json.loads(st_r.get("synchronizationstatus") or "{}")
                last_op = sync.get("lastFinishedPublishOperation", {})
                if last_op.get("operationEnd", "") == prev_end:
                    continue
                diags = last_op.get("diagnosticDetails") or []
                prop_errs = [
                    err
                    for d in diags
                    for err in d.get("diagnosticList", [])
                    if "Error" in str(err.get("$kind", ""))
                ]
                if last_op.get("status") == "Succeeded" and not prop_errs:
                    print(f"  ✅ Bot published live via PvaPublish (publishedon={st_r.get('publishedon')})!")
                    return bot_id
                if prop_errs:
                    print(f"  ❌ PvaPublish reported compiler PropertyErrors: {prop_errs[:3]}")
                    sys.exit(1)
            print("  ✅ PvaPublish submitted cleanly.")
            return bot_id
        if "409" in pub_r.text or pub_r.status_code in (409, 429):
            wait_s = 10 * (attempt + 1)
            print(f"  ⏳ Bot provisioning still settling (409 Conflict), retrying PvaPublish in {wait_s}s...")
            time.sleep(wait_s)
            continue
        print(f"  WARN: PvaPublish returned {pub_r.status_code}: {pub_r.text[:400]}")
        break
    return bot_id


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env", default=ENV_URL_DEFAULT)
    parser.add_argument("--zip", default="")
    parser.add_argument("--no-bump", action="store_true")
    args = parser.parse_args()

    print("\nCEO Engagement Copilot Studio Deployer")
    print("=" * 50)
    if args.zip:
        zip_path = Path(args.zip)
    else:
        if not args.no_bump:
            bump_version()
        zip_path = build_and_validate_zip()

    import_solution(args.env, zip_path)
    bind_and_publish_bot(args.env)


if __name__ == "__main__":
    main()
