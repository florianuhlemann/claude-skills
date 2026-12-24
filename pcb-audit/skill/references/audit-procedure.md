# Audit procedure, gate by gate

What to check at each gate, against which document, with which script.
Every item that fails becomes a finding with evidence
(`findings-template.md`); every item not checked is listed under "Not
checked" with the reason. Paths are those of a project that follows the
pcb-design structure; on another project, find the equivalent file or
record the gap.

The lists below do not know your board. What this kind of board needs beyond
them comes from the questions of the constraint register and from your own
profile and risk list; `field-notes.md` helps where a trigger fits.

## Contents

- Two tiers · Inputs and coverage
- Your own view first: profile, risks, expected demands
- Judging the constraint register: complete, then met
- Premises, provenance, negative controls
- Sign-off sweep · Scope: what the owner takes out or changes
- Gate 1 requirements · Gate 2 architecture and parts (each with its list of checks) · Gate 3 datasheets and calculations
- Gate 4 schematic · Gate 5 library and 3D · Gate 6 layout · Gate 7 production · Gate 8 response and retrospective
- Independent audit before the first order tag
- Script findings and waivers · Closing an audit
- Fab facts used here, with date
- Severity, "when" and status guide

## Two tiers: with and without kicad-cli

An auditor working in a sandbox (the Claude app, a reviewer's laptop)
usually has no KiCad; the designer has. Both are full audits. Tier A is
the files themselves and is always run; Tier B adds what only KiCad can
recompute. `bash scripts/preflight.sh` prints the tier.

| Check | Tier A: files, always | Tier B: with kicad-cli, in addition |
|---|---|---|
| Netlist | shipped export (date against the `.kicad_sch` files) compared with the board: `pcb_nets.py <pcb> --netlist <net>`; no export shipped: `pcb_nets.py <pcb> --write-net build/pcb.kicad_net` and audit that (the board as built; schematic = board is then not provable, say so) | fresh export from the schematic, then the same parity run against it |
| ERC | shipped report read: date, severity settings, errors and warnings; taken as given | re-run, compared with the shipped report |
| DRC | shipped report read (date, rules file, exclusions); parity from `pcb_nets.py`; fab minimums from `board_stats.py` (narrowest track per class, via and drill table); clearance itself taken as given | re-run with the project rules and schematic parity through `drc_gate.py` |
| Fab files | `check_fab_files.py` on the shipped gerbers/drills (folder or `gerbers.zip`), `--board` and `--size` | same; a fresh export does not replace the files that will be ordered |
| Documents, register, rails, copper and lengths, changes, cost, BOM and CPL | the scripts of `scripts/README.md` read the files | same, on the fresh netlist |
| Live parts data | JLC/LCSC pages when reachable; otherwise the project's dated table, named as taken as given | same |

The report's "Checks run" names the tier and, for each item taken as
given, what it was and its date: shipped ERC/DRC reports, live stock not
reachable, physical checks not possible (part in hand, render review).

Tier B exports (never reuse the designer's copies without checking their
date against the source files):

```
source scripts/kicad_env.sh
"$KICAD_CLI" sch erc --severity-all --format json -o build/erc.json hardware/<board>.kicad_sch
"$KICAD_CLI" sch export netlist -o build/net.kicad_net hardware/<board>.kicad_sch
"$KICAD_CLI" pcb drc --severity-all --schematic-parity --format json -o build/drc.json hardware/<board>.kicad_pcb
```

Flag spelling differs between KiCad releases: `kicad-cli <cmd> --help`.

## Inputs and coverage

| Input | Used at gate | If missing |
|---|---|---|
| `docs/requirements.md` (parameter block, must/should/could, mechanical inputs, single-fault table) | 1, all | reduced: requirements taken from the user in the audit request, stated in the report |
| `docs/constraints.csv` and the table "asked" in `docs/design-notes.md` | 2–8 | an older project: write the demands you derive yourself into `build/constraints.csv` and pass it with `--constraints`; missing register = one finding, not one per row |
| `docs/design-notes.md`, `docs/calculations.md` (C-nn), `docs/key-values.md` | 2–8 | reduced: claims checked against the board only, no traceability check |
| `docs/parts/<mpn>.md`, `docs/datasheets/` | 3, 4 | reduced: datasheets fetched by the auditor, list which |
| `docs/netlist-expect.json` (+ `scripts/netlist_checks.py`) | 4 | reduced: auditor writes a pin map for the ICs it audits, from the datasheets, and says so |
| `docs/rails-expect.json` (Vref and window per regulator, from `docs/parts/`) | 2, 3, 4 | reduced: `check_rails.py --discover` lists the dividers; the auditor recomputes each by hand from the datasheet and says so |
| `hardware/waivers.txt` | 4–7 | none needed: every script finding is then open until answered |
| netlist export (`*.kicad_net`, in the package or `build/`) | 4, 6 | Tier A: `pcb_nets.py --write-net`; parity not provable, say so |
| `hardware/*.kicad_sch`, `*.kicad_pcb`, `*.kicad_pro`, `.kicad_dru` | 4–7 | no schematic/board audit possible: stop and ask |
| `hardware/drc-allowlist.txt` | 6, 7 | every DRC warning becomes a finding until justified |
| review documents (`docs/review/`, layout and lint tables, earlier `docs/audits/`) | sweep, 6–8 | nothing to sweep; record it |
| `lib/` (manifest, footprints, 3D) | 5 | footprints checked as placed on the board |
| `production/rev<X>/` (gerbers, drill, bom, cpl, pdf, step, erc/drc reports), `production/README.md` | 7 | gate 7 limited to what the user supplies |
| git history and tags | 7, 8 | revision parity checked from title blocks and silk only |

**Full coverage** means every row present. Otherwise the report header
says "reduced coverage", lists the missing rows and what was done instead.
Never fill a gap from memory or from what the design "probably" does.

## Your own view first

You will audit boards of a kind that nobody here has built. A reviewer who
reads the designer's list first checks that list and misses what it lacks. So,
**before opening the designer's profile, risks, register or notes**, read only
what the owner asked for and what the board connects to, and write down:

1. **Profile**, one line each with a number or "unknown": energy (sources,
   stores, highest voltage and current, what can hurt or burn) · signals
   (fastest edge, smallest signal with its allowed error, highest node
   impedance, strongest disturber) · links to the outside · mechanics ·
   surroundings the owner states · life (update, repair, test) · unknowns.
2. **Three to five statements that kill the project if they are false**, each
   with the cheapest test that could refute it.
3. **The demands you expect** from the questions
   (`check_constraints.py --questions`), for the nets, parts and board
   properties that the profile makes critical: what limit, from which relation,
   data sheet page or standard. Ten good ones are enough.

Put it into `docs/audits/evidence/` with date and time, then compare:

| Comparison | Result |
|---|---|
| A demand of yours that the register lacks | **the most valuable finding there is**: severity by what happens if it is not met |
| A killing risk of yours that the designer does not name, or names without a test | `major`; `blocker` by the severity guide |
| A demand of the designer that you did not have | check its source, learn from it |
| Same demand, other number | recompute both; the wrong one gets the finding |
| A field that neither of you knows | say so: which quantity governs, which source was opened, what stays unproven, and who could judge it |

Mains, medical, explosive atmospheres, protection of people and radio approval
need a qualified person or a certified test. The audit then states what it
checked and does **not** call the board safe or compliant; a project that
claims so without that test gets a `blocker`.

## Judging the constraint register

`check_constraints.py --gate <N>` (in `gate_summary.py` from gate 2 on) reads
`docs/constraints.csv` and the table "asked". In this order:

1. **Is the derivation complete?** Every net or its class, every active part
   and the board were asked every question; each answer is a K-nn or "none,
   because ...". The script finds what was not asked. You read what it cannot
   judge: is a "none" true, does a group hide a net that differs (one pair in
   "signals" faster than the rest), what was left out as passive or unclassified?
2. **Is each demand the right one?** Source opened, number recomputed through
   its relation, worst direction, unit. An assumption is judged by what changes
   if it is wrong.
3. **Can its check fail?** It measures this quantity, on this object, with this
   limit, and was seen failing once. A measurement is judged like G2-20.
4. **Is it met on this revision?** Repeat the check of every row due at this
   gate; evidence of an earlier revision counts as a stale sign-off.
5. **Was it carried through?** Net classes, `.kicad_dru`, rails expectation, pin
   options and script limits hold the register's number. Layer count, stack-up,
   finish and service follow from rows; a default nobody derived is a finding
   when a row contradicts it.

**Method gap.** Ask of every finding, yours included: which question would have
found it? Name its key in the column "Rule / requirement". If none would, write
the missing question on the line "Method gap" of the report. The next kind of
trap then improves the questions instead of lengthening a list of traps.

## Premises, provenance, negative controls

- **Check each premise against the board before writing a finding**: fab
  minimum, data sheet drawing, neck in a fill, pin function. Quote the source
  (the fab's page of today, the fitted part's data sheet, the board file). A
  wrong premise costs the designer a round.
- **Provenance:** expectations come from data sheets, never from a generator
  or from the schematic itself; a file written from the schematic checks nothing.
- **Read the original again.** An expectation made from the designer's documents
  passes his reading errors with zero failures. For every part whose misreading
  kills a function (supplies, resets, straps, clocks, thresholds, protection,
  contacts of connectors and switches) open the maker's pages yourself, drawings
  as pictures, and list these parts in the report row "Originals read again".
- **Audit what gets built**: board file, gerbers, drills, BOM, CPL. When a
  generator wrote them, its table is intent, not product.
- **Verify the verifier:** each script's `--self-test`, and one negative
  control on the real project (`audit_netlist.py --corrupt`, or one planted
  fault in a copy). A check never seen failing is no evidence. Read the
  designer's own scripts for what they skip.
- **A script's limits and names are assumptions too.** The check scripts print the
  limits they used and what they did not recognise (ground nets, capacitors,
  supply pins, thresholds). A limit that the register gives another value, or a
  net class the script did not know, means: run it again with the right option.
- **Recalculated means calculated.** Do the sum first. The line carries the
  result and the formula with its numbers, or the file that produced it.
- **Lint lists are read item by item**; one blanket sentence is a finding.
- **Evidence has ranks**, for every claim and not only for parts (table in
  G2-03). Measurements beat drawings, drawings beat memory.

## Sign-off sweep

Before the gate checks, list every claim the project makes
about itself and re-measure it on the current files.

**Where to look:** `docs/review/` and layout reports (distance and loop
tables, deviation acceptances), `docs/calculations.md` rows marked ✓,
`docs/key-values.md`, `hardware/drc-allowlist.txt`, lint tables, earlier
audit reports and their response tables, CHANGELOG lines saying
"closed" or "fixed", `production/README.md` "verified" items.

**Scope first:** `diff_revisions.py <revision the claims were made on>
WORKTREE --markdown build/changes.md` lists what changed and which gates
re-run; a claim in an area the diff touches is re-measured first, and
`--pairs <claims.txt>` measures every claimed length in both revisions at
once. The diff narrows the order of work, not the sweep: a claim the diff
does not touch is still checked.

**Per sign-off:** what is claimed · the evidence behind it (which
revision, measured how) · the measurement now (tool and output) ·
verdict. A failed one goes to "Signed off as OK but not true on this
revision" with the original claim, the new number and where the claim
is repeated.

How a sign-off goes stale; ask each one all of these:

- Was the thing it measured changed since? (a re-route, a new part, a C-nn
  or K-nn whose input moved)
- Was the right quantity measured? (routed copper, not air; the worst case,
  not the nominal value)
- Was the check run again after `closed`, or only the text changed?
- Is the reason one for this item, or a template sentence?
- Is the conclusion right but its number wrong? It stands, and the number is
  corrected so that nobody designs around it.

**Justification diversity.** Count distinct justification strings
against rows in every allowlist and lint table; a handful of sentences
over a hundred rows is class waving, a finding unless the project says
once, by class, why the lint does not apply and changes the lint:

```
sed -n 's/.* # //p' hardware/drc-allowlist.txt | sort | uniq -c | sort -rn | head
awk -F'|' 'NF > 3 { print $(NF-1) }' docs/review/<lint-table>.md | sort | uniq -c | sort -rn | head
```

**Cross-document numbers.** The same quantity stated in several
documents (board size, a margin, a drop, a loop length, a current
budget) must agree. Reading task: list each quantity with every place
it appears and its value there; a mismatch is a finding on every copy
but the one that is measured. `lint_stale_values.py` sees only
key-values entries.

## Scope: what the owner takes out or changes

- Findings are about this order. Something the owner put out of scope is
  not a finding, at any severity; it is one line under "Not checked" with
  the owner's words and date. What stays in scope is this board's side of
  the shared interface.
- The owner changes something **during the audit**: write date, words and
  consequence into the header row "Scope changes" and sort the work done:

| Work done so far | What happens to it |
|---|---|
| findings on the part or circuit that goes | dropped; one line under "Not checked" ("changed by the owner on <date>, not audited further") |
| findings on what stays | stay, unchanged |
| findings that also hold for the replacement (temperature, height, edge distance) | reworded as a condition on the new part |
| results that depended on it (area, budget, cost, timing) | reopened: the old result no longer describes the board |

- A message from the owner overrules the document; a document that still
  says the old thing is a `docs` finding only after the designer had a
  chance to change it. Only the owner's own words change the scope, not the
  designer's summary of them.

## Gate 1 — requirements

Against: the owner's words, `docs/requirements.md`, concept documents. Every
row is answered in the report's section "Gate checks" (`check_gate_docs.py
--gate 1 --list` prints the table to paste). The designer runs
`check_gate_docs.py --gate <1|2> --project . --documents` before handover; it
leaves out the audit answers.

| ID | Question | Not needed when |
|---|---|---|
| G1-01 | Is every parameter stated with its source, and what does each assumption or open row change? | |
| G1-02 | Is every order of the owner in must/should/could, unbent, and do the requirements agree with each other? | |
| G1-03 | Are the mechanical inputs fixed: outline, heights with their reference face and tolerance, underside, edges, mating parts? | |
| G1-04 | Does the single-fault table cover every path that carries energy and every supply that leaves the board? | |
| G1-05 | Does the right protection act first at the real source current? | no two protections in series or on one supply |
| G1-06 | Is the total loss stated in watts, and does nothing rest on an assumed temperature of surroundings, case or airflow? | |
| G1-07 | What happens with the wrong supply: next higher common voltage, reversed, plugged live? | |
| G1-08 | Do the numbers in the concept hold when recomputed? | no number is given |
| G1-09 | What is out of scope, and by whose word? | |
| G1-10 | Does the board profile agree with the one you wrote before reading it, unknown fields included? | |
| G1-11 | Are these the statements that kill the project if false, and is each tested before anything is built on it? | |
| G1-12 | What does the user read or see when it fails: input out of range each way, sensor dead or unplugged, supply low, fault inside? | nobody reads or relies on an output |
| G1-13 | How does the builder prove on the finished device that it does its main job, not only that it has no faults? | |

- **G1-01, parameter block:** each value stated, none "TBD". `operating_range`
  and `calc_ambient` are results of gate 2 (G2-17); only a limit the owner
  named himself stands here, with date.
- **An open question is judged by what it changes.** What would be different
  with the other answer?
  - A part type, the outline or an interface: `major`, `before ordering`,
    with the question the owner has to answer. The far end of a connector, a
    height limit without its reference face and the supply always belong here.
  - Other values only: acceptable, no finding, when the consequence and the
    gate that closes it are written down; `minor`, `docs`, when they are not.
  - Nothing: not a finding.
  - A risk the designer proposes to accept is an open question until the owner's
    answer stands there with its date.
- **G1-02:** compare with the owner's own words, not with the designer's
  summary of them. Where one word leaves two circuits open (one indicator per
  channel or one in total), ask.
- **G1-03:** outline, holes, keep-outs, ports at edges, access, labels, each
  with its source; "provisional" is a `major`. A height without its reference
  face (which side of the board, springs and tolerance included) is open. Add up
  the stack over **both faces**, per area where parts lie over each other: body,
  leads through the board at their longest, insulation, board, body.
- **G1-04, single-fault table.** One row per path that carries or stores
  energy; the columns are the faults that this path can have: switch stuck on
  and stuck off, load shorted, load open, load feeding back, input reversed,
  clamp or fuse failed. Each cell names a consequence and either the
  protection with its number or an accepted risk; "accepted" is the owner's
  word. A dash is an empty cell: say why the fault cannot happen. A protection
  covers a fault only if the fault's current and energy lie on its curve: read
  the curve. Missing path, empty cell or a protection that does not cover its
  fault = `major` while this is paper, `blocker` when someone can be hurt.
- **G1-05:** a table per fault: source current · each protection in the path ·
  its time at that current · which one acts. The source current is what the
  supply really delivers into a short; not stated: ask, and give the current
  above which the result turns. One that must be soldered acting before one
  that recovers is `major`. A source in current limit may hold the fault below
  every trip point: then what else hangs on that rail, and for how long? Fuse,
  holder, switch and contact: rated for DC at this voltage, and can each break
  the highest current?
- **G1-06:** the sum in watts at full and at expected load, recomputed, as a
  fact for the owner. No verdict follows from it here; what air temperature each
  heat source stands is a result of gate 2 (G2-17). An assumed ambient, case or airflow is `major` when a part
  or the outline was chosen by it, otherwise `minor`, `docs`.
- **G1-08:** recompute every number; ask of each protection whether it
  protects and of each measurement whether the chosen parts can make it.
- **G1-10, G1-11:** see "Your own view first". A test that can only confirm is
  no test. An older project without profile or risk list: one `docs` finding,
  and your own list stands in for it.
- **G1-12, G1-13:** a failure that looks like a good reading is `major`,
  `blocker` when someone relies on it for safety. The proof of the main job is a
  test with the real input or load and an accept window, judged like G2-20.

## Gate 2 — architecture and parts

Against: `docs/design-notes.md` (block diagram, candidates, table "asked"),
`docs/constraints.csv`, `docs/interfaces.md`, the live JLC parts pages.

| ID | Question | Not needed when |
|---|---|---|
| G2-01 | Is every line of the parts list right today: number, stock, life cycle, category, assembly type, and does the cost name what comes from elsewhere? | |
| G2-02 | Does each "there is none" or "it cannot be done" survive a second search? | the project makes no such claim |
| G2-03 | How good is the evidence for each part without a data sheet of its own, and which gate closes it? | every part has its own data sheet |
| G2-04 | Do all rails stay in their windows and all converters in their ratings, worst case? | |
| G2-05 | Does every part and every port get the supply its data sheet allows? | |
| G2-06 | Is every used pin right: number, function, supply domain, none used twice? | no part whose pins have a choice of functions |
| G2-07 | Is every controlled node in a safe state before anything controls it, and can the board be brought back when its memory is wrong? | nothing is switched, configured or programmed |
| G2-08 | Is the order of the rails and of any reset or enable right at power-up, power-down and after a short dip? | one rail, no sequence asked by any part |
| G2-09 | Is every relation in time between signals met at both ends, and does every clock reach every pin that needs it? | no signals with a relation in time |
| G2-10 | Can each side of every interface play its role, with the other side off too? | no interface between two active parts |
| G2-11 | What meets what when a connector is mirrored, one contact off, fed by the wrong plug or plugged while running? | nothing is plugged |
| G2-12 | Is there a placement sketch, and does it show the real board? | |
| G2-13 | Can every pad be reached with the fab's track, gap and via limits? | one track with its gaps fits between the pads of every part |
| G2-14 | Do parts list, notes and sketch name the same parts and values? | |
| G2-15 | Does the interface document tell the other side all limits, and is each pin that leaves the board protected? | no pin leaves the board |
| G2-16 | Is the board inside today's limits of the chosen fab and assembly service? | |
| G2-17 | Is the board's temperature range the result of its parts and heat sources, each limit from its data sheet? | |
| G2-18 | Is every connection marked fixed with a reason or free with its allowed alternatives, and was the freedom used? | no part or connector can be wired another way |
| G2-19 | Does the constraint register hold every demand you expect, and are its layer count, stack-up and service derived? | |
| G2-20 | Can each measurement that closes a claim really decide it: range, load on the node, accuracy, access? | no claim is closed by a measurement |

**G2-01 parts, live.** Do not copy the designer's table. Per line: the
number exists and is the named part (MPN, package); stock ≥ `quantity` ×
count + attrition; category (Basic / Preferred / Extended, Extended with a
written reason); assembly type (one standard-only part moves the whole
board to standard PCBA); life cycle (active, not for new designs, last order).
Parts the assembler does not supply: source, price and who fits them, in the
cost too. Record date and values seen; a type code is
checked once against a part page before it is trusted. UI and display
parts: JLC-placeable or a costed hand plan. Write no second client:

```
python3 scripts/bom_cost.py docs/parts.csv --live --qty 2     # columns ref or role, lcsc, qty; --qty = `quantity`
python3 -I scripts/jlc_search.py C123 C456                      # single lines: MPN, package, stock, category, assembly
```

The first gives category, stock with attrition, assembly type, fees and
part cost; it does not compare the MPN, so read the names with the second.
Assembly reads `eco+std` or `STD-ONLY`. When JLC cannot be read the gate stays
INCOMPLETE: answer `open: <reason>` and name the project's dated table as taken
as given. No `docs/parts.csv`: write one into `build/` and pass it with
`--parts`. An unaccepted standard-only part is `major`, an Extended passive
without a reason or an unanswered merge suggestion usually `minor`.

**G2-02 negative claims.** "No such part exists", "none fits", "not
possible" closes a door for the whole design, so it needs more evidence than a
choice does:

1. Which field was read, and in which source?
2. How many candidates were there, and in how many was that field empty?
   Empty is not "does not fit": every empty one is unchecked.
3. Repeat it a second way: another source, another search word, the function
   instead of the package. Open the candidates with an empty field that fit
   otherwise.

`jlc_search.py "<word>" --all --min-stock <n> --economic --where
"<Field><=<value>"` reads the field from each part's detail record and prints how
many candidates had no value; `--unknown` lists them. "read N of M" below M means
the search was not complete. It is one way of the two. A claim with unchecked
candidates becomes "none among the n checked, m not checked"; `major` if a part,
a must requirement or the case depends on it. "Impossible" needs a bound that is
calculated or a rule that is quoted.

**G2-03 parts without their own data sheet.** Rank what there is:

| Rank | Evidence | Closes |
|---|---|---|
| 1 | Data sheet or pin table of the maker for this order code | everything it states |
| 2 | Written answer of the maker or distributor naming the order code | what it states |
| 3 | Measurement on the part in hand (method written down) | what was measured |
| 4 | Published schematic of a board that was built and runs with this order code, compared pin by pin by the auditor | the pins and supply voltages compared, nothing else |
| 5 | Source code naming the chip (boot loader, kernel) | that it is supported; not the pins |
| 6 | Data sheet of a sibling part plus a statement that both are the same (forum, shop, "pin compatible") | nothing: this is an assumption |

Count what was compared ("45 of 128 pins"), and name the rest. Ranks 5 and
6 alone are `major` at gates 2 and 3 with the evidence that would close
them. Rank 4 closes the pins that are connected on that board, no others.
Before gate 4 passes, every used pin and every supply voltage needs rank 1
to 4; otherwise `blocker` there, with one exception: an open **signal** pin
may stay as a residual risk (answer `decided`) if the document names the
pin, says what a mistake costs (this interface or the whole board), and the
owner accepted it in writing. Supply, ground, strap, clock and reset pins
can never be closed that way: a mistake there costs the board. Limits taken
from a sibling part become a measurement on the first board. The same ranks hold
for every other claim: clause of the standard, written answer, measurement,
something built that runs, secondary text, memory.

**G2-04 rails.** `check_rails.py --values --expect docs/rails-expect.json`
takes the planned dividers from `"rt"` and `"rb"` in each check; no
netlist is needed. The window is the narrowest of all parts on the rail,
with the page. A cure ("better resistors") is computed too: the script
prints which ratio fits. A threshold has two: trip **and** release, each inside
its window (`rising`, `falling`). A regulator at light load: does its output
leave the reference's tolerance (`load_reg_pct`, page)? Then the current sum per rail against converter,
inductor and fuse, with input current at the lowest supply voltage, drops
counted; every consumer of the block diagram is in the sum.

**G2-05 supply windows.** Each part's operating range against the worst case of
its rail from G2-04, over temperature, not against the nominal; each port's
supply pin; and the absolute maximum of every pin whose neighbour lives on
another supply, also while one of the two is off.

**G2-06 pins.** From the data sheet of the fitted part, not from the
designer's table: number · function and where it is listed · supply domain ·
state in reset. Compare every row by script and plant two errors (wrong number,
wrong function) to see it fail. No pin twice, no combination the table forbids.

**G2-07 before and without control.** For every switched or configured node:
its level while the controller is off, in reset, unplugged, being programmed,
from all pulls and leakages of all connected parts. A node that can move, heat or
fire something must be off in each of these states. Anything read at reset:
level, and what it selects. Which parts keep running through a reset of the
controller, and do they drive one of these pins? A pull that only software sets:
is it needed before software runs? A way back with a corrupted memory that is
documented by the maker and reachable in the case.

**G2-08 sequence.** Order, ramp and spacing per data sheet against the enable and
reset times, each with minimum and maximum; an RC delay with the spread of the
threshold. Repeat it for a short dip of the input: which delays start again,
and which rail does the reset watch?

**G2-09 timing.** For each relation and both directions: sender's output delay
(min and max), track delays, receiver's set-up and hold, margin left. The same
holds for dead times and for a measurement that waits for something to settle.
Follow each clock from its source to **every** pin that needs it. A term on the
data sheet's front page proves nothing; the pin table does.

**G2-10 roles.** Each side can take the role the design gives it, the software
that will be used supports it (name the version or file), and swapped lines are
named from one side. With the other side off, unplugged or in reset: which end
holds each line, and does current flow into an unpowered part?

**G2-11 connectors.** `check_connector.py docs/interfaces.md` for contact
rows: mirrored n on N+1−n, skewed n on n+1. Supply on a signal or on another
supply is `major`, `blocker` once it is drawn; supply on GND is a short and needs a limit
that recovers (G1-05). Changing the order costs nothing now. Read the list of
contacts that the script took for signals and what it took from the document
(`Keyed: <reason>`, `Dir` SW for switch contacts): is that true in the drawing?
Which other plug fits the shell? Plugged while running: which contact makes
first, what inrush or arc follows?

**G2-12 placement sketch.** Always required; none is a `major`. Read what the
sketch's script tests and what it leaves out. It has to contain:

- every line of the parts list, with the count; missing parts are named
- courtyards, not bodies, from the footprint that will be used, and the
  assembly's spacing between them
- keep-outs with name, side of the board and source (case, connector
  drawing, antenna); one side's keep-out is not the other's
- plugs, cards and cables in their fitted position, edge distances

A fill percentage or "all parts fit" proves room, not routing. Name the
tightest places from the register (width, number of connections through it,
the smallest loop, the most sensitive node) and ask for a trial routing of
these before the parts are frozen. A sketch made before a part changed counts
for nothing.

**G2-13 reach of every pad.** From geometry and the fab's numbers of today: one
track between two pads needs track + 2 × gap; hole edge and pad edge of every
via against **every** pad, unused ones included. No open hole in or touching a
solder pad.

**G2-14:** go from the notes to the list and back; every value named in
the notes, the sketch or a data sheet circuit (feedback, load, reference
and supply parts) has a line.

**G2-15:** per contact the voltage range, the current, the drive strength,
the highest input voltage also with this board off, and which side has the
pull. Pins that go off the board have ESD and series parts or a reason.

**G2-16:** fab and assembly pages read today: layers, sides, quantity,
size, pitch, hole to copper, edge distance, finish per thickness, outline
shape. Two pages that disagree are both quoted; not stated: a question to
the fab, not a finding.

**G2-17 temperature range.** Only from data sheets, part by part; no
**assumed** surroundings, case or airflow, by the designer or by you.

1. List every fitted part, hand-fitted ones too: minimum, maximum, page, and
   the **kind** of rating: ambient (Ta), case (Tc) or junction (Tj), with
   its condition (with or without heat sink, derated above which value).
2. Range = highest minimum … lowest maximum. Compute it yourself and compare
   it with `operating_range`; name the parts that set each end and the next
   step up. `calc_ambient` is the upper end, used only where a data sheet
   formula needs an ambient (junction temperature, derating).
3. A Tj rating is no ambient limit: the part is calculated at
   `calc_ambient`; if it fails there, it belongs below the common limit.
4. All parts should share one upper limit. For each part below it a
   replacement with the same function is named, or it sets the limit.
5. Every heat source gives a **result**, one more row of the range:
   T_air,max = T_limit − P · R_th(chain), a curve with its fold-back where the
   power varies. Recompute it: worst P, each link of the chain with page and
   condition (copper, sink, interface), heat of neighbours in P. A row below
   the parts' range sets the range.

`bom_cost.py docs/parts.csv --live` prints range, limiting parts and open
values from the `temp` column and JLC's record. JLC's value is a hint
without kind or page: check the limiting parts and every part near them in
the data sheet. Findings: no rating stated anywhere, `major` (closed by a
data sheet or another part); a stated range the parts do not carry, or an
owner's limit outside it, `major`; a part below the common limit without a
word about it, `minor`.

**G2-18 freedom of connection.** Parts can often be connected in more than
one way, and that solves what moving them does not. Every function carries
FIXED (reason) or FREE (allowed pins or groups, page), in the pin table and
in `docs/pin-options.json`: pins with a choice, equal units in one package,
contacts of an own connector whose far end is not built, rotation or side of a
part, polarity where the data sheet allows it.

- FIXED without a reason, or a function in no list: `minor`; `major` when a
  tight place (G2-12) depends on it.
- An allowed alternative the data sheet does not support: `major`, since
  the swap comes later, unseen. Check every FREE entry against the function
  table: supply domain and input tolerance, special capability, state in reset,
  anything that reads this very pin, two functions wanting the same one.
- Not used: rotations, contact order and pin choice are compared once, with
  numbers, before the placement is judged. The output of pcb-design's
  `pin_options.py` is enough if it belongs to this sketch and this file;
  crossings are a hint, not a proof that it can be routed.

**G2-19 register.** "Judging the constraint register", steps 1 to 3 and 5. From
this gate on every active part has been asked; rows may still be open for a
later gate. A register without a demand you expect: `major`. No register in a project from before it
existed: one `minor`, and your own demands take its place.

**G2-20 measurements.** Every test that shall close a claim: acceptance tests,
`gated` rows, answers to the question `test`, "measured on the first board". For
each one: range and resolution · **what the instrument does to the node** (its
input resistance against the node's source resistance, its capacitance, its
voltage drop in series: compute the reading with it connected) · accuracy against
the distance to the accept limit · a point to reach it, safely · the state in
which the fault would show. One that cannot decide is `major`, as the claim stays
open. Name the judged ones in the row "Acceptance measurements".

## Gate 3 — datasheets and calculations

Against: `docs/parts/<mpn>.md`, `docs/datasheets/`, `docs/calculations.md`,
the register rows due here.

- Every claim in a parts summary traced to a page (`pdftotext -layout <pdf> -
  | grep -n`, or page by page) of the **fitted vendor's** data sheet; a family
  sheet stands only for what it states for the ordered variant.
- **Datasheet condition, not just the number.** For every figure a calculation
  uses, ask: same copper, area and layers? same mode, class, voltage and
  temperature? this vendor? minimum, typical or maximum, and does the worst case
  set the margin? junction, case or ambient? unit?
- **Each part's ten questions** (`check_constraints.py --questions`) are
  answered with a value and page or "none, because". Look hardest where the
  profile is hard, and where the data sheet contradicts itself: which statement
  wins and why.
- **Parts without a function in the block diagram** have an entry with page too:
  connectors, switches, magnetics, crystals, fuses. **Which contact does each
  switch or detect contact close to**, open or closed at rest, and what sits
  there on this board? Read it in the drawing; the word "detect" says neither.
- Spot-recompute every C-nn that a protection, a rating or a key value depends
  on, with the values actually in the netlist, errors with their signs.
- **What exists at this gate** is checked by `gate_summary.py --gate 3`: planned
  dividers, an entry per part, a result per C-nn, no empty absolute-maximum cell.
- **Rail and threshold dividers:** `check_rails.py --values`, at gate 4 on the
  netlist with `--discover --corrupt`. Vref (min/typ/max with page) and window in
  `docs/rails-expect.json` are checked against data sheet and requirement; the
  worst case over every corner must sit inside. `RAIL-BORDER` is a nominal that
  passes and a worst case that does not; every `RAIL-UNVERIFIED` divider and
  every divider the script lists without knowing the pin name is explained.
- `docs/key-values.md` lists each value used in more than one place, with its C-nn.

## Gate 4 — schematic

Against: `docs/parts/`, `docs/netlist-expect.json`, reference circuits, the
single-fault table, the register. From here on the real nets are compared with
it: `check_constraints.py` lists every net that nobody asked.

1. **ERC** zero errors; every warning justified in writing. Tier A: the
   shipped report, its date against the schematic files, taken as given.
2. **Netlist pin by pin:** `audit_netlist.py build/net.kicad_net`
   (expectations from `docs/parts/`, provenance checked), then `--corrupt`
   once: it must report "corruption detected". Tier A without an export: the same
   on `pcb_nets.py --write-net` output. Remaining pins by hand against the
   reference circuit and the register. Then `check_rails.py` on the same
   netlist. Every function sits on its FIXED pin or on an allowed one of
   `docs/pin-options.json`.
3. **Loss per part:** V²/R or I²R in the worst held state against the package
   rating derated at `calc_ambient`. **Each indicator in the fault it exists
   for**, with real forward voltage and gain. Equal parts in parallel: what
   makes them share?
4. **Capacitors at supply pins:** `check_decoupling.py build/net.kicad_net
   --findings build/findings/decoupling.json` (no board yet: D1–D3). Every cap on
   a supply net carries `Decouples`; each supply pin has its cap or a data
   sheet reason for sharing. Read which parts have no supply pin in their symbol.
5. **Undriven states** (question `driver`): with the controller off, in reset and
   unplugged, the level of every node from all pulls and leakages on it, reset
   pulls included, against V_IL/V_IH or the switch's threshold. One that lands in
   a valid level by accident is a finding of the board even if firmware can cure it
   (status `firmware`, with the line in the firmware notes). `firmware` cannot
   answer a level that is needed before firmware runs.
6. **Misplug** (question `handling`), every connector a person plugs: one
   position off, reversed, another plug that fits, the standard cable of the tool
   used on it, plugged live. What meets what, and is anything damaged?
7. **Scenario walk-through.** Every single-fault row and every requirement
   scenario (power-up, normal use, each fault, power loss, reverse connection,
   the load feeding back) through the circuit with the values in the netlist;
   one table: scenario · path · result with numbers · OK or finding ID.
8. Part fields complete (LCSC, MPN, manufacturer, category with date, assembly
   type, stock, value/tolerance/rating/dielectric/package, `Fit`); a part whose
   choice depends on one vendor's behaviour is marked no-substitute.
9. Deviations from the reference circuit listed (pin, reference value, actual,
   reason); safety argument and equal channels re-run if a value changed;
   placeholders recomputed.
10. In a rework, the schematic is its own gate before layout changes are looked at.
11. **Cost:** `bom_cost.py build/net.kicad_net`, again on the release
    candidate (gate 7); severities as in G2-01.

## Gate 5 — library and 3D

Against: data sheet land patterns and drawings, the parts in hand.

- Project library only: every symbol and footprint on the board resolves to
  `lib/` (or the project's own library), not to a global library.
- Per footprint: pad size, pitch, courtyard against the data sheet's land
  pattern, source named; pin-1 mark at pad 1; polarity mark at the right end; no
  silk between pads.
- 3D model present and aligned (pins on pads, outline on F.Fab, height); one
  that disagrees with the data sheet stays open, "cosmetic" closes nothing.
- **Hand-fitted and mating parts measured in hand**; gender confirmed on the real
  counterpart; heat reliefs on hand-soldered pads.
- **Hole tolerance stack, every THT hole** (`board_stats.py` drill table):

  | Ref | Pin max (diagonal for square pins) | Drill | Finished min…max at the fab's tolerance | Vendor hole window | Clearance min…max per side | Verdict |
  |---|---|---|---|---|---|---|

  Finished minimum ≥ pin maximum + insertion clearance (house default 0.1 mm by
  hand, 0.2–0.3 mm by machine); press-fit and retention pins stay inside the
  vendor's window at both ends. Each variant is checked against its own drawing;
  one drill table shared by variants is a finding.
- CPL rotation of each fab-placed part measured from the fab's footprint and
  recorded as "measured"; polarised parts without a row are a finding.

## Gate 6 — layout

Against: the board file, the register, `docs/calculations.md`, the mechanical inputs.

0. **Freedom used first.** More vias, layers, finer rules or a longer detour are
   accepted after rotation, side, pin choice and contact order were tried within
   G2-18: `pin_options.py` on this board shows no VIOLATION, its proposal is taken
   or declined with a reason. Otherwise `minor`; `major` when it costs money.
   **After a swap** seven places agree: schematic, netlist, board
   (`pcb_nets.py --netlist`), pin table, `interfaces.md` (`check_connector.py`
   again), `pin-options.json`, firmware notes. One with the old pin is a `major`,
   a swap made only on the board a `blocker`.
1. **DRC.** Tier B: project `.kicad_dru`, schematic parity on, `drc_gate.py
   build/drc.json hardware/drc-allowlist.txt` must pass; kicad-cli 10 ignores DRC
   exclusions stored in the project, so a clean GUI DRC is no evidence. Tier A:
   the shipped report with its date and rules, `pcb_nets.py --netlist` for parity,
   `board_stats.py` for track, via and drill minimums against the fab. Read each
   allowlist justification. **Do the rules hold the register's numbers?** A clean
   DRC against defaults proves the defaults.
2. **Pad exits** (`check_entry_angles.py`) and **track geometry**
   (`check_track_geometry.py`): house taste for looks and solderability, not
   physics. Each item is justified or a `minor`; a register row wins over both.
3. **Routed copper for every length claim.** `net_path.py <pcb> A B`, or `--pairs`
   with the claimed numbers. Which paths: those a data sheet or a register row
   limits (`layout`, `edge`, `disturbs`, `error`, `timing`). A straight-line
   number is a finding when the copper is longer or passes vias; "through the
   plane" means pin > via > plane.
4. **Capacitors at the pins:** `check_decoupling.py build/net.kicad_net
   hardware/<board>.kicad_pcb --constraints docs/constraints.csv` (D4–D7). The
   allowed distance follows from the part's question `needs` (ΔV·Δt/ΔI gives an
   inductance, about 1 nH per mm of loop without a plane below); without a row the
   script's default counts and that is stated.
5. **Resistance budget:** each power path from the real fills, pin fan-out and
   thermal reliefs included; the narrowest neck measured; against `calculations.md`.
6. **Return paths** (question `return`): `board_stats.py` for fill pieces, islands
   and unfilled zones. For each net that the profile makes critical: which copper
   carries the current back, and is it unbroken below the whole route, at each
   layer change and at the connector? Via pitch, plane count, fences and matched
   lengths are judged against the row that asks for them, with its number; a
   number nobody derived proves nothing in either direction.
7. **Mechanics and edges:** outline, holes, cut-outs and ports match the
   mechanical inputs; body and copper to edge by the ordered service (fab facts);
   silk revision = planned tag, text readable at the fab's minimum, test points
   labelled by function.
8. **Every row of the register due here** is measured again on this board file,
   whatever its question. Rows without a script are measured by hand, with the
   method named.

## Gate 7 — production

Against: `production/rev<X>/`, `production/README.md`, `CHANGELOG.md`, git
tags, the live fab pages.

- **Fab-file alignment** (`check_fab_files.py production/rev<X>/gerbers.zip
  --board hardware/<board>.kicad_pcb --size <W>x<H>`): concentric flash on both
  outer copper layers at every plated drill, holes inside the outline, outline =
  documented size, drill table = board. DRC cannot see export errors.
- ERC/DRC reports in the package are from the current files; `drc_gate.py` passes.
- **Stale values:** `lint_stale_values.py <project>` clean. **Claims pass:**
  `--claims`; each listed sentence traced to a K-nn, a C-nn or a measurement.
- Gate 6 items 2–4 and 8, cross-document numbers and justification diversity
  (sign-off sweep) again on the release candidate; the scenario walk-through of
  gate 4 too when a value or connection changed.
- **Register closed:** no open row; every `gated` row names place, method and
  accept limit for the first board, and the order in which it is powered up.
- **Revision parity:** silk revision = tag about to be set; title blocks,
  README, CHANGELOG and folder carry the same revision and date; the tag is new.
- **Audited = shipped:** `diff_revisions.py <audited> <candidate>
  --expect-no-changes-in electrical,mechanical,production` exits 0; any change
  re-opens the gates it names.
- **BOM/CPL:** every BOM designator appears in the CPL and vice versa (DNP,
  hand-fit and excluded parts accounted for); no designator ranges (`R1-R5`);
  LCSC on every JLC line; category, stock and assembly type live again;
  rotations checked in the fab's preview on order day.
- **DFM list** (evidence mostly from `board_stats.py`):

  | Item | Check |
  |---|---|
  | Surface finish | flat enough for the finest pitch, solderable for its storage time, allowed by the parts; the reason is written |
  | No-substitute parts | a design that relies on one vendor's limit or pinout says so in the BOM and README |
  | Mask dams | smallest pad gap minus twice the mask expansion against the fab's minimum dam |
  | Aux origin | inside the outline, on a corner; no negative CPL coordinates; gerbers, drills and CPL from the same origin |
  | Inside corners | sharp ones get the router bit's radius; case and nearby parts tolerate it |
  | Loose THT parts | placement confirmed by the quote, or the hand-solder fallback written down |
  | Holes under paste | tented, plugged, windowed paste, or accepted with X-ray |
  | Body-to-edge | parts closer than the fab's rule listed by ref for the DFM answer |
  | Completeness | gerber copper layers = board layers; drill files; STEP; hand-fit BOM and plan if needed |
  | Cost | `bom_cost.py <net> --pcb <board> --qty <quantity>`: no standard-only part unless accepted at gate 2; Extended lines with their reason; each suggestion taken or declined; README counts equal the script's |

## Gate 8 — audit response and retrospective

Against: the designer's response table, the board.

- A `decided` that accepts a risk carries the owner's words and date.
- Every finding ID answered: `closed` (fix in the files, check re-run),
  `decided`, `gated` (measurement, probe point or method, accept limit),
  `firmware`, or `declined with numbers`. A decline with numbers that
  refute the premise is a valid answer; the auditor checks the numbers,
  not the tone.
- Re-run the checks behind each `closed` item; an ID without an answer
  keeps the gate open. Cite earlier IDs with their report file name.
- Script findings: re-run the scripts with `--findings`; a closed item's
  fingerprint is gone (`diff_revisions.py` lists findings new, gone and
  unchanged between the two revisions). A fingerprint that is still there
  is not closed, whatever the response says.
- After release: `docs/retrospective.md` exists; lessons recorded.

## Independent audit before the first order tag

Run gates 4, 6 and 7 together on the release candidate before the first tag,
not after each tag.

## Script findings and waivers

`check_decoupling.py` and `check_rails.py` write schema `findings/1` into
`build/findings/`. A fingerprint from rule and anchors (parts, pins, named nets)
stays the same across revisions while the problem does. `findings_gate.py
build/findings/*.json --waivers hardware/waivers.txt` combines them:

| Rule | Behaviour |
|---|---|
| open finding at `--fail-on` (default `major`) | gate fails |
| waiver line `<fingerprint> \| <anchor> [\| rev=<rev>] # <justification>` | the finding is marked waived and stays in the list |
| waiver without justification, or a fingerprint waived twice | input error (exit 2) |
| waiver on a blocker | never accepted; the gate fails |
| waiver that matches no current finding | stale: fails; remove it or find out why the finding went away |
| waiver with an older or no `rev=` | listed as carried forward; `--strict` fails; re-confirmed in the report |

The designer writes the waiver file; the auditor reviews each new line against
its source and lists it under "Decisions reviewed and endorsed".

## Closing an audit: gate summary and report gate

0. Gates 1 and 2: fill "Gate checks" first (`check_gate_docs.py --gate <N>
   --list`); the summary reads the answers and is `INCOMPLETE` without them.
1. `gate_summary.py --gate <N>` (or without `--gate` for a stand-alone
   audit) runs every check that applies at the gate on the project and
   prints one table. Of each gate it asks only what exists then. `INCOMPLETE`
   means a required check could not run (input missing): record it under "Not
   checked" or supply the input. A missing register is one finding; do not repeat
   it in other rows;
   `WARN` lists are read item by item; `FAIL` items are findings or
   answered ones. Paste the table into "Checks run".
2. Write the report, then `check_report_sections.py
   docs/audits/gate<N>-<date>.md --findings build/findings/*.json
   --waivers hardware/waivers.txt`. The verdict is given only when it exits 0.

## Fab facts used here, with date

Read the page again on the day; these are starting points, not limits of physics.

| Fact (JLCPCB) | Value | Read |
|---|---|---|
| Finished plated hole against the drill value | about −0.08/+0.13 mm | capabilities page; date not recorded, read it before relying on it |
| Body or pad to board edge, Economic | more than 0.3 mm | FAQ part 2, item 14 (page of 2026-09-09) |
| Body to board edge, Standard | ≥ 2.5 mm | assembly terms §2.3 (page of 2026-12-08), which name no service |
| Finish and pitch | HASL is uneven: at 0.5 mm pitch and pads of 0.2–0.25 mm take ENIG or write the reason | house rule from it |
| Silk text | ≥ 1.0 mm high | house default, above the fab's minimum |

## Severity, "when" and status guide

| Severity | Use when | Examples |
|---|---|---|
| `blocker` | The board is lost, someone can be harmed, or a must-have function cannot be reached without a new spin | wrong supply pin wired; absolute maximum exceeded in a normal state; drills not on their pads; files that cannot be ordered |
| `major` | Likely defect, a must-have reached only by a detour (software, a rework by hand, a smaller range), or a rule broken with a consequence; answered before the next gate | a demand the register lacks; a limit of the register missed; a contact that software can poll instead; unjustified DRC warning; sign-off not true on this revision with a margin consequence |
| `minor` | Deviation without functional consequence | a house rule broken without a demand behind it; a stale number with no margin consequence |
| `note` | Observation, no action required | alternative part with better stock |

**Gates 1 to 3: nothing is built yet.** Severity says what happens if the
work simply goes on from here:

| State | Severity |
|---|---|
| Not proven, would scrap the board if wrong (pinout of a sibling part, assumed height, unconfirmed supply voltage), and a later gate closes it | `major`, `before ordering`; the finding names the evidence that closes it and that gate |
| The same, still not proven at the gate named, or nobody can name what would close it | `blocker` |
| Proven wrong on paper, and the next gate cures it cheaply (value, connection, another part, text) | `major`; if it is still wrong at gate 4, the definition above decides, not the repetition |
| Proven wrong, and no way of drawing the next gate reaches the must requirement (architecture, outline, a part everything hangs on) | `blocker` |
| Someone can be hurt | `blocker` at every gate |
| Either answer leaves the board as it is | not a finding |

The latest gate that can be named is 4 for pins, supplies and connector
orders, 5 for heights and footprints, 7 for anything else: after that it is
ordered. What only a built board can show (ripple, noise, a measured
temperature of a part) is `gated`
with its accept limit, not carried as "assumed".

Verdict per gate: any blocker → `FAIL`; majors or minors only → `PASS
with findings`; notes only or nothing → `PASS`.

**When** (one per finding, independent of severity):

| When | Meaning |
|---|---|
| `before ordering` | changes copper, a part or the order, or a measurement the order depends on |
| `this spin if cheap` | worth doing if the board is touched anyway; otherwise next revision with a check on the first board |
| `next revision` | accepted for this build, recorded for the next |
| `docs` | text, tables or numbers only |

**Status words** (designer's answer): `closed` · `decided` · `gated` ·
`firmware` · `declined with numbers`. A `gated` answer names the
measurement, the probe point or method, and the accept limit
("input spike at the regulator's VIN pin, probe on the pin with a short
ground spring, first full-load turn-off, accept ≤ the recommended
maximum"); "measure on board 1" alone is not an answer.
