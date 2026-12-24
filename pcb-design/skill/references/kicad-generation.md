# Scripted KiCad generation and automation

How to produce and edit KiCad 10 files without the GUI, and the traps that
cost real time. Read before writing any script that touches `.kicad_sch`,
`.kicad_pcb` or the pcbnew API.

`source scripts/kicad_env.sh` sets `KICAD_CLI` and `KICAD_PYTHON`; pcbnew runs
only in KiCad's own Python, never assume the system `python3` can import it.

## Schematic generation

`scripts/sch_lib.py` holds the general half: symbols from the project library,
rails as power symbols, labels, pull-up and divider chains, rows of capacitors,
sheets with shared nets, and the KiCad files. Which part goes where is a script
of the project; `sch_lib.py --example <dir>` writes a small project and prints
the script behind it. Own symbols come from a pin table (`own` in
`lib/manifest.json`, `build_lib.py`).

Order: pin tables in `docs/parts/` and `interfaces.md` → `make_expect.py` →
`build_lib.py` → the project's drawing script → `kicad-cli sch upgrade --force` →
netlist → `make_expect.py --check` → ERC → PDF, **every sheet looked at as a
picture**.

- **Repeatable:** every UUID is derived from sheet and name, for the pins of
  **all** units of a symbol too, or KiCad adds random ones. Run twice: no
  difference. Random UUIDs break the link between symbols and footprints.
- Everything on 2.54 mm (1.27 mm at most); quotes escaped (`1.3"` corrupts the
  file silently); the title block area stays free.
- A text turns with its symbol, **its justification too**: left and right swap
  at 90° and 180°.
- PWR_FLAG on the sheet that makes the rail, and on `power_in` pins that are only
  fed through a passive part. Kelvin points are net ties.
- An open-collector output on a power output raises an ERC error; 0 Ω between
  them where the data sheet allows it.
- **Value text, one rule per kind:** resistor `82k`, `4k7`; capacitor `100n`;
  inductor `4.7u`; IC, transistor, diode, connector: the order code. Tolerance,
  voltage, power and dielectric stand in fields of their own (`Tolerance`,
  `Voltage`, `Power`, `Dielectric`), where `bom_cost.py` compares them.
- `Decouples` is written from the project's table, for capacitors on a feedback,
  reference or bootstrap pin as well.
- A manual edit goes back into the script, or the script is retired explicitly.

## Board generation and edits (pcbnew API, KiCad 10)

- **Removals last.** After `board.Remove()` / `fp.Remove()`, wrappers of *other*
  objects can stop resolving. Read and modify first, **one process per job**.
- **One zone per process**; several in one process have scrambled their outlines.
- **Silent death in pipes.** Scripts can die on a wx assert when piped; the board
  is not saved, and DRC then judges the *old* one. Run unpiped, log to files, and
  **verify the edit itself** in the `.kicad_pcb` before DRC.
- Check signatures against the running version (`Duplicate()` has changed).
- **GND islands: via first, removal last.** Fill with island removal "never", a
  GND via into every island with room (default size, then 0.45 mm), restore,
  refill. What remains has no room and is harmless.
- **The stitching grid is the last step**: every change starts by removing it and
  ends by placing it again, clear of pads, tracks, holes and silk.
- Compare parts, tracks, vias and pads before and after each scripted step: the
  list holds the intended change and nothing else.

## Block-first layout

The scripts propose, describe and measure blocks; placing and routing one is work
by hand or by a script of the project.

*Sensitivity* (how short must this link be) forms the blocks; the *number of
wires* only decides which blocks become neighbours. Counting wires for both
makes a length-tolerant bus the strongest link and a decoupling cap a weak one.

| Class | Links, pad to pad | Effect |
|---|---|---|
| hard | decoupling (`Decouples`), crystal, switching node and bootstrap, feedback, compensation | same block, rule with limit and source |
| medium | clamp/ESD and termination at a connector, parts between one pin and a rail, series resistor at its driver, differential pair | same block where one end is a small part |
| weak | everything else, slow buses included | may cross between blocks |
| repel | strongest disturber to most sensitive net, high to low voltage | `apart` rule; written by the owner, never guessed |

1. **Propose.** `block_plan.py propose build/net.kicad_net --plan
   hardware/blocks.json`. A guess with a reason per part; answer each line of
   "Look at" (what names and pin types did not explain). Corrections go into
   `hardware/blocks-overrides.json` (format in the script header).
2. **The owner confirms** each block and fills in the limits from the register,
   pad to pad, with the K-id as `source`. A later `propose` lists differences
   and never writes over the file.
3. **Rough floorplan**: fixed parts, then blocks by their wires to each other. It
   gives each block its maximum size and the side on which every port leaves;
   a block solved without them has to be solved again.
4. **Work packages.** `block_plan.py package` writes one self-contained file per
   block. **Place and route together:** a variant is scored on its copper; vary
   order and rotation. A block laid out by the owner is taken as it is. Parallel
   sub-agents only if the user wants them, each writing only its own file.
5. **Measure and freeze.** `block_check.py hardware/blocks.json <board>
   <block>`; `frozen` only when routed and every hard rule is met, DRC and
   `check_decoupling.py` (pcb-audit) on top.
6. **Arrange the blocks** as rigid units in 90° steps, then the **connection
   pass** with `pin_options.py` before any routing (order of changes:
   `checklists.md`), then route between them; `block_check.py` on the whole board.
7. **Only the affected block goes back** when something does not fit.

**Repeated channels** are solved once (`same_as` with a part map) and checked
each. Turning a block keeps its distances, mirroring on the same side does not.

