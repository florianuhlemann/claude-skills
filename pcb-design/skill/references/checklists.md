# Checklists, gate 3 onward

The demands are in `docs/constraints.csv`; these lists are the second look: is
it all there, and was it measured. Deep read, handover and audit response are
**mandatory**; the others are guidelines: result into `docs/design-notes.md`,
with what was skipped and why.

## Deep read (per active part, `docs/parts/<mpn>.md`)

Read beyond the reference circuit: feature descriptions, cautions, footnotes
of the tables, layout chapter. Ask the part questions of `method.md` section 3
and write each demand into the register with its page. What a reader usually
passes over (above about 40 pins let a script read the pin table, count the pins
and compare it with a second source):

- limits that hold only in **some states**: sources off, sleep, start-up,
  during reset, input above or below the output (back-feed)
- input and output ranges near the rails; headroom of current sources
- the **unit and condition** of every time and every figure; "typical",
  "coarse", "not tested" are not limits
- **absolute maximum of every pin**, internal ones too (enable, feedback,
  bootstrap, good, strap), in every supply state: into the absolute-maximum table
- which pins still work in which power mode (wake-up, interrupt)
- internal pulls, references and test currents that the circuit around it
  works against
- pins bonded together or missing in this package; straps; **NC or reserved**:
  may copper touch it, or a track run through?
- **more than one ground**: which parts return to which, where the pad goes
- a threshold's two edges; the reset pins that software switches on only later
- thermal resistance **with its copper condition**; another board = recalculate
- every error term with its **sign**: DC bias, input current (positive **into**
  the pin, as `docs/rails-expect.json` takes it), hysteresis as specified
- thresholds and references min/typ/max with page and temperature range: input
  of `docs/rails-expect.json`
- ESD, latch-up and process notes (reflow, wave, moisture)
- **the fitted maker's** data sheet: a "pin-compatible" part has other limits;
  a module's figures are compared with those of the chip inside

## Pre-layout checklist (schematic)

- [ ] Register: no `open` row for gate 4; every net and part in the "asked" table.
- [ ] `make_expect.py <project> --check build/net.kicad_net` without a difference; every sheet looked at **as a picture** (texts over each other are no ERC finding); PWR_FLAG on the sheet that makes the rail.
- [ ] Every cap that belongs to one pin (supply, reference, bootstrap, feedback) carries `Decouples` = `<ref>:<pin number>` (`U1:12,U1:34`; numbers, never names) or `bulk`. Values after DC bias.
- [ ] `docs/rails-expect.json`: one check per regulator output and threshold divider; the worst corner stays inside the window (`check_rails.py`), and every part's supply window contains the rail's **actual** min…max.
- [ ] Footprint names set; those not in `lib/` yet are listed. ERC warns about them until gate 5, and about nothing else.
- [ ] Absolute-maximum table complete; dissipation at maximum input, maximum load and `calc_ambient`; stability parts as the data sheet asks.
- [ ] Input protection for each column of the single-fault table: reverse, overvoltage, short; which protection acts first (`calculations.md`).
- [ ] Every net has a defined level in every state (`driver`): boot, strap, reset and enable pins driven by another chip worked out for that chip's reset state (its pulls, min/max) against V_IL/V_IH; unused pins as the data sheet asks; a pin that copper runs through is on that net in the schematic too.
- [ ] Connectors as checked at gate 2, interfaces.md = schematic; clocks wired to every pin that needs them; bus pull-ups once per bus; addresses unique; ESD on every external signal.
- [ ] No used pin without evidence rank 1–4, except accepted signal pins (`gates-1-2.md`); every function on its FIXED pin or on an allowed one of `docs/pin-options.json`.
- [ ] Test points on every rail and for every row whose check is a measurement, **named by function**; debug access; holes from the mechanical inputs.
- [ ] Part fields complete (LCSC, MPN, manufacturer, category with date, assembly type, stock, value/tolerance/rating/package); title blocks; `docs/key-values.md` and the firmware notes started.

