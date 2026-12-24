# Field notes for the auditor

**These notes are incomplete.** Read the lines whose trigger fits your board
profile, as a help for where to look harder. A field that is missing here is
audited with the questions of the register ("Your own view first" in
`audit-procedure.md`), not skipped. Lines marked * were never tried by us:
they name what governs and what to open first, nothing more.

| Trigger in the profile | Ask harder | Typical trap |
|---|---|---|
| A part with a choice of functions per pin, or straps | Compare both data sheet tables as text, every row, by script. Boot order with empty and with corrupted memory; pulls of the neighbours at the end of reset | two functions on one pin; an open console input that stops the boot; a recovery path that needs an unfitted part |
| Parallel or synchronous bus | Margin in both directions; with the clock from the far end, clock and data delays add. Voltage from the limit tables of both ends | a chip whose own clock output must be wired back to one of its inputs |
| Fine-pitch array | Distances to unused balls too; hole to copper at that pitch; finish | the escape script leaves out unconnected balls; a via in a ball |
| Flat or ribbon cable | Contact side of both ends, same-side or opposite-side cable, mirrored contacts, bend and latch in the fitted position | a wrong cable type puts the highest supply on the most sensitive contact |
| Two protections in series | Let-through I²t of the one that recovers against the melting I²t of the one-shot, at the real source current | a source in current limit never trips anything, and all else on that rail stays down |
| Energy from a load or a store (motor, coil, capacitor, cell) | Where the energy goes when switch, fuse or plug opens; clamp voltage against every rating on that rail | a clamp rated for the current but not for the energy |
| Allowed error small, or node impedance high | Every leakage, bias and reset pull on the node as an error with its sign; settling before sampling; common mode in every state | a valid reading while the sensor is not connected; the test meter's own input resistance pulls the node |
| Power turned into heat on purpose, or a switch held half on | Safe operating area at DC **and** at the real pulse length, at the real case temperature; sharing between parallel parts; fold-back over air temperature (G2-17) | the headline power holds at 25 °C case and for one short pulse |
| Direct current through a fuse, holder, switch or plug | DC voltage rating, breaking current against the highest the source delivers, arc when it opens | only the AC rating is printed |
| A loop closed over something you do not know (foreign source, load, cable) | Stable over the whole range of its impedance, cable inductance included; what happens at plugging in and out while running | proven on the bench with short leads |
| Long standby on a cell | Cell current at real light-load efficiency; each always-on path; pulse load on the cold, old cell | rail current taken for cell current |
| Two copper layers | Return path drawn for each strong or fast current; thermal figures measured on four layers | "ground below" that a track has cut |
| Moisture or outdoors, by the owner's word | Clearance at the working voltage, coating or a decision against it, surface leakage at high impedance, contact material | a clearance taken from the fab's minimum |
| Hand-fitted or press-fit parts | Pin and hole at both ends of the tolerance; gender and standoffs on the real counterpart | one footprint for two variants |
| Outputs that can hurt or ignite | Every path into the output, over the return too, worst single and double fault, stored energy | "the firmware prevents it" |
| Switching converter | The loop that carries di/dt for this topology, on routed copper; output capacitor after DC bias; inductor at peak current, hot | the right distance at the wrong loop |
| Mains, high voltage * | creepage and clearance by working voltage, pollution degree, category; insulation class: IEC 60664-1 and the product's standard; **qualified person** | |
| Half bridge from discrete switches * | dead time, gate charge, commutation loop, stall within the safe operating area: gate driver's layout note, transient thermal curve | |
| Fast memory, multi-gigabit links * | impedance, reference changes, skew by group: the controller's hardware design guide, interface standard | |
| Own antenna, RF stage * | reference layout copied exactly, matching measured, radio approval: maker's reference design; **certified test** | |
| Low-noise stage * | voltage and current noise against source resistance, supply coupling, microphonics: amplifier's data sheet and noise note | |
| Vehicle supply * | load dump, cranking, reverse: ISO 7637-2, ISO 16750-2 | |
| Medical, explosive atmosphere * | leakage current; energy and surface temperature: IEC 60601-1, IEC 60079; **qualified person, certified test** | |

A trap found on one project enters this table only when it can be written as a
question with a trigger, without a part number.
