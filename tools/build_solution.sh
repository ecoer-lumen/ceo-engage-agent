#!/usr/bin/env bash
# build_solution.sh — Build Copilot Studio solution ZIP for deployment (macOS & Linux compatible)
# Adapted from ../dso-bot/tools/build_solution.sh

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
SRC="$ROOT/solutions/ceo-engage-agent"
SOL_XML="$SRC/solution.xml"

echo ""
echo "──────────────────────────────────────────────────────"
echo " Building: ceoengageagent"
echo "──────────────────────────────────────────────────────"

if [ ! -f "$SOL_XML" ]; then
  echo "ERROR: $SOL_XML not found"
  exit 1
fi

VERSION=$(python3 -c "import re,sys; print(re.search(r'<Version>([0-9.]+)</Version>', open(sys.argv[1]).read()).group(1))" "$SOL_XML")
LABEL=$(python3 -c "import re,sys; print(re.search(r'<UniqueName>([^<]+)</UniqueName>', open(sys.argv[1]).read()).group(1))" "$SOL_XML")
VERSION_SLUG="${VERSION//./_}"
OUT="$ROOT/${LABEL}_${VERSION_SLUG}.zip"

echo "Version : ${VERSION}"
echo "Output  : ${OUT}"

# Regenerate [Content_Types].xml including all botcomponents/*/data files
CT="$SRC/[Content_Types].xml"
python3 - "$SRC" "$CT" << 'PYEOF'
import sys
from pathlib import Path

src = Path(sys.argv[1])
ct = Path(sys.argv[2])
lines = [
    '<?xml version="1.0" encoding="utf-8"?>',
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">',
    '  <Default Extension="xml" ContentType="application/octet-stream" />',
    '  <Default Extension="json" ContentType="application/octet-stream" />',
]
bc = src / "botcomponents"
if bc.is_dir():
    for d in sorted(bc.iterdir()):
        if d.is_dir() and (d / "data").is_file():
            lines.append(f'  <Override PartName="/botcomponents/{d.name}/data" ContentType="application/octet-stream" />')
lines.append("</Types>")
ct.write_bytes(("\r\n".join(lines) + "\r\n").encode("utf-8"))
PYEOF
echo "Regenerated [Content_Types].xml"

TMPDIR=$(mktemp -d)
trap 'rm -rf "$TMPDIR"' EXIT

echo "Converting files to Power Platform CRLF rules..."
python3 - "$SRC" "$TMPDIR" << 'PYEOF'
import os, sys
from pathlib import Path

src = Path(sys.argv[1])
dst = Path(sys.argv[2])
for root, _, files in os.walk(src):
    for fname in files:
        if fname.endswith(":Zone.Identifier") or fname == ".DS_Store":
            continue
        p = Path(root) / fname
        rel = p.relative_to(src)
        out = dst / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        raw = p.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
        if fname == "botcomponent.xml":
            # Power Platform requires NO trailing newline on botcomponent.xml
            raw = raw.rstrip(b"\n")
            out.write_bytes(raw.replace(b"\n", b"\r\n"))
        else:
            if raw and not raw.endswith(b"\n"):
                raw += b"\n"
            out.write_bytes(raw.replace(b"\n", b"\r\n"))
PYEOF

echo "Creating ZIP archive..."
rm -f "$OUT"
python3 - "$TMPDIR" "$OUT" << 'PYEOF'
import os, sys, zipfile

tmpdir, out = sys.argv[1], sys.argv[2]
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
    for root, _, files in sorted(os.walk(tmpdir)):
        for f in sorted(files):
            path = os.path.join(root, f)
            arcname = os.path.relpath(path, tmpdir)
            zf.write(path, arcname)
PYEOF

if [ -f "$OUT" ] && [ -s "$OUT" ]; then
  SIZE=$(du -h "$OUT" | cut -f1)
  echo "✅ Built: $OUT ($SIZE)"
else
  echo "❌ Build failed — ZIP not created"
  exit 1
fi
