# Gates 1 and 2: before a netlist exists

`method.md` leads: profile, risk first, register; this file adds the questions to
the owner and what a gate has to hand over. G1-nn and G2-nn are pcb-audit's
checks. Formulas: `calculations.md`; templates: `doc-templates.md`.

**Read and calculate ahead.** The risk list, the rail table and the parts need
data sheet pages and `C-nn` entries now. Start `docs/calculations.md` and
`docs/parts/` for exactly those; gate 3 completes them.

**Scripts of the partner skill** (pcb-audit 1.0.0 or newer; `preflight.sh`
compares). Without it, by hand:

| Script | Shows | By hand |
|---|---|---|
| `check_gate_docs.py --gate <1\|2> --project . --documents` | your documents are complete | every heading of the templates is there, no empty cell, no "TBD" |
| `check_rails.py --values --expect docs/rails-expect.json` | worst corner of each divider | V_ref min · (1 + R_t,min/R_b,max) and max · (…max/…min) |
| `check_connector.py docs/interfaces.md` | mirrored, one contact off | write contact n beside N+1−n and beside n+1 |
| `check_constraints.py` | nothing was left unasked | nets and parts list against the "asked" lists |

## Ask, assume, or leave alone (G1-01, G1-09)

Sort every open point, so that the work goes on without the owner:

- **Stop question:** the other answer changes a part, the outline or an
  interface. All of these go to the owner in **one round**, each with your
  recommendation and what it costs if it is wrong.
- **Assumption:** everything else. Written down with its consequence
  ("if wrong: other resistor values, no new part") and the gate that closes it.
- **Out of scope:** recorded with the owner's words and date; stop working
  on it. The interface to it stays in scope. If the order names more than the
  skill delivers (a case, a finished device, firmware), say so now.

All three stand once, in "Open points" of requirements.md. Numbers told to the
owner go into key-values.md like any other, so that the stale-value check finds
them after a change.

An unknown far end of a connector, a height limit without its reference
face and an unknown supply are always stop questions.

## Gate 1: questions to the owner (one round)

They fill the board profile; drop those the profile answers with "none",
and say so. Add the ones the profile raises.

1. Purpose, users, where and how it is used; what must never happen. A harm
   in the profile: how deep shall the safety analysis go?
2. **Mechanical inputs** (G1-03): outline, size limit and what drives it ·
   fixings, or "none" · keep-outs · labels · **height above and below the
   board, each with its reference face** (springs and tolerance included) ·
   where the board rests, how far leads may stick out below. Heights before
   any connector is chosen. Case design is out of scope.
3. **Every link to the outside** (G1-03, G2-11), one row each: what is at the
   far end and does it exist yet · who supplies whom, voltage and current ·
   mating part, wire or cable · which edge, what may protrude · cable path:
   direction, bend, what is in the way.
4. **Supply** (G1-07): exact type of the source, its current limit (also into
   a short) and adjustment range, which loads share it, the next higher common
   voltage that could be plugged in, plugging in while it runs. A cell: chemistry, design cell, forbidden
   cells, charging, runtime.
5. Temperature: **nothing is assumed** about surroundings, case or airflow.
   The range is the result of the parts at gate 2; only a limit the owner
   names by himself is written down, with date. Heat made on purpose: which
   sink, what may it weigh and cost, who fits it.
6. Quantity now and later; layers, assembly service and hand assembly are
   results of the register, but a wish of the owner is written down.
7. Several equal channels: state, indication and diagnosis per channel or
   together? What does the user see when it fails, and how does he check at the
   end that the device does its main job?
8. Firmware or operating system, debug access, update and recovery path.
9. **Assumption audit** (G1-08): recompute every number of the concept, and
   test every "protection" and "measurement" it claims.

**Then a sketch, always.** A scaled drawing for the owner: outline, big
parts and connectors at their edges, plugs and cables in fitted position, every
keep-out labelled with **name, side and source** (`area_check.py` draws it).
People correct in a picture what they pass over in a text.

## Single-fault table (gate 1, every power path, always; G1-04)

One row per path from a source to a load, supplies that leave the board
included. The columns fit any board; one that cannot happen gets "no,
because …".

| Path | Source, switch or element shorts | … opens | Energy comes back from the load | Input wrong or reversed | Neighbour unpowered, unplugged or in reset | What ends it: element, time at this fault current |
|---|---|---|---|---|---|---|

Each cell: consequence and the protection that covers it, with the number,
or a risk **the owner** accepted. A fuse covers a fault only if the fault
current sits on the fast side of its curve. Two protections in series:
which acts first **at the real source current** (G1-05, `calculations.md`)?
The one that has to be replaced must not be the one that goes. Parallel
branches: one common fuse does not end the short of a single one.

**Total loss** (G1-06): the sum in watts at full and at expected load, as a
fact for the owner. No ambient is assumed. Every heat source gives a
**result** instead, the highest air temperature at which it holds:
T_air,max = T_limit − P · ΣR_th. One line on an ordinary board; where the power
varies, a curve of power against air temperature with a fold-back, and the
owner decides on sink, power or range.

## Gate 2: parts (G2-01, G2-14, G2-16)

- [ ] Parts list `docs/parts.csv` complete, resistors that set a value and
  capacitors a data sheet asks for included; `bom_cost.py docs/parts.csv
  --live --qty <n>` gives category, assembly type, stock, fees and part
  cost. Every Extended line has its reason; parts bought elsewhere carry
  `source` and `price`, or the total leaves them out.
- [ ] `jlc_search.py --dump-basic` once, then look roles up by category: a
  keyword search hides Basic parts, and "0 of 0" only says that the word is not JLC's.
- [ ] A page in `docs/parts/` for connectors, switches, inductors and crystals
  too: contacts, ratings and drawing are read, not remembered.
