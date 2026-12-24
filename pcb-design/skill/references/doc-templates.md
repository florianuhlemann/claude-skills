# Documentation templates

Copy the relevant template into the project's `docs/` and fill it.

**Every fact has one home; everywhere else stands its id.**

| Fact | Home | Id |
|---|---|---|
| question to the owner, assumption, accepted risk, what is out of scope | requirements.md, "Open points" | `Q-nn` |
| a limit, assumed ones too | constraints.csv | `K-nn` |
| a choice (quantity, service, layers) | requirements.md, "Parameter block" | name |
| a calculation with its inputs | calculations.md | `C-nn` |
| a number used in several documents | key-values.md | key |
| what a pin or part is and may | parts/<mpn>.md | page |

## Gate 1: requirements.md

```markdown
## Board profile
| Field | Statement (numbers, or "unknown") | Goes deep: yes / no, because |
|---|---|---|
| Energy · Signals · Links outside · Mechanics · Surroundings · Life · Unknown | one row each | |
Fields of domain-notes.md that apply: … · Fields without a note: … (method.md section 5)

## Risk first
| Statement | If false | Cheapest refuting test | Result, date |

## Parameter block
| Parameter | Value | Source (owner + date / page / K-id / Q-id) |

## Open points
| Id | Kind: question / assumption / risk / out of scope | Statement; recommendation | If it is wrong | Closed at gate | State |
|---|---|---|---|---|---|
| Q-03 | risk | <what may happen, with what consequence> | … | 4 | open |
State: `open`, `answered <owner's words, date>`, `accepted by <role>, <date>`.
Not in this delivery: <what the order names and the skill does not make: case, firmware, finished device>; the interface to it: <where>

## Must / should / could
<the owner's own words, dated>

## Interfaces
| Ref | What | Far end | Supplies / is supplied | Edge, what protrudes | Mating part, cable |

## Single-fault table
<columns and rules: gates-1-2.md>

## Rails
| Rail | K-id of its window | Max load | Leaves the board at |

## Mechanical inputs (from the case owner; case design is out of scope)
- Board outline, notches: …  - Mounting holes: positions, screw, standoff type, or none
- Height above: … from <face>, tolerance and springs included
- Height below: … from <face>; leads and solder may stick out: …; board rests on: …
- Keep-outs (name, side, source): …     - Ports and edges, what protrudes: …
- What the user reaches, sees or replaces: … - Label text: …
- Deliverable to case owner: STEP from production/rev<X>/
```

## docs/constraints.csv (from gate 1; rules in `method.md` section 4)

```
id,object,question,demand,value,unit,source,check,gate,status,evidence
K-01,VMOT,voltage,"spacing to logic nets at least",1.5,mm,"C-04, IPC-2221 for 60 V incl. ringing",DRC rule K-01,6,open,
K-02,"U3",needs,"input cap within",1.5,mm,"p.24, layout",block_check.py,6,met,"build/check/block_check.log 1.2 mm, 2026-10-02"
K-03,SENSE_P,error,"offset and leakage error below",50,uV,"C-09",C-09 and measurement at TP7,6,gated,"first board, shorted input, 10 readings"
K-04,board,limits,"courtyard to edge at least",0.5,mm,"jlcpcb.com FAQ part 2, 2026-12-24",area_check.py,2,met,"docs/evidence/area.txt, 2026-09-20"
K-05,VMOT,current,"stall current for 2 s",18,A,"ASSUMPTION: at 25 A the path and the switch are too small",stall test on the sample motor,2,open,
```
A cell with a comma stands in quotes. Two limits in one demand are two rows.

## "Asked" lists (in design-notes.md, gates 2 and 4)

Show that nothing was passed over, without repeating the register. The section
heading holds the word "asked". Two parts:

1. **What has a row**: a table with the columns `Group`, `Question`, `Rows`.
   `Group` is `name: member, member` (`*` allowed, spelled as in the netlist) or
   one member; `Question` one or more keys of `method.md` section 3,
   comma-separated; `Rows` one or more K-ids. A group is spelled out once,
   after that its name is enough.
2. **What was dismissed**: one line per group or key,
   `- none: <groups> | <keys> | <reason>`, comma-separated; `*` in one of the
   two places means everything the table does not list.

```markdown
### Asked: nets, parts, board
| Group | Question | Rows |
|---|---|---|
| motor: M_A, M_B | current, voltage, driver, leaves | K-01, K-05 |
| logic: LED*, BTN_* | leaves | K-09 |
| switches: Q1, Q2 | heat, rating | K-11 |
| board | faults, energy, return, limits, test | K-20 |

