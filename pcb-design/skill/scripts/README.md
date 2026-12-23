# Scripts

Thirteen scripts, all shipped with the skill. Python 3 standard library
and bash; `sexpr.py` is the shared S-expression module; only
`sync_models.py` needs KiCad's bundled Python (`pcbnew`). Every Python
script that checks something carries a `--self-test` with a planted
failure; `preflight.sh` runs them all. The project files a script reads
are part of the skill's project structure (`SKILL.md`) and documented in
the script's header. The scripts live in the skill's folder
(`<skill dir>/scripts/`), not the project's; run them with the project
as working directory or argument.

| Script | When | Purpose |
|---|---|---|
| `preflight.sh` | step 0 | Is kicad-cli found, is the JLC parts API reachable, which optional tools exist; prints the manual fallback for each missing one. |
| `kicad_env.sh` | always | `source` it: sets `KICAD_CLI` and `KICAD_PYTHON` (macOS bundle path included). |
| `jlc_search.py "<kw or Cxxxx>"` | gates 2–3 | JLC parts API: LCSC code, Basic/Preferred/Extended, assembly type, stock, price; `--economic`, `--basic`, `--json`, `--datasheet DIR` downloads the PDF. Fails loudly with the manual procedure when the API is unreachable. |
| `bom_cost.py <net> [--pcb <board>] [--qty N] [--live] [--markdown <out>]` | gates 4 and 7 | Cost gate: JLC lines and placements per category, standard-only lines, Economic vs Standard assembly fees for the order (published JLC fees with their date), findings (standard-only, Extended passive, no LCSC or category, stale category) and suggestions that save a line (one package per value, near resistor values, one decoupling value, single-placement Extended); dividers and sense resistors are not merged. `--markdown` writes the README counts. Source of pcb-audit's copy. |
| `pdf_grep.sh <pdf> <regex>` | gate 3 | Page numbers and matching lines for citations in `docs/parts/`. Needs poppler (`pdftotext`, `pdfinfo`). |
| `build_lib.py [project]` | gate 5 | Builds `lib/<name>.kicad_sym`, `.pretty`, `3d/` and the lib tables from `lib/manifest.json` (format in the header); renames need a datasheet "checked" note; `lib/lib_patches.py` hook for project edits. |
| `fp_silk.py lib / check / board <pcb>` | gates 5–6 | Applies the footprint silk convention to the library, lints silk-to-pad clearance, syncs graphics into a placed board; kinds inferred, overrides in `lib/silk-kinds.json`. |
| `sync_models.py <pcb> [--lib] [--graphics]` | gates 5–6 | Copies the library's 3D models (and selected graphics) onto a routed board without re-placing. pcbnew Python, run unpiped. |
| `sexpr.py` | — | Shared S-expression parse/dump used by the scripts above. |
| `drc_gate.py drc.json allowlist` | gates 6–7 | Errors, unconnected items and parity always fail; a warning passes only with an exact allowlist line carrying a justification; stale lines fail. Needed because kicad-cli 10 ignores the project's DRC exclusions. Copy; the source lives in pcb-audit. |
| `lint_stale_values.py <project>` | before every tag | "Previous values" from `docs/key-values.md` must not survive anywhere (CHANGELOG, retrospective, `docs/history/` exempt). Copy; the source lives in pcb-audit. |
| `fix_cpl_rotation.py` | gate 7 | KiCad position CSV → JLC CPL: rotation table, placement at the pad centre (`--pcb`; a hand-set centre per footprint in the table), BOM filter with designator ranges expanded (`--bom`); names the parts whose rotation no JLC preview has confirmed. Called by the export chain. |
| `export_production.sh <project> <rev>` | gate 7 | Tag check, optional `scripts/regenerate.sh` hook, stale-value lint, revision check (title block / silk carry `rev <rev>` or `v<rev>`; a bare number does not count), ERC, DRC gated by the allowlist, gerbers (copper layers read from the board) and drills on one origin (drill/place origin; warns when the board sets none), BOM split JLC / hand-fit with one row per part number, CPL, PDFs, STEP, renders. |

## Not shipped

The check scripts (netlist audit, pad-exit and track-geometry lints,
claims pass, decoupling check, fab-file alignment check) live in the
pcb-audit skill and run at its gate audits. Schematic/board generators and the `regenerate.sh`
hook, routing finishers, pour and resistance-budget tools depend on one
board's geometry and stay in that project. The export chain calls
`scripts/regenerate.sh` only if the project has one.
