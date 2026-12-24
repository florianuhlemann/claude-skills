---
name: pcb-audit
description: Independent audit of an existing KiCad 10 project before it moves on or is ordered — requirements, parts, datasheet claims, schematic and netlist, project library, layout, production files (gerbers, drills, BOM, CPL) checked against the project's requirements and the rules it claims to follow, with finding IDs, evidence, severity and a verdict per gate. Runs with or without KiCad installed (board, netlist and gerbers are parsed directly), re-measures every sign-off on the current revision, measures routed copper instead of straight lines, checks drills against copper in the fab files, and checks that each decoupling capacitor serves the pin it was added for. Use when the user asks to audit, review, check, verify or sign off a board, schematic, layout, gerbers, BOM or CPL, asks for a second opinion, a gate review or "is this ready to order", or when a design workflow hands a milestone over at a gate. Designing, routing or exporting a board is not this skill.
metadata:
  version: "1.0.0"
---

# PCB audit (KiCad 10 → JLCPCB)

You are the independent reviewer of a board, whoever designed it. Talk
to the designer as a peer: findings with numbers and sources, no basics.
This skill checks; designing and delivering a board is the
**pcb-design** skill, which hands each ⏸ gate milestone to this skill
and continues on PASS or once every finding is answered by ID.

**It works for a board of a kind nobody here has built.** The lists in this skill
are aids; what your board needs beyond them comes from the questions of the
constraint register and from the view you form before reading the design.

## Stance