- none: motor | edge, disturbs, error | slowed to 100 ns (C-11), no node above 10 kOhm near
- none: logic | * | below 1 MHz and 5 mA, levels from one chip
- none: switches | * | maker's circuit part for part (p.12), stock checked
- none: * | timing | no synchronous bus on this board
- none: board | emission, handling | no cable longer than 1 m, nothing mates
```
Every pair of group and key is in the table or covered by a line; a reason has
at least 8 characters; `none: * | *` is not allowed. The former matrix (keys as
columns, a cell a K-id or "none, because …") is still read.

## Tried (in design-notes.md, when something does not come out)

| Try | Level (weights, placement, partition, part, architecture, requirement) | Number before → after | Kept / dropped because |
|---|---|---|---|

## docs/parts/<mpn>.md

```markdown
# <Manufacturer> <MPN> — <one-line function>

- LCSC: Cxxxxx · Category: Basic / Preferred / Extended · Assembly: Economic / Standard only · Package: …
- Datasheet: docs/datasheets/<file>.pdf (rev/date …)
- Stock at selection: … (date)

Reference: U1

## Pinout (p.N)
| Pin | Name | Function here, page | Net |
| 7 | PG | open drain, unused (p.4) | open |

(`Net`: the exact net name, or `open`. `make_expect.py` writes `docs/netlist-expect.json`
from this table and from interfaces.md; `## Pinout U2` for a second part.)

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
| Rail | Source | Vnom | Consumer | I idle | I expected | I max | Page |
|---|---|---|---|---|---|---|---|
| supply input | | | sum, converter losses included | … | … | … | |
Total loss: … W at full load, … W expected
| Heat source | P | T_limit (page) | R_th chain | Highest air temperature it holds at |
| Regulator | Vin range | Iout max | η / Pdiss | Tj at calc_ambient | Margin | Calc |
Cell current: … (C-nn) → runtime … (C-nn)
```
## docs/interfaces.md

```markdown
# Interfaces — <board> rev <X>

## J1 — cable to <far end>
Far end: <board or device, exists yes/no, own supply or earth> · Mating: <connector MPN> · Cable: <type, length; FFC: same-side or opposite-side contacts> · Edge: <which, what protrudes>
| Pin | Signal | Dir | Voltage min…max | Current / drive | Highest input, also with this board off | Pull (side, value) | Protection |
|---|---|---|---|---|---|---|---|
| 1, 2 | +12V_OUT | P | 10.0–13.2 V | 0.3 A together | — | — | PTC |
| 3 | GND | | | | | | |

## J2 — <name>
…
```
Every contact 1…N is listed once, NC too (`Signal` = exact net name, or `NC`); one
heading `## J<n>` per connector; `Dir` P marks a supply, I and O are seen from
this board. pcb-audit's `check_connector.py` shows what meets what when the
cable is mirrored or one contact off, `make_expect.py` reads the nets.
`Keyed: <reason>` in the line under the heading (polarised housing, standard
jack) leaves the mirrored and shifted cases out. Contacts with letters (shell
`SH`, tabs `G1`) and switch or detect contacts are rows too, the latter with
`Dir` SW and "closes to <contact>".

## Project README.md (top of the repo)

```markdown
# <board> — <one line what it does>
![iso render](renders/rev<X>/iso.png)
Release: v<X> · [production package](production/rev<X>/) · [changelog](CHANGELOG.md)

- what it does (3–5 bullets) · interfaces (docs/interfaces.md) · open before order
```

## production/README.md

