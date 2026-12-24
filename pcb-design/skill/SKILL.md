---
name: pcb-design
description: House rules for designing printed circuit boards in KiCad 10 for JLCPCB fabrication and economic assembly — gated workflow (requirements → architecture → datasheet read → schematic → library → layout → production → retrospective), project parameters, 4-layer stackup, via/stitching rules, live LCSC sourcing (category, stock), project-local library, single-source key values, calculations and FMEA, kicad-cli ERC/DRC/export chain, 3D renders. Use this skill whenever the user mentions a PCB, circuit board, schematic, KiCad, JLCPCB, LCSC, footprint, gerber, BOM, stackup, layout, routing, or asks to "design a circuit/board for…", even if only a component, module, or MCU is named and the word "PCB" never appears. Also use it to prepare an existing KiCad project for production or to write a board retrospective. Enclosure/case CAD is out of scope; the skill only collects the board's mechanical constraints.
metadata:
  version: "1.0.0"
---

# PCB design (KiCad 10 → JLCPCB)

Treat the user as an experienced engineer and talk to them as a peer:
trade-offs, numbers, sources; skip the basics unless asked.

**The skill derives, it does not remember.** What a board demands is found by
asking every net, every part and the board the same questions, and written
with its source into one register, `docs/constraints.csv`. The defaults below
are starting points for a board nobody has looked at yet. A field we never
built is worked through with `references/method.md`, not skipped and not
treated like the last board. **Load `method.md` for every board.**

**Scope.** Laying out, designing and delivering the board for KiCad and
JLCPCB; checking is the gate audit's (see Workflow). Not in scope:
enclosure/case design (the board delivers a STEP and its mechanical
constraints), firmware, a finished device, and the autorouter itself: sxroute
is a separate tool that the skill runs but does not ship.
Built for Claude Code with a local KiCad 10; the Claude app (no kicad-cli,
pcbnew or JLC API) gets rules and documents only. `scripts/` means
`<skill dir>/scripts/`. Before the first gate run `bash scripts/preflight.sh`
once: kicad-cli, JLC API, version of the partner skill pcb-audit, and what to do
by hand without them.

## Project parameters (gate 1, `docs/requirements.md`)

| Parameter | Default |
|---|---|
| `quantity` | 2 assembled boards |
| `layers`, stack-up, finish, assembly service | **results of the register**; start from the conventions below |
| `assembly_sides`, `tht_allowed` | by the service's rules at the time; THT single side, JLC-fitted |
| `hand_assembly_allowed` | no; if yes, each hand-fitted part carries `Fit=hand` and a costed plan |
| `operating_range` | **a result, not an input** (gate 2): highest minimum … lowest maximum of all fitted parts, each from its data sheet; a heat source adds the air temperature it holds at |
| `calc_ambient` | the upper end of `operating_range`; used only where a data sheet formula needs an ambient |
| `part_rating` | one common upper limit for all parts; each part below it has a replacement named, or sets the limit |
| supply, `safety_limits`, `interface_connectors`, `mechanical_inputs` | asked at gate 1 |
| `safety_analysis` | ask; **the one-page single-fault table per power path is mandatory regardless** |

## House defaults, and when they do not hold

A default counts until a row of the register says otherwise. Fab numbers and
their dates are in `references/jlcpcb-rules.md`.

