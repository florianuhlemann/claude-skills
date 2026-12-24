# Domain notes: aids for fields we have touched

**These notes are incomplete**: a help for asking the right question where the
trigger fits. A field or demand that is not listed is worked out with `method.md`
(sections 3 and 5), never skipped.

## Pins with several functions, straps, several rails (processor, SoC, FPGA)

*Trigger: a part whose pins are multiplexed or read at reset, or that needs
more than one supply.* Read at gate 2: these chapters choose the parts.

- **Pin table** (G2-06): function · port · pin number · page of the pin list
  and of the function table · supply domain · state in reset. No pin twice,
  all functions at the same time. Compared with the data sheet by a script
  that also finds a planted error. Trap: small packages bond two pads to one pin.
- **Supply domain per port** from the voltage of the chip at the other end;
  sequencing rules when a port serves two voltages.
- **Boot and recovery** (G2-07): strap levels at the end of reset, all pulls
  included, the neighbour's too (V_IL/V_IH, min and max); first flash with
  empty memory; recovery with corrupted memory, reachable in the case, through
  a **documented** state. An open console input needs a pull.
- **Rail sequence and reset** (G2-08): delays at minimum and maximum
  threshold, again after a short dip of the input.
- **Synchronous bus** (G2-09): margin in both directions (`calculations.md`);
  it chooses clock mode and parts. Follow each clock to every pin, back to its
  source too: some parts need their own clock output wired to an input.
- **Serial link** (G2-10): master or slave, host or device, mode, bit order,
  who drives when the other side is off. Two masters do not talk.
- **Driver support** (name file or version) for the mode that is planned. A name in the
  multiplexer table proves a pin, not a function.
- **Memory:** I/O voltage from the limit tables of memory and controller, not
  from the feature list; the data line that the boot code reads is not free to
  swap. In the package or outside, and its supply for this variant.

## Fine-pitch arrays (BGA, WLCSP)

*Trigger: any ball array, or a lead pitch at the limit of the service.*

- Escape from geometry: gap = pitch − pad; one track needs track + 2 × gap
  rule. A via between four balls has pitch · √2/2 − (via + pad)/2 to each.
  Where neither fits, outer rows leave outward and inner balls use empty places
  or dearer vias. Draw it at gate 2.
- Unused balls are copper and count for every distance; a track may leave
  through one only if the data sheet calls it not connected ("reserved" is not that).
- No via in a ball pad unless it is filled and capped; the solder runs into it.

## Cable connectors and flat cables

*Trigger: a contact row that can be mirrored, shifted or plugged live.*

- What meets what: straight, mirrored, one contact off
  (`check_connector.py docs/interfaces.md`, pcb-audit). No supply may meet a
  signal or another supply. Each supply next to GND, with GND opposite it when
  mirrored, does that. The order is free until gate 4, fixed after it.
- FFC: contact side of both connectors and same-side or opposite-side cable.
- Cable folded at an edge: bend radius from its maker, stiffener and latch
  drawn in the fitted position.
- Current per contact with its derating for all contacts loaded, drop over
  2 × cable length.

## Cells and long standby

*Trigger: a cell, or a budget in µA.*

- Cell current, not rail current: I_cell = I_rail · V_rail / (V_cell · η) with
  η at the real light load. State it for the nominal and the empty cell.
- Everything permanently on the rail counts: quiescent currents, dividers,
  leakage of clamps at the working voltage (a Zener near its voltage leaks
  tens of µA warm), feedback leakage × divider impedance as an error.
- Allowed path resistance from the cell's own resistance.
- Converter in pulse mode: its output sits off the nominal value (data sheet), and that
  belongs into the rail window.
- Charging: current, voltage and temperature window per cell data sheet; the
  charger's own heat; what happens with a deeply empty cell.
- Reverse cell: a keyed holder is no protection; is the protection transistor
  specified at the voltage of the empty cell?
- Radio or motor peaks: V_cell,min = V_cell − I_peak · (R_cell,cold,old + path);
  bulk capacitor from I·Δt/ΔV.

## Switching converters

*Trigger: any inductor or transformer that is switched.*

- Keep small what carries di/dt: the loop of input capacitor, switches and
  rectifier. Its inductance times di/dt is the ringing that must stay below the
  switch's rating. Which loop that is depends on the topology (buck: input,
  boost: output, half bridge: supply capacitor): draw it.
- Keep small and away what carries dv/dt: the switching node; feedback, compensation and
  current sense far from it, on quiet ground. Measured distances go into `blocks.json`.
- Enable or undervoltage divider on a **wide input**: start threshold at the
  lowest and pin maximum at the highest input both hold? If no ratio does
  both, clamp the pin and recalculate the thresholds with the clamp's leakage.
- Inductor: I_sat ≥ I_out + ΔI/2 with margin, ΔI = (V_in − V_out)·D/(f·L) for
  a buck, at the hottest point. Output capacitor after DC bias inside the loop's window.
- A converter in current limit or hiccup may never trip the fuse behind it.

## Two copper layers

*Trigger: `layers` = 2.* The ground is no plane, so every rule that assumes one
has to be shown again.

- No signals on the far side below converters, set **before** the first router
  run. Return path drawn for each high current and fast edge.
- Thermal figures of the data sheet are mostly for four layers: recalculate.
- Stitching wherever both sides are ground, parts included; narrow pitch
  (2.54 mm is house taste) because it has to join two broken pours into one.

## Small signals, precise measurement

*Trigger: an allowed error below about 1 mV, or a node above about 100 kΩ.*

- Error budget with signs: offset, drift · ΔT, bias current · source
  resistance, reference, resistor tracking, noise in the bandwidth, leakage of
  the board. Each has a share; the largest gets the work.
