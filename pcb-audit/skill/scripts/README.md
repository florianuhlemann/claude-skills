# Scripts

Twenty-one files, all shipped with the skill. Python 3 standard library and
bash, no pcbnew, no KiCad needed except where marked Tier B. Every script
that checks something carries a `--self-test` with a planted failure that
must be caught; `preflight.sh` runs them all and prints the tier. Run a
script's negative control once on the real project too before trusting a
clean result (`audit_netlist.py --corrupt`, or plant one fault by hand in
a copy). Paths: `scripts/` is this skill's folder (`<skill dir>/scripts/`),
not the project's; run each script with the project as working directory.

**Tier A** (always): the scripts read the project files directly: the
`.kicad_pcb`, a netlist export, gerbers and drills. **Tier B** (with
kicad-cli) adds fresh ERC, DRC with schematic parity and netlist exports:
`kicad-cli sch export netlist -o build/net.kicad_net hardware/<board>.kicad_sch`.
Without an export, `pcb_nets.py --write-net` writes the board's pad nets
in the same form, and `audit_netlist.py` and `check_decoupling.py` run on
it unchanged.

| Script | Gate | Tier | Purpose |
|---|---|---|---|
| `preflight.sh` | step 0 | — | python3, kicad-cli (optional), optional tools, every self-test; prints Tier A or B. |
| `board_stats.py <pcb> [--pro] [--json]` | every audit | A | Evidence base: outline bbox, loops, edge arc radii, sharp inside corners; copper layers, stackup, finish; tracks per layer and the narrowest per net class (`.kicad_pro`); via histogram; zones per net and layer with outline and fill area, fill pieces and islands, unfilled zones; finished-hole table; parts SMD/THT per side, DNP, board-only; DFM: finest pitch, smallest pad gap and mask dam, vias under paste, aux origin and negative CPL coordinates. Flags listed; `--strict` exits 1 on a flag. |
| `pcb_nets.py <pcb> [--netlist <net>] [--write-net <out>] [--json]` | 4, 6 | A | Pad → net map from the board. `--netlist`: parity with the export (missing/extra footprints and pads, net differs, renamed net, value or footprint differs, pads of one number on two nets), exit 1 on any difference. `--write-net`: the board's pad nets as a kicad-cli-style netlist, footprint properties (`Decouples`) and pin types included. |
| `net_path.py <pcb> <REF.PAD> <REF.PAD> [--no-via]`, `--pairs <file> [--tol]` | 6, 7 | A | Routed copper length (tracks and arcs, true arc length), via count and path between two pads of a net; straight-line distances beside it; "zone only" or "through the plane" (which via each end reaches, after how much track) when no track joins them. `--pairs` checks a list of claimed lengths, exit 1 on a claim exceeded or a pair not connected by tracks. |
| `check_fab_files.py <dir or zip> [--board <pcb>] [--size WxH]` | 7 | A | Fab-file alignment on the files that get ordered: F1 a centred flash (or region) on both outer layers at every plated drill, with the common offset named when drills and gerbers use different origins; F2 holes inside the outline bbox; F3 outline = documented size and board Edge.Cuts; F4 drill table and positions = the board's holes; F5 layers present. Reads RS-274X and Excellon. `--write-fixtures DIR` writes the self-test's clean and planted sets. |
| `audit_netlist.py <net>` | 4 | A/B | Pin-by-pin audit against `docs/netlist-expect.json` plus the project's value checks in `scripts/netlist_checks.py` (optional); `--corrupt` negative control on the real project. Input: the kicad-cli export or `pcb_nets.py --write-net`. Its `load_detail()` (properties, DNP, pin names) is the netlist reader of `check_rails.py`. |
| `check_decoupling.py <net> [<pcb>]` | 4, 6 | A/B | `Decouples` field audit: D1 unassigned cap, D2 assigned to a pin on another net, D3 supply pin without a cap; with the board D4 pad-to-pin distance (`--max-dist`, default 2.0 mm edge to edge), D5 cap reached from the pin only through a via or the plane, D6 nearest same-net cap is not the assigned one, D7 no return-net via within `--gnd-via-dist` (1.0 mm); routed copper length and via count per row. Table per cap, `--json`, `--findings <out>` (schema findings/1), `--waivers <file>`, exit 1 on a blocker/major that is not waived. `--write-fixtures DIR` writes the self-test's clean and planted cases; the self-test asserts both pairs pass `pcb_nets.py` parity. |
| `check_rails.py <net> [--expect docs/rails-expect.json] [--discover] [--findings <out>] [--waivers <file>] [--corrupt]` | 3, 4 | A/B | Output (or trip) voltage of every declared regulator recomputed from the divider in the netlist: Rt/Rb found from the declared IC and FB pin (parallel arms, series chains, DNP parts named), worst case over every tolerance corner (Vref, each resistor from its `Tolerance` property or `r_tol_pct`, FB current with its sign) against `expect_v`. RAIL-VOUT / BORDER / MARGIN / NODIV / DNP / EXTRA / SOURCE / IMPLAUSIBLE; `--discover` lists FB/VFB/ADJ/COMP dividers no check declares (RAIL-UNVERIFIED, coverage). `--corrupt` negative control. Report table printed. |
| `check_entry_angles.py <pcb>` | 6 | A | Pad-exit lint R1–R3 (two-pin outward ≤ 45°, IC pins along the long axis turning outside the pad, no bend inside a pad, round pads through the centre). |
| `check_track_geometry.py <pcb>` | 6 | A | Zero-length and duplicate segments, off-45° segments, acute corners, 45° T-branches outside pads. |
| `drc_gate.py drc.json allowlist` | 6, 7 | B | Errors, unconnected items and parity always fail; a warning passes only with an exact allowlist line carrying a justification; stale lines fail. Needed because kicad-cli 10 ignores the project's DRC exclusions. Exit 2 with usage on `-h`, a missing argument or an input it cannot read. |
| `lint_stale_values.py <project>` | 7 | A | "Previous values" from `docs/key-values.md` must not survive anywhere (CHANGELOG, retrospective, `docs/history/` exempt); `--claims` lists untraced protection/distance/direction claims. No self-test: plant one previous value in a copy to see it fire. |
| `bom_cost.py <net> [--pcb <board>] [--qty N] [--strict]` | 2, 4, 7 | A | Cost gate: JLC lines per category, standard-only lines, Economic vs Standard assembly fees (published JLC fees with their date), Extended passives, parts without LCSC or category, stale categories, and lines that could be merged (package, near resistor values, decoupling values, single-placement Extended). Copy of the pcb-design script. |
| `findings.py` | — | — | Shared findings format (schema `findings/1`): `make_finding` with enum checks, stable fingerprint `<rule>:<12 hex>` from rule and anchors (parts, nets without sheet path or automatic names, pins), deterministic atomic `write_findings`, `load_findings`, waiver file reader and `apply_waivers`. `findings.py validate <files>` checks files. Used by `check_decoupling.py`, `check_rails.py`, `findings_gate.py`, `check_report_sections.py`. |
| `findings_gate.py <findings.json ...> [--waivers hardware/waivers.txt] [--fail-on major] [--strict]` | 3–7 | A | Script findings against the project's waivers: open findings at `--fail-on` fail; a blocker is never waivable; a waiver matching nothing is stale and fails; a waiver from another revision is listed as carried (`--strict` fails). Waived findings stay listed, marked. |
| `diff_revisions.py <base> <head> [--repo] [--pairs] [--expect-no-changes-in ...] [--markdown <out>]` | sweep, 7, 8 | A | Two revisions (git refs, `WORKTREE` or folders; git files read with `git show`, working tree untouched): components, wiring after renames (nets matched by their pins; automatic names never count), footprints, copper per net and layer, board, BOM/CPL, claimed lengths in both revisions, findings by fingerprint; prints the gates to re-run with the reason. `--expect-no-changes-in electrical,mechanical,production` exits 1 on a change in those classes (audited = shipped). |
| `check_report_sections.py <report.md> [--findings ...] [--waivers ...]` | every audit | — | Report gate, last step before the verdict is signed: title, every required section of `references/findings-template.md` present and not empty, no template placeholder or TODO left, verdict and counts consistent with the findings table, IDs `A<gate>-<nn>` unique and of this gate, evidence in every finding row, cited IDs exist; with `--findings` every open script finding is referenced as `[fp:<fingerprint>]`. |
| `gate_summary.py [--project .] [--gate N] [--strict] [--json <out>]` | every audit | A/B | Runs the check scripts that apply at the gate on the project (inputs found in the pcb-design layout; the board's netlist when no export is shipped) and prints one table: category, check, required, PASS/WARN/FAIL/SKIP, one-line result; details of warnings and failures. Overall PASS / WARN / FAIL / INCOMPLETE (a required check skipped); exit 1 on FAIL or INCOMPLETE. Writes `build/findings/*.json` and runs `findings_gate.py` on them. |
| `pcb_board.py` | — | A | Shared board reader (footprints, pads with custom-pad primitives, tracks and arcs, vias, zones and fills, Edge.Cuts, stackup) and the copper walkers: `track_path` (via-free reach, check_decoupling D5) and `NetGraph`/`route` (shortest routed path, vias reached). Used by the five board scripts above. |
| `kicad_env.sh` | Tier B | B | `source` it: sets `KICAD_CLI` (and `KICAD_PYTHON` when pcbnew is importable). Copy of the pcb-design script. |
| `sexpr.py` | — | — | Shared S-expression parse/dump used by the scripts that read KiCad files. Copy of the pcb-design module. |

`drc_gate.py` and `lint_stale_values.py` are sourced here; pcb-design ships
copies (identical apart from one header line) for its export chain.
`sexpr.py`, `kicad_env.sh` and `bom_cost.py` are copies of pcb-design's
files (header line names the source). Change a shared script in both skills in the same
release.

The layout lints and `board_stats.py` print a list and exit 0; the list is
reviewed item by item at the gate (`--strict` exits 1 on any finding).

**Findings format and waivers.** Scripts that support `--findings` write
schema `findings/1` (`findings.py`): one record per finding with a
fingerprint that stays the same across revisions while the finding's
anchors (rule, parts, pins, named nets) do. The auditor cites it in the
report as `[fp:<fingerprint>]`. A finding the designer accepts goes into
`hardware/waivers.txt`, one line `<fingerprint> | <anchor> [| rev=<rev>] #
<justification>`; the designer writes the file, the auditor reads it and
lists each new waiver under "Decisions reviewed and endorsed". Two runs on
the same files give the same bytes; the `inputs` list records the SHA-256
of the files measured.
