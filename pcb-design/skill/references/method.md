# Method: from an unknown board to a checked list of demands

Loaded for every board. It says how to find out what the board demands, where
each number comes from, and what to do when there is none. What is derived here
wins over house defaults and domain notes.

## 1. Board profile (gate 1, `docs/requirements.md`)

One line per field, with numbers or "unknown". The last column decides which
questions of section 3 are worked out for every single net and part; the
others are asked per group.

| Field | State | Goes deep when |
|---|---|---|
| Energy | every source, every store (cell, capacitor, inductor, moving mass), highest voltage and current, **power dissipated on purpose**, what a fault can heat, move, burn or shock | a fault current or stored energy can do harm; a net leaves extra-low voltage (60 V DC, 30 V AC in IEC 62368-1; look up the standard that applies); a part is there to turn power into heat |
| Signals | fastest edge, smallest signal with its allowed error, highest node impedance, strongest disturber | a track is longer than the critical length (`edge`); the allowed error is below what the disturber couples in |
| Links outside | every connector, cable, antenna, what is at the far end, and whether it has its own supply or earth | always for its nets: `leaves`, `driver`, `voltage`; two far ends with their own grounds: `return` |
| Mechanics | outline, heights with reference face, fixings, forces, who mates what | anything stands at an edge, mates, or is fitted by hand |
| Surroundings | only what the owner states: temperature, moisture, vibration, standards | he states one; otherwise the parts set the range |
| Life | quantity, update, repair, test, first power-up, years | it cannot be opened or updated later |
| Failure as seen by the user | what does the product show or do when it fails; is a wrong but plausible result possible, and what does he do with it | he would act on it: `faults`, `test` |
| Unknown | what nobody has said, and the fields never done before | always: section 5 |

**A relative wish becomes a limit** ("not worse than", "as small as possible"):
reference value with its source, allowed share of it, who confirms it, one register row.

Then name the fields of `domain-notes.md` whose trigger fits, and the fields
that have no note. A field without a note is worked with section 5, not skipped.

## 2. Risk first

Write the three to five statements that kill the project if they are false,
each with the **cheapest test that could refute it**. Do these tests before
anything is built on the statement, whatever gate they belong to; repeat the
list when the architecture changes.

| Statement | If false | Cheapest refuting test | Result, date |
|---|---|---|---|
| (motor stage) the switch survives 2 s of stall on this copper | larger package, other cooling | transient thermal curve, ten minutes; then a stall on an evaluation board | |
| (small-signal amplifier) current noise · source resistance fits the noise budget | other input stage | one line of arithmetic | |