**When not to encapsulate.** Two large parts whose caps and escapes share an
area are one block (`assign`). A board with one IC and a handful of parts needs
only the list of short connections in design-notes. Links that are short but
crossing: merge, or accept the length.

## Routing with sxroute (default)

sxroute is a KiCad autorouter, a **separate tool** and not part of this skill.
`route_board.py` looks at `$SXROUTE_DIR` or `--sxroute` (checkout with a built
binary, or package) and on PATH, nowhere else. Not found, not built or older
than its sources: **ask the user**, do not search, download or build. Without
it: by hand, or the fallback below; `--check-only` judges any board.

**What it routes.** Everything that is not locked and not a pour net, pairs and
power classes included. Converter loops, switching node, feedback, sense,
reference, crystal and RF are routed by hand or in their block first and
**locked**: the router knows geometry and rules, not current loops.

**Order**
1. *Placement reviewed*, blocks measured, keep-outs under silk and converters set.
2. *Rules in the KiCad project*, the only source: net classes, board minimums,
   `.kicad_dru`. Few rules: strict exit angles, minimum lengths and forbidden
   areas leave connections open. Conditions the adapter cannot read are listed as
   ignored; DRC alone judges those.
3. *Pairs* end in `P`/`N` (or `+`/`-`). Lock a pair completely or not at all.
   Skew is measured per net: add up both sides of a series part by hand.
4. *GND goes to the pours*, never to the router: its zones exist before routing,
   on 4L also on In1/In2, or the router takes the inner layers for signals.
5. `route_board.py hardware/<board>.kicad_pcb`. It works on copies in
   `build/route/`; everything not locked is routed anew.

**Preferences** without a field in KiCad go into `hardware/router.json`; start
from sxroute's `router.default.json`, keep only the keys that differ:

| Key | Use |
|---|---|
| `priority`, `critical` | class order, e.g. `{"Power": 8, "USB": 7}`; `critical` classes are shoved, not ripped up |
| `route_layers` | `["F.Cu", "B.Cu"]` on SIG/GND/GND/SIG |
| `fanout` | 4L: `{"nets": ["GND"], "max": 1.5, "vias": [[0.45, 0.3]]}`, a via at every SMD GND pad before the signals. Not on a tight 2L board |
| `chain` | rip-up budget; 2000–4000 on a dense board that stays open at the default 400 |
| `variants.direct` | `["C401.1", "U1.1", 6]`: joined by track without a via within 6 mm. **One line per `Decouples` pair and per power path.** Only the variant runner searches for it, the wrapper reports every miss |
| `pref_clearance`, `variants.score` | generous distance as a cost; what "better" means |

On 2L the bottom carries the ground: `-- --layer-cost 1,1.6`.

**Reading the result.** Exit 0 needs no open pad, DRC gate and parity clean,
pairs within skew, `direct` joints met, blocks passed, locked copper and parts
unchanged.
- *Open signal pads*: look at the spot (`-- --plot`). **Change the placement
  before the weights**: turn or move the part, swap within `pin-options.json`,
  change the peripheral instance, free a channel; then `chain`; only then more
  vias, layers or finer rules. sxroute's own `swap_groups` is worthless until the
  schematic follows. Two or three rounds without progress: `method.md` section 8.
- *Last 1–3 leftovers*: by hand, then lock them; do not rerun and hope.
- *Open GND pads*: a via at the pad, islands, stitching; last, on the result.
- *Clean, but the paths are poor*: `--variants --refine`, minutes on a
  100-part board; meets `direct` joints that a single run misses.
- After hand edits, stitching and silk: `route_board.py --check-only`.

**Clean is not finished.** No open pad and no DRC error still allow caps reached
through vias, unmatched pairs, long detours and poor pad exits. Before a
candidate is recommended: pcb-audit's `check_decoupling.py`, `net_path.py` for
every power path and suspicious detour, `check_entry_angles.py`,
`check_track_geometry.py`, and a look at each copper layer. The owner accepts,
then the file is copied to `hardware/`.

Later scripts move vias on the 45° grid and never delete one.

**Fallback Freerouting**, only when the user agrees: Java ≥ 21 and ~64 MB, **ask
before downloading**. Non-critical nets only, after power, pairs, RF and matched
groups are routed by hand: `kicad-cli pcb export dsn` → headless run → import
`.ses` → `route_board.py --check-only`. Not deterministic, leaves connections
open or shorted on dense boards.

## Verify the verifier

Every automated check gets a **negative control** before it is believed: make it
fail on purpose once. False "OK"s so far came from an empty result of a tool that
could not read its input, a path that did not exist, a filter on the wrong word,
and a script that died before the next one judged the old file. A script of the
project gets a `--self-test`.

A verifier can also pass **by not looking**: parts skipped for their names, a
check that does not apply to this kind of board and says nothing. Let it list what
it could not classify; a miss that a person catches becomes a self-test case.

**Generators and the routed board drift.** Once routing has started, the routed
board is the reference: every change goes into the script **and** the board, and
a regeneration leaves `git diff` on `hardware/` empty before any tag
(`export_production.sh` runs `scripts/regenerate.sh` when the project has one).

## 3D models

KiCad's models → LCSC/EasyEDA for the exact part → vendor STEP (often 403 for
`curl`; ask the user to fetch it). Check pin-on-pad, F.Fab outline and seating
height against the data sheet: imported models come with a z offset that is not
the seating height, inverted rotation or a lateral offset. Offset and rotation
stand in `lib/manifest.json`; the owner looks at side and top renders.
Placeholder boxes only when listed with their dimensions.
