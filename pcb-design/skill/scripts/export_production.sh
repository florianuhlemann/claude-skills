#!/usr/bin/env bash
# Production export chain for the pcb-design skill (KiCad 10 kicad-cli). v0.10.0
#
# Usage: export_production.sh <project-dir> <rev>
#   project-dir contains hardware/<name>.kicad_pro|.kicad_sch|.kicad_pcb and
#   rotation-corrections.csv. The helper scripts (kicad_env.sh, drc_gate.py,
#   lint_stale_values.py, fix_cpl_rotation.py) are taken from this script's
#   own folder, the skill's scripts/; the project needs no copies.
#
# Runs ERC + DRC first and aborts on errors, then exports gerbers, drills,
# BOM (LCSC fields), position file -> JLC CPL, assembly PDF, STEP and
# 3D renders (top / bottom / isometric).
#
# kicad-cli sub-commands drift between major versions. If anything here
# fails, run `kicad-cli <cmd> --help` and adapt — do not silently drop
# an output.
set -euo pipefail

PROJ="${1:?project dir}"; REV="${2:?rev, e.g. 0.3}"
HW="$PROJ/hardware"
NAME="$(basename "$(ls "$HW"/*.kicad_pro | head -n1)" .kicad_pro)"
SCH="$HW/$NAME.kicad_sch"; PCB="$HW/$NAME.kicad_pcb"
OUT="$PROJ/production/rev$REV"; RND="$PROJ/renders/rev$REV"
SCRIPTS="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$OUT" "$RND"
# shellcheck source=kicad_env.sh
source "$SCRIPTS/kicad_env.sh" >/dev/null
kicad-cli() { "$KICAD_CLI" "$@"; }

echo "== Stale-value lint"
python3 "$SCRIPTS/lint_stale_values.py" "$PROJ" || { echo "stale values in docs — fix before exporting"; exit 1; }

echo "== Release tag"
if git -C "$PROJ" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  if git -C "$PROJ" tag -l | grep -qx "rev$REV\|v$REV"; then
    [ "${FORCE:-0}" = 1 ] || { echo "tag rev$REV / v$REV already exists — bump the revision (silk revision = release tag). FORCE=1 to override"; exit 1; }
  fi
fi

echo "== Outputs up to date (generators)"
if [ -x "$PROJ/scripts/regenerate.sh" ]; then
  "$PROJ/scripts/regenerate.sh" || { echo "regenerate.sh failed"; exit 1; }
  if git -C "$PROJ" rev-parse --is-inside-work-tree >/dev/null 2>&1 && [ -n "$(git -C "$PROJ" status --porcelain -- hardware)" ]; then
    echo "regeneration changed files under hardware/ — generators and board have drifted; reconcile before tagging"
    git -C "$PROJ" status --porcelain -- hardware; exit 1
  fi
fi

echo "== Revision consistency"
# The revision only counts with a rev/v prefix: title block (rev "0.3"), silk "Rev 0.3" or "v0.3".
# A bare 0.3 is every 0.3 mm via drill and proves nothing.
REV_RE="(^|[^[:alpha:]])(rev|v) ?\"?${REV//./\\.}([^.0-9]|\$)"
for f in "$HW"/*.kicad_sch "$PCB"; do
  [ -f "$f" ] || continue
  grep -qiE -- "$REV_RE" "$f" || echo "WARNING: revision '$REV' not found in $f (title block rev, silk 'rev $REV' / 'v$REV')"
done

echo "== ERC"
kicad-cli sch erc --severity-all --exit-code-violations \
  --format report --output "$OUT/erc.rpt" "$SCH" \
  || { echo "ERC violations — fix before exporting"; exit 1; }

echo "== DRC"
# kicad-cli 10 does not apply the .kicad_pro DRC exclusions (tested 2026-10-16): justified warnings live in
# hardware/drc-allowlist.txt ("<type>|<item description> # reason -> design-notes §") and drc_gate.py enforces it.
kicad-cli pcb drc --severity-all --refill-zones --save-board --schematic-parity \
  --format json --output "$OUT/drc.json" "$PCB" >/dev/null || true
kicad-cli pcb drc --severity-all --schematic-parity --format report --output "$OUT/drc.rpt" "$PCB" >/dev/null || true
if [ -f "$HW/drc-allowlist.txt" ]; then
  python3 "$SCRIPTS/drc_gate.py" "$OUT/drc.json" "$HW/drc-allowlist.txt" \
    || { echo "DRC gate failed — fix, or justify the warning in hardware/drc-allowlist.txt"; exit 1; }
else
  python3 - "$OUT/drc.json" <<'PY' || { echo "DRC violations — fix, or create hardware/drc-allowlist.txt with justified warnings"; exit 1; }
import json, sys
d = json.load(open(sys.argv[1])); n = len(d.get("violations", [])) + len(d.get("unconnected_items", [])) + len(d.get("schematic_parity", []))
print(f"DRC: {n} violation(s)"); sys.exit(1 if n else 0)
PY
fi

echo "== Gerbers"
# Gerbers, drills and the position file all use the drill/place (aux) origin. It must sit inside
# the board or at a corner (bottom-left is usual) so the CPL has no negative coordinates.
grep -q '(aux_axis_origin' "$PCB" || echo "WARNING: no drill/place origin set in $PCB — exports use the page origin and the CPL gets negative Y; place it inside the board or at a corner"
GERB="$OUT/gerbers"; mkdir -p "$GERB"
# copper layer list from the board itself (2L boards have no In*.Cu)
# the "|| true" matters: under pipefail an empty match would end the script on every 2L board
INNER="$( (grep -oE '"In[0-9]+\.Cu"' "$PCB" || true) | tr -d '"' | sort -t n -k 2 -n -u | paste -sd, -)"
LAYERS="F.Cu,${INNER:+$INNER,}B.Cu,F.Paste,B.Paste,F.Silkscreen,B.Silkscreen,F.Mask,B.Mask,Edge.Cuts"
echo "   layers: $LAYERS"
kicad-cli pcb export gerbers \
  --layers "$LAYERS" \
  --subtract-soldermask --use-drill-file-origin --no-x2 --no-netlist \
  --output "$GERB/" "$PCB"

echo "== Drills"
# --drill-origin plot = the drill/place file origin, the same one --use-drill-file-origin gives the
# gerbers and the position file. "absolute" here offset every hole from its pad by the aux origin.
kicad-cli pcb export drill --format excellon --excellon-separate-th \
  --excellon-units mm --excellon-zeros-format decimal \
  --drill-origin plot --generate-map --map-format gerberx2 \
  --output "$GERB/" "$PCB"
(cd "$OUT" && rm -f gerbers.zip && zip -qr gerbers.zip gerbers)

echo "== BOM"
kicad-cli sch export bom \
  --fields 'Reference,Value,Footprint,LCSC,MPN,Manufacturer,JLC_Category,JLC_Assembly,Fit,${QUANTITY}' \
  --labels "Designator,Value,Footprint,LCSC Part #,MPN,Manufacturer,Category,Assembly,Fit,Quantity" \
  --group-by "Value,Footprint,LCSC" --exclude-dnp --ref-range-delimiter "" \
  --output "$OUT/bom_all.csv" "$SCH"
# split: Fit == hand -> bom_handfit.csv (owner solders), rest -> bom.csv (JLC places)
python3 - "$OUT" <<'PY'
import csv, re, sys, pathlib
out = pathlib.Path(sys.argv[1]); rows = list(csv.DictReader(open(out/"bom_all.csv", newline="", encoding="utf-8")))
fn = rows[0].keys() if rows else []
# JLC warns when one part number stands in several rows (same LED or button with two schematic values):
# one row per LCSC number, footprint and Fit; differing values are listed in the Value cell.
merged = {}
for i, r in enumerate(rows):
    num = (r.get("LCSC Part #") or "").strip()
    m = merged.setdefault((num, r["Footprint"], r.get("Fit") or "") if num else i, r)
    if m is r:
        continue
    refs = [d.strip() for d in (m["Designator"] + "," + r["Designator"]).split(",") if d.strip()]
    m["Designator"] = ",".join(sorted(refs, key=lambda d: (re.sub(r"\d", "", d), int(re.sub(r"\D", "", d) or 0))))
    m["Quantity"] = str(int(m["Quantity"]) + int(r["Quantity"]))
    if r["Value"] not in m["Value"].split(" / "):
        m["Value"] += " / " + r["Value"]
rows = list(merged.values())
fps = {}
for r in rows:
    if (r.get("LCSC Part #") or "").strip():
        fps.setdefault(r["LCSC Part #"].strip(), set()).add(r["Footprint"])
for num, f in fps.items():
    if len(f) > 1:
        print(f"WARNING: {num} is used with two footprints: {', '.join(sorted(f))}")
hand = [r for r in rows if (r.get("Fit") or "").strip().lower() == "hand"]
jlc = [r for r in rows if r not in hand]
for name, rs in (("bom.csv", jlc), ("bom_handfit.csv", hand)):
    with open(out/name, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fn); w.writeheader(); w.writerows(rs)
std = [r["Designator"] for r in jlc if "standard" in (r.get("Assembly") or "").lower() and "economic" not in (r.get("Assembly") or "").lower()]
print(f"   JLC lines: {len(jlc)}  hand-fit lines: {len(hand)}  standard-only: {len(std)} {std if std else ''}")
PY

# Claims pass and layout lints are not run here: the pcb-audit gate-7 audit of the
# release candidate replaces them (before the first order tag).

echo "== Position -> CPL"
# SMD *and* THT: JLC economic PCBA fits THT parts, so they belong in the CPL. JLC places by the centre of the pads,
# KiCad by the footprint anchor; they differ for SMD parts too (a DPAK by 0.84 mm), hence --centroid all.
kicad-cli pcb export pos --format csv --units mm --side both \
  --exclude-dnp --use-drill-file-origin --output "$OUT/pos_kicad.csv" "$PCB"
python3 "$SCRIPTS/fix_cpl_rotation.py" "$OUT/pos_kicad.csv" \
  "$PROJ/rotation-corrections.csv" "$OUT/cpl.csv" --pcb "$PCB" --centroid all --bom "$OUT/bom.csv"

echo "== Assembly drawing (fab layers + ref designators)"
kicad-cli pcb export pdf --layers "F.Fab,Edge.Cuts" --include-border-title \
  --output "$OUT/assembly_top.pdf" "$PCB"
kicad-cli pcb export pdf --layers "B.Fab,Edge.Cuts" --mirror --include-border-title \
  --output "$OUT/assembly_bottom.pdf" "$PCB"

echo "== Schematic PDF"
kicad-cli sch export pdf --output "$OUT/schematic.pdf" "$SCH"

echo "== STEP"
kicad-cli pcb export step --subst-models --output "$OUT/$NAME.step" "$PCB"

echo "== Renders"
kicad-cli pcb render --side top    --width 2400 --height 1800 --quality high --output "$RND/top.png" "$PCB"
kicad-cli pcb render --side bottom --width 2400 --height 1800 --quality high --output "$RND/bottom.png" "$PCB"
kicad-cli pcb render --side top --rotate "-30,0,-30" --zoom 0.9 --width 2400 --height 1800 --quality high --output "$RND/iso.png" "$PCB"

echo "== Done: $OUT  renders: $RND"
echo "Next: pcb-audit's check_fab_files.py on $GERB (holes on pads; or gerbers + drills in one viewer),"
echo "      cpl.csv rotations in the JLC order preview, production/README.md, CHANGELOG.md, git tag rev$REV"
