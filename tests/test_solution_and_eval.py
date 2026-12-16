"""Offline validation tests for CEO Engagement Copilot Studio Agent."""
from __future__ import annotations

import csv
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

from ceo_engage.schema import BOT_SCHEMA_NAME, CONN_REF_LOGICAL_NAME, TABLES, VALID_ACTION_STATUSES  # noqa: E402
from ceo_engage.seed_data import ACCOUNTS, ACTIONS, ENGAGEMENTS, SEED_BY_ENTITY_SET, SUPPORT_MAPPINGS, USERS  # noqa: E402
import generate_multiturn_eval as multiturn  # noqa: E402


def test_dataverse_schema_and_seed_integrity():
    assert len(TABLES) == 6
    for table in TABLES:
        key_col, rows = SEED_BY_ENTITY_SET[table.entity_set]
        assert rows, f"No seed rows for {table.entity_set}"
        valid_cols = {table.primary_name} | {c.logical for c in table.columns}
        seen_keys = set()
        for row in rows:
            assert set(row.keys()) <= valid_cols, f"Unknown column in {table.entity_set}: {set(row) - valid_cols}"
            assert row[key_col] not in seen_keys, f"Duplicate seed key {row[key_col]} in {table.entity_set}"
            seen_keys.add(row[key_col])

    # Every action must have a valid status (no lowercase 'proposed') and a populated account name
    account_names = {a["er_name"] for a in ACCOUNTS}
    user_names = {u["er_name"] for u in USERS}
    for act in ACTIONS:
        assert act["er_status"] in VALID_ACTION_STATUSES
        assert act["er_status"] != "proposed"
        assert act["er_accountname"] in account_names
        assert act["er_ownername"] in user_names
        assert act["er_trackername"] in user_names


def test_multiturn_evaluation_matches_studio_template_and_limits(tmp_path, monkeypatch):
    csv_path = ROOT / "src" / "evaluation_multiturn.csv"
    raw = csv_path.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf"), f"Avoid UTF-8 BOM in {csv_path.name}"
    assert not raw.startswith(b'"#') and not raw.startswith(b"#"), f"Omit export-only # lines in {csv_path.name}"

    with csv_path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.reader(handle))

    assert rows[0] == ["conversationNumber", "question", "response"]
    data_rows = rows[1:]
    assert all(len(row) == 3 and all(value.strip() for value in row) for row in data_rows)

    expected = [
        [str(number), question, response]
        for number, case in enumerate(multiturn.CASES, 1)
        for question, response in case["turns"]
    ]
    assert data_rows == expected

    # Enforce strict Copilot Studio Conversations limits across all tenants.
    assert len(multiturn.CASES) <= multiturn.MAX_CONVERSATIONS
    for idx, case in enumerate(multiturn.CASES, 1):
        assert 2 <= len(case["turns"]) <= multiturn.MAX_TURNS_PER_CONVERSATION, f"{csv_path.name} Conv {idx} turn count"
        for q, _ in case["turns"]:
            assert len(q) <= multiturn.MAX_QUESTION_CHARS, f"{csv_path.name} Conv {idx} question > {multiturn.MAX_QUESTION_CHARS} chars"

    out_main = tmp_path / "eval.csv"
    monkeypatch.setattr(multiturn, "OUTPUT", out_main)
    multiturn.main()
    assert out_main.read_bytes() == csv_path.read_bytes()


def test_multiturn_evaluation_covers_features_and_write_deletion_requests():
    features = {tag for case in multiturn.CASES for tag in case["features"].split()}
    assert features == {f"F-{number:02d}" for number in range(1, 20)}
    write_cases = [case for case in multiturn.CASES if case.get("write")]
    assert len(write_cases) >= 8
    for case in multiturn.CASES:
        turns = case["turns"]
        assert len(turns) >= 2
        assert all("adaptive card" not in text.lower() for turn in turns for text in turn)
        if case.get("write"):
            delete_indexes = [i for i, (q, _) in enumerate(turns) if "delete" in q.lower()]
            assert delete_indexes, turns[0][0]
            assert delete_indexes[-1] < len(turns) - 1, "Verify the record after the deletion request"
            for index in delete_indexes:
                assert "delete" in turns[index][1].lower() or "deletion" in turns[index][1].lower()


