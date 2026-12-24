# Calculations — template and standard set

Every calculation goes into `docs/calculations.md` in this format, named `C-nn`;
its limit goes into `docs/constraints.csv` with the entry as source. `method.md`
section 3 names the relation for each question; this file holds the ones that
need more than one line, `domain-notes.md` those of single fields.

## Entry template

```markdown
### C-07 Regulator dissipation, U3

**Purpose:** verify U3 stays within rating at worst case (K-12).
**Formula:** P = (Vin − Vout) · Iout ; Tj = Ta + P · RθJA
**Inputs:**
- Vin max = 5.25 V (interface standard, docs/requirements.md §3)
- Iout max = 180 mA (power-budget table, rail +3V3 peak)
- RθJA = 250 K/W (data sheet p.5, SOT-23-5, JEDEC board)
- Ta = `calc_ambient` = 85 °C (lowest maximum in the parts table, set by U1)
**Result:** P = 1.95 V · 0.18 A = 0.351 W → Tj = 85 + 88 = 173 °C
**Margin:** Tj max 125 °C → **FAIL** by 48 K.
**Decision:** copper alone does not do it (RθJA ≈ 150 K/W → Tj = 138 °C);
switch to a buck converter → see C-08.
```

A failing calculation is kept with its decision, under a heading that ends in
"(history)": the stale-value check then leaves its old numbers alone.

## Rules for every calculation

- **Every thermal figure names its copper condition.** R_θJA is a
  property of the test board, not the part: write "42 K/W (JEDEC 2s2p, 4L,
  2 oz, 1 in²)", then reproduce that copper or recompute for this one (maker's
  note, copper area). The worst state decides (stall, short, highest input), not the nominal one.
- **Every error term has a sign.** Derive which way DC bias, input current
  and hysteresis move the result; take the fitted maker's value.
- **A limit comes from the maker's guaranteed column.** Typical, or a
  value at 25 °C only, gets an added share with its source; a distributor's record is none.
- **Leakage at the hottest point**: sum every diode, clamp, switch and
  capacitor on a node, times its resistance, against its error (`error`). The
  leakage of silicon roughly doubles every 10 K (rule of thumb), so a figure at
  25 °C alone is no answer; Schottky types first.
- **Series string**: voltage and power of **each** part at the tolerance that
  loads it most, against its own rating; the number of parts follows.
- **Ambient** in a data sheet formula (junction temperature, derating of
  resistor, fuse, capacitor) is **`calc_ambient`, the board's own upper limit**
  from the parts table (`gates-1-2.md`). No assumed temperature of
  surroundings, case or airflow. If that limit changes, recompute.
- **A heat source gives the air temperature it holds at**, not a verdict:
  T_air,max = T_limit − P · (R_th junction–case + interface + sink), every term
  with page and condition (airflow the sink's figure needs, one or several
  sources on it). The result is a row of the temperature range. If the power
  varies: curve P(T_air) = (T_limit − T_air)/ΣR_th and the fold-back that keeps to
  it. Pulses: transient thermal curve and safe operating area for that length.
- **Fuses are checked on the time-current curve** against each fault
  current they are claimed to cover, and against the legitimate peak
  (stall, inrush) for nuisance trips.
- **Per-resistor power** in the worst *held* state (button pressed,
  fault present), against the rating derated at `calc_ambient`.
- **Absolute maximum of every pin, in every supply state**: table below.
  A divider that meets its thresholds can still pass the pin's limit.
- **Resistance from the real fills**, not from a centreline.

**Derating targets** are house taste, used where the data sheet gives no
curve: capacitors ≤ 50 % of rated voltage, resistors ≤ 50 % of rated power (half the
self-heating), semiconductors T_j ≤ 80 % of maximum, inductors I_sat ≥ 1.3 ×
peak. What counts is the derived number: effective capacitance, junction and
winding temperature. They do not hold for safety distances or lifetime.

