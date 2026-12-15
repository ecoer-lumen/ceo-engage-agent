#!/usr/bin/env python3
"""Provision and seed the CEO Engagement Dataverse tables in Power Platform.

Modeled on ../lighthouse-bot-init/tools/provision_dataverse.py and ../dso-bot/tools/provision_dataverse.py.
Uses `az account get-access-token` for zero-secret Entra auth.

Usage:
    python3 tools/provision_dataverse.py --env https://org44070ef7.api.crm.dynamics.com --all
    python3 tools/provision_dataverse.py --env https://org44070ef7.api.crm.dynamics.com --seed-only
    python3 tools/provision_dataverse.py --env https://org44070ef7.api.crm.dynamics.com --clean-seed
    python3 tools/provision_dataverse.py --env https://org44070ef7.api.crm.dynamics.com --verify
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from ceo_engage.schema import (  # noqa: E402
    CONN_REF_DISPLAY_NAME,
    CONN_REF_LOGICAL_NAME,
    DATA_SOLUTION_DISPLAY_NAME,
    DATA_SOLUTION_UNIQUE_NAME,
    PUBLISHER_UNIQUE_NAME,
    ColumnSpec,
    TABLES,
    TableSpec,
)
from ceo_engage.seed_data import SEED_BY_ENTITY_SET  # noqa: E402

try:
    import requests
except ImportError:
    print("ERROR: 'requests' not installed. Run: pip install -r requirements.txt")
    sys.exit(1)

ENV_URL_DEFAULT = "https://org44070ef7.api.crm.dynamics.com"
CONNECTOR_ID = "/providers/Microsoft.PowerApps/apis/shared_commondataserviceforapps"


def _get_token(env_url: str) -> str:
    env = dict(os.environ)
    env["PATH"] = f"/opt/homebrew/bin:/usr/local/bin:{env.get('PATH', '')}"
    resource = env_url.rstrip("/")
    result = subprocess.run(
        ["az", "account", "get-access-token", "--resource", resource, "--query", "accessToken", "-o", "tsv"],
        capture_output=True,
        text=True,
        env=env,
    )
    if result.returncode != 0 or not result.stdout.strip():
        print("ERROR: az account get-access-token failed. Run `az login` first.")
        print(result.stderr.strip())
        sys.exit(1)
    return result.stdout.strip()


def _headers(token: str) -> Dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json; IEEE754Compatible=false",
        "Accept": "application/json; IEEE754Compatible=false",
        "OData-MaxVersion": "4.0",
        "OData-Version": "4.0",
    }


def _api(env_url: str, path: str) -> str:
    return f"{env_url.rstrip('/')}/api/data/v9.2/{path}"


def _req(method: str, url: str, *, retries: int = 4, backoff: float = 2.0, **kwargs):
    delay = 1.5
    for attempt in range(retries + 1):
        try:
            return getattr(requests, method)(url, **kwargs)
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as exc:
            if attempt == retries:
                raise
            print(f"  WARN: transient network error ({exc.__class__.__name__}), retrying in {delay:.1f}s...")
            time.sleep(delay)
            delay *= backoff


def _label(text: str, lang: int = 1033) -> Dict[str, Any]:
    return {
        "@odata.type": "Microsoft.Dynamics.CRM.Label",
        "LocalizedLabels": [
            {"@odata.type": "Microsoft.Dynamics.CRM.LocalizedLabel", "Label": text, "LanguageCode": lang}
        ],
        "UserLocalizedLabel": {
            "@odata.type": "Microsoft.Dynamics.CRM.LocalizedLabel",
            "Label": text,
            "LanguageCode": lang,
        },
    }


def _attr_payload(col: ColumnSpec) -> Dict[str, Any]:
    req_level = {"Value": "None"}
    if col.kind == "string":
        return {
            "@odata.type": "Microsoft.Dynamics.CRM.StringAttributeMetadata",
            "AttributeType": "String",
            "SchemaName": col.logical,
            "LogicalName": col.logical,
            "DisplayName": _label(col.display),
            "RequiredLevel": req_level,
            "MaxLength": col.max_len,
            "Format": "Text",
        }
    if col.kind == "memo":
        return {
            "@odata.type": "Microsoft.Dynamics.CRM.MemoAttributeMetadata",
            "AttributeType": "Memo",
            "SchemaName": col.logical,
            "LogicalName": col.logical,
            "DisplayName": _label(col.display),
            "RequiredLevel": req_level,
            "MaxLength": col.max_len,
            "Format": "TextArea",
        }
    if col.kind == "int":
        return {
            "@odata.type": "Microsoft.Dynamics.CRM.IntegerAttributeMetadata",
            "AttributeType": "Integer",
            "SchemaName": col.logical,
            "LogicalName": col.logical,
            "DisplayName": _label(col.display),
            "RequiredLevel": req_level,
            "MinValue": -2147483648,
            "MaxValue": 2147483647,
            "Format": "None",
        }
    if col.kind == "bool":
        return {
            "@odata.type": "Microsoft.Dynamics.CRM.BooleanAttributeMetadata",
            "AttributeType": "Boolean",
            "SchemaName": col.logical,
            "LogicalName": col.logical,
            "DisplayName": _label(col.display),
            "RequiredLevel": req_level,
            "OptionSet": {
                "@odata.type": "Microsoft.Dynamics.CRM.BooleanOptionSetMetadata",
                "TrueOption": {"Value": 1, "Label": _label("Yes")},
                "FalseOption": {"Value": 0, "Label": _label("No")},
            },
        }
    if col.kind == "date":
        return {
            "@odata.type": "Microsoft.Dynamics.CRM.DateTimeAttributeMetadata",
            "AttributeType": "DateTime",
            "SchemaName": col.logical,
            "LogicalName": col.logical,
            "DisplayName": _label(col.display),
            "RequiredLevel": req_level,
            "Format": "DateOnly",
            "DateTimeBehavior": {"Value": "DateOnly"},
        }
    raise ValueError(f"Unsupported column kind: {col.kind}")


def provision_table(env_url: str, token: str, table: TableSpec) -> None:
    hdrs = _headers(token)
    r = _req("get", _api(env_url, f"EntityDefinitions(LogicalName='{table.logical}')?$select=LogicalName"), headers=hdrs, timeout=30)
    if r.status_code == 200:
        print(f"  ~ Table '{table.logical}' already exists.")
    else:
        payload = {
            "@odata.type": "Microsoft.Dynamics.CRM.EntityMetadata",
            "SchemaName": table.logical,
            "EntitySetName": table.entity_set,
            "DisplayName": _label(table.display),
            "DisplayCollectionName": _label(table.plural),
            "Description": _label(table.description),
            "OwnershipType": "UserOwned",
            "IsActivity": False,
            "HasActivities": False,
            "HasNotes": False,
            "ChangeTrackingEnabled": True,
            "PrimaryNameAttribute": table.primary_name,
            "Attributes": [
                {
                    "@odata.type": "Microsoft.Dynamics.CRM.StringAttributeMetadata",
                    "AttributeType": "String",
                    "SchemaName": table.primary_name,
                    "LogicalName": table.primary_name,
                    "DisplayName": _label(table.primary_display),
                    "RequiredLevel": {"Value": "ApplicationRequired"},
                    "MaxLength": 300,
                    "IsPrimaryName": True,
                }
            ],
        }
        cr = _req("post", _api(env_url, "EntityDefinitions"), headers=hdrs, json=payload, timeout=300)
        if cr.status_code not in (200, 201, 204):
            print(f"  ERROR creating table {table.logical}: {cr.status_code} {cr.text[:400]}")
            sys.exit(1)
        print(f"  + Created table '{table.logical}' ({table.entity_set}). Waiting for readiness...")
        time.sleep(8)

    # Fetch existing attributes once to skip cleanly
    attrs_r = _req(
        "get",
        _api(env_url, f"EntityDefinitions(LogicalName='{table.logical}')/Attributes?$select=LogicalName"),
        headers=hdrs,
        timeout=30,
    )
    existing_attrs = {a["LogicalName"] for a in attrs_r.json().get("value", [])} if attrs_r.status_code == 200 else set()

    for col in table.columns:
        if col.logical in existing_attrs or col.logical == table.primary_name:
            print(f"    ~ {table.logical}.{col.logical} exists")
            continue
        attr = _attr_payload(col)
        delay = 6
        for attempt in range(6):
            ar = _req(
                "post",
                _api(env_url, f"EntityDefinitions(LogicalName='{table.logical}')/Attributes"),
                headers=hdrs,
                json=attr,
                timeout=90,
            )
            if ar.status_code in (200, 201, 204):
                print(f"    + {table.logical}.{col.logical} ({col.kind})")
                time.sleep(1.5)
                break
            if ar.status_code == 400 and "already exists" in ar.text.lower():
                print(f"    ~ {table.logical}.{col.logical} already exists")
                break
            if ar.status_code in (400, 429, 500) and ("0x80040216" in ar.text or ar.status_code in (429, 500)):
                print(f"    [retry {attempt+1}] {table.logical}.{col.logical} waiting {delay}s...")
                time.sleep(delay)
                delay = min(delay * 2, 60)
                continue
            print(f"    ERROR {table.logical}.{col.logical}: {ar.status_code} {ar.text[:300]}")
            sys.exit(1)

    # Create alternate key if missing
    kr = _req(
        "post",
        _api(env_url, f"EntityDefinitions(LogicalName='{table.logical}')/Keys"),
        headers=hdrs,
        json={
            "@odata.type": "Microsoft.Dynamics.CRM.EntityKeyMetadata",
            "SchemaName": table.alt_key_schema,
            "DisplayName": _label(f"{table.display} Key"),
            "EntityLogicalName": table.logical,
            "KeyAttributes": list(table.alt_key_attrs),
        },
        timeout=45,
    )
    if kr.status_code in (200, 201, 204):
        print(f"    + Alternate key {table.alt_key_schema} ({', '.join(table.alt_key_attrs)})")
    elif kr.status_code == 400 and ("already" in kr.text.lower() or "duplicate" in kr.text.lower() or "exists" in kr.text.lower()):
        print(f"    ~ Alternate key {table.alt_key_schema} exists")


def ensure_data_solution(env_url: str, token: str) -> None:
    """Ensure unmanaged `ceoengageagent_data` solution exists in DEV and contains all 6 `er_ceo*` tables."""
    hdrs = _headers(token)
    # 1. Resolve publisher Evan
    pub_r = _req(
        "get",
        _api(env_url, f"publishers?$filter=uniquename eq '{PUBLISHER_UNIQUE_NAME}'&$select=publisherid"),
        headers=hdrs,
        timeout=30,
    )
    pubs = pub_r.json().get("value", []) if pub_r.status_code == 200 else []
    if not pubs:
        print(f"  WARN: publisher '{PUBLISHER_UNIQUE_NAME}' not found; skipping data solution packaging.")
        return
    pub_id = pubs[0]["publisherid"]

    # 2. Ensure solution `ceoengageagent_data` exists
    sol_r = _req(
        "get",
        _api(env_url, f"solutions?$filter=uniquename eq '{DATA_SOLUTION_UNIQUE_NAME}'&$select=solutionid,version,ismanaged"),
        headers=hdrs,
        timeout=30,
    )
    sols = sol_r.json().get("value", []) if sol_r.status_code == 200 else []
    if not sols:
        cr = _req(
            "post",
            _api(env_url, "solutions"),
            headers=hdrs,
            json={
                "uniquename": DATA_SOLUTION_UNIQUE_NAME,
                "friendlyname": DATA_SOLUTION_DISPLAY_NAME,
                "version": "1.0.0.0",
                "description": "Dataverse schema (6 er_ceo* tables) for CEO Engagement Agent. Kept separate from the bot solution so bot upgrades/uninstalls never drop production data.",
                "publisherid@odata.bind": f"/publishers({pub_id})",
            },
            timeout=30,
        )
        if cr.status_code not in (200, 201, 204):
            print(f"  WARN creating {DATA_SOLUTION_UNIQUE_NAME}: {cr.status_code} {cr.text[:250]}")
            return
        print(f"  + Created unmanaged data solution '{DATA_SOLUTION_UNIQUE_NAME}'.")
    else:
        if sols[0].get("ismanaged"):
            print(f"  ~ '{DATA_SOLUTION_UNIQUE_NAME}' is Managed in this environment; skipping unmanaged AddSolutionComponent.")
            return
        print(f"  ~ Data solution '{DATA_SOLUTION_UNIQUE_NAME}' exists (v{sols[0].get('version')}).")

    # 3. Add every er_ceo* table (ComponentType=1, IncludeSubcomponents=True) into ceoengageagent_data
    added = 0
    for table in TABLES:
        er = _req(
            "get",
            _api(env_url, f"EntityDefinitions(LogicalName='{table.logical}')?$select=MetadataId"),
            headers=hdrs,
            timeout=30,
        )
        if er.status_code != 200:
            print(f"  WARN: could not resolve MetadataId for {table.logical}")
            continue
        meta_id = er.json()["MetadataId"]
        ar = _req(
            "post",
            _api(env_url, "AddSolutionComponent"),
            headers=hdrs,
            json={
                "ComponentId": meta_id,
                "ComponentType": 1,
                "SolutionUniqueName": DATA_SOLUTION_UNIQUE_NAME,
                "AddRequiredComponents": False,
                "DoNotIncludeSubcomponents": False,
            },
            timeout=60,
        )
        if ar.status_code in (200, 204):
            added += 1
        else:
            print(f"  WARN adding {table.logical} to {DATA_SOLUTION_UNIQUE_NAME}: {ar.status_code} {ar.text[:200]}")
    print(f"  + Packaged {added}/{len(TABLES)} Dataverse tables into '{DATA_SOLUTION_UNIQUE_NAME}'.")


def publish_tables(env_url: str, token: str) -> None:
    entities_xml = "".join(f"<entity>{t.logical}</entity>" for t in TABLES)
    payload = {"ParameterXml": f"<importexportxml><entities>{entities_xml}</entities></importexportxml>"}
    r = _req("post", _api(env_url, "PublishXml"), headers=_headers(token), json=payload, timeout=120)
    if r.status_code in (200, 204):
        print("  Published all CEO Engagement tables.")
    else:
        print(f"  WARN PublishXml returned {r.status_code}: {r.text[:200]}")


def ensure_connection_reference(env_url: str, token: str) -> str:
    """Create or bind `er_ceodataverse` to an active Dataverse connection in this environment."""
    hdrs = _headers(token)
    # Find an existing bound Dataverse connection id in this org
    active_conn_id = ""
    conns_r = _req(
        "get",
        _api(env_url, f"connectionreferences?$filter=connectorid eq '{CONNECTOR_ID}' and connectionid ne null&$select=connectionid,connectionreferencelogicalname"),
        headers=hdrs,
        timeout=30,
    )
    if conns_r.status_code == 200:
        items = [x for x in conns_r.json().get("value", []) if x.get("connectionid")]
        if items:
            active_conn_id = items[0]["connectionid"]

    check = _req(
        "get",
        _api(env_url, f"connectionreferences?$filter=connectionreferencelogicalname eq '{CONN_REF_LOGICAL_NAME}'&$select=connectionreferenceid,connectionid"),
        headers=hdrs,
        timeout=30,
    )
    existing = check.json().get("value", []) if check.status_code == 200 else []
    if existing:
        ref_id = existing[0]["connectionreferenceid"]
        if active_conn_id and existing[0].get("connectionid") != active_conn_id:
            _req(
                "patch",
                _api(env_url, f"connectionreferences({ref_id})"),
                headers=hdrs,
                json={"connectionid": active_conn_id, "statecode": 0, "statuscode": 1},
                timeout=30,
            )
            print(f"  + Bound connection reference '{CONN_REF_LOGICAL_NAME}' to active Dataverse connection.")
        else:
            print(f"  ~ Connection reference '{CONN_REF_LOGICAL_NAME}' ready (bound={bool(existing[0].get('connectionid') or active_conn_id)}).")
        return ref_id

    body: Dict[str, Any] = {
        "connectionreferencelogicalname": CONN_REF_LOGICAL_NAME,
        "connectionreferencedisplayname": CONN_REF_DISPLAY_NAME,
        "connectorid": CONNECTOR_ID,
    }
    if active_conn_id:
        body["connectionid"] = active_conn_id
    cr = _req("post", _api(env_url, "connectionreferences"), headers=hdrs, json=body, timeout=30)
    if cr.status_code not in (200, 201, 204):
        print(f"  WARN creating connection reference '{CONN_REF_LOGICAL_NAME}': {cr.status_code} {cr.text[:250]}")
        return ""
    print(f"  + Created connection reference '{CONN_REF_LOGICAL_NAME}' (bound={bool(active_conn_id)}).")
    return ""


def clean_all_rows(env_url: str, token: str) -> None:
    hdrs = _headers(token)
    for table in reversed(TABLES):
        pk = f"{table.logical}id"
        deleted = 0
        while True:
            r = _req("get", _api(env_url, f"{table.entity_set}?$select={pk}&$top=100"), headers=hdrs, timeout=30)
            if r.status_code != 200:
                break
            rows = r.json().get("value", [])
            if not rows:
                break
            for row in rows:
                _req("delete", _api(env_url, f"{table.entity_set}({row[pk]})"), headers=hdrs, timeout=30)
                deleted += 1
        print(f"  Cleaned {deleted} row(s) from {table.entity_set}.")


def seed_all_rows(env_url: str, token: str) -> None:
    hdrs = _headers(token)
    for table in TABLES:
        key_col, rows = SEED_BY_ENTITY_SET[table.entity_set]
        pk = f"{table.logical}id"
        created = updated = 0
        for row in rows:
            key_val = str(row[key_col]).replace("'", "''")
            q = _req(
                "get",
                _api(env_url, table.entity_set),
                params={"$filter": f"{key_col} eq '{key_val}'", "$select": pk, "$top": "1"},
                headers=hdrs,
                timeout=30,
            )
            found = q.json().get("value", []) if q.status_code == 200 else []
            if found:
                rid = found[0][pk]
                pr = _req("patch", _api(env_url, f"{table.entity_set}({rid})"), headers=hdrs, json=row, timeout=30)
                if pr.status_code in (200, 204):
                    updated += 1
                else:
                    print(f"  ERROR updating {table.entity_set} {row[key_col]}: {pr.status_code} {pr.text[:200]}")
            else:
                cr = _req("post", _api(env_url, table.entity_set), headers=hdrs, json=row, timeout=30)
                if cr.status_code in (200, 201, 204):
                    created += 1
                else:
                    print(f"  ERROR inserting {table.entity_set} {row[key_col]}: {cr.status_code} {cr.text[:200]}")
        print(f"  Seeded {table.entity_set}: {created} created, {updated} updated.")


def verify_tables(env_url: str, token: str) -> None:
    hdrs = _headers(token)
    print("\nVerifying Dataverse tables & row counts:")
    for table in TABLES:
        pk = f"{table.logical}id"
        r = _req("get", _api(env_url, f"{table.entity_set}?$select={pk},er_name&$top=200"), headers=hdrs, timeout=30)
        if r.status_code != 200:
            print(f"  ✗ {table.entity_set}: HTTP {r.status_code} {r.text[:200]}")
            sys.exit(1)
        vals = r.json().get("value", [])
        print(f"  ✓ {table.entity_set:24s} -> {len(vals):3d} rows")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--env", default=ENV_URL_DEFAULT, help=f"Dataverse URL (default: {ENV_URL_DEFAULT})")
    parser.add_argument("--all", action="store_true", help="Provision schema, bind connection reference, seed data, and verify")
    parser.add_argument("--schema-only", action="store_true", help="Provision tables and columns only")
    parser.add_argument("--seed-only", action="store_true", help="Upsert seed rows only")
    parser.add_argument("--clean-seed", action="store_true", help="Delete all rows then re-seed")
    parser.add_argument("--verify", action="store_true", help="Verify tables and print row counts")
    args = parser.parse_args()

    if not any((args.all, args.schema_only, args.seed_only, args.clean_seed, args.verify)):
        args.all = True

    print(f"Authenticating to {args.env}...")
    token = _get_token(args.env)
    print("  Authenticated.")

    if args.all or args.schema_only:
        print("\nProvisioning CEO Engagement Dataverse schema...")
        for t in TABLES:
            provision_table(args.env, _get_token(args.env), t)
        publish_tables(args.env, _get_token(args.env))
        ensure_data_solution(args.env, _get_token(args.env))
        ensure_connection_reference(args.env, _get_token(args.env))

    if args.clean_seed:
        print("\nCleaning existing rows...")
        clean_all_rows(args.env, _get_token(args.env))
        seed_all_rows(args.env, _get_token(args.env))
    elif args.all or args.seed_only:
        print("\nUpserting seed rows...")
        seed_all_rows(args.env, _get_token(args.env))

    if args.all or args.verify or args.seed_only or args.clean_seed:
        verify_tables(args.env, _get_token(args.env))


if __name__ == "__main__":
    main()
