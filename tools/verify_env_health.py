#!/usr/bin/env python3
"""Read-only environment health gate for DEV / Test / PROD Copilot Studio deployments.

Verifies before releasing to Teams:
  1. All 6 `er_ceo*` Dataverse tables exist (HTTP 200) and `er_ceousers` has active directory rows.
  2. Connection reference `er_ceodataverse` exists and is bound to a non-null `connectionid`.
  3. Bot `er_ceoengagementbot` exists and `lastFinishedPublishOperation.status == 'Succeeded'`
     with zero compiler PropertyErrors.
  4. 100% of `.action.*` botcomponents have a non-empty `botcomponent_connectionreference`
     linked to `er_ceodataverse` (preventing runtime `ConnectionReferenceNotFound`).

Usage:
  python3 tools/verify_env_health.py --env https://org44070ef7.api.crm.dynamics.com
  python3 tools/verify_env_health.py --env https://org0aec1e6b.api.crm.dynamics.com
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _http as http  # noqa: E402
from ceo_engage.schema import BOT_SCHEMA_NAME, CONN_REF_LOGICAL_NAME, TABLES  # noqa: E402

ENV_URL_DEFAULT = "https://org44070ef7.api.crm.dynamics.com"


def _token(env_url: str) -> str:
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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--env", default=ENV_URL_DEFAULT)
    args = parser.parse_args()

    base = f"{args.env.rstrip('/')}/api/data/v9.2"
    hdrs = {"Authorization": f"Bearer {_token(args.env)}", "Accept": "application/json"}
    failures = 0

    def check(label: str, ok: bool, detail: str) -> None:
        nonlocal failures
        mark = "PASS" if ok else "FAIL"
        if not ok:
            failures += 1
        print(f"  {mark:4s}  {label:42s} {detail}")

    print(f"\n=== CEO Engagement Agent Environment Health Gate ({args.env}) ===")

    # 1. All 6 Dataverse tables exist + row counts
    for table in TABLES:
        pk = f"{table.logical}id"
        r = http.get(f"{base}/{table.entity_set}", params={"$select": pk, "$top": "200"}, headers=hdrs, timeout=30)
        if r.status_code == 200:
            cnt = len(r.json().get("value", []))
            ok = cnt > 0 if table.entity_set == "er_ceousers" else True
            check(f"Table {table.entity_set}", ok, f"{cnt} row(s)" + ("" if ok else " (er_ceousers MUST have active users!)"))
        else:
            check(f"Table {table.entity_set}", False, f"HTTP {r.status_code} (table missing!)")

    # 2. Connection reference bound
    crs = http.get(
        f"{base}/connectionreferences",
        params={"$filter": f"connectionreferencelogicalname eq '{CONN_REF_LOGICAL_NAME}'", "$select": "connectionreferenceid,connectionid,statecode"},
        headers=hdrs,
        timeout=30,
    ).json().get("value", [])
    if not crs:
        check(f"ConnectionRef {CONN_REF_LOGICAL_NAME}", False, "Not found in environment")
    else:
        cid = crs[0].get("connectionid")
        check(f"ConnectionRef {CONN_REF_LOGICAL_NAME}", bool(cid), f"connectionid={cid or 'NULL (UNBOUND!)'}")

    # 3. Bot + PvaPublish health
    bots = http.get(
        f"{base}/bots",
        params={"$filter": f"schemaname eq '{BOT_SCHEMA_NAME}'", "$select": "botid,name,publishedon,synchronizationstatus,authenticationmode"},
        headers=hdrs,
        timeout=30,
    ).json().get("value", [])
    if not bots:
        check(f"Bot {BOT_SCHEMA_NAME}", False, "Not found in environment")
        print(f"\nResult: FAILED ({failures} check(s) failed)")
        return 1

    bot = bots[0]
    bot_id = bot["botid"]
    sync = json.loads(bot.get("synchronizationstatus") or "{}")
    last_pub = sync.get("lastFinishedPublishOperation") or {}
    diags = last_pub.get("diagnosticDetails") or []
    prop_errs = [e for d in diags for e in d.get("diagnosticList", []) if "Error" in str(e.get("$kind", ""))]
    pub_ok = last_pub.get("status") == "Succeeded" and not prop_errs
    check(
        f"Bot publish ({BOT_SCHEMA_NAME})",
        pub_ok,
        f"status={last_pub.get('status')}, publishedon={bot.get('publishedon')}, errors={len(prop_errs)}",
    )

    # 4. 100% of .action.* components linked via botcomponent_connectionreference
    comps = http.get(
        f"{base}/botcomponents",
        params={
            "$filter": f"_parentbotid_value eq {bot_id} and contains(schemaname,'.action.')",
            "$select": "botcomponentid,schemaname",
            "$expand": "botcomponent_connectionreference($select=connectionreferencelogicalname,connectionid)",
        },
        headers=hdrs,
        timeout=30,
    ).json().get("value", [])
    unlinked = [
        c["schemaname"]
        for c in comps
        if not any(
            r.get("connectionreferencelogicalname") == CONN_REF_LOGICAL_NAME and r.get("connectionid")
            for r in c.get("botcomponent_connectionreference", [])
        )
    ]
    check(
        f"Action -> {CONN_REF_LOGICAL_NAME} links",
        len(comps) > 0 and not unlinked,
        f"{len(comps) - len(unlinked)}/{len(comps)} linked" + (f" (UNLINKED: {unlinked[:4]})" if unlinked else ""),
    )

    print(f"\nResult: {'PASSED' if failures == 0 else f'FAILED ({failures} check(s) failed)'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
