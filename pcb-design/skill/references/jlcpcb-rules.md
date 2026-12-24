# JLCPCB fabrication and economic-PCBA rules

Fab and service facts only, each with its date; what a board needs comes from
`docs/constraints.csv`, and these rows are the question `limits` there.

Last reconciled with jlcpcb.com (PCB and assembly capabilities, assembly
FAQ part 2, assembly terms, price page): **2026-12-24**. JLC changes
capabilities, categories and fees without notice: reconcile again before part
selection and before layout, with the date.

## Board (standard 4-layer stackup, the house default)

The trace, clearance and via defaults are JLC's limits without surcharge plus
some reserve. They say nothing about current, voltage or impedance.

| Item | Value used by this skill | Note |
|---|---|---|
| Stackup | JLC04161H-7628 (or current standard 4L) | ~0.2 mm prepreg outer, ~1.0 mm core; outer 1 oz, inner 0.5 oz. Use JLC's impedance calculator for the stack offered at order time. |
| Min trace / clearance | 0.127 / 0.127 mm design default | JLC allows ~0.09 mm on multilayer; use only for escapes, after checking. |
| Via default / minimum | 0.3/0.6 mm · 0.3/0.45 mm | Minimum pad = hole + 0.15 mm (0.45 mm for the 0.3 mm hole), as in `jlcpcb-4layer.kicad_dru`; JLC itself fabricates down to hole + 0.1 mm, which this skill does not use. A 0.15 mm hole, or 0.2–0.25 mm with a pad below 0.45 mm, costs extra; this skill never goes below 0.3 mm hole. |
| Hole to hole | ≥ 0.5 mm | |
| PTH finished-hole tolerance | about −0.08 / +0.13 mm | Size hand-fitted holes against the **minimum**: measured lead + 0.2–0.25 mm. |
| 2 oz copper min trace/space | 0.16 mm on 2 layers, 0.15 mm on multilayer | Page of 2026-12-24 (2.5 oz: 0.2 mm). Read the page before a copper-weight change. |
| Copper to edge | more than 0.3 mm (0.5 mm default) | JLC: ≥ 0.2 mm at routed edges, 0.4 mm at V-cut. |
| Hole to edge | ≥ 0.5 mm | |
| Solder mask dam | ≥ 0.2 mm (green) | Stay green. |
| Silkscreen | Line ≥ 0.15 mm, **text height ≥ 1.0 mm** | Smaller labels were rejected in practice. Silk over pads is removed silently. |
| Finish | HASL-LF default; ENIG for ball arrays, leadless or leaded pitch **below** 0.5 mm, exposed contacts | At 0.5 mm leads ENIG is a choice, not JLC's demand: price from the quote, reason in the design notes. Economic: ENIG only at 1.6 mm green. |
| Finished thickness | ± 10 % (1.6 mm: 1.44–1.76 mm) | Counts for leads and sunk connectors below the board. |
| Size tiers | Check at order time | Cheapest tier historically ≤ 100 × 100 mm. |
| Rails | Economic: not needed. Standard: needed, single boards from 70 × 70 mm | See the assembly table. |

## Assembly: Economic against Standard

Read 2026-12-24 on jlcpcb.com/capabilities/pcb-assembly-capabilities unless
noted; re-read for every project.

| | Economic | Standard |
|---|---|---|
| Sides | one (SMT and THT) | one or two |
| Layers · thickness | 2, 4, 6 · 0.8–1.6 mm, standard stackup only | 1–32 · no limit |
| Single board | 10 × 10 … 470 × 500 mm | **70 × 70** … 460 × 500 mm |
| Panel | 10 × 10 … 250 × 250 mm | 70 × 70 … 250 × 250 mm |
| Quantity | 2–50 (fewer for some thickness/colour) | 2–80000 |
| Edge rails, fiducials | **not necessary** | necessary |
| Delivery | single, or panel with mouse bites | also V-cut |
| Smallest package | 0402 | 01005 |
| IC lead pitch · BGA pitch | **0.4 mm · 0.5 mm** | 0.35 mm · 0.3 mm |
| Finish | HASL; **ENIG only at 1.6 mm green** | no limit |
| Gold fingers, castellations, edge plating | no | yes |
| Reflow | 255 °C, fixed | 240 °C |
| X-ray | hidden joints (BGA): automatic, with a fee | same |
| Body and copper to edge | **more than 0.3 mm** (FAQ part 2, item 14, updated 2026-09-09) | body **≥ 2.5 mm** (assembly terms §2.3, updated 2026-12-08) |

- **Distance to the edge.** The terms state 2.5 mm without naming a service; the
  FAQ item is about Economic, where JLC panels and routes the boards itself. So
  on Economic 0.5 mm to the courtyard and more than 0.3 mm to copper, 1–3 mm for
  SMD parts where there is room. Connectors at or over the edge: their pads
  decide, and it goes into the order remark.
