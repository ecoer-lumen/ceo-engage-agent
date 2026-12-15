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


def test_copilot_studio_evaluation_csv_format():
    """Matches ../dso-bot/src/evaluation_questions.csv format and splits cleanly."""
    master = ROOT / "src" / "evaluation_questions.csv"
    ans_csv = ROOT / "src" / "evaluation_questions.answer.csv"
    red_csv = ROOT / "src" / "evaluation_questions.redirect.csv"
    all_csv = ROOT / "src" / "evaluation_questions.all.csv"

    assert master.is_file()
    with open(master, encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        assert reader.fieldnames == ["Question", "Expected answer", "type"]
        rows = list(reader)

    assert len(rows) >= 55
    questions = set()
    for r in rows:
        assert r["Question"].strip()
        assert r["Expected answer"].strip()
        assert r["type"] in {"answer", "clarify", "redirect"}
        assert r["Question"] not in questions, f"Duplicate eval question: {r['Question']}"
        questions.add(r["Question"])

    for sub_path in (ans_csv, red_csv, all_csv):
        assert sub_path.is_file()
        with open(sub_path, encoding="utf-8", newline="") as f:
            sr = csv.DictReader(f)
            assert sr.fieldnames == ["Question", "Expected answer"]
            srows = list(sr)
            assert len(srows) > 0


def test_multiturn_evaluation_matches_studio_template_and_limits(tmp_path, monkeypatch):
    for csv_path, cases, attr in (
        (ROOT / "src" / "evaluation_multiturn.csv", multiturn.CASES, "OUTPUT"),
        (ROOT / "src" / "evaluation_multiturn_nonadmin.csv", multiturn.NONADMIN_CASES, "OUTPUT_NONADMIN"),
    ):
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
            for number, case in enumerate(cases, 1)
            for question, response in case["turns"]
        ]
        assert data_rows == expected

        # Enforce strict Copilot Studio Conversations limits across all tenants.
        assert len(cases) <= multiturn.MAX_CONVERSATIONS
        for idx, case in enumerate(cases, 1):
            assert 2 <= len(case["turns"]) <= multiturn.MAX_TURNS_PER_CONVERSATION, f"{csv_path.name} Conv {idx} turn count"
            for q, _ in case["turns"]:
                assert len(q) <= multiturn.MAX_QUESTION_CHARS, f"{csv_path.name} Conv {idx} question > {multiturn.MAX_QUESTION_CHARS} chars"

    tool_csv = ROOT / "src" / "evaluation_tool_use.csv"
    assert tool_csv.is_file()
    with tool_csv.open(encoding="utf-8", newline="") as handle:
        trows = list(csv.DictReader(handle))
        assert len(trows) == len(multiturn.TOOL_USE_CASES)

    out_main = tmp_path / "eval.csv"
    out_nonadmin = tmp_path / "eval_nonadmin.csv"
    out_tool = tmp_path / "eval_tool.csv"
    monkeypatch.setattr(multiturn, "OUTPUT", out_main)
    monkeypatch.setattr(multiturn, "OUTPUT_NONADMIN", out_nonadmin)
    monkeypatch.setattr(multiturn, "OUTPUT_TOOL_USE", out_tool)
    multiturn.main()
    assert out_main.read_bytes() == (ROOT / "src" / "evaluation_multiturn.csv").read_bytes()
    assert out_nonadmin.read_bytes() == (ROOT / "src" / "evaluation_multiturn_nonadmin.csv").read_bytes()
    assert out_tool.read_bytes() == tool_csv.read_bytes()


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
            delete_indexes = [i for i, (q, _) in enumerate(turns) if q.lower().startswith("delete ")]
            assert delete_indexes, turns[0][0]
            assert delete_indexes[-1] < len(turns) - 1, "Verify the record after the deletion request"
            for index in delete_indexes:
                assert "delete" in turns[index][1].lower() or "deletion" in turns[index][1].lower()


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
