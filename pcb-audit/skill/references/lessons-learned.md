# Lessons learned (audits)

**Entry rule.** A lesson enters only if it can be phrased as a question or a
step that would also have helped on three unlike boards (for example a motor
power stage, a battery radio sensor, a low-noise amplifier). Otherwise it
belongs to that project's retrospective. No part numbers, no board portraits.

| What process failed | How it showed | Which step catches it now |
|---|---|---|
| The auditor worked through the designer's list | what the list lacked was found late, by the owner or by chance | own profile, risks and demands before reading (G1-10, G1-11, G2-19) |
| A finding became one more trap in a list | the next kind of board got the traps of the last one | line "Method gap" in the report |
| A measurement was carried forward | a length accepted once was cited for three revisions after a re-route; a distance was ticked, never measured | sign-off sweep; routed copper with `net_path.py` |
| The check looked at the design, not at what is ordered | drills and gerbers had different origins; DRC and renders were clean | `check_fab_files.py` on the files that are ordered |
| A check could not fail | DRC ran on an old file; lints folded an angle or left out unconnected pads | self-test, negative control, reading what a script skips |
| The check inherited the designer's reading | expectations made from his documents: hundreds of pins ok, a misread switch contact among them | the auditor reads the original again (row "Originals read again") |
| A planned measurement was taken as proof | the instrument would have pulled the node far from its value | G2-20: range, load on the node, accuracy, access |
| A gate asked for what the next gate makes | it could only end INCOMPLETE, so nobody read the word any more | `gate_summary.py` asks of each gate what exists then |
| "There is none" was accepted | the searched field was empty in most records; the board got extra parts for it | G2-02: field, candidates, empty ones, second way |
| A cure was noted, not calculated | the better parts did not suffice either | cures are recomputed; `check_rails.py` prints what fits |
| "Recalculated" was written before calculating | by the auditor himself | evidence rule of the report gate |
| A front-page phrase stood for a data sheet fact | a connection the pin table asks for was missing | follow each clock, supply and reset to every pin (G2-09) |
| Only the intended state was examined | faults, mirrored plugs, reset states and dips changed who drives what | questions `driver`, `leaves`, `faults`, `handling` |
| Assumed surroundings were argued over | two rounds about a temperature while an unrated part went unnoticed | G2-17: data sheets only, part by part |
| Freedom was not listed | crossings were fought with vias; turning one part and sorting free contacts removed them | G2-18, gate 6 item 0 |
| Audit premises were not checked | findings declined with numbers: another part's drawing, a fab limit misremembered | premise first, source quoted |
| Audits ran after the tag | three audits after three tags cost two releases | one independent audit before the first order tag |
| Schematic and layout changes were shown together | a wiring change went through unseen | schematic is its own gate in a rework |
| Scope changed during an audit | findings on parts that no longer existed | "Scope" section, header row "Scope changes" |
