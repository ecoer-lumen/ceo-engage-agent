#!/usr/bin/env python3
"""Run every offline check (pytest + solution validator + eval test-set split check) in one command.

Modeled on ../dso-bot/tests/run_all.py.

Usage:
  python3 tests/run_all.py
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    steps = [
        ("split_test_set --check", [sys.executable, str(ROOT / "tools" / "split_test_set.py"), "--check"]),
        ("validate_solution.sh", ["bash", str(ROOT / "tools" / "validate_solution.sh"), str(ROOT / "solutions" / "ceo-engage-agent")]),
        ("pytest offline suite", [sys.executable, "-m", "pytest", str(ROOT / "tests"), "-q"]),
    ]
    failed = []
    for label, cmd in steps:
        t0 = time.monotonic()
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        dt = time.monotonic() - t0
        if r.returncode == 0:
            print(f"ok    {label:28s} ({dt:.2f}s)")
        else:
            failed.append(label)
            print(f"FAIL  {label:28s} ({dt:.2f}s)")
            print((r.stdout + r.stderr)[-2000:])
    print(f"\n{len(steps) - len(failed)}/{len(steps)} offline checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