Cost (`bom_cost.py build/net.kicad_net`, before layout)
- [ ] No standard-only part, or Standard PCBA accepted at gate 2 with the fee difference the script prints.
- [ ] No Extended resistor, capacitor, inductor or ferrite without a written reason (value, tolerance, rating or size that no Basic part has).
- [ ] Every suggestion answered in design-notes; dividers, current-set and sense resistors stay as they are (the script knows them by net name: check its list), and what it says it did not compare is compared by hand.
- [ ] Every JLC-placed part has an LCSC number and a dated `JLC_Category`; older than a month: `--live`. Parts from elsewhere have source and price.

## Hand-fitted and mating parts (gate 5, `Fit=hand` and anything that mates)

- [ ] The part is **measured in hand** (lead diameter, square-pin diagonal, peg positions); the drawing is checked against the part, not the other way round.
- [ ] Hole = largest measured lead + clearance that is still ≥ 0.1 mm at the fab's smallest finished hole (`jlcpcb-rules.md`: + 0.2–0.25 mm for JLC).
- [ ] Thermal reliefs on every hand-soldered pad; the hand-assembly plan names the soldering of each.
- [ ] Mating gender confirmed on the real counterpart; polarity on silk **and** in the interfaces table.
- [ ] CPL rotation of every JLC-placed part measured from JLC's footprint, recorded in `rotation-corrections.csv`, preview still checked.

## Footprint validation (gate 5, per footprint in `lib/`)

