# Documentation templates

Copy the relevant template into the project's `docs/` and fill it.
Keep tables terse; put reasoning in design-notes.

## docs/parts/<mpn>.md

```markdown
# <Manufacturer> <MPN> — <one-line function>

- LCSC: Cxxxxx · Category: Basic / Preferred / Extended · Assembly: Economic / Standard only · Package: …
- Datasheet: docs/datasheets/<file>.pdf (rev/date …)
- Stock at selection: … (date)

## Pinout (p.N)
| Pin | Name | Function | Note |

## Absolute maximum (p.N)
| Parameter | Value |

## Recommended operating (p.N)
| Parameter | Min | Typ | Max |

## Feedback reference (regulators and threshold pins; p.N)
| Pin | Reference | Min | Typ | Max | Condition / temperature range | FB/ADJ current (sign: + into the pin) |

## Reference circuit (p.N)
Components and values from the typical application; layout
guidelines (p.N) in one or two sentences.

## Used in this design
Deviations from the reference circuit (list, with reasons) — mirrors
the deviation list in design-notes.
```

## Power-budget table (section in docs/calculations.md)

```markdown
## Power budget (at calc_ambient)
| Rail | Source | Vnom | Consumer | I typ | I peak | Note |
|---|---|---|---|---|---|---|
| Regulator | Vin range | Iout max | η / Pdiss | Tj at calc_ambient | Margin | Calc |
Cell current: … (C-nn) → runtime … (C-nn)
```
## docs/interfaces.md

```markdown
# Interfaces — <board> rev <X>

## J1 — USB-C (power + data)
Mating: <connector MPN / cable spec>
| Pin | Signal | Voltage | Dir | Note |

## J2 — <name>
…
```

## Project README.md (top of the repo)

```markdown
# <board> — <one line what it does>
![iso render](renders/rev<X>/iso.png)
Release: v<X> · [production package](production/rev<X>/) · [changelog](CHANGELOG.md)

- what it does (3–5 bullets)
- interfaces (link to docs/interfaces.md)
- status / open before order
```
The render comes first: the board is visible before any text.

## production/README.md

```markdown
# <board> rev <X> — production package (<date>)

Fab: JLCPCB · 4 layers · JLC04161H-7628 · 1.6 mm · 1 oz outer / 0.5 oz inner
Mask: green · Silk: white · Finish: HASL-LF (or ENIG, reason) · Qty: 2
Assembly: economic · side(s): … · parts: … basic / … preferred / … extended · standard-only: 0 (see design-notes)
<counts table from bom_cost.py <net> --pcb <board> --qty <n> --markdown: lines, placements, mix, fees with their date>
Files: gerbers.zip, bom.csv, cpl.csv, assembly.pdf, board.step, erc.rpt, drc.rpt
Order remark (paste into the form): <parts over the edge and by how much; pin 1 of parts JLC's preview does not show>
Preview: look first at <parts with unconfirmed rotation or without a rule>; expected orientation: <connector X opens left, …>
Preview checked: <date>, rotations OK for packages …
Git tag: rev<X>
```

## CHANGELOG.md

```markdown
# Changelog — <board>

## rev 0.3 — 2026-10-15
- Replaced AP2112 LDO with TPS62840 buck (C-07/C-08 thermal fail)
- Added fiducials
- JLC order #…

## rev 0.2 — …
```

## FMEA (only when the safety analysis was requested)

```markdown
# FMEA — <board> rev <X>

Scope: … Single-fault criterion: no single component or firmware
fault may lead to <hazard>.

| # | Component / function | Failure mode | Effect | Detection | Mitigation | Residual risk | Status |
|---|---|---|---|---|---|---|---|
| F-01 | Q3 output switch | short D-S | channel energised | current sense via R-shunt, MCU | series second switch Q4, shunt crowbar | low | implemented |
```

## docs/key-values.md (single source of truth)

```markdown
# Key values — <board>

| Key | Current value | Previous values | Where used | Calc |
|---|---|---|---|---|
| R_REF (R7) | 1.2 kΩ 0.1 % | 1.0 kΩ | sch, fmea, firmware notes, calculations | C-04 |
| I_test design | 1–5 mA | — | requirements, firmware notes | C-02 |
| I_fault max single | 4.7 mA | 7.7 mA (double) | fmea, README | C-09 |
```
Other documents write "R_REF (see key-values)" or quote the key name.
`scripts/lint_stale_values.py` greps all docs and schematic text for
every entry in "Previous values" and fails if one is found.

## Firmware notes (section in docs/design-notes.md)