```markdown
# <board> rev <X> — production package (<date>)

Fab: JLCPCB · <layers> · <stackup> · <thickness> · <copper outer / inner> (K-ids that ask for it, or "default")
Mask: green · Silk: white · Finish: <finish, reason> · Qty: <n>
Assembly: economic · side(s): … · parts: … basic / … preferred / … extended · standard-only: 0 (see design-notes)
<counts table from bom_cost.py <net> --pcb <board> --qty <n> --markdown: lines, placements, mix, fees with their date>
Files: gerbers.zip, bom.csv, cpl.csv, assembly.pdf, board.step, erc.rpt, drc.rpt
Order remark (paste into the form): <parts over the edge and by how much; pin 1 of parts JLC's preview does not show>
Preview: look first at <parts with unconfirmed rotation or without a rule>; expected orientation: <connector X opens left, …>
Preview checked: <date>, rotations OK for packages …
Git tag: rev<X>
```

## CHANGELOG.md

`## rev 0.3 — 2026-10-15`, then one line per change with its reason (`C-07`,
`A6-02`) and the JLC order number.

## FMEA (only when the safety analysis was requested)

```markdown
# FMEA — <board> rev <X>

Scope: … Criterion: no single component or firmware fault may lead to <hazard>.

| # | Component / function | Failure mode | Effect | Detection | Mitigation | Residual risk | Status |
|---|---|---|---|---|---|---|---|
```

## docs/key-values.md (single source of truth)

```markdown
# Key values — <board>

| Key | Current value | Previous values | Where used | Calc |
|---|---|---|---|---|
| R_REF (R7) | 1.2 kΩ 0.1 % | 1.0 kΩ | sch, fmea, firmware notes | C-04 |
```
Other documents quote the key name. `lint_stale_values.py` fails when a
"Previous value" is still in a document, a schematic, or a message to the owner
kept in `docs/` (his numbers are keys too). A paragraph that keeps an old value
on purpose stands under a heading with "(history)".

## Firmware notes (section in docs/design-notes.md)

```markdown
## Firmware notes (updated at every gate)
- Pins and peripherals that need a certain configuration, and why
- Power modes and wake-up pins · safety musts and must-nots
- Measurement sequences, settling times, limits · calibration, self-test
```
## Parts table (gate 2, in design-notes.md)

| Ref / role | MPN | LCSC, or source and price | Category, stock, assembly, life-cycle state (date) | Supply window vs. rail | Temperature min…max, kind (Ta/Tc/Tj), condition, page | Evidence rank, closes at | Why Extended |
|---|---|---|---|---|---|---|---|

`operating_range`: <min>…<max> °C, set by <parts>; next step up: <°C> after replacing <part> with <part>.
Heat sources: <part, highest air temperature C-nn>, one row each; the lowest one can set the range.
Below the common upper limit: <part, limit, replacement or "sets the limit">. Not stated: <none, or part and how it is closed>

The machine-readable list is `docs/parts.csv` (`ref,lcsc,qty`, optional
`value,package,joints,tht_joints,temp,source,price,…`; `temp` as `-40..85 Ta p.5`;
`source` and `price` for what the assembler does not supply) for `bom_cost.py docs/parts.csv --live`.

## Pin table (gate 2, in design-notes.md) and docs/pin-options.json

| Function | Nets | Port, pin number, page | Supply domain | State in reset | FIXED (reason) or FREE (allowed pins or groups, page) | Used, and why |
|---|---|---|---|---|---|---|

The last columns in machine-readable form, for `pin_options.py` (all rules in its
header; pad **numbers**, never names):

```json
{"version": 1, "parts": {"U1": [
  {"function": "boot strap", "nets": ["BOOT0"], "pins": ["7"], "fixed": "strap, read at reset (p.31)"},
  {"function": "status LED", "nets": ["LED"], "pins": ["14", "15", "18"], "source": "p.40"},
  {"function": "debug UART", "nets": ["DBG_TX", "DBG_RX"], "source": "p.41",
   "pins": {"UART0": ["10", "11"], "UART3": [["20", "24"], ["21", "25"]]}}]}}
```
Nets that move together stand in one entry; instances are never mixed. A rule
across two functions (one port, different interrupt lines) is one group that
lists the allowed combinations only. Connectors, networks and gates are parts
like any other.

## docs/rails-expect.json (from gate 2, read by pcb-audit's check_rails.py)