| Topic | Default | Derived from | Does not hold when |
|---|---|---|---|
| Fab | JLCPCB **economic PCBA**, 1.6 mm, green, HASL-LF | lowest fees; service table | pitch, sides, a standard-only part or edge rules ask for Standard; fine pitch or exposed contacts ask for ENIG |
| Layers | 4L SIG/GND/GND/SIG, power as pours outside | `return`: an unbroken ground about 0.2 mm below every signal | slow and simple, or heavy copper: 2L; inner balls, many rails, more signals than two layers carry: 6L; high voltage needs copper-free zones |
| Vias | 0.3/0.6 mm, minimum 0.3/0.45 | no surcharge; about 1 A each for 10 K | current: several per path; escape at fine pitch: `limits` |
| GND stitching | grid 10 mm on 4L, 2.54 mm on 2L (house taste, joins broken pours); a GND via at every decoupling cap | λ/20 = 145 mm/f[GHz]/20, with f ≈ 0.35/t_rise: 10 mm serves edges down to 0.5 ns | faster edges and radio: calculate; high-impedance or isolated areas: no pour there |
| Length matching | none, except pairs (±0.15 mm, house taste) | allowed skew · 150 mm/ns | `timing` leaves less margin than the length difference costs |
| Impedance | none for tracks below the critical length | `edge`: length > t_rise · v / 6 | an interface standard sets a value: the fab's calculator for the stack at order time |
| Decoupling distance | 1–2 mm, cap 100 nF per supply pin | `needs`: allowed inductance for fast logic (about 1 nH) | slow analog: data sheet; faster or larger steps: calculate; bulk: farther |
| Power paths | own net class per segment, wide or poured, necks only at fine pads | `current`: loss, drop, heating | — |
| Clearance, width | 0.127 mm | fab limit plus reserve | `voltage` and `current` always come first |
| Passives | 0603, C0G where the value matters | Basic range, hand rework | power, voltage, loop length, pitch ≤ 0.65 mm (0402) |
| Edge | > 0.3 mm copper, 0.5 mm courtyard | Economic service | Standard: 2.5 mm body or rails; `voltage` to the case |

**House rules** (order, not physics):

- KiCad **10.0.7**, `kicad-cli` for every check and export (`source
  scripts/kicad_env.sh`). Sub-command differs? `kicad-cli <cmd> --help`.
- Never a category, fee or stock from memory; live, with the date.
- LCSC number before a part enters the schematic. Three live checks:
  **category** (Basic/Preferred; Extended with written reason), **stock** ≥
  `quantity` × count + attrition, **assembly type** (one standard-only part
  moves the whole board to Standard PCBA, so resolve it at gate 2). Whatever
  the user touches or sees must be placeable or carry a costed hand plan.
- Temperature from data sheets only, part by part; no assumption about case,
  airflow or surroundings. "Not stated" is a finding.
- Silkscreen: name, revision, date; connector names and pin 1; polarity;
  controls and test points labelled **by function**; no refdes; text ≥ 1.0 mm.
- Written as you go; undocumented = not done. Every fact has one home
  (`doc-templates.md`), everywhere else stands its id.
- `main` + tags from day one (`rev0.1`… at production gates, `v1.0` at
  release); commit at every gate. The working tree shows the current revision only.

## Workflow — stop at every ⏸, present, hand to the audit, wait

Rework gets dearer with every gate. At every ⏸ hand the milestone to the
**pcb-audit** skill (report in `docs/audits/`); continue on PASS or once
every finding is answered by ID — `closed` / `decided` / `gated`
(measurement, probe point, accept limit) / `firmware` / `declined with
numbers`, with fix location. A script finding answered `decided` is waived
with fingerprint and reason in `hardware/waivers.txt`. A gate is done as in
`method.md` section 9: no `open` row for it, everything asked, every check
has failed once on purpose.

1. **Requirements** (`gates-1-2.md`) — **board profile**; **risk list** with the
   cheapest refuting test for each, tested before anything is built on it;
   questions to the owner in **one round**, the rest as assumptions with
   their consequence; never assumed: a connector's far end, the heights, the supply.
   What the order names and the skill does not deliver is said now.
   Register started; single-fault table per power path; assumption audit;
   total loss in watts; a **scaled sketch** to the owner. ⏸ *audit gate 1.*
2. **Architecture & parts** (`gates-1-2.md`, the `domain-notes.md` whose
   trigger fits) — block diagram in `docs/design-notes.md`; the questions to
   every net group and part, lists "asked"; parts with LCSC number, live
   category, stock, assembly type; `operating_range`; layers, stack-up,
   service and finish as results; `docs/rails-expect.json` started; every
   function marked **FIXED (reason) or FREE (allowed pins)** and the free ones
   chosen to untangle the lines; placement study with `area_check.py` (it fits ≠
   it routes); cost with `bom_cost.py docs/parts.csv --live`. ⏸ *audit gate 2.*
