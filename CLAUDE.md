# claude-skills

Public repository of Claude skills. One folder per skill:

```
<skill>/
  README.md        install links, what the skill does
  CHANGELOG.md     version history (outside the bundle)
  <skill>.skill    zip of skill/, with a top-level <skill>/ folder inside
  skill/           SKILL.md (frontmatter: name, description, metadata.version), references/, scripts/, assets/
```

## Roles

The top-level session is the **repo manager**. It owns git (branch, commits,
pushes, pull requests), the root README, this file, `tools/`, and the
version/release decision for each skill. It does not edit a skill's content
itself.

Each skill has a **sub-agent** in `.claude/agents/<skill>.md`, running on
Opus. Content work on a skill (SKILL.md, references, scripts, assets,
bundle, changelog entry) is delegated to that agent with a brief:
what to change, which version to target, and any user feedback verbatim.
The agent edits only its own folder, rebuilds the bundle, runs the checks,
and reports back. The manager reviews the diff, commits and opens the PR.

| Skill | Agent | State |
|---|---|---|
| `pcb-design/` | `.claude/agents/pcb-design.md` | design and deliver: gates 1–8, library, layout, production chain |
| `pcb-audit/` | `.claude/agents/pcb-audit.md` | check: per-gate audit of an existing project, run at every ⏸ gate of pcb-design |

The two skills install separately, so each ships every script it runs. A
script both need exists in both folders, byte-identical apart from a header
line naming the source skill; the check scripts (`drc_gate.py`,
`lint_stale_values.py`) are sourced in `pcb-audit`, infrastructure
(`sexpr.py`, `kicad_env.sh`) and the parts and cost
queries (`jlc_search.py`, `bom_cost.py`) in `pcb-design`. Whoever changes a shared
script briefs the other agent to refresh its copy in the same release;
`tools/check_shared_copies.py` fails on any drift or on a same-named file
that is not marked as a copy. The
findings format (`A<gate>-<nn>`, severities, status words) and the
`Decouples` field convention are shared vocabulary and change only in both
skills at once.

## Rules that apply to every skill

- **Process, not single solutions.** A lesson from a board enters a skill
  only as a question, a derivation or a step that would also help on three
  unlike boards (for example a motor power stage, a battery radio sensor, a
  low-noise amplifier). A fact about one part or one project stays in that
  project. Every number names what it is derived from and when it does not
  hold.
- **No personal data** in anything under a skill folder except the
  copyright line in `LICENSE` and the root README: no names, e-mail
  addresses, project names, board names, customer names, file paths from a
  private machine. Earlier boards are "the first board", "the second
  board". `tools/check_private.sh <skill>` must pass before a commit.
- **Version** in `skill/SKILL.md` frontmatter (`metadata.version`) and a
  dated entry at the top of `CHANGELOG.md` for every change that ships.
- **Bundle** rebuilt with `tools/build_skill.sh <skill>` whenever anything
  under `skill/` changes; never edit the `.skill` zip by hand.
- **Scripts** are Python 3 standard library or bash (the one exception is
  `sync_models.py`, which needs KiCad's bundled Python for `pcbnew` and says
  so in its header), carry a `--self-test` where they check something, and `python3 -m py_compile` / `bash -n` must
  be clean. Everything a skill's workflow needs ships inside the skill;
  a script that is not needed is deleted, not parked elsewhere.
- Commit messages describe the skill and version ("pcb-design 0.6.0: …").
- `__pycache__/` and `.DS_Store` are ignored and must not be committed.

## Tools

- `tools/build_skill.sh <skill>`: rebuilds `<skill>/<skill>.skill` from `<skill>/skill/`.
- `tools/check_private.sh <skill>`: greps the skill folder for e-mail
  addresses and for the terms in `.private-terms.txt` (git-ignored, one
  regex per line, kept locally so the terms themselves never land in the
  public repo).
- `tools/check_skill.sh <skill>`: syntax check of all scripts, self-tests,
  frontmatter/version sanity (description length and name format through
  `check_skill_metadata.py`), bundle freshness, shared copies, privacy
  check. Run before every commit that touches a skill.
- `tools/check_skill_metadata.py [SKILL.md ...]`: description ≤ 1024
  characters (after unwrapping), no angle brackets, name ≤ 64 of
  `[a-z0-9-]`; table sorted by margin. A skill within 50 characters is
  `CLOSE`: shorten before adding trigger words.
- `tools/check_shared_copies.py`: copies equal their source apart from the
  header line; same-named files in two skills are declared copies or listed
  as intentionally different (`README.md`, `preflight.sh`).

## CI

`.github/workflows/ci.yml` runs on every push to `main` and every pull
request: the tools' self-tests, `check_skill.sh` for each skill, the
metadata and shared-copies checks under Python 3.10 and 3.12, and a narrow
ruff gate (syntax, undefined names, redefinitions, mutable defaults, bare
except; ruff pinned). A new skill is added to the workflow's check_skill
steps. The private terms run in CI only when the repository secret
`PRIVATE_TERMS` is set (one regex per line); otherwise CI checks e-mail
addresses only. Dependabot keeps the action versions current.
