# pcb-design

A gated workflow for designing PCBs in KiCad 10 for JLCPCB fabrication and economic assembly: requirements → architecture → datasheet read → schematic → library → layout → production → retrospective.

The core is a method, not a list of circuits: a board profile, the riskiest statements tested first, the same questions to every net, every part and the board, and each answer with its source in one register (`docs/constraints.csv`). Fields the skill has worked in come as notes with a trigger; fields it has not are marked as such and worked out from data sheets and standards. House defaults say what they are derived from and when they do not hold.

It ships design rules, checklists, document templates and scripts: parts search and cost (`jlc_search.py`, `bom_cost.py`), placement study and pin assignment before a netlist exists (`area_check.py`, `pin_options.py`), library build, helpers for a generated schematic (`sch_lib.py`, `make_expect.py`), layout blocks, routing wrapper, DRC gate, production export and CPL rotation. They are listed by gate in [`scripts/README.md`](skill/scripts/README.md).

## State of 1.0.0

- **Where it comes from.** The rules come from five boards that were designed while the skill grew, mostly controller boards and one dense processor board, not all of them built. **No board made with this version has been built yet.**
- **Tried on foreign boards, on paper.** Fresh agents used the version before this one on three kinds of board nobody here had made (a high-voltage battery instrument, a distribution of small RF signals, a power stage that dissipates on purpose). They worked through gates 1 and 2 and stopped there; what they missed is in this version. Nothing of it was built or measured.
- **Used most:** requirements, parts, cost, data sheet reading, schematic checks.
- **Least proven:** layout and production. Blocks are proposed and measured, placing them is not automated, and a result that passes every check still needs somebody who looks at it.
- **Routing** uses sxroute, a separate KiCad autorouter that is **not public yet** and not included. Without it `route_board.py` cannot route; you route by hand, or with Freerouting for non-critical nets, and `route_board.py --check-only` still judges the board.
- Not a substitute for a qualified person or a certified test: mains, medical, explosive atmospheres, protective functions, radio approval.

Its checking counterpart is the separate **pcb-audit** skill (1.0.0 or newer), which audits the project at every gate. Without it the skill says what to check by hand.

## Install

**Claude app:** download [`pcb-design.skill`](pcb-design.skill) (click the file, then **Download**) and add it under **Settings → Capabilities → Skills → Upload skill**.

**Claude Code:** copy the [`skill/`](skill/) folder into `~/.claude/skills/pcb-design/`.

The primary target is Claude Code with a local KiCad 10 install; the Claude app sandbox has no `kicad-cli`, no `pcbnew` and no route to the JLC parts API, so there the skill works as rules and documents only and every script says what to do by hand.

## Browse the source

- [`skill/SKILL.md`](skill/SKILL.md): the skill itself, rules and workflow.
- [`skill/references/`](skill/references/): the method, gates 1 and 2, domain notes, JLCPCB rules, calculations, checklists, doc templates, lessons learned.
- [`skill/scripts/`](skill/scripts/): the scripts, documented in [`scripts/README.md`](skill/scripts/README.md).
- [`skill/assets/`](skill/assets/): KiCad design rules file and rotation corrections.
- [`CHANGELOG.md`](CHANGELOG.md)

The `.skill` file is a zip of the `skill/` folder.
