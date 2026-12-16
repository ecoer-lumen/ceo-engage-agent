#!/usr/bin/env python3
"""Remove dummy Dataverse records created by `src/evaluation_multiturn.csv` runs.

Because BRD F-01 prohibits deleting accounts, engagements, and actions through chat,
running the live write conversations in Copilot Studio Evaluation intentionally leaves
`Eval MultiTurn` rows in Dataverse (after verifying the agent refuses chat deletion).

Run this script after an evaluation run to remove ONLY those exact test rows and restore
Kate Johnson's baseline support mapping (Denise Smith / Lesley Larson) without touching
any other data.

Usage:
  python3 tools/cleanup_eval_data.py --env https://org44070ef7.api.crm.dynamics.com --dry-run
  python3 tools/cleanup_eval_data.py --env https://org44070ef7.api.crm.dynamics.com
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _http as http  # noqa: E402

ENV_URL_DEFAULT = "https://org44070ef7.api.crm.dynamics.com"

# Exact filters for rows created by conversations 12..20 in src/evaluation_multiturn.csv.
CLEANUP_TARGETS = [
    (
        "er_ceorecapversions",
        "er_ceorecapversionid",
        "er_name,er_accountname,er_meetingdate,er_versionnumber",
        "contains(er_accountname,'Eval MultiTurn') or contains(er_recapcontent,'Eval MultiTurn') "
        "or contains(er_outcomesummary,'Eval MultiTurn') "
        "or (er_accountname eq 'BCG' and (er_meetingdate eq 2026-10-12 or er_meetingdate eq 2026-12-13))",
    ),
    (
        "er_ceoactions",
        "er_ceoactionid",
        "er_name,er_description,er_accountname",
        "contains(er_description,'Eval MultiTurn') or contains(er_accountname,'Eval MultiTurn') or contains(er_engagementtitle,'Eval MultiTurn')",
    ),
    (
        "er_ceoengagements",
        "er_ceoengagementid",
        "er_name,er_accountname,er_meetingdate",
        "contains(er_name,'Eval MultiTurn') or contains(er_accountname,'Eval MultiTurn') "
        "or contains(er_recapcontent,'Eval MultiTurn') or contains(er_outcomesummary,'Eval MultiTurn') "
        "or (er_accountname eq 'BCG' and (er_meetingdate eq 2026-10-12 or er_meetingdate eq 2026-12-13 "
        "or er_meetingdate eq 2028-05-20 or er_meetingdate eq 2028-05-27 or er_meetingdate eq 2028-06-10))",
    ),
    (
        "er_ceoaccounts",
        "er_ceoaccountid",
        "er_name",
        "contains(er_name,'Eval MultiTurn')",
    ),
]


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


def _headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json; IEEE754Compatible=false",
        "Accept": "application/json; IEEE754Compatible=false",
        "OData-MaxVersion": "4.0",
        "OData-Version": "4.0",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--env", default=ENV_URL_DEFAULT)
    parser.add_argument("--dry-run", action="store_true", help="List matching test rows without modifying Dataverse")
    args = parser.parse_args()

    base = f"{args.env.rstrip('/')}/api/data/v9.2"
    hdrs = _headers(_dv_token(args.env))

    total = 0
    for entity_set, pk, select_cols, flt in CLEANUP_TARGETS:
        r = http.get(
            f"{base}/{entity_set}",
            params={"$filter": flt, "$select": f"{pk},{select_cols}"},
            headers=hdrs,
            timeout=30,
        )
        r.raise_for_status()
        rows = r.json().get("value", [])
        for row in rows:
            summary = {k: row.get(k) for k in select_cols.split(",")}
            if args.dry_run:
                print(f"[dry-run] would delete {entity_set}({row[pk]}): {summary}")
            else:
                dr = http.delete(f"{base}/{entity_set}({row[pk]})", headers=hdrs, timeout=30)
                dr.raise_for_status()
                print(f"deleted {entity_set}({row[pk]}): {summary}")
            total += 1

    # Restore Kate Johnson's baseline support mapping if Conversation 20 was interrupted mid-run.
    sm = http.get(
        f"{base}/er_ceosupportmappings",
        params={"$filter": "er_name eq 'Kate Johnson'", "$select": "er_ceosupportmappingid,er_cosname,er_eaname"},
        headers=hdrs,
        timeout=30,
    )
    sm.raise_for_status()
    for row in sm.json().get("value", []):
        if row.get("er_cosname") != "Denise Smith" or row.get("er_eaname") != "Lesley Larson":
            if args.dry_run:
                print(f"[dry-run] would restore Kate Johnson support mapping (currently {row.get('er_cosname')} / {row.get('er_eaname')})")
            else:
                pr = http.patch(
                    f"{base}/er_ceosupportmappings({row['er_ceosupportmappingid']})",
                    headers=hdrs,
                    json_body={
                        "er_cosname": "Denise Smith",
                        "er_cosemail": "denise.smith@lumen.com",
                        "er_eaname": "Lesley Larson",
                        "er_eaemail": "lesley.larson@lumen.com",
                    },
                    timeout=30,
                )
                pr.raise_for_status()
                print("restored Kate Johnson support mapping -> Denise Smith (CoS) / Lesley Larson (EA)")

    verb = "matched" if args.dry_run else "removed"
    print(f"Done: {total} Eval MultiTurn test record(s) {verb}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