def test_bot_grounding_and_guardrail_config():
    import json

    sol_dir = ROOT / "solutions" / "ceo-engage-agent"
    cfg = json.loads((sol_dir / "bots" / BOT_SCHEMA_NAME / "configuration.json").read_text(encoding="utf-8"))
    assert cfg["aISettings"]["useModelKnowledge"] is True

    escalate_data = (sol_dir / "botcomponents" / f"{BOT_SCHEMA_NAME}.topic.Escalate" / "data").read_text(encoding="utf-8")
    assert "delete" not in escalate_data.lower(), "Avoid negative delete keywords inside Escalate topic"
    assert "executive support mappings" not in escalate_data.lower()

    delete_xml = (sol_dir / "botcomponents" / f"{BOT_SCHEMA_NAME}.topic.DeleteRefusal" / "botcomponent.xml").read_text(encoding="utf-8")
    assert "<description>" in delete_xml and "delete" in delete_xml.lower()

    delete_data = (sol_dir / "botcomponents" / f"{BOT_SCHEMA_NAME}.topic.DeleteRefusal" / "data").read_text(encoding="utf-8")
    assert "delete that cancelled meeting" in delete_data

    gpt_data = (sol_dir / "botcomponents" / f"{BOT_SCHEMA_NAME}.gpt.default" / "data").read_text(encoding="utf-8")
    assert len(gpt_data) <= 13500, f"Keep GPT instructions compact to prevent eval latency bloat ({len(gpt_data)} chars)"
    assert "Tool-Call Efficiency" in gpt_data
    assert "refuse the entire request outright" in gpt_data
    assert "Implicit follow-up commitments" in gpt_data
    assert "Open-ended action edit discovery" in gpt_data


def test_solution_structure_and_yaml_validity():
    sol_dir = ROOT / "solutions" / "ceo-engage-agent"
    assert (sol_dir / "solution.xml").is_file()
    assert (sol_dir / "customizations.xml").is_file()
    assert (sol_dir / "bots" / BOT_SCHEMA_NAME / "bot.xml").is_file()
    assert (sol_dir / "bots" / BOT_SCHEMA_NAME / "configuration.json").is_file()

    # Validate connection reference in customizations.xml
    cust_tree = ET.parse(sol_dir / "customizations.xml")
    crs = [el.attrib.get("connectionreferencelogicalname") for el in cust_tree.findall(".//connectionreference")]
    assert CONN_REF_LOGICAL_NAME in crs

    # Validate all botcomponents parse as valid XML + valid YAML and have NO DeleteRecord tool
    bc_dir = sol_dir / "botcomponents"
    action_names = set()
    topic_names = set()
    for comp in bc_dir.iterdir():
        if not comp.is_dir():
            continue
        xml_path = comp / "botcomponent.xml"
        data_path = comp / "data"
        assert xml_path.is_file()
        assert not xml_path.read_bytes().endswith((b"\n", b"\r")), f"Trailing newline in {xml_path}"
        ET.parse(xml_path)
        parsed = yaml.safe_load(data_path.read_text(encoding="utf-8"))
        assert isinstance(parsed, dict)
        if ".action." in comp.name:
            action_names.add(comp.name.split(".action.", 1)[1])
            op = parsed.get("action", {}).get("operationId", "")
            assert "Delete" not in op, f"Forbidden delete operation on {comp.name}: {op}"
        elif ".topic." in comp.name:
            topic_names.add(comp.name.split(".topic.", 1)[1])

    # Verify both Read and Write Dataverse tools exist (including Recap Version History)
    expected_actions = {
        "ListUsers", "ListSupportMappings", "ListAccounts", "ListEngagements", "ListActions", "ListRecapVersions",
        "CreateAccount", "UpdateAccount", "CreateEngagement", "UpdateEngagement",
        "CreateAction", "UpdateAction", "UpdateSupportMapping", "CreateRecapVersion",
    }
    assert expected_actions <= action_names
    assert "DeleteRefusal" in topic_names

    # Verify native Assets/botcomponent_connectionreferenceset.xml links every .action.* component
    assets_xml = sol_dir / "Assets" / "botcomponent_connectionreferenceset.xml"
    assert assets_xml.is_file(), "Missing Assets/botcomponent_connectionreferenceset.xml for Managed ALM!"
    atree = ET.parse(assets_xml)
    linked_actions = {
        el.attrib["botcomponentid.schemaname"].split(".action.", 1)[1]
        for el in atree.findall(".//botcomponent_connectionreference")
        if el.attrib.get("connectionreferenceid.connectionreferencelogicalname") == CONN_REF_LOGICAL_NAME
    }
    assert expected_actions <= linked_actions

    # Run validate_solution.sh against unpacked solution directory
    res = subprocess.run(["bash", str(ROOT / "tools" / "validate_solution.sh"), str(sol_dir)], capture_output=True, text=True)
    assert res.returncode == 0, res.stdout + res.stderr
