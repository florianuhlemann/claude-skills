# Audit report template

One file per audited gate and day: `docs/audits/gate<N>-<YYYY-MM-DD>.md`
in the project (a second audit on the same day appends `-2`). An audit of
several gates at once (the pre-tag audit) writes one file per gate, each
with its own verdict. The auditor writes the report and does not edit the
design; the designer answers in the response table at the bottom.

**The report gate.** `scripts/check_report_sections.py <report>` must exit
0 before the verdict is given: it reads the skeleton below, so headings
are kept exactly as written (not renamed, merged or translated), every
section has content, no placeholder in angle brackets or TODO is left, and
the verdict line agrees with the findings table. A section with nothing
to report says so in one line ("None: 12 sign-offs re-measured, all
hold."); a section that does not apply says `Not applicable: <reason>`.

**Keep it short.** Tables, one line of evidence per finding, a short
note under the table only where one line cannot carry the premise or the
consequence. Long essay reports hid stale sign-offs across rounds: the
same accepted number was carried forward three times because nobody
could find it again. Detail that does not change a verdict or a "when"
goes out.

**IDs.** `A<gate>-<nn>`, numbered from 01 per gate within this report and
unique in it. Gate numbers repeat across revisions, so outside the report
an ID is cited with the report file name: `gate7-2026-10-19/A7-03`. A
finding that comes back cites its earlier ID that way.

**Severity** (`blocker` / `major` / `minor` / `note`) drives the verdict:
any blocker → `FAIL`; majors or minors → `PASS with findings`; otherwise
`PASS`. **When** says when to act, independent of severity:
`before ordering` / `this spin if cheap` / `next revision` / `docs`.

**Evidence** is something the designer can open: `file:line`, datasheet
name and page, a measured value in mm with the two objects measured
between (routed copper, not a straight line, for any length), a script
output line quoted exactly, a live page with the date seen. "Looks wrong"
is not evidence.

**Script findings** (schema `findings/1`, written with `--findings` and
collected by `gate_summary.py` in `build/findings/`) carry a fingerprint.
Put it in the evidence cell as `[fp:D3:bc93509348be]`, or in the checks-run
line where the item is justified; `check_report_sections.py --findings
build/findings/*.json --waivers hardware/waivers.txt` reports every open
blocker, major or minor whose fingerprint the report does not mention. A
waiver (`hardware/waivers.txt`, written by the designer, never by the
auditor) is listed under "Decisions reviewed and endorsed" with its
fingerprint and justification the first time it appears, and re-confirmed
when its `rev=` is older than this revision.

```markdown
# Audit — gate <N> (<gate name>) — <YYYY-MM-DD>

| | |
|---|---|
| Project revision | <git commit / tag / file dates> |
| Gate | <N> <name>; requested <stand-alone / as the gate review of a pcb-design project> |
| Requirements used | docs/requirements.md @ <commit> (or: stated by the user in the request) |
| Coverage | full / reduced — missing: <inputs>; done instead: <…> |
| Tier | A (files) / B (kicad-cli <version>); scripts self-tested <date> |

**Verdict: <PASS / PASS with findings / FAIL>** — <n> blocker, <n> major, <n> minor, <n> note; <n> before ordering.

## Standing questions

| Question | Answer |
|---|---|
| Correct (wiring, values, calculations)? | <one or two sentences, with IDs> |
| Manufacturable? | |
| Would it work as built? | |
| Borderline values that could fail? | |
| Decisions to revisit? | |
| Signed off as OK but not true on this revision? | |

## Findings

| ID | Severity | When | Finding | Evidence | Rule / requirement |
|---|---|---|---|---|---|
| A<N>-01 | blocker | before ordering | <what is wrong, one sentence> | <file:line, page, routed mm, script line; [fp:<fingerprint>] for a script finding> | <requirement ID, rule, datasheet section> |
| A<N>-02 | major | this spin if cheap | … | … | … |

<Only where one line is not enough: premise checked (source and value),
consequence with a number, what would close it (the criterion, not the
fix).>

## Signed off as OK but not true on this revision

| Claim (where) | Evidence then | Measured now | Finding |
|---|---|---|---|
| <"loop < 5 mm, 2 vias" — review document, CHANGELOG> | <revision, method> | <net_path.py: routed mm, vias> | A<N>-0x |

<Changes since the revision the claims were made on: diff_revisions.py <tag> WORKTREE --markdown; the re-run gates it lists are the ones re-measured here.>

## Checked and found correct

| Item | Source checked |
|---|---|
| <pin map of U1, all pins> | <datasheet, table/page; netlist export or pcb_nets.py> |
| <C-05 recomputed with the netlist values> | <calculations.md, datasheet page> |

## Decisions reviewed and endorsed

| Decision | Why it stands |
|---|---|
| <architecture or part choice the designer need not revisit> | <one line with the number> |
| <waiver [fp:<fingerprint>], hardware/waivers.txt line, rev> | <its justification checked against the source> |

## Checks run

| Check | Command / source | Result |
|---|---|---|
| Tier | preflight.sh | A / B |
| Parity | pcb_nets.py <pcb> --netlist <net> | 0 differences |
| Netlist | audit_netlist.py <net> --corrupt | <n> ok, 0 FAIL; corruption detected |
| Board | board_stats.py <pcb> | flags: … |
| Fab files | check_fab_files.py <gerbers.zip> --board <pcb> --size WxH | OK / misses |
| Lengths | net_path.py <pcb> --pairs <claims.txt> | <n> pairs, <n> over the claim |
| Decoupling | check_decoupling.py <net> <pcb> --findings build/findings/decoupling.json | table below |
| Rails | check_rails.py <net> --discover --corrupt | <n> checks, worst case in window; corruption detected; <n> unverified dividers justified |
| Gate summary | gate_summary.py --gate <N> | PASS / WARN / FAIL / INCOMPLETE; table below |
| Findings | findings_gate.py build/findings/*.json --waivers hardware/waivers.txt | <n> open, <n> waived, 0 stale |
| Changes | diff_revisions.py <last audited tag> WORKTREE | re-run gates: <list> |
| Report gate | check_report_sections.py <this report> --findings build/findings/*.json | OK |
| Taken as given | <shipped ERC report, date>; <shipped DRC report, date>; <live stock not reachable: project table of date>; <physical check not possible: …> | |

<Paste the gate_summary.py table, the check_decoupling.py and check_rails.py
tables and every lint list here; one line per listed item: justified
(where) or finding ID; distinct justification strings / rows.>

## Premises verified

| Premise | Source checked | Value |
|---|---|---|
| <fab minimum, datasheet limit, pin function, part category> | <page / URL / board file> | <value, date> |

## Not checked

<Item — reason (input missing, tool missing, out of scope for this gate).>

## Designer response (filled by the designer)

| ID | Status | Fix location / numbers |
|---|---|---|
| A<N>-01 | closed / decided / gated / firmware / declined with numbers | <file, section, rev; for gated: measurement, probe point or method, accept limit; for declined: the numbers that refute the premise> |
```

The gate stays open until every ID has a status. `closed` means the fix
is in the files and the check that found it was re-run; `gated` names the
measurement, the probe point or method and the accept limit (and the gate
or build where it is taken); `declined with numbers` carries the numbers
that refute the premise, and the auditor checks those numbers before
accepting.
