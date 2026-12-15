#!/usr/bin/env bash
# validate_solution.sh — Pre-import validation for ceoengageagent Copilot Studio solution
# Adapted from ../dso-bot/tools/validate_solution.sh (macOS & Linux compatible)

set -uo pipefail

if [ $# -lt 1 ]; then
    echo "Usage: $0 <solution.zip|solution_directory>"
    exit 1
fi

INPUT="$1"
CLEANUP=false
if [ -f "$INPUT" ]; then
    WORK_DIR=$(mktemp -d)
    CLEANUP=true
    unzip -q "$INPUT" -d "$WORK_DIR"
elif [ -d "$INPUT" ]; then
    WORK_DIR="$INPUT"
else
    echo "Error: $INPUT is not a file or directory"
    exit 1
fi

cleanup() {
    if [ "$CLEANUP" = true ] && [ -d "$WORK_DIR" ]; then
        rm -rf "$WORK_DIR"
    fi
}
trap cleanup EXIT

python3 - "$WORK_DIR" "$CLEANUP" << 'PYEOF'
import os, re, subprocess, sys, xml.etree.ElementTree as ET
from pathlib import Path

work = Path(sys.argv[1])
is_zip = sys.argv[2] == "true"
errors = 0

def ok(msg):
    print(f"  ✓ {msg}")

def fail(msg):
    global errors
    print(f"  ✗ {msg}")
    errors += 1

print("\n═══════════════════════════════════════════════════════════════")
print(" Power Platform Solution Validation (ceoengageagent)")
print("═══════════════════════════════════════════════════════════════\n")

for req in ("solution.xml", "customizations.xml", "[Content_Types].xml"):
    if (work / req).is_file():
        ok(f"{req} exists")
    else:
        fail(f"{req} MISSING")

bc_dir = work / "botcomponents"
if bc_dir.is_dir():
    ok("botcomponents/ directory exists")
else:
    fail("botcomponents/ directory MISSING")

# XML well-formedness
xml_bad = 0
for p in work.rglob("*.xml"):
    try:
        ET.fromstring(p.read_bytes())
    except Exception as exc:
        fail(f"XML parse error in {p.relative_to(work)}: {exc}")
        xml_bad += 1
if xml_bad == 0:
    ok("All XML files are well-formed")

# botcomponent.xml trailing newline check
nl_bad = 0
for p in bc_dir.rglob("botcomponent.xml"):
    b = p.read_bytes()
    if b.endswith((b"\n", b"\r")):
        fail(f"Trailing newline in {p.relative_to(work)}")
        nl_bad += 1
if nl_bad == 0:
    ok("No botcomponent.xml files have trailing newlines")

# CRLF check (enforced on built ZIP)
if is_zip:
    lf_bad = 0
    for p in work.rglob("*"):
        if p.is_file() and (p.suffix in (".xml", ".json") or p.name == "data"):
            b = p.read_bytes()
            # Remove all \r\n and check if any bare \n remains
            if b"\n" in b.replace(b"\r\n", b""):
                fail(f"LF-only line endings in {p.relative_to(work)}")
                lf_bad += 1
    if lf_bad == 0:
        ok("All packaged files use strict CRLF line endings")

# [Content_Types].xml completeness
ct_text = (work / "[Content_Types].xml").read_text(encoding="utf-8")
missing_ct = 0
for d in sorted(bc_dir.iterdir()):
    if d.is_dir() and (d / "data").is_file():
        expected = f'/botcomponents/{d.name}/data'
        if expected not in ct_text:
            fail(f"Missing Content_Types Override for {expected}")
            missing_ct += 1
if missing_ct == 0:
    ok("All botcomponents/*/data entries present in [Content_Types].xml")

# Version check
sol_text = (work / "solution.xml").read_text(encoding="utf-8")
m = re.search(r"<Version>(\d+\.\d+\.\d+\.\d+)</Version>", sol_text)
if m:
    ok(f"Solution version valid: {m.group(1)}")
else:
    fail("Invalid or missing <Version> in solution.xml")

print("")
if errors:
    print(f"Validation FAILED with {errors} error(s).")
    sys.exit(1)
print("Validation PASSED (0 errors).")
PYEOF
