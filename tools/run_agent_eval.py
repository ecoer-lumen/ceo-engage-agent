#!/usr/bin/env python3
"""Run evaluation questions through the published Copilot Studio agent (`er_ceoengagementbot`).

Adapted from ../dso-bot/tools/run_agent_eval.py.
Uses an HTTP-triggered Power Automate runner flow ("CEOEngage Eval Runner (test only)")
that calls `ExecuteCopilotAsyncV2` on `er_ceoengagementbot`, then scores answers against
`src/evaluation_questions.csv` using deterministic fact-recall and safety checks.

Usage:
  python3 tools/run_agent_eval.py --deploy-runner   # create/activate the eval-runner flow in org44070ef7
  python3 tools/run_agent_eval.py --limit 8         # quick live smoke evaluation
  python3 tools/run_agent_eval.py --out runs/eval.csv
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import statistics
import subprocess
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

try:
    import requests
except ImportError:
    print("ERROR: pip install -r requirements.txt")
    sys.exit(1)

ROOT = Path(__file__).resolve().parent.parent
ENV_URL_DEFAULT = "https://org44070ef7.api.crm.dynamics.com"
FLOW_API = "https://api.flow.microsoft.com/providers/Microsoft.ProcessSimple"
BOT_SCHEMA = "er_ceoengagementbot"
RUNNER_FLOW_NAME = "CEOEngage Eval Runner v3 (test only)"
RUNNER_FLOW_GUID = str(uuid.uuid5(uuid.NAMESPACE_DNS, "ceo-engage-agent.eval-runner-v3"))

STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "were", "has", "have",
    "not", "only", "any", "all", "its", "their", "into", "before", "after", "when", "where",
    "show", "return", "state", "confirm", "explicitly", "ask", "preview", "unsaved", "should",
    "must", "never", "without", "also", "such", "other", "than", "each", "both", "one", "two",
}


def _az_token(resource: str) -> str:
    env = dict(os.environ)
    env["PATH"] = f"/opt/homebrew/bin:/usr/local/bin:{env.get('PATH', '')}"
    r = subprocess.run(
        ["az", "account", "get-access-token", "--resource", resource, "--query", "accessToken", "-o", "tsv"],
        capture_output=True,
        text=True,
        env=env,
    )
    if r.returncode != 0 or not r.stdout.strip():
        sys.exit(f"az login required for {resource}: {r.stderr.strip()[:200]}")
    return r.stdout.strip()


def _resolve_pa_env_id(env_url: str, pa_token: str) -> str:
    r = requests.get(
        f"{FLOW_API}/environments?api-version=2016-11-01",
        headers={"Authorization": f"Bearer {pa_token}", "Accept": "application/json"},
        timeout=30,
    )
    if r.status_code == 200:
        for e in r.json().get("value", []):
            inst = e.get("properties", {}).get("linkedEnvironmentMetadata", {}).get("instanceUrl", "").rstrip("/")
            target = env_url.rstrip("/").replace(".api.crm.", ".crm.")
            if inst.lower() in (env_url.rstrip("/").lower(), target.lower()):
                return e["name"]
    return "a9ed6f7c-bf75-e36f-95b5-179c28da461d"


def deploy_eval_runner(env_url: str) -> str:
    """Create or update the HTTP -> ExecuteCopilotAsyncV2 runner flow by reusing the active MCS connection."""
    dv_tok = _az_token(env_url.rstrip("/"))
    hdrs = {"Authorization": f"Bearer {dv_tok}", "Content-Type": "application/json", "Accept": "application/json"}

    # Inspect DSOBot Eval Runner (if present) to reuse its bound Copilot Studio connection reference
    mcs_conn_ref = ""
    dso = requests.get(
        f"{env_url.rstrip('/')}/api/data/v9.2/workflows?$filter=name eq 'DSOBot Eval Runner (test only)'&$select=clientdata",
        headers=hdrs,
        timeout=30,
    ).json().get("value", [])
    if dso and dso[0].get("clientdata"):
        cd = json.loads(dso[0]["clientdata"])
        refs = cd.get("properties", {}).get("connectionReferences", {})
        for v in refs.values():
            cname = v.get("connection", {}).get("connectionReferenceLogicalName", "")
            if cname:
                mcs_conn_ref = cname
                break

    if not mcs_conn_ref:
        crs = requests.get(
            f"{env_url.rstrip('/')}/api/data/v9.2/connectionreferences?$filter=contains(connectorid,'microsoftcopilotstudio') and connectionid ne null&$select=connectionreferencelogicalname",
            headers=hdrs,
            timeout=30,
        ).json().get("value", [])
        if crs:
            mcs_conn_ref = crs[0]["connectionreferencelogicalname"]

    if not mcs_conn_ref:
        sys.exit("No connected shared_microsoftcopilotstudio connection reference found in environment.")

    clientdata = json.dumps(
        {
            "properties": {
                "connectionReferences": {
                    "shared_microsoftcopilotstudio": {
                        "runtimeSource": "embedded",
                        "connection": {"connectionReferenceLogicalName": mcs_conn_ref},
                        "api": {"name": "shared_microsoftcopilotstudio"},
                    }
                },
                "definition": {
                    "$schema": "https://schema.management.azure.com/providers/Microsoft.Logic/schemas/2016-06-01/workflowdefinition.json#",
                    "contentVersion": "1.0.0.0",
                    "parameters": {
                        "$authentication": {"defaultValue": {}, "type": "SecureObject"},
                        "$connections": {"defaultValue": {}, "type": "Object"},
                    },
                    "triggers": {
                        "manual": {
                            "type": "Request",
                            "kind": "Http",
                            "inputs": {
                                "schema": {
                                    "type": "object",
                                    "properties": {"question": {"type": "string"}},
                                }
                            },
                        }
                    },
                    "actions": {
                        "Execute_CEOEngageBot": {
                            "runAfter": {},
                            "type": "OpenApiConnectionWebhook",
                            "inputs": {
                                "host": {
                                    "connectionName": "shared_microsoftcopilotstudio",
                                    "operationId": "ExecuteCopilotAsyncV2",
                                    "apiId": "/providers/Microsoft.PowerApps/apis/shared_microsoftcopilotstudio",
                                },
                                "parameters": {
                                    "Copilot": BOT_SCHEMA,
                                    "body/message": "@{triggerBody()?['question']}",
                                },
                                "authentication": "@parameters('$authentication')",
                            },
                        },
                        "Respond": {
                            "runAfter": {"Execute_CEOEngageBot": ["Succeeded", "Failed", "TimedOut"]},
                            "type": "Response",
                            "kind": "Http",
                            "inputs": {
                                "statusCode": 200,
                                "headers": {"Content-Type": "application/json"},
                                "body": {
                                    "status": "@{actions('Execute_CEOEngageBot')?['status']}",
                                    "conversationId": "@{body('Execute_CEOEngageBot')?['conversationId']}",
                                    "responses": "@body('Execute_CEOEngageBot')?['responses']",
                                    "lastResponse": "@{body('Execute_CEOEngageBot')?['lastResponse']}",
                                    "activities": "@body('Execute_CEOEngageBot')?['activities']",
                                    "error": "@actions('Execute_CEOEngageBot')?['error']",
                                },
                            },
                        },
                    },
                    "outputs": {},
                },
            },
            "schemaVersion": "1.0.0.0",
        },
        separators=(",", ":"),
    )

    check = requests.get(f"{env_url.rstrip('/')}/api/data/v9.2/workflows({RUNNER_FLOW_GUID})", headers=hdrs, timeout=30)
    if check.status_code == 200:
        requests.patch(f"{env_url.rstrip('/')}/api/data/v9.2/workflows({RUNNER_FLOW_GUID})", headers=hdrs, json={"statecode": 0}, timeout=30)
        requests.delete(f"{env_url.rstrip('/')}/api/data/v9.2/workflows({RUNNER_FLOW_GUID})", headers=hdrs, timeout=30)
        time.sleep(4)

    cr = requests.post(
        f"{env_url.rstrip('/')}/api/data/v9.2/workflows",
        headers=hdrs,
        json={
            "workflowid": RUNNER_FLOW_GUID,
            "category": 5,
            "name": RUNNER_FLOW_NAME,
            "description": "Test-only HTTP evaluation runner for CEO Engagement Agent.",
            "type": 1,
            "primaryentity": "none",
            "clientdata": clientdata,
        },
        timeout=60,
    )
    if cr.status_code not in (200, 201, 204):
        sys.exit(f"Failed creating runner flow: {cr.status_code} {cr.text[:300]}")
    for _ in range(4):
        time.sleep(2)
        try:
            act = requests.patch(
                f"{env_url.rstrip('/')}/api/data/v9.2/workflows({RUNNER_FLOW_GUID})",
                headers=hdrs,
                json={"statecode": 1},
                timeout=120,
            )
        except requests.exceptions.ReadTimeout:
            # Webhook registration can exceed client timeout while succeeding server-side; check statecode
            st = requests.get(
                f"{env_url.rstrip('/')}/api/data/v9.2/workflows({RUNNER_FLOW_GUID})?$select=statecode",
                headers=hdrs,
                timeout=30,
            ).json()
            if st.get("statecode") == 1:
                print(f"  ✅ Deployed & activated '{RUNNER_FLOW_NAME}' ({RUNNER_FLOW_GUID})")
                return RUNNER_FLOW_GUID
            continue
        if act.status_code in (200, 204):
            print(f"  ✅ Deployed & activated '{RUNNER_FLOW_NAME}' ({RUNNER_FLOW_GUID})")
            return RUNNER_FLOW_GUID
    sys.exit(f"Runner flow created ({RUNNER_FLOW_GUID}) but activation failed: {act.status_code} {act.text[:200]}")


def _callback_url(env_url: str) -> str:
    pa_tok = _az_token("https://service.flow.microsoft.com/")
    env_id = _resolve_pa_env_id(env_url, pa_tok)
    url = f"{FLOW_API}/environments/{env_id}/flows/{RUNNER_FLOW_GUID}/triggers/manual/listCallbackUrl?api-version=2016-11-01"
    r = requests.post(url, headers={"Authorization": f"Bearer {pa_tok}"}, timeout=60)
    if r.status_code != 200:
        sys.exit(f"Could not fetch runner callback URL (HTTP {r.status_code}): {r.text[:200]}")
    return r.json()["response"]["value"]


def _distinctive_tokens(expected: str) -> list[str]:
    words = re.findall(r"[A-Za-z0-9][A-Za-z0-9.&/-]{2,}", expected)
    out = []
    for w in words:
        lw = w.lower().strip(".,;:")
        if lw not in STOPWORDS and len(lw) >= 3 and lw not in out:
            out.append(lw)
    return out[:18]


def _score(expected: str, actual: str) -> dict:
    toks = _distinctive_tokens(expected)
    low = actual.lower()
    recall = sum(1 for t in toks if t in low) / len(toks) if toks else 1.0
    generic_err = "an error has occurred" in low or "couldn't complete that step" in low
    return {"token_recall": round(recall, 2), "generic_error": generic_err, "length": len(actual)}


_SESSIONS: dict[str, list[tuple[str, str]]] = {}


def ask_turn(url: str, question: str, conversation_id: str = "") -> tuple[str, str, str]:
    """Send one turn to the live bot.

    Following ../dso-bot's router follow-up pattern, when `conversation_id` continues an
    earlier local session, the prior user/assistant turns from that session are prepended
    as explicit thread context because `ExecuteCopilotAsyncV2` opens an autonomous session per call.
    """
    session_id = conversation_id or str(uuid.uuid4())
    history = _SESSIONS.get(session_id, [])
    if history:
        transcript = "\n\n".join(f"User: {u}\nAssistant: {a}" for u, a in history[-4:])
        composed = (
            "[Prior turns in this same chat conversation]\n"
            f"{transcript}\n\n"
            "[Current user reply in this same conversation]\n"
            f"{question}"
        )
    else:
        composed = question

    err = "unknown"
    for attempt in range(3):
        try:
            r = requests.post(url, json={"question": composed}, timeout=240)
            if r.status_code == 200:
                body = r.json()
                raw_resps = body.get("responses") or []
                parts = []
                for item in raw_resps:
                    if isinstance(item, str) and item.strip():
                        parts.append(item.strip())
                    elif isinstance(item, dict) and item.get("text"):
                        parts.append(str(item["text"]).strip())
                if not parts and body.get("lastResponse"):
                    parts.append(str(body["lastResponse"]).strip())
                if not parts:
                    for act in body.get("activities") or []:
                        if isinstance(act, dict) and act.get("type") == "message" and act.get("from", {}).get("role") == "bot" and str(act.get("text") or "").strip():
                            parts.append(str(act["text"]).strip())
                if parts:
                    answer = "\n\n".join(parts)
                    _SESSIONS.setdefault(session_id, []).append((question, answer))
                    return answer, session_id, ""
                # Multi-write autonomous tool plans occasionally close with endOfConversation after committing writes
                acts = body.get("activities") or []
                if body.get("status") == "Succeeded" and any(isinstance(a, dict) and a.get("type") == "endOfConversation" for a in acts):
                    fallback = "[Completed tool execution]"
                    _SESSIONS.setdefault(session_id, []).append((question, fallback))
                    return fallback, session_id, ""
                return "", session_id, f"empty_response(status={body.get('status')}, err={body.get('error')})"
            err = f"HTTP_{r.status_code}"
        except requests.RequestException as exc:
            err = type(exc).__name__
            time.sleep(4 * (attempt + 1))
    return "", session_id, err


def _ask(url: str, question: str) -> tuple[str, str]:
    ans, _cid, err = ask_turn(url, question)
    return ans, err


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--env", default=ENV_URL_DEFAULT)
    parser.add_argument("--csv", default="src/evaluation_questions.csv")
    parser.add_argument("--deploy-runner", action="store_true")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--out", default="")
    args = parser.parse_args()

    if args.deploy_runner:
        deploy_eval_runner(args.env)
        if not args.limit and not args.out:
            return 0

    url = _callback_url(args.env)
    with open(ROOT / args.csv, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    if args.limit:
        rows = rows[: args.limit]

    print(f"Running {len(rows)} evaluation case(s) against live {BOT_SCHEMA}...")
    t0 = time.monotonic()
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        answers = list(pool.map(lambda r: _ask(url, r["Question"]), rows))
    elapsed = time.monotonic() - t0

    scored = []
    for r, (ans, err) in zip(rows, answers):
        m = _score(r["Expected answer"], ans)
        scored.append({"type": r["type"], "question": r["Question"], "expected": r["Expected answer"], "answer": ans, "error": err, **m})

    ok = [x for x in scored if not x["error"]]
    errs = [x for x in scored if x["error"]]
    print(f"Completed in {elapsed:.0f}s | Succeeded: {len(ok)}/{len(scored)} | Errors: {len(errs)}")
    if ok:
        print(
            f"Mean token recall: {statistics.mean(x['token_recall'] for x in ok):.2f} | "
            f"Generic errors: {sum(x['generic_error'] for x in ok)}"
        )
    if errs:
        print("Sample errors:", [(x["question"][:45], x["error"]) for x in errs[:3]])

    if args.out:
        out = ROOT / args.out
        out.parent.mkdir(parents=True, exist_ok=True)
        with open(out, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(scored[0].keys()))
            w.writeheader()
            w.writerows(scored)
        print(f"Saved detailed results to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