3. **Datasheets & calculations** (`checklists.md`, `calculations.md`) — PDFs into
   `docs/datasheets/` (`jlc_search.py --datasheet`, `pdf_grep.sh` for pages).
   One `docs/parts/<mpn>.md` per active IC from a **deep read** of the fitted
   maker's data sheet, its demands into the register. `docs/calculations.md`
   with power budget and **absolute-maximum table**; `docs/key-values.md`;
   firmware notes; `docs/rails-expect.json` complete, never from the schematic.
4. **Schematic** (`kicad-generation.md`; drawn by script with `sch_lib.py`, or by
   hand) — hierarchical sheets per block; ERC zero errors; pre-layout checklist;
   `docs/netlist-expect.json` from the pin tables (`make_expect.py`, never from
   the schematic) and the netlist checked against it; deviation list against reference circuit and register. **Cost
   pass** before layout: `bom_cost.py build/net.kicad_net`; every Extended line
   keeps its written reason, every suggestion is taken or declined. Held as
   its own gate even in a rework. ⏸ *audit gate 4: schematic PDF, netlist,
   checklist, deviations, single-fault table (+ FMEA).*
5. **Library & 3D** — project library only (`lib/`), footprints checked
   against the land pattern (KiCad's own too), silk convention, real 3D models
   for anything with a height or a mating part; hand-fitted and mating parts
   **measured in hand**. ⏸ *audit gate 5, only for hand-made footprints,
   placeholders or model/datasheet disagreements.*
6. **Layout** (`kicad-generation.md`) — outline and holes from the mechanical
   inputs; net classes, `.kicad_dru` and block limits filled from the register
   (`constraints.py` compares them); placement **by block**: `block_plan.py` proposes, the owner
   confirms (`hardware/blocks.json`), each block is placed and routed as a unit
   and measured with `block_check.py`, then blocks are arranged as rigid
   units and turned, pins reassigned within `docs/pin-options.json`
   (`pin_options.py`; the schematic changes first). **Placement review before
   any routing.** What the register marks as critical is routed by hand or in
   its block and **locked**; the rest with **sxroute** through `route_board.py`
   (not found: ask the user where it is). Something stays open or poor:
   `method.md` sections 7 and 8. No candidate is recommended before it passed
   every check, not only DRC. DRC with the project's `.kicad_dru` (start:
   `assets/jlcpcb-4layer.kicad_dru`), zero errors, warnings justified in
   `hardware/drc-allowlist.txt` (`drc_gate.py`). ⏸ *audit gate 6: register,
   renders, DRC, allowlist, resistance budget.*
7. **Production** — `scripts/export_production.sh`; `production/README.md`
   with the isometric render first and the counts from `bom_cost.py <net>
   --pcb <board> --markdown`; revision + date in title blocks and silk (silk
   revision = tag); changelog. ⏸ *audit gate 7 of the release candidate
   **before** the first order tag*, then tag. Stock, category and assembly type
   re-checked **on order day**; the owner checks rotation and position of
   every part in JLC's preview (order-day list in the checklists).
8. **Audits & retrospective** — every audit, external ones included,
   answered ID by ID as above. After release: `docs/retrospective.md`;
   proposals for the skill pass the entry rule of `lessons-learned.md`.

## Project structure

```
<board>/
├── hardware/           KiCad project, .kicad_dru, drc-allowlist.txt, waivers.txt,
│                       blocks.json (+ blocks-overrides.json), router.json
├── lib/                manifest.json, lib_patches.py, silk-kinds.json → symbols,
│                       footprints, 3d/ (${KIPRJMOD} paths), built by build_lib.py
├── docs/               requirements, constraints.csv, key-values, design-notes,
│                       calculations, interfaces, (fmea), datasheets/, parts/, parts.csv,
│                       area.json, pin-options.json, netlist-expect.json,
│                       rails-expect.json, audits/, retrospective
├── production/rev<X>/  gerbers.zip, bom.csv, cpl.csv, pdfs, step, erc/drc
├── production/README.md · renders/rev<X>/ · scripts/ · rotation-corrections.csv · CHANGELOG.md
```

## Working rules

- **Sourcing:** `jlc_search.py` (category, assembly type, stock, price;
  `--where "Height<=12.5"` reads the detail records). API down: search
  jlcpcb.com/parts by hand, record the same fields and the date.