- Input common-mode window **in every operating state**, sources off included,
  margin in mV; output headroom of current sources at the largest load.
- Settling and start-up times against the measurement sequence; excitation or
  open-wire detection currents against filter and gain; C0G in filters.
- Kelvin connections as net ties; same metal and temperature at both inputs.
  High-impedance nodes: guard ring at the same potential, clean surface.

## High current, and loads that give energy back

*Trigger: a path above a few amperes, or a motor, coil, actuator, heater.*

- Path resistance from the real fills, pin fan-out and thermal reliefs
  included; the worst part is usually the last millimetre at the pin. Loss I²·R
  and drop against the budget; several vias per path (`calculations.md`).
- Energy that comes back: ½·L·I² and the moving mass. Where does it go when the
  switch opens, the supply is unplugged, or the source cannot sink? The clamp's
  voltage must stay below every rating on that rail.
- Switch: safe operating area at stall and short, for the time until something
  ends it; the driver's state before firmware runs.
- Indicators calculated for the fault they exist for (open load, blown fuse).

## Outputs that can hurt or fire something

*Trigger: igniter, heater, laser, valve, anything the profile calls harmful.*

- Every current path into the output, over the return as well; worst single
  and double fault in mA against the smallest current or energy that triggers.
- Stored energy ∫i²dt of every capacitor that can discharge into it.
- "Arbitrary firmware plus one hardware fault" must not trigger it (FMEA);
  `method.md` section 5 says when a qualified person is needed.

## High voltage at small power

*Trigger: a net above extra-low voltage whose source gives milliamperes.*
Worked on paper by a tester of this skill, not built.

- Is it harmful? Touch current through the body model and stored ½·C·V² against
  the classes of the product's standard (IEC 62368-1), in the single fault too.
  Which capacitor stays charged, for how long, and what does the user see of it?
- Voltage rating of **each** resistor, not only its power: number in series =
  V_max / (rating · margin), over the tolerance of the parts.
- Leakage over surface and flux beside megohms: spacing, slot, coating, cleaning.
- Clamp or reference over tolerance and temperature against the regulated value:
  can it conduct at the working voltage, does it still protect at its upper end?
- A 10 MΩ meter pulls the node down: measure through a known divider or a
  low-ohm tap, or calculate the load in.

## Small signals distributed in 50 Ω

*Trigger: one source, several equal outputs over coaxial cable.*
Worked on paper by a tester of this skill, not built.

- "Not worse than the source" in numbers: added noise as an allowed share of the
  source's own at each offset; without a data sheet figure measure early, and
  name the other amplifier or passive splitter now.
- Isolation between outputs: what does an open, shorted or driven output do to
  its neighbours?
- Shields join the grounds of all devices: loop current, transformer or isolated
  output; an isolated connector must not touch a metal panel.
- Level and return loss over the band; delay between outputs over temperature, if
  someone compares phases.

## Power dissipated on purpose

*Trigger: a part that is there to turn power into heat (load, linear stage, brake).*
Worked on paper by a tester of this skill, not built.

- Heat path term by term to the air (`calculations.md`): result is the air
  temperature it holds at, or a curve with fold-back. The sink is a part too.
- Safe operating area at DC and at the longest pulse: switching transistors are
  often not specified for linear use. Parallel ones: what makes them share?
- The control loop closes over a foreign source and its cable: lowest and highest
  impedance, plugging in and out while running.
- One protection per parallel branch; DC breaking current of fuse and holder;
  off state when the control supply is missing.

## Ready-made radio modules

*Trigger: a module with its own antenna.* Antenna keep-out on all layers and
the position at the edge from the module's data sheet, metal of the case and
cables included; supply peak at transmit; the approval of a module holds only
for the antenna and layout its maker names. A feed line on the board: short,
the module's impedance, ground vias beside it closer than λ/20.

## Common external links

*Trigger: a standard plug.* Take impedance, skew, supply limits and detection
resistors from the interface standard and the maker's layout guide, not from a
similar board. Never feed back into the plug's supply. Surge and ESD parts at
the connector, before anything else. Magnetics, terminations and shield as the
transceiver's data sheet draws them; "inside the connector" is a claim to be proven.

## Not tried by us: where to start

No experience stands behind these lines. They name the governing quantities
and what to open first; everything else comes from `method.md` section 5.

| Field, trigger | Governing quantities | Open first |
|---|---|---|
| Mains, isolated supplies | creepage and clearance by working voltage, pollution degree and overvoltage category; insulation class; fault current | IEC 62368-1 or the product's standard, IEC 60664-1; **qualified person** |
| Motor half bridges from discrete transistors | gate charge and drive, dead time, shoot-through, commutation loop, returned energy | gate driver data sheet and its layout note, SOA and transient thermal curves |
| Parallel or fast memory, multi-gigabit serial | impedance, length by byte group, reference changes, via stubs, loss | the controller's hardware design guide, JEDEC or interface standard, maker's evaluation board |
| Low-noise amplifiers | e_n, i_n · R_s, loop gain, coupling from the supply, microphonics of capacitors | amplifier data sheet and noise note |
| Own antenna or matching, RF power | impedance, reference plane, shield, losses, radiated limits | IC reference layout copied exactly; network analyser on the first board; radio approval |
| High voltage with power behind it | field strength, creepage, slots, corona, stored charge | IPC-2221 for distances, the product's standard; **qualified person** |
| Vehicle supplies | load dump, cranking, reverse supply | ISO 7637-2, ISO 16750-2 |
| Medical, explosive atmospheres | leakage current; energy and surface temperature | IEC 60601-1; IEC 60079 series; **qualified person, certified test** |