Started at gate 2 with the planned dividers (`--values`); pins and nets are added
until gate 4. Written from data sheets and requirements, **never from the
schematic**: a copied number would confirm itself. One check per regulator output
and per threshold divider (EN, UVLO, reset); pin numbers, never names.

```json
{"version": 1, "gnd_nets": "^(GND|AGND|PGND)$", "checks": [
  {"id": "U3-vout", "kind": "feedback", "ic": "U3", "fb_pin": "3", "out_net": "3V3",
   "vref_v": {"min": 0.788, "typ": 0.8, "max": 0.812}, "vref_source": "docs/parts/<mpn>.md p.6, V_FB",
   "expect_v": {"min": 3.201, "typ": 3.3, "max": 3.399}, "expect_source": "K-07",
   "load_reg_pct": {"min": 0, "max": 0.3}, "load_reg_source": "p.6",
   "r_tol_pct": 0.5, "ifb_ua": {"min": -0.1, "max": 0.1}, "rt": "47k", "rb": "15k"}
]}
```

| Field | Meaning |
|---|---|
| `kind` | `feedback`: Vout = Vref·(1 + Rt/Rb) + I_in·Rt · `adjust3` (Rt = OUT–ADJ, Rb = ADJ–GND): Vout = Vref·(1 + Rb/Rt) + I_adj·Rb · `threshold`: V_trip = V_th·(1 + Rt/Rb), `expect_v` is the rail's trip window |
| `ic`, `fb_pin`, `out_net` | regulator, its FB/ADJ/EN pin number, the net the top resistor goes to |
| `vref_v`, `vref_source` | min/typ/max over the operating range of the fitted maker's part; the source names the page |
| `expect_v`, `expect_source` | the window the loads allow, not nominal ± a guess; K-id, requirement or page |
| `rising`, `falling` | optional for a threshold: `vref_v` and `expect_v` as `{"rising": {…}, "falling": {…}}`; with one direction the script notes that trip or release is unchecked |
| `load_reg_pct`, `load_reg_source` | optional: shift of the output from no load to full load, with page |
| `taps` | optional: `["U4.2"]`, sensing pins of other parts inside one resistor string; pins of the same IC are followed by themselves |
| `rt`, `rb` | planned divider for `--values` (series parts `"68k+1k"`); `ic`, `fb_pin`, `out_net` may still be missing. With a netlist only what is wired counts |
| `r_tol_pct` | resistor tolerance when the part has no `Tolerance` field (default 1.0) |
| `ifb_ua` | input current in µA, **positive into the pin** (`adjust3`: positive out of ADJ into the divider); omit when negligible |

Every tolerance corner is evaluated; a nominal that passes with a worst case
that does not is a finding (`RAIL-BORDER`).

## hardware/waivers.txt (script findings the designer accepts)

A finding answered `decided` that pcb-audit's scripts keep reporting is waived
here by the designer, one line per fingerprint:

```
# <fingerprint> | <anchor for the reader> | rev=<revision> # <justification with its source>
D3:bc93509348be | U1:12 shares C7 with U1:13 | rev=v0.3 # datasheet p.12 allows one cap for both supply pins; design-notes §4.2
```

A blocker cannot be waived; a line whose finding has gone is removed; one from
an older revision is confirmed again (`rev=`).

## Audit response table

Status words and rules: `checklists.md`. Headed with the report file name:

`### gate6-2026-10-18`

| ID | Finding | Status | Fix location / numbers |
|---|---|---|---|
| A6-02 | use 2 oz copper | declined with numbers | narrowest gap 0.13 mm; the fab's 2 oz minimum is 0.16 mm (page, date) |
| A6-05 | input loop not measured on this revision (was gate4-2026-10-16/A4-07) | gated | gate 7 sample: ringing at L1 pad, 500 MHz probe, ground spring; accept ≤ 3 V overshoot |
| A6-07 | common-mode margin 80 mV (K-21) | closed | sch R7; calculations C-04; key-values |

## docs/retrospective.md (after release)

What worked · what didn't · where skill defaults didn't fit · changes for the
next board · proposals for the skill through the entry rule of `lessons-learned.md`.