```markdown
## Firmware notes (updated at every gate)
- Pins/peripherals that firmware must configure a specific way, and why
- Power modes and the pins that can wake from each
- Safety musts / must-nots (from FMEA)
- Measurement sequences, settling times, limits
- Calibration / self-test hooks
```
## Mechanical inputs (section in requirements.md)

```markdown
## Mechanical inputs (from the case owner; case design is out of scope)
- Board outline: …  - Mounting holes: positions, screw, standoff type
- Keep-outs: …     - Edge-facing ports: …
- Display mount: … - Battery access / polarity marking / forbidden cells: …
- Label text: …    - Deliverable to case owner: STEP from production/rev<X>/
```
## docs/rails-expect.json (gate 3/4, read by pcb-audit's check_rails.py)

Written from `docs/parts/` and the requirements, **never from the
schematic**: the check recomputes each output from the divider actually
in the netlist and compares it with this file, so a number copied from
the schematic would confirm itself. One check per regulator output and
per threshold divider (EN, UVLO, reset). Pin numbers, never names.

```json
{
  "version": 1,
  "gnd_nets": "^(GND|AGND|PGND)$",
  "checks": [
    {
      "id": "U3-vout",
      "kind": "feedback",
      "ic": "U3",
      "fb_pin": "3",
      "out_net": "3V3",
      "vref_v": {"min": 0.788, "typ": 0.8, "max": 0.812},
      "vref_source": "docs/parts/<mpn>.md p.6, EC table, V_FB",
      "expect_v": {"min": 3.201, "typ": 3.3, "max": 3.399},
      "expect_source": "docs/requirements.md R-07 (3.3 V +-3 %)",
      "r_tol_pct": 1.0,
      "ifb_ua": {"min": -0.1, "max": 0.1}
    }
  ]
}
```

| Field | Meaning |
|---|---|
| `kind` | `feedback`: Vout = Vref·(1 + Rt/Rb) + I_in·Rt · `adjust3` (LM317 style, Rt = OUT–ADJ, Rb = ADJ–GND): Vout = Vref·(1 + Rb/Rt) + I_adj·Rb · `threshold`: V_trip = V_th·(1 + Rt/Rb), `vref_v` is the pin threshold, `expect_v` the rail's trip window |
| `ic`, `fb_pin`, `out_net` | the regulator, its FB/ADJ/EN pin number, the net the top resistor goes to |
| `vref_v` | min/typ/max over the operating temperature range of the fitted vendor's part |
| `vref_source` | must name the page (`p.6`) |
| `expect_v` | the rail window the requirements or the loads allow, not the nominal ± a guess |
| `expect_source` | requirement ID (`R-07`) or page |
| `r_tol_pct` | resistor tolerance when the part has no `Tolerance` field (default 1.0) |
| `ifb_ua` | FB input current in µA, **positive into the pin** (`adjust3`: positive out of the ADJ pin into the divider node); omit when negligible |

The audit evaluates every tolerance corner; a nominal that passes and a
worst case that does not is a finding (`RAIL-BORDER`).

## hardware/waivers.txt (script findings the designer accepts)

pcb-audit's check scripts give each finding a fingerprint
(`D3:bc93509348be`). A finding answered `decided` that the scripts will
keep reporting is waived here, one line each, by the designer (the
auditor reviews, never edits):

```
# <fingerprint> | <anchor for the reader> | rev=<revision> # <justification with its source>
D3:bc93509348be | U1:12 shares C7 with U1:13 | rev=v0.3 # datasheet p.12 allows one cap for both supply pins; design-notes §4.2
```

A blocker cannot be waived; a line whose finding has gone fails the
audit (remove it); a line from an older revision is re-confirmed at the
next audit (update `rev=`).

## Audit response table

One table per audit report, headed with the report file name. Status
words: closed / decided / gated / firmware / declined with numbers. An ID
from another report is cited with its file name; `gated` carries the
measurement, the probe point or method and the accept limit.

`### gate6-2026-10-18`

| ID | Finding | Status | Fix location / numbers |
|---|---|---|---|
| A6-02 | use 2 oz copper, min 0.16 mm | declined with numbers | JLC 2 oz minimum is 0.2 mm; HotRod pads are 0.20 mm |
| A6-05 | buck input loop not measured on this revision (was gate4-2026-10-16/A4-07) | gated | gate 7 sample: SW-node ringing at L1 pad, 500 MHz probe, ground spring; accept ≤ 3 V overshoot |
| A6-07 | PGA CM margin 80 mV (Eq. 15) | closed | sch R7 1.2k; calculations C-04; fmea §3; key-values |

## docs/retrospective.md (after release)

Timeline · what worked · what didn't · recurring problems · where skill
defaults didn't fit · concrete changes for the next board · concrete
changes for the skill (→ `references/lessons-learned.md`).