- [ ] Pads, pitch, courtyard and slots against the drawing of the **fitted** part, KiCad's own footprints too; source in the description.
- [ ] Hand-made footprint: the **reference face of every dimension chain** is named, and the result is checked against a second source that does not come from the same reading (maker's model, photo, part in hand). A placeholder model drawn from the footprint proves nothing.
- [ ] Silk convention of SKILL.md, by `fp_silk.py check` and one look at a render of the footprint alone; no outline touching pad corners, nothing between pads; reference and second pin-1 cue on F.Fab.
- [ ] Test points, net ties, fiducials: "exclude from BOM" and "exclude from position files" set.
- [ ] 3D model present and aligned (pin-on-pad, F.Fab outline, seating plane/height).

## Layout checklist

Before routing
- [ ] Outline, holes, cut-outs, edge-facing ports from the mechanical inputs — nothing "provisional". Distance to the edge by service (`jlcpcb-rules.md`), notches included; for parts at or over the edge the pads and holes decide, not the body; overhang written into the order remark.
- [ ] Net classes, `.kicad_dru` and block limits filled from the register, K-id as source (`constraints.py`); pairs named `P`/`N`; ground zones in place; critical copper locked, each pair completely or not at all; one `direct` line in `router.json` per `Decouples` pair and power path.
- [ ] Blocks (`hardware/blocks.json`): confirmed by the owner; `block_plan.py propose --plan` lists no difference, no part unassigned, its "Look at" lines are answered; every hard rule has a limit and a source.
- [ ] Each block, repeated and mirrored ones too: `block_check.py` PASS and routed before it is frozen, and again on the finished board.
- [ ] **Freedom of connection used as a planned pass**: `pin_options.py docs/pin-options.json <board>` shows no VIOLATION; its proposal and the four rotations of the large parts are taken or declined with a reason.
- [ ] After every swap, in this order: schematic, netlist, board, pin table, `interfaces.md`, `pin-options.json`, firmware pin table; then DRC with parity, `make_expect.py --check`, `check_connector.py`. Never on the board alone.
- [ ] Placement review (F.Fab + ratsnest): two-pin parts in line with their connections, no avoidable crossings; no hand route splits a net's cluster.

After routing
- [ ] Register: every layout row `met` with the measured value, or `gated` with point, method and limit. Measured on the copper, not ticked.
- [ ] Routed with `route_board.py`; every rule it lists as ignored is covered by DRC or checked by hand, every "NOT measured" pair measured; `route_board.py --check-only` exits 0 on the finished board (after hand edits, stitching and silk).
- [ ] **What DRC does not see**, checked on every candidate before it is recommended: cap reaches its pin on copper without a via (pcb-audit's `check_decoupling.py`) · power path through single small vias · track much longer than the direct way (`net_path.py`) · two tracks between the same two pads · tracks and slots in a plane · pad exits and track geometry.
- [ ] Return path under every fast or sensitive net and beside every large current; tracks in a plane layer each have an allowlist line with the reason; every pour island has a via or is too small for one.
- [ ] Resistance per power path from the real fills, pin fan-out and thermal reliefs included, against its budget; thermal vias and copper area as the heat calculation assumes.
- [ ] Silkscreen: name/rev/date (revision = planned tag), connector labels, pin 1, polarity, controls, **test points by function**, nothing over pads; `fp_silk.py check` clean.
- [ ] Review pictures for the owner: one copper layer plus outline each, with and without filled pours; bottom seen from below.
- [ ] Real 3D models everywhere; placeholders listed and resolved before the production tag.
- [ ] DRC with the project's `.kicad_dru`: zero errors; every remaining warning in `hardware/drc-allowlist.txt` with its justification (`drc_gate.py` passes, no stale entries).

## Handover checklist (production gate)

- [ ] Gate-7 audit of the release candidate done and answered **before** the first order tag; nothing electrical, mechanical or production changed between the audited commit and the tag (pcb-audit's `diff_revisions.py <audited> <tag candidate> --expect-no-changes-in electrical,mechanical,production`).
- [ ] ERC and DRC clean (reports in `production/rev<X>/`); stale-value lint clean.
- [ ] If the project has generators: run twice, no diff under `hardware/`, schematic ↔ board parity.
- [ ] The test plan proves the main job of the finished device, with instruments that suit each limit.
- [ ] Export chain outputs complete; CPL includes THT parts; rotations checked in JLC preview; table updated.
- [ ] Holes on pads in the exported files: pcb-audit's `check_fab_files.py` on the production gerbers folder clean (or gerbers and drills opened together in one viewer).
- [ ] BOM: every line LCSC + live category + live assembly type + stock ≥ `quantity` × qty + attrition; Extended and standard-only parts with reasons; counts in README (`bom_cost.py <net> --pcb <board> --qty <quantity> --live --markdown`).
- [ ] `production/README.md`, `bom_handfit.csv` with the hand-assembly plan, `CHANGELOG.md`, revision/date in **all** title blocks and silk, firmware notes current, STEP for the case owner, git tag on `main`.

## Order day (owner, in JLC's order form)

- [ ] Upload the three files of one export (`gerbers.zip`, `bom.csv`, `cpl.csv`); after any re-export say which of them changed.
- [ ] Preview, part by part: the ones `fix_cpl_rotation.py` listed as not confirmed or without a rule first; pin 1 on every IC (some packages also fit turned by 180°), polarity bars, openings of connectors toward the edge, part centred on its pads.
- [ ] Corrections go into `rotation-corrections.csv` (offset, `confirmed` with the date, centre if needed) and a new export, **never** by hand in the preview: moved by hand and corrected in the file counts twice.
- [ ] Parts without a model in the preview: "Confirm Parts Placement" where offered, and pin 1 described in the order remark.
- [ ] Order remark from `production/README.md` pasted (overhang, pin 1 of unshown parts, what must not be changed).

## Audit response (after every audit, gate or external)

One table per audit in `docs/design-notes.md` (`doc-templates.md`). IDs are the
audit's (`A<gate>-<nn>`), outside that report cited with its file name.
`closed` means the fix is in the files and the check that found it re-ran;
`gated` names the measurement, the probe point, the accept limit and the
gate or build where it is taken; `declined with numbers` carries the numbers
that refute the premise. A sign-off holds for the revision it was measured on.
Check an audit's premises first; it reads as authoritative, and it isn't.
Waivers: `hardware/waivers.txt` (`doc-templates.md`).
