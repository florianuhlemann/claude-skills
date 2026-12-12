# Roadmap

Open points after pcb-audit 0.3.0 / pcb-design 0.8.0 (tooling and audit
gates taken over from a comparison with kicad-happy, MIT; re-implemented,
no code copied).

## To verify on a real project

- A KiCad 10 netlist export: how a DNP symbol and a `Tolerance` field are
  written (`audit_netlist.load_detail()` reads `(property (name "dnp"))`
  and a set `DNP` field), and that every node carries `pinfunction`
  (needed by `check_rails.py --discover`).
- `gate_summary.py --gate 4/6/7` on a full project; adjust which checks
  are required per gate if the table reads wrong.
- `diff_revisions.py` on two real tags (spot check against `git diff`),
  including a re-annotated revision and the production CSV columns.
- `check_report_sections.py` on the last real audit reports; reports
  written before 0.3.0 will fail on the verdict line or "None:" lines.
- CI on GitHub: first pull request green on 3.10 and 3.12; action tags
  `@v7` resolve (dependabot keeps them current afterwards).

## Next (not started)

Cost and speed (the goal: good boards, fast, cheap):

- Board size and layer count as a costed decision at gates 1/2 (JLC
  price tiers by area, 2L vs 4L; the default is 4L today).
- Part-count checklist for the architecture step: MCU-internal pulls,
  fewer rails, one regulator instead of two, parts that do two jobs.
- A library of proven circuit blocks (LDO, buck, USB-C, reverse
  protection, MCU core) with Basic parts, calculations and
  `rails-expect.json` ready, reused instead of designed again.
- Designer runs `check_rails.py` and `check_decoupling.py` before
  handing a gate over (copies in pcb-design), saving an audit round.
- `bom_cost.py`: part prices from the live API for a per-board cost,
  and a Basic alternative proposed for each Extended passive.

Audit tooling:

- More scripts on the findings schema: `pcb_nets.py` parity classes,
  `net_path.py --pairs`, `board_stats.py` flags, `audit_netlist.py`,
  `check_fab_files.py`. `drc_gate.py` and `lint_stale_values.py` are
  shared copies and change in both skills at once.
- `diff_revisions.py` Tier B (fresh schematic netlist per revision through
  a temporary worktree and kicad-cli).
- Datasheet extraction for Vref and limits (phase B of the rail check),
  an evidence gate for agent-written findings, derating, thermal and
  hot-loop checks, part lifecycle.
- Determinism guard in CI (run each measuring script twice, compare
  bytes), isolated-install smoke (run every self-test from a copy of the
  skill outside the repo), ratchet baselines.
