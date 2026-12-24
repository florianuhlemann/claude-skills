# Scripts

Twenty-five files, all shipped with the skill. Python 3 standard library and
bash, no pcbnew, no KiCad needed except where marked Tier B. Options, input
formats, rules and limits stand in each script's header (`--help` or the first
lines). Every script that checks something has a `--self-test` with planted
failures; `preflight.sh` runs them all and prints the tier. Run a negative control
once on the real project too (`--corrupt`, or one fault planted in a copy).
`scripts/` is this skill's folder; the working directory is the project.

**Tier A** (always) reads the project files: `.kicad_pcb`, a netlist export,
gerbers and drills. **Tier B** (with kicad-cli) adds fresh ERC, DRC and netlist
exports. Without an export `pcb_nets.py --write-net` writes the board's pad nets in
the same form.

| Script | Gate | Tier | Purpose |
|---|---|---|---|
| `preflight.sh` | step 0 | — | python3, kicad-cli, every self-test; prints Tier A or B. |
| `check_gate_docs.py --gate 1\|2\|3 [--documents] [--list]` | 1–3 | A | Are the sections, tables and entries there that this gate needs (gate 3: an entry with page per part, a result per C-nn, no empty absolute-maximum cell); gates 1 and 2: is every G1-nn / G2-nn answered with evidence in the newest report. `--documents`: the designer before handover. `--list`: the table for the report. |
| `check_constraints.py --gate N [--constraints <csv>] [--asked <md>] [--wording]`, `--questions` | 2–8 | A | Register and "asked" lists: first the gaps (who was not asked what), then faulty rows, then the wording as one count (`--wording` lists it); assumptions and measurements to judge are listed to be read. Exit 2 without a register; the auditor may pass his own. |
| `check_connector.py <interfaces.md or csv> [--connector J5] [--rows 2] [--supply REGEX]` | 2, 4 | A | Which contact meets which with a mirrored cable or one contact off. BAD, SHORT, TABLE. The document may say `Keyed: <reason>` and `Dir` SW with "closes to <contact>"; what was taken from it is printed. |
| `check_rails.py <net> [--expect <json>] [--discover] [--findings <out>] [--waivers <file>] [--corrupt]`, or `--values` | 2, 3, 4 | A/B | Output or threshold recomputed from the divider in the netlist (or the planned one), every tolerance corner against the window; trip and release (`rising`, `falling`); strings of resistors with pins at the inner nodes; load regulation; undeclared dividers. |
| `board_stats.py <pcb> [--pro] [--json]` | every audit | A | Outline, layers, stackup, tracks per class, vias, zones and fill pieces, hole table, parts, DFM figures; `--strict` exits 1 on a flag. |
| `pcb_nets.py <pcb> [--netlist <net>] [--write-net <out>]` | 4, 6 | A | Pad → net map; parity with the export; the board as a netlist. |
| `net_path.py <pcb> <REF.PAD> <REF.PAD> [--no-via]`, `--pairs <file>` | 6, 7 | A | Routed copper length and vias between two pads, or a list of claimed lengths. |
| `check_fab_files.py <dir or zip> [--board <pcb>] [--size WxH]` | 7 | A | On the files that are ordered: a flash at every plated drill, holes inside the outline, size, drill table, layers. |
| `audit_netlist.py <net> [--corrupt]` | 4 | A/B | Pin by pin against `docs/netlist-expect.json`, plus the project's `scripts/netlist_checks.py`. It repeats reading errors of the documents the expectation was made from. |
| `check_decoupling.py <net> [<pcb>] [--constraints <csv>]` | 4, 6 | A/B | `Decouples` field audit D1–D7: assigned, right net, every supply pin, distance, reach without via, nearest cap, return via. |
| `check_entry_angles.py`, `check_track_geometry.py <pcb>` | 6 | A | House taste: pad exits; zero-length and duplicate segments, odd angles, acute corners. |
| `drc_gate.py drc.json allowlist` | 6, 7 | B | Errors, unconnected items and parity fail; a warning passes only with an exact, justified allowlist line; stale lines fail. |
| `lint_stale_values.py <project> [--claims]` | 7 | A | "Previous values" of `docs/key-values.md` survive nowhere; exempt: CHANGELOG, retrospective, `docs/history/`, `docs/audits/`, lines and sections marked "(history)". `--claims` lists untraced sentences. |
| `jlc_search.py <keyword or Cxxxxx ...>` | 2 | A, network | JLC's parts library live: stock, category, assembly type, price, attributes; counts candidates without a value for a `--where` field. |
| `bom_cost.py <net or parts.csv> [--live] [--pcb <board>] [--qty N] [--strict]` | 2, 4, 7 | A | Category mix, standard-only lines, assembly fees with their date, temperature range from the parts, lines that could be merged. |
| `findings.py`, `findings_gate.py <json ...> [--waivers <file>] [--fail-on major] [--strict]` | 3–7 | A | Shared findings format with stable fingerprints; open findings, waivers of a blocker and stale waivers fail. |
| `diff_revisions.py <base> <head> [--pairs] [--expect-no-changes-in ...]` | sweep, 7, 8 | A | What changed between two revisions after renames, which gates re-run, audited = shipped. |
| `check_report_sections.py <report.md> [--findings ...] [--waivers ...]` | every audit | — | Report gate: sections filled, verdict = table, evidence, IDs, gate checks, originals read and measurements judged, method gap, "recalculated" with numbers, fingerprints cited. |
| `gate_summary.py [--project .] [--gate N] [--strict] [--json <out>]` | every audit | A/B | Runs what applies at the gate and asks only for what exists then; one table, PASS / WARN / FAIL / INCOMPLETE. Writes `build/findings/*.json`. |
| `pcb_board.py`, `sexpr.py`, `kicad_env.sh` | — | — | Shared board reader and copper walkers (tracks join by copper overlap); S-expression parser; `KICAD_CLI` for Tier B. |

`drc_gate.py` and `lint_stale_values.py` are sourced here, pcb-design ships
copies; `sexpr.py`, `kicad_env.sh`, `bom_cost.py` and `jlc_search.py` are copies
of pcb-design's. The header line names the source; change both in one release.

**Waivers.** A finding is cited as `[fp:<fingerprint>]`. The designer accepts one in
`hardware/waivers.txt`: `<fingerprint> | <anchor> [| rev=<rev>] # <justification>`;
rules in `references/audit-procedure.md`.
