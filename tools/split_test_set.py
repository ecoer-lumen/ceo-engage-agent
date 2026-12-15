#!/usr/bin/env python3
"""Write the two Copilot Studio import files from src/evaluation_questions.csv and print the test-set hash.

Adapted from ../dso-bot/tools/split_test_set.py.
The master file carries `Question,Expected answer,type` (`answer`, `clarify`, or `redirect`).
Copilot Studio's "Answer quality" grader marks a valid refusal (`redirect`) or preview/missing-field
question (`clarify`) as "Not answered", so those go into `evaluation_questions.redirect.csv` (graded
by Meaning match / CompareMeaning only), while `evaluation_questions.answer.csv` uses both graders.
Also writes `src/evaluation_questions.all.csv` (`Question,Expected answer`) for single-file CompareMeaning runs.

Usage:
  python3 tools/split_test_set.py [--check]
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import sys
from collections import Counter
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"
MASTER = SRC / "evaluation_questions.csv"
TYPES = {"answer", "redirect", "clarify"}


def test_set_hash() -> str:
    return hashlib.sha256(MASTER.read_bytes()).hexdigest()[:12]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()

    with open(MASTER, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    bad = [r.get("Question", "")[:60] for r in rows if r.get("type") not in TYPES]
    if bad:
        print(f"ERROR: {len(bad)} row(s) without a valid type: {bad[:3]}", file=sys.stderr)
        return 1
    if any(not r.get("Question", "").strip() or not r.get("Expected answer", "").strip() for r in rows):
        print("ERROR: empty Question or Expected answer found", file=sys.stderr)
        return 1

    print(f"{len(rows)} cases {dict(Counter(r['type'] for r in rows))}  test-set hash {test_set_hash()}")
    if args.check:
        return 0

    splits = (
        ("answer", {"answer"}),
        ("redirect", {"redirect", "clarify"}),
        ("all", TYPES),
    )
    for name, keep in splits:
        path = SRC / f"evaluation_questions.{name}.csv"
        with open(path, "w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, quoting=csv.QUOTE_ALL, lineterminator="\n")
            handle.write("Question,Expected answer\n")
            writer.writerows([r["Question"], r["Expected answer"]] for r in rows if r["type"] in keep)
        print(f"  wrote {path.relative_to(SRC.parent)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
