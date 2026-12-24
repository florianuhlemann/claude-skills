# pcb-audit

Independent audit of an existing KiCad 10 project for JLCPCB, gate by gate: requirements and single-fault table, live part checks, datasheet claims traced to pages and to the right test condition, ERC and pin-by-pin netlist audit, decoupling assignment, footprints and hole tolerances, DRC with a justified allowlist, routed copper lengths, layout lints, fab-file alignment, stale values and claims, revision parity, BOM/CPL consistency. Each audit writes a short report, `docs/audits/gate<N>-<date>.md`, that opens with six standing questions (correct? manufacturable? would it work? borderline? decisions to revisit? signed off but not true on this revision?) and lists findings with ID, evidence, severity, when to act, and a verdict. Works stand-alone on any KiCad 10 project and as the gate review of the [pcb-design](../pcb-design/) workflow.

**State of 1.0.0, honestly.** Used once for real, at the schematic side (gates 3 and 4) of a dense processor board, where it found a blocker and two majors that the designer's own checks had passed; and once on paper (gates 1 and 2) on a kind of board nobody here has built, with five faults planted: four were found, plus a real one nobody had seen. The missed one (a test meter that would have loaded the node it measures) is now a question of its own. The layout and production checks (gates 6 and 7) have self-tests and were run on boards by earlier versions, but not yet by this version on a real board. Read its PASS as a careful second opinion, not as proof.

**Works without KiCad.** Tier A reads the files themselves: board, netlist export, gerbers and drills, BOM and CPL. It is Python 3 standard library only, so it runs fully in the Claude app sandbox. Tier B adds kicad-cli re-runs of ERC and DRC with schematic parity. `scripts/preflight.sh` says which applies, and the report names what was taken as given.

**Made for boards nobody here has built.** The auditor writes down his own board profile, the three to five statements that kill the project if false, and the demands he expects, before he reads the designer's. Then he judges whether the derivation is complete (every net, every part and the board were asked the same 25 questions, `docs/constraints.csv`), and only then whether each demand is right and met. A finding that no question would have led to improves the questions ("method gap" in the report), not a list of traps. Field notes help where a trigger fits and say where they end.

**Starts before there is a schematic.** At gates 1 and 2 a list of manual checks is answered with evidence, one by one; the gate stays `INCOMPLETE` until every answer is there (`check_gate_docs.py`). Each gate is asked only for what exists then.

**Reads the originals.** An expectation made from the designer's documents passes his reading errors. The auditor opens the maker's pages again for every part whose misreading kills a function, judges each measurement that shall close a claim, and the report names both.

What the scripts check that DRC does not (each prints the limits it used and what it did not recognise):
- `check_constraints.py`: the constraint register: which net, part or board property was never asked, and rows without a concrete source, a check, evidence, or still open at their gate. Gaps come first, wording faults as a count.
- `check_connector.py`: what meets what when a cable is mirrored or sits one contact off; no supply may land on a signal or on another supply. Keyed jacks and switch contacts are taken from the interface document, and it says so.
- `check_decoupling.py`: each decoupling capacitor serves the pin its `Decouples` field names (right net, at the pin, pin → cap → via rather than through the plane, nearest cap is the assigned one).
- `net_path.py`: routed copper length and vias between two pads, checked against every length a review document claims.
- `check_fab_files.py`: a flash under every drill on both outer layers, all holes inside the outline, the outline equal to the documented size, and the drill table equal to the board's. A drill-origin offset passes every DRC.
- `pcb_nets.py`: the board's pad nets against the netlist export (parity without KiCad), or as the netlist to audit when none ships.
- `board_stats.py`: layers, stackup, finish, track classes, vias, fills and plane pieces, drill table, parts, and DFM evidence.
- `check_rails.py`: each regulator's output (and each threshold divider) recomputed from the resistors actually in the netlist, worst case over every tolerance corner against a window written from the datasheet; undeclared dividers listed; trip and release of a threshold, one string of resistors for several pins, load regulation. With `--values` it checks planned dividers before a netlist exists and prints the ratio that fits.
- `bom_cost.py` (copy of pcb-design's): Basic/Preferred/Extended mix, standard-only parts, Economic vs Standard assembly fees, and BOM lines that could be merged away. With `--live` and a plain parts list it checks stock, category and assembly type at JLC before a netlist exists (`jlc_search.py`, also a copy).
- `diff_revisions.py`: what changed between two revisions (git tags, working tree or folders) after net renames are taken out, which gates must re-run, and whether the shipped revision equals the audited one.

How an audit closes: `gate_summary.py` runs every check that applies at the gate and gives one table with PASS / WARN / FAIL / INCOMPLETE; scripts write their findings with stable fingerprints, accepted ones are waived with a reason in `hardware/waivers.txt` (`findings_gate.py`); `check_report_sections.py` holds the report back until every section is filled, no placeholder is left, the verdict matches the findings, every "recalculated" shows its numbers and every open script finding is cited.

## Install

**Claude app:** download [`pcb-audit.skill`](pcb-audit.skill) (click the file, then **Download**) and add it under **Settings → Capabilities → Skills → Upload skill**.

**Claude Code:** copy the [`skill/`](skill/) folder into `~/.claude/skills/pcb-audit/`.

## Browse the source

- [`skill/SKILL.md`](skill/SKILL.md): the skill itself: stance, tiers, report format, per-gate checks.
- [`skill/references/`](skill/references/): per-gate audit procedure with the sign-off sweep, field notes by trigger, report template, lessons learned.
- [`skill/scripts/`](skill/scripts/): check scripts with self-tests, documented in [`scripts/README.md`](skill/scripts/README.md).
- [`CHANGELOG.md`](CHANGELOG.md)

The `.skill` file is a zip of the `skill/` folder.