## Standard calculations (do the ones that apply)

- **Trace width** — IPC-2221: I = k · ΔT^0.44 · A^0.725 (k = 0.048 outer,
  0.024 inner layer, A in mil², ΔT in K). ΔT = 10 K is house taste; take less
  next to a sensitive part, more only with the heat path calculated. Holds for a single track in still
  air, not for a neck in a pour. A 0.3 mm via with 20 µm plating carries about 1 A by the same formula.
- **Path resistance** — R = ρ·L/(w·t), ρ_Cu = 1.72e-8 Ω·m, 1 oz ≈ 35 µm, plus
  vias, contacts, cable; against the source's own resistance and the allowed
  drop. The net class per segment follows from this, not from the narrowest pad.
- **All capacitance on a rail** — the loads' own capacitors count: the sum after
  DC bias lies between the regulator's minimum and maximum.
- **Threshold** — trip and release, each min/max, against the lowest and the
  highest supply; hysteresis above ripple and load step.
- **Bulk capacitance** — C ≥ I·Δt / ΔV for the load step and
  C ≥ I_ripple / (2π·f·ΔV) for ripple; then the ceramic's DC-bias curve. State
  the effective value: a small case can lose more than half.
- **Decoupling distance** — allowed inductance L = ΔV·Δt/ΔI, minus the
  capacitor's and the package's own; the rest divided by about 1 nH/mm (thin track,
  no plane below) or 0.3–0.5 nH/mm (wide, plane 0.2 mm below) is the length out and back.
- **Pull-ups** — open drain: R_min = (V_dd − V_OL)/I_OL, R_max = t_r /
  (0.8473 · C_bus); choose inside the window.
- **Crystal load** — C1 = C2 = 2·(C_L − C_stray) with the capacitance the chip's
  data sheet gives for its pins (3–5 pF in total is an ASSUMPTION where it gives
  none); ESR,max and drive level of the crystal against the chip's limits.
- **Fuse** — hold current ≥ maximum continuous current at `calc_ambient` with
  the maker's table (1.25 × where there is none: house taste), trip current
  below the rating of wire, contacts and tracks; voltage and breaking current **for
  DC**, fuse and holder.
- **Impedance** — the fab's calculator for the stack at order time; the target
  from the interface standard; record width, gap, reference layer.

## Before the netlist (gate 2)

**Which protection acts first** — table per fault: source current into a
short (ask; if unknown, give the current above which the answer turns) ·
melting time and I²t of the one-shot fuse at it · **longest** trip time of
the resettable fuse at it. The resettable one protects the other only while
I² · t_trip stays below the melting I²t. A converter in current limit or
hiccup may never trip it; then the rail stays down as long as the short lasts.

**Voltage at the far end** — V_far = V_out,min − I · (R_fuse,max +
R_contacts + 2 · R_cable), against the lowest supply of the parts there. The
resettable fuse is often the largest term.

**Total loss** — sum of all losses in W, at full and at expected load, each
regulator's from its efficiency curve: a fact for the owner. Input current idle,
expected and maximum, converter losses included.

**Synchronous bus** — both directions, worst case:
set-up margin = T_period (or half) − t_out,max − t_track,data ± t_track,clock −
t_setup; hold margin = t_out,min + track delays − t_hold. With the clock from
the far end, clock and data delays add. A margin near 0 ns is a finding: other
part, other clock mode, or a length limit written down.

**Rail window** — V_out over reference min/max, both resistors at their
tolerance and load regulation from no load to full load against the narrowest load on the rail; `check_rails.py --values`
(pcb-audit) computes every corner and the ratio that fits.

**Absolute-maximum table** — one row per IC pin that is not simply on
its own rail: pin, limit (page), highest and lowest voltage in every
supply state (each source alone, both, maximum input, start-up, reset of
the neighbour chip), with resistor tolerance and pin current; margin.
A calculation script stops when a limit is passed, and is tried once with a value
that breaks it.