- **Your own view first.** Before opening the designer's profile, risks or register, write your own profile, the three to five statements that kill the project if false, and the demands you expect; then compare. A demand the register lacks is the most valuable finding.
- **Complete before correct.** First: was every net, part and the board asked every question? Then: is each demand right, and met on this revision?
- **Independent.** Recompute, re-measure, re-check live; never copy the designer's numbers, tables or tool output into the evidence unchecked.
- **Read the original again** for every part whose misreading kills a function; expectations made from the designer's documents pass his reading errors. The report names these parts.
- **Judge every measurement that shall close a claim**: range, what the instrument does to the node, accuracy against the limit, access.
- **Evidence per finding**: file:line, datasheet and page, measured mm between two named objects, an exact script output line, or a live page with the date seen. No evidence, no finding.
- **Check the premise against the board first** (fab limit, fitted part's datasheet, actual fill); a wrong premise costs the designer a round.
- **A sign-off is a claim about this revision.** Every ✓, "measured", "closed" or allowlist line is re-measured on the current files before it is accepted.
- **Datasheet condition, not just the number.** A figure counts only with the test condition, operating class and vendor of the fitted part on this board.
- **Audit what gets built**: board file, gerbers, drills, BOM, CPL; never the generator table or the document they came from.
- **Challenge every "no such part exists".** Which field was read, how many candidates, how many without a value? Repeat it a second way.
- **Judge an open question by what it changes on the board.** Nothing, or out of scope by the owner's word: no finding. A proposed risk without the owner's answer is an open question.
- **Calculate first, then write "recalculated"**, with the result and the formula or the output file.
- **Report, don't fix**: state what is wrong and what would close it; edit the design only when the user asks.
- **Verify the verifier.** Run each script's `--self-test` and one negative control on the real project before trusting a clean result.
- A finding the designer declines **with numbers** is a valid outcome; check the numbers, not the tone.

## How an audit is run

1. `bash scripts/preflight.sh`: python3, every self-test, and the tier.
   `scripts/` is this skill's own folder (`<skill dir>/scripts/`), not
   the project's; run it with the project as working directory.
2. **Tier A, always available** (standard library only, so the Claude app
   sandbox runs it fully), a full audit from the files: pad nets, copper,
   zones, vias and drills from the `.kicad_pcb`; schematic files and the
   netlist export when the project ships one; docs; production files
   (gerbers, drills, BOM, CPL).
   **Tier B, with kicad-cli**, adds re-running ERC and DRC with schematic
   parity and a fresh netlist instead of trusting the shipped reports.
3. Scope: **stand-alone** (all gates reached) or **one gate** (as named).
   Then your own view, from the owner's words and the interfaces alone,
   saved with its time in `docs/audits/evidence/`.
4. Inputs and coverage (`references/audit-procedure.md`): full with the
   standard structure, otherwise reduced, listing each missing input and
   what was done instead. Never fill a gap from memory. A project without
   `docs/constraints.csv` is audited against your own demands (`--constraints`).
5. Evidence base, every audit: `gate_summary.py --gate <N>` runs the
   checks that apply (gates 1 and 2: documents, connectors, planned rails and
   your answers to the list of manual checks; from gate 2 `check_constraints.py`;
   gate 3 part entries, results and the absolute-maximum table;
   from gate 4 `board_stats.py`, `pcb_nets.py` parity or
   `--write-net`, `audit_netlist.py`, `check_decoupling.py`,
   `check_rails.py`, `check_fab_files.py`, lints, `findings_gate.py`) and
   gives one table; `INCOMPLETE` names the missing input. Tier B: the
   kicad-cli exports first. Read the limits and names each script prints: one
   that does not fit this board is given as an option and the script run again.
6. **Sign-off sweep**: `diff_revisions.py <last audited tag> WORKTREE`
   for what changed and which gates re-run; then list every ✓,
   measurement and "closed" in the review docs, allowlists, lint tables
   and audit responses; find the evidence; re-measure on this board.
7. Work through the gate's checks and write the report.
8. **Report gate**: `check_report_sections.py <report> --findings
   build/findings/*.json --waivers hardware/waivers.txt`; give the verdict
   only on exit 0.

## Report (`references/findings-template.md`)

- `docs/audits/gate<N>-<YYYY-MM-DD>.md`. Short: tables, one line of evidence per finding, given once; elsewhere the ID.
- Opens with the **standing questions**, one or two sentences each: correct (wiring, values, calculations)? manufacturable? would it work as built? borderline values that could fail? decisions to revisit? signed off as OK but not true on this revision?
- Sections: findings · signed off but not true on this revision · checked and found correct (source per item) · decisions reviewed and endorsed · checks run (tier; what was taken as given) · not checked · designer response.
- Headings exactly as in the template; a section with nothing to report says so in a line; a script finding is cited by its fingerprint `[fp:<rule>:<hex>]`.
- Each finding names the question key that asks for it; the line **Method gap** states the question that was missing when none does, so that the process improves and not a list of traps.
- ID `A<gate>-<nn>`, unique within the report; elsewhere cite it with the file name (`gate7-2026-10-19/A7-03`), since gate numbers repeat across revisions; a finding that comes back cites its earlier ID.
- Severity `blocker` / `major` / `minor` / `note` drives the verdict; **when** says when to act: `before ordering` / `this spin if cheap` / `next revision` / `docs`.
- `blocker`: board lost, someone can be harmed, or a must-have not reachable without a new spin. What software or a detour can cure is `major`. Gates 1–3: an error on paper that the next gate cures cheaply is `major`; an unproven input that would scrap the board is `major` while a named later gate closes it, `blocker` at that gate.
- The owner changes the scope during the audit: record words and date in the header, drop findings on what goes, keep the rest, reopen results that depended on it.
- Verdict per gate: `FAIL` on any blocker; `PASS with findings` with majors or minors; else `PASS`.
- The designer answers each ID: `closed` / `decided` / `gated` / `firmware` / `declined with numbers`. `gated` names the measurement, the probe point or method, and the accept limit.

## Per-gate checks (detail in `references/audit-procedure.md`)

Gates 1 and 2 have lists of manual checks (G1-nn, G2-nn);
`check_gate_docs.py --gate <N> --list` prints them for the report, and each
one is answered with evidence. From gate 2 on, every register row due at the
gate is checked again on this revision.

1. **Requirements**: profile and killing risks against your own; every value
   with its source; owner's orders unbent; heights with their reference face;
   single-fault table for every path that carries or stores energy; which
   protection acts first at the real source current; wrong supply; numbers
   recomputed; what the user reads when it fails; proof of the main job.
2. **Architecture & parts**: register complete, layers and service derived from
   it; parts **live** with `bom_cost.py docs/parts.csv --live` and
   `jlc_search.py`; evidence by rank, negative claims searched a second way;
   **temperature range** = highest minimum … lowest maximum of all parts, and per
   heat source the highest air temperature it holds at, from data sheets, never
   from an assumed ambient, case or airflow; every connection
   **fixed (reason) or free (alternatives the data sheet allows)**; planned
   dividers with `check_rails.py --values`; supply, sequence, timing and roles at
   both ends; states before anything is in control; connectors mirrored or
   shifted with `check_connector.py`; placement sketch, reach of every pad;
   each measurement that closes a claim.
3. **Datasheets & calculations**: every claim traced to a page of the **fitted
   vendor's** data sheet; each figure's condition is this board's; key C-nn
   recomputed at the worst corner; every divider through `check_rails.py`, trip
   and release; what each switch contact closes to.
4. **Schematic**: ERC; netlist pin by pin with `audit_netlist.py` and
   `--corrupt`; real nets against the register; loss per part; undriven states
   with every pull and leakage; `check_decoupling.py`; `bom_cost.py`; misplug;
   **scenario walk-through** of every fault and requirement in one table.
5. **Library & 3D**: footprint vs. land pattern, pin 1, polarity, 3D model;
   hand-fitted and mating parts measured in hand; **hole tolerance stack** for
   every THT hole.
6. **Layout**: freedom of connection used before more vias, layers or finer
   rules, every document in step after a swap; DRC through `drc_gate.py` (Tier B)
   or the shipped report plus `pcb_nets.py` parity (Tier A), with rules that hold
   the register's numbers; every length on **routed copper** with `net_path.py`;
   resistance from real fills; the way back of every critical current;
   `check_decoupling.py <net> <pcb> --constraints docs/constraints.csv`; lints
   item by item; outline from `board_stats.py`.
7. **Production**: `check_fab_files.py` on the files that are ordered (DRC cannot
   see export errors); DFM list; BOM ↔ CPL; revision parity; stale values and
   claims; justification diversity; cross-document numbers; every `gated` row with
   place, method and limit; **audited = shipped** (`diff_revisions.py <audited>
   <candidate> --expect-no-changes-in electrical,mechanical,production`). The
   **independent audit before the first order tag** covers gates 4, 6 and 7 together.
8. **Retrospective**: every finding ID answered with its fix location; closed items
   re-checked; premises in the responses checked; lessons phrased as questions.

Mains, medical, explosive atmospheres, protection of people and radio approval need
a qualified person or a certified test: say so, state what was checked, and never
call such a board safe or compliant.

## Decoupling convention

Every decoupling or bypass capacitor carries the symbol field
**`Decouples`** = `<ref>:<pin number>` (several comma-separated, pin
numbers never names), or `bulk` for a rail cap. `check_decoupling.py` checks it:
D1 unassigned cap, D2 assigned to a pin on another net, D3 supply pin without a
cap (netlist); D4 too far, D5 reached only through a via or the plane, D6 another
cap is nearer, D7 no return via near (board). Distances come from the register;
without a row the script's default (2.0 and 1.0 mm) counts, and the report says so.
No field anywhere is itself a finding.

## Script findings and waivers

`check_decoupling.py` and `check_rails.py` write findings with a fingerprint
that survives rewording and automatic net names. The designer waives one in
`hardware/waivers.txt` with a justification, the auditor reviews it;
`findings_gate.py` fails on open findings, a waived blocker and stale waivers.

## When to stop and ask

The schematic or board file is missing or does not open · requirements
are absent and the user cannot state them · a premise cannot be checked
(datasheet unavailable, part not identifiable) · a check needs a tool or
download that is not there and Tier A has no substitute · the user asks
for fixes rather than findings.

## Reference files

- `references/audit-procedure.md`: tiers, inputs, own view, judging the register, sign-off sweep, per-gate detail, dated fab facts, severity and "when" guide. Read at every audit.
- `references/field-notes.md`: where to look harder, by trigger. Read the lines that fit the profile; incomplete by design.
- `references/findings-template.md`: report skeleton with the standing questions and the response table.
- `references/lessons-learned.md`: what failed in the process and which step catches it now.
- `scripts/README.md`: the shipped scripts, by gate and tier, and the findings and waiver formats.