- **Symbol fields:** `LCSC`, `MPN`, `Manufacturer`, `JLC_Category` (with
  date), `JLC_Assembly`, `Stock_at_selection`, `Datasheet`, `Fit`, and `Source`
  and `Price` of a part from elsewhere; passives: the value alone in `Value`, tolerance,
  voltage, power and dielectric in fields.
- **Library:** `build_lib.py` copies stock symbols and footprints into `lib/`
  from `lib/manifest.json` and draws own symbols from a pin table with page;
  project edits in `lib/lib_patches.py`; hand-made footprints cite the drawing. `fp_silk.py lib`, then `check`; on a routed
  board `sync_models.py` and `fp_silk.py board`. Models: KiCad →
  LCSC/EasyEDA → vendor STEP (ask the user to fetch); re-align each one.
- **Footprint silk:** pin-1 marker is a filled triangle pointing at pad 1, on
  its axis just beyond the outer end, ≥ 0.2 mm from copper; body outline only
  on pad-free sides; polarity bar/"+" at the outer pad end; refdes on F.Fab.
- **Schematic:** flow left → right, `UPPER_SNAKE` nets, Kelvin points as net
  ties, a note per IC, test points on every rail and for every measurement of the
  register, debug header, title block. Pairs end in `P`/`N`, or KiCad does not see them.
- **Decoupling:** field `Decouples` = `<ref>:<pin number>` (`U1:12,U1:34`; never
  names) or `bulk`. Copper pin → cap pad → via/plane, never pin → via with the cap
  hanging on the plane.
- **Pad exits and tracks:** two-pin parts leave outward ≤ 45° off the pad axis;
  IC and connector pins along the long axis, turning outside the pad; 45° grid,
  no acute corners, no pad pair joined twice. They judge the result; they are not
  constraints for the router.
- **Ground** goes to the pours, not to the router; an island gets a via before
  KiCad may remove it; every signal has its return path beside it (`return`).
- After every scripted edit, verify it in the file before trusting DRC. ERC/DRC
  after every meaningful change, all severities; `lint_stale_values.py` before
  every tag. Every automated step fails once on purpose before it is trusted.
- **Measurements beat drawings and drawings beat memory.**

## Safety

The profile says whether the board can hurt someone or destroy a connected
device. If so, say it at gate 1 and ask about the full analysis: single-fault
argument with a structural proof, FMEA, stored-energy check, re-checked after
every value change. If declined, the single-fault table remains. A device that
measures or indicates can also harm by a wrong, plausible result. Mains, medical,
explosive atmospheres, protective functions and radio approval need a qualified
person or a certified test: `method.md` section 5.

## When to stop and ask

Unclear or conflicting requirement · standard-only part unavoidable · stock or
category problem · a fab rule must be relaxed · model and data sheet disagree ·
trade-off touching cost, safety or a stated requirement · JLC's live rules differ
from the reference · a large download or new tool is needed. Options with numbers,
recommend one, wait.

## Reference files

- `references/method.md` — **always**: profile, risk first, questions with their relations, register, unknown field, evidence, freedoms, dead end, done.
- `references/gates-1-2.md` — gates 1 and 2: questions to the owner, single-fault table, parts evidence, temperature range, rails, freedom of connection, placement study.
- `references/domain-notes.md` — aids by trigger: processors, ball arrays, cables, cells, converters, 2 layers, precision, high current, high voltage, 50 Ω distribution, dissipation, radio modules; starting points for fields not tried.
- `references/checklists.md` — from gate 3: deep read, pre-layout, hand-fitted parts, footprints, layout, handover, order day, audit response.
- `references/calculations.md` — entry template, rules, standard set, protection order, bus timing, absolute-maximum table.
- `references/doc-templates.md` — templates for every document and JSON file named above.
- `references/jlcpcb-rules.md` — fab limits, Economic against Standard (read 2026-12-24), fees, export settings, rotation.
- `references/kicad-generation.md` — before any script on KiCad files, block-first layout, routing.
- `references/lessons-learned.md` — which process failures the steps catch, and the entry rule for new ones.
- `assets/jlcpcb-4layer.kicad_dru`, `assets/rotation-corrections.csv` · `scripts/README.md` — the twenty-one shipped scripts, by gate.