**The deciding property is in no data sheet** (a tolerance between two samples, a
drift, a behaviour of the owner's part): measure it first, on a sample, and
name now the fallback that would replace it, with what it costs.

A risk you propose stays an open question until the owner answers it; only
then it is `accepted by`, with date (`doc-templates.md`, "Open points").

A test that can only confirm is no test. "It fits", "it exists", "it is
supported" are such statements as soon as outline or main part hangs on them.

## 3. Derive the demands: the same questions to everything

The keys are the values of the column `question` in the register. Group what
is alike and ask the group. "Nothing critical here" is an answer too, with its
reason.

Asked of **every net** (nets of the same kind together, as a net class):

| Key | Question | The relation that makes it a number | No number to be had |
|---|---|---|---|
| `current` | Continuous, peak and for how long? | load data sheet; I_in = P_out / (η · V_in,min); copper: R = ρ·L/(w·t), drop I·R, loss I²·R, heating by IPC-2221 | take what the source or its fuse can deliver as the upper bound |
| `voltage` | Highest voltage to each neighbour, transients included? | clamp or ring voltage (L·di/dt); spacing from IPC-2221, for mains and safety from the standard's creepage tables | no clamp that limits it = an open fault, add one |
| `edge` | Fastest edge or highest frequency; does length matter? | long when length > t_rise · v / 6, v ≈ 150 mm/ns on FR4 (1 ns: 25 mm); then impedance, reference, termination | assume the fastest edge of that logic family, mark ASSUMPTION, measure on the first board |
| `error` | Allowed error; impedance and leakage it stands at the hottest point? Does the instrument that measures it change it? | error = ΣI_leak(T_max) · R_source + tolerance + noise √(4kTRB), each against its share of the budget; meter: R_in / (R_in + R_source) | ask which decision hangs on the value; its half step is the budget |
| `disturbs` | How strongly does it disturb others? | i = C·dv/dt into a neighbour, u = L·di/dt along a loop (about 1 nH per mm without a plane below) | rank nets by dv/dt and di/dt, keep the strongest and the most sensitive apart, measure |
| `driver` | Who drives it in every state: off, reset, unplugged, before firmware? A pull that only software switches on: is the net used before that? Which parts keep running while another one resets or dips, and what do they drive into it, straps included? | level = divider of all pulls and leakages against V_IL / V_IH | treat it as undriven: add a pull that wins, and compute that |
| `leaves` | Does it leave the board, and what can come back in, also when plugged in or out while running? | V_far = V_min − I · (R_fuse + R_contacts + 2 · R_cable); highest voltage of any wrong plug; ESD level by standard | take the highest voltage present in the system and the largest current of its source |
| `timing` | Relation in time to other nets? | margin = T − t_out,max − t_setup ± track delays; length tolerance = allowed skew · v | the interface standard; else copy the maker's evaluation board and say so |

Asked of **every part**:

| Key | Question | The relation that makes it a number | No number to be had |
|---|---|---|---|
| `supply` | Is its window inside the rail in every corner? | V_rail min…max over reference, resistors, drift **and load regulation, light load too**, against recommended min…max | not stated = not usable, or measured and accepted by the owner |
| `absmax` | Every pin below its absolute maximum in every supply state? | pin voltage and current with each source alone, both, highest input, start-up, neighbour in reset | add series resistance or a clamp that makes the number |
| `heat` | Does the junction stay below its limit, and up to which air temperature? By which path does heat made on purpose leave? | T_j = `calc_ambient` + P · R_th **for this copper**; for a heat source T_air,max = T_limit − P · ΣR_th (`calculations.md`) | next larger package, copper or sink; temperature measured on the first board |
| `stability` | What keeps it stable, also when the loop closes over a foreign source, load or cable? | **all** C on the rail, at the loads too, after DC bias between the regulator's minimum and maximum, ESR and L in its window; loop, gate and oscillator margins at both ends of the foreign impedance | copy the maker's typical circuit part for part, load step on the first board |
| `sequence` | Which order, ramp and delay does it need, also after a short dip? A threshold has two edges: trip and release? | t = −R·C·ln(1 − V_th/V) at minimum and maximum threshold; both edges against both ends of the supply | tie enable to the good signal of the rail before |
| `tolerance` | What is left at the worst corner, over drift and ageing? | sum of all corners with their signs; ppm/K · ΔT | the next better class, or trim and calibration as a step with an owner |
| `rating` | Do temperature, voltage, current and power ratings cover the use, **at DC** where it is DC, and at the real pulse length? | kind of range (Ta, Tc, Tj); derating at `calc_ambient`; DC voltage and breaking current of fuse, holder, switch, relay (AC figures mislead); safe operating area at DC and pulse; share of each part in a series string, voltage and power | "not stated" is a finding: other part, or accepted by the owner |
| `layout` | What does its data sheet demand of the layout? | distance pad to pad, loop area, copper area, keep-out, with page | derive from `disturbs`, `error` and `needs` of its nets |
| `assembly` | Can it be bought, still be ordered (life-cycle state), placed, soldered, reached? If not from the assembler: who buys, carries and fits it? | stock against quantity, state, service, height, edge distance, mass on its pads, price and source | sample in hand, measured |
| `needs` | What must its neighbours give it? More than one ground: which parts return to which, where does the pad go? | C ≥ I·Δt/ΔV; allowed inductance L ≤ ΔV·Δt/ΔI, which gives the distance; pulls, clock, load, reference | the typical circuit of the data sheet |

Asked of **the board**:

| Key | Question | The relation that makes it a number | No number to be had |
|---|---|---|---|
| `faults` | What does each single fault do, whom can it hurt, and which one gives a wrong but plausible result? | fault current and energy against the time-current curve or clamp that ends it; what detects the wrong result | the owner accepts the risk in writing, or the circuit changes |
| `energy` | Where does all energy come from, go to, and stay? | ΣP_in = ΣP_out + loss; stored ½·C·V², ½·L·I², with the time to discharge | state the bound the source sets |
| `return` | Does every current have its way back beside it? Several devices with their own earth or supply: where does the current **between their grounds** flow? | impedance of the return path; a slot adds its perimeter as loop; ground difference over the loop's resistance | an unbroken plane below, until shown unnecessary |
| `emission` | What does it radiate or let in, and which limit applies? | loop area · I · f² against the standard's limit; cables as antennas | filter and shield places kept free, pre-compliance measurement |
| `limits` | What do fab and assembly allow? | fab page with date against the smallest feature that the rows above ask for | ask the fab before the gate |
| `test` | How is each claim measured, and what is powered first? How does the builder prove that the finished device **does its main job**, not only that nothing is wrong? | per row test point, accept limit and an instrument that suits it: range, input resistance ≥ 100 × the node's for 1 %, accuracy better than a quarter of the limit (house taste), access; current limit for the first power-up | a row that cannot be measured needs another check |
| `handling` | Mating, mis-mating, service, transport? Every switch, detect and mounting contact: which contact does it close to, and what sits there? | what meets what when mirrored or one off; forces, cycles, reach of a tool; heights of both faces added where parts lie over each other | a sample in hand |

## 4. The constraint register, `docs/constraints.csv`

The one place where a demand lives. Header, exactly:

`id,object,question,demand,value,unit,source,check,gate,status,evidence`

| Column | Content |
|---|---|
| `id` | `K-01`, `K-02` …; never reused |
| `object` | net, net class, reference, area or `board`; one per row, spelled as in the netlist |
| `question` | a key of section 3 |
| `demand` | the sentence with its direction: "stays below", "at least", "no" |
| `value`, `unit` | the limit; empty only when the demand is a yes/no |
| `source` | page, formula (`C-07`), standard and clause, fab page + date, owner + date, or `ASSUMPTION: <what happens if wrong>` |
| `check` | script, calculation or measurement that proves it |
| `gate` | the gate at which it must be settled |
| `status` | `open` / `met` / `gated` (measured later: where, how, accept limit) / `accepted` (by the owner, with date) |
| `evidence` | file, value, date; required for `met` and `accepted` |

**Everything that holds a limit is filled from it** and names the K-id as its
source: `.kicad_dru`, `area.json`, `blocks.json`, `rails-expect.json`,
`pin-options.json`; for a net class, which has no such field, the class is the
`object`. A limit changes here first.
`constraints.py <project>` finds ids that do not exist and values that differ.

**Layers, stack-up, fab service and finish are results.** Start from the house
default, read the register, and say which rows confirm it or force another.

A project without this file is an older one: carry over the limits you work on.

## 5. A field never done before

1. Name the **governing quantity**: what decides whether it works (a loop's
   inductance, a leakage, a creepage distance, an eye opening, a heat path)?
2. Read in this order: data sheet with its layout chapter · the maker's
   application note and evaluation board · the standard · a published design
   that was built · a textbook relation. Take the first two before any forum.
3. Write each demand into the register with its page. A demand without a
   number is a question for step 1.
4. Look for **contradictions**: feature list against limit table, note against
   data sheet, two editions. The newer and more specific one counts; write it down.
5. Say what stays **unproven**, what it costs if wrong, and who could judge it.

**Say it plainly when a qualified person or a certified test is needed**:
mains, medical, explosive atmospheres, anything that protects people, radio
approval. The skill then delivers register, sources, distances and open
questions, marks the board "not released for <use>", and never calls it safe.

## 6. Evidence, and claims that something does not exist

Best first, for a part, a rule or any other claim:
1 the primary document for exactly this thing (data sheet for the order code,
clause of the standard, fab page of today) · 2 a written answer of its maker
naming it · 3 a measurement on it, with method · 4 something built that runs
with exactly this thing, compared point by point · 5 source code, secondary
texts, catalogue fields · 6 a sibling, "usually", memory.
**Ranks 5 and 6 prove nothing**; they say where to look, and a distributor's
record is never the source of a limit. "Typical" is not guaranteed; a figure
given only at 25 °C gets an added share for the range, with the source of that
share. A statement in a document of ours counts as the rank of its source.

**"There is none", "it cannot be done", "nobody makes it" are claims.** Write
down what was searched and in which field, how many candidates, how many had
**no value** there, and a second way of looking. "Not found in n tries" is not
"impossible": impossible needs a bound that is calculated or a rule that is
quoted.

## 7. What can still move

Before a problem is called hard, list what is free. Cheapest reversible one first:

| Freedom | Costs | Decides |
|---|---|---|
| orientation, side, order, position | an edit | designer |
| pin, instance, channel, contact order, free polarity | schematic and firmware table | designer, within the list of allowed ones |
| value, package, topology of a small circuit | recalculation | designer |
| part | sourcing, data sheet, footprint | designer; owner if price or stock changes |
| partition into blocks or boards, interface | rework of a gate | owner agrees |
| layer count, finish, assembly service | money per order | owner agrees |
| **the owner's requirement** | what he wanted | only the owner, by a question with numbers |

## 8. Two demands conflict, or nothing works

1. Write both demands with their K-ids and numbers, and what is missing (mm, mV, K, euros).
2. Find the **assumption that couples them** ("both on this side", "one supply",
   "this package"). Test it; it is often nobody's demand.
3. Relax or move one of them with section 7, and recalculate only what hangs on it.
4. Measure progress by one number. After **two or three rounds without progress
   go one level up**: weights → placement → partition → part → architecture →
   requirement.
5. Keep the best state, and log each try (what, number before and after, why
   dropped) in design-notes, so that nobody tries it again.

## 9. Done means

- No row of the register is `open` for this gate; `gated` rows name place, method and limit.
- Every net and every part was asked: the lists "asked" in design-notes show
  the rows, and one line per group or key what was dismissed and why.
- Every check has failed once on purpose, and says what it did not look at.
- The profile, the risk list and the parts still describe the same board.