- [ ] Indicators: V_f,max plus the driver's drop against the **lowest** rail.
- [ ] Life-cycle state beside stock: a series can be closed for orders while stock lasts.
- [ ] Board checked against the service table in `jlcpcb-rules.md`, re-read today.

**"No such part exists"** (G2-02) is a claim as in `method.md` section 6:
`jlc_search.py "<kw>" --all --min-stock <n> --economic --where "Height<=12.5"`
reads the detail records and prints how many had no value. Open the data sheets
of those that fit otherwise. Some functions are in no field at all.

**Temperature range: the result of the parts list** (G2-17). `operating_range` =
highest minimum … lowest maximum of all fitted parts, hand-fitted ones too.

- Each value from the part's data sheet with page and **kind**: ambient (Ta),
  case (Tc) or junction (Tj). A condition belongs to it: a part may have
  two ambient limits, with and without heat sink; the one that applies counts.
- A Tj rating is no ambient limit. The part is calculated at `calc_ambient`,
  the board's own upper limit; if it fails there, it is a part below the others.
- **Aim for one common upper limit.** For each part below it name a
  replacement with the same function, or say that it sets the limit; the
  limiting parts and the next step up go to the owner.
- One row per heat source with its T_air,max; it can be the one that sets the range.
- "Not stated" is a finding, never a guess: close it with the data sheet or
  with another part.
- `temp` column of `docs/parts.csv` (`-40..85 Ta p.5`); `bom_cost.py --live`
  prints range, limiting parts and open values. JLC's record is only a hint.

**A part without its own data sheet** (G2-03). Ranks for a part's pins:
1 maker's data sheet or pin table for this order code · 2 written answer of
maker or distributor naming it · 3 measurement on the part · 4 schematic of
a board that was built and runs with this order code, compared pin by pin ·
5 source code naming the chip · 6 data sheet of a sibling. **Look for rank 4
first.** Note what was compared ("45 of 128 pins"), and name the rest.

**Before gate 4 passes, every used pin and every supply voltage needs rank 1
to 4**, with one exception: an open **signal** pin may stay as a residual risk
(answer `decided`) if the document names the pin, says what a mistake costs
(this interface or the whole board), and the owner accepted it in writing.
Supply, ground, strap, clock and reset pins can never be closed that way: a
mistake there costs the board. Current and temperature limits taken from a
sibling part become a measurement on the first board.

## Gate 2: rails and links (G2-04, G2-05, G2-11, G2-15)

- [ ] Rail table: the window is the **narrowest of all loads** on the rail,
  with page. Start `docs/rails-expect.json` now, with the planned `"rt"` and
  `"rb"`; `check_rails.py --values` shows the worst corner and which ratio fits.
- [ ] Current sum per rail against converter, inductor and fuse; input
  current at the lowest supply voltage. Every consumer is in the sum.
- [ ] **Each supply that leaves the board:** load list from data sheets, and
  the voltage at the **far end** after fuse, contacts and cable at the lowest
  output. Higher voltage and a converter over there is often the answer.
- [ ] Table per connector in `docs/interfaces.md` (template), checked with
  pcb-audit's `check_connector.py`; per contact voltage range, current, drive,
  highest input voltage also with this board off, side of the pull; ESD and
  series parts on every pin that leaves the board, or a reason.
- [ ] A pin on another supply domain than its driver: against its absolute maximum.

## Gate 2: freedom of connection (G2-18)

Sorting free contacts by the pins they lead to, or turning one part by 90°, can
remove most crossings with no part moved.

- [ ] Every function is **FIXED** (reason: strap, boot source, only one pin,
  supply domain) or **FREE** (allowed pins or groups, page). Table in
  design-notes, the same in `docs/pin-options.json` (`doc-templates.md`).
- [ ] Beyond controller pins: which peripheral instance · chip select,
  reset, LED, any GPIO · which channel goes to which connector · gates and
  op-amp units · elements of a resistor network · parallel switches · contacts of an own connector
  while the far end is not built · **rotation** and side of a part · polarity
  or swapped pairs, only where the data sheet says so.
- [ ] Traps, checked for each FREE line: a line that must not move (read at
  boot) · pins of one peripheral that must stay in
  one group · supply domain and input tolerance · interrupt or wake capability,
  two inputs on one interrupt line · analog or drive strength · state in reset ·
  the driver knows the instance · two free functions that want the same pin.
- [ ] **Choose now, before the placement is judged**: order around the chip
  counts, not distance. Contacts in the order of the pins, supplies still next
  to GND, each large part in its four rotations.
  `pin_options.py docs/pin-options.json docs/area.json --nets <file>` measures it
  without a board: positions from the placement study, nets from
  `make_expect.py` or `{"U1": {"1": "SDA"}}` by hand for the large parts.

## Gate 2: placement study (G2-12, G2-13)

- [ ] `area_check.py docs/area.json --svg …`: **every** line of the parts
  list, courtyards of the real footprints, keep-outs with side and source,
  each short connection within its limit, THT pins against the bottom.
  Read "NOT CHECKED" and the list of parts without pins in its output.
- [ ] Heights over **both** faces, per area where parts lie over each other
  (`height`, `tail` in area.json; pins lift what lies on them), against what the
  owner was told at gate 1.
- [ ] **A fill percentage proves room, not routing.** Declare the tight
  places as `channels` and name the hardest connections of the profile (longest bus,
  largest current, smallest signal, converter loops); trial-route these before
  the parts are frozen.
- [ ] Every pitch below 0.5 mm and every ball array: escape drawn once.
- [ ] A part changed: run the sketch again; parts in notes, list and sketch are the same.
- [ ] Every check of a project script has a case that must fail.