- **Own break-off rails** are possible: 5 mm wide, 2 mm tooling holes, 1 mm
  fiducials 3.85 mm from the panel edge, 2 mm routed gap, mouse-bite tabs ≥ 5 mm;
  parts and copper ≥ 1.5 mm from a tab, 2 mm near connectors (JLC blog, 2026-12-05).
- **THT** on one side, soldered by JLC; the CPL carries these parts.
  **Wave soldering does not go next to SMT standoffs or nuts**: with both on
  the board, settle the THT process first.
- **Attrition** per part: stock covers `quantity` × count **plus** attrition.
- Economic pools orders: bare boards beyond the assembled number may come
  back reflowed with tin on the pads (terms §5.7).
- Outlines with a notch or cut-out in Economic: no JLC page says; ask. The
  smallest routing bit is 0.8 mm (JLC blog, 2026-11-25): inner corners R ≥ 0.5 mm.

## Fine-pitch and BGA limits

From jlcpcb.com/capabilities/pcb-capabilities, 2026-12-24. How to work out an
escape with them: `domain-notes.md`. `area_check.py` does not check this.

- Ball pads of 0.20–0.25 mm need ENIG.
- Ball pad to track ≥ 0.10 mm, 0.09 mm at the least on multilayer; track and
  gap 0.09 mm, 3 mil only inside the fan-out. SMD pads of different nets ≥ 0.15 mm apart.
- Hole edge to track or foreign pad ≥ 0.2 mm, inner layer via hole to copper
  ≥ 0.2 mm.
- Filled and capped vias (via in pad) are JLC's default only from 6 layers;
  otherwise they are ordered and cost extra.
- Pitch at the service's limit leaves no reserve: say so at gate 2.

## Parts and categories

Three independent properties per part, checked live and recorded with the date:
**category** (Basic / Preferred extended / Extended: fees), **stock** against
`quantity` × count + attrition, **assembly type** ("Economic & Standard" or
"Standard only"). One standard-only part forces the whole order to Standard PCBA:
replace it, or accept Standard at gate 2 with the cost noted. The parts-page
label is the authority.

- **Basic**: no feeder fee. **Preferred extended**: feeder fee waived
  on Economic PCBA. **Extended**: feeder loading fee per part type per
  order. Published fees (jlcpcb.com/help/article/pcb-assembly-price,
  updated 2026-10-22; the quote is the authority):

  | Fee | Economic PCBA | Standard PCBA |
  |---|---|---|
  | Setup | $8.18 | $25.56 single side, $51.12 double side |
  | Feeder loading | $3.07 per Extended type | $1.53 per type, Basic included |
  | Stencil | $1.53 | $8.21 single, $16.42 double |
  | SMT joint | $0.0016 | $0.0016 (less above 50k joints) |
  | THT (manual) | $0.0164 per joint + $3.58 hand soldering per order | same |
  | X-ray (BGA and other hidden joints JLC flags) | $1.64 per piece up to 10, $0.82 up to 50, less above | same |

  `bom_cost.py` applies this table (its `FEES` carry the date; `--fees`
  overrides). Parts migrate between categories.
- Re-check stock and category **on order day**; parts with a few hundred in
  stock are flagged from gate 2 on.

## CPL / rotation

JLC's orientation convention differs from KiCad's for many packages.
Start from `assets/rotation-corrections.csv`, apply with
`fix_cpl_rotation.py`, **check every distinct package in the order preview**, add
fixes to the project table. THT parts are in the CPL too (no `--smd-only`).

- **An offset is a guess until a preview confirmed it**, and it belongs to JLC's
  model of that part number. The script lists parts with unconfirmed offsets.
- **JLC places by the centre of the pads**, KiCad exports the footprint
  anchor, which can be most of a millimetre apart. Hence `--centroid all`; a part that is
  still off gets `centre_x_mm`/`centre_y_mm` in the table.
- **One BOM row per part number.** JLC warns when the same LCSC number
  stands in two rows; the export chain merges them.
- **Parts over the edge** (sockets, antennas): JLC adds rails or a frame
  and needs gaps there. No JLC rule for overhanging THT parts was found
  (2026-12): say it in the order remark.

## Gerber / drill export settings JLC accepts

- RS-274X, no X2 attributes, no netlist attributes, subtract mask from
  silk, Protel extensions.
- Layers: F.Cu, In1.Cu, In2.Cu, B.Cu, F.Paste, B.Paste, F.Silkscreen,
  B.Silkscreen, F.Mask, B.Mask, Edge.Cuts.
- Drill: Excellon, PTH/NPTH separate, decimal.
- One origin for gerbers, drills and the position file: the drill/place
  (aux) origin (`--use-drill-file-origin` / `--drill-origin plot`). It
  lies inside the board or at a corner, so the CPL has no negative
  coordinates. Mixed origins put every hole off its pad and pass DRC.

## Surcharges to avoid

Via hole < 0.3 mm · blind/buried vias · non-green mask · thick copper · odd
thickness · larger size tier · castellations, edge plating, impedance control ·
manual placement of odd parts.
