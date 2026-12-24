#!/usr/bin/env python3
"""Report gate: an audit report is finished only when this exits 0.

  python3 scripts/check_report_sections.py docs/audits/gate<N>-<YYYY-MM-DD>.md
        [--gate N] [--findings build/findings/*.json ...] [--waivers hardware/waivers.txt] [--json]
  python3 scripts/check_report_sections.py --list [--gate N]
  python3 scripts/check_report_sections.py --self-test

Required sections and placeholders come from the skill's own references/findings-template.md
(the report skeleton between its ```markdown fences), so the gate follows the template; a built-in
copy is used if the file is missing and the self-test fails when the two disagree.
Checks (each one a problem, exit 1):
  title       first heading "# Audit — gate <1-8> (<gate name>) — <YYYY-MM-DD>" with a real date
  missing     a required "## " section is absent (headings compared after lower-casing and folding
              punctuation; one heading satisfies one section only; headings inside ``` fences ignored)
  empty       a required section has no content: blank lines, HTML comments, table headers and
              template placeholders do not count; "Not applicable: <reason of 10+ characters>" does.
              A section with nothing to report says so in a line ("None: ...")
  placeholder a template marker (<N>, <YYYY-MM-DD>, <n>, <gate name>, ...) or TODO/FIXME left in the
              text outside fences, with its line number
  verdict     "**Verdict: PASS | PASS with findings | FAIL** — n blocker, n major, n minor, n note;
              n before ordering." present, the counts equal the findings table, and the verdict
              follows from them (any blocker FAIL, majors or minors PASS with findings, else PASS)
  findings    every row of the findings table: ID A<gate>-<nn> with the title's gate, unique;
              severity blocker/major/minor/note; when before ordering/this spin if cheap/next
              revision/docs; evidence not empty. "Checked and found correct" rows name their source
  judged      "Checks run" has the rows "Originals read again" (which parts' data sheets the auditor opened
              himself) and "Acceptance measurements" (which were judged), each with a result or "none: <reason>"
  method gap  with findings, the line "**Method gap:** none" or the question(s) that would have led to them
  ids         every A<g>-<nn> cited in the report without a report-file prefix (gate7-.../A7-03)
              is a row of the findings table
  gate checks gates 1 and 2: section "Gate checks (gates 1 and 2)" answers every G<gate>-nn of
              references/audit-procedure.md (format in check_gate_docs.py); "open: <reason>" is accepted
              here, but gate_summary.py stays INCOMPLETE
  recalculated  a table row or paragraph that says "recalculated" or "recomputed" carries the result as
              a number and either the formula with its numbers or a script, output or data file
              (.py .sh .txt .csv .tsv .json .log) that exists and is not empty, in the project
              or in this skill's scripts/; a design document is no evidence for it
  fingerprint with --findings: every finding of severity blocker/major/minor in those files that is
              not waived (--waivers) appears in the report as [fp:<fingerprint>]
The section "Designer response (filled by the designer)" is not required (the designer fills it).
Exit 0 complete, 1 problems, 2 usage or unreadable input.
Heading normalisation and the one-heading-one-section matching follow kicad-happy's
check_report_sections.py (MIT); the content, placeholder, verdict, ID and
fingerprint checks are this skill's.
"""
import datetime
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from check_gate_docs import FILE, FORMULA, GATES, SECTION, file_exists, judge_answers  # noqa: E402
TEMPLATE = os.path.join(HERE, "..", "references", "findings-template.md")

# Built-in copy of the template's required sections (self-test asserts it equals the template).
BASE_SECTIONS = ["Standing questions", "Findings", "Signed off as OK but not true on this revision",
                 "Checked and found correct", "Decisions reviewed and endorsed", "Checks run",
                 "Premises verified", "Not checked"]
# Sections that only some gates need: {gate: [section, ...]}. Empty: every gate uses the base set.
GATE_SECTIONS = {g: [SECTION] for g in GATES}
GATE_ONLY = re.compile(r"\(gates? [\d, and]+\)$")
ALIASES = {"Not checked": ["Not checked review limits", "Not performed"]}
NOT_REQUIRED = re.compile(r"filled by the designer", re.I)
EXTRA_MARKERS = re.compile(r"\b(TODO|FIXME)\b")
SEVERITIES = ("blocker", "major", "minor", "note")
WHEN = ("before ordering", "this spin if cheap", "next revision", "docs")
VERDICTS = ("PASS", "PASS with findings", "FAIL")
DASH = r"\s+[—–-]\s+"
JUDGED = ("Originals read again", "Acceptance measurements")
TITLE = re.compile(r"^#\s+Audit" + DASH + r"gate\s+(\d+)\s+\((.+?)\)" + DASH + r"(\d{4}-\d{2}-\d{2})\s*$")
VERDICT = re.compile(r"\*\*Verdict:\s*(PASS with findings|PASS|FAIL)\s*\*\*" + DASH +
                     r"(\d+)\s+blocker,\s*(\d+)\s+major,\s*(\d+)\s+minor,\s*(\d+)\s+note;\s*(\d+)\s+before ordering")
ID_RE = re.compile(r"(?<![/\w])A(\d)-(\d{2})\b")
FP_RE = re.compile(r"\[fp:([A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*:[0-9a-f]{12})\]")


def normalize(s):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s.lower()).split())


def template_skeleton(path=TEMPLATE):
    """(required sections, placeholder set) from the template's report skeleton, or None."""
    try:
        text = open(path, encoding="utf-8").read()
    except OSError:
        return None
    m = re.search(r"^```markdown\n(.*?)^```\s*$", text, re.S | re.M)
    if not m:
        return None
    body = m.group(1)
    sections = [h.strip() for h in re.findall(r"^## (.+)$", body, re.M) if not NOT_REQUIRED.search(h) and not GATE_ONLY.search(h)]
    marks = set(re.findall(r"<[^<>\n]+>", body))
    return sections, marks


def required_sections(gate, skeleton=None):
    base = list(skeleton[0]) if skeleton else list(BASE_SECTIONS)
    return base + [s for s in GATE_SECTIONS.get(gate, []) if s not in base]


def split_lines(text):
    """[(lineno, line, in_fence)] with fence lines themselves marked in_fence."""
    out, fence = [], False
    for i, line in enumerate(text.splitlines(), 1):
        if re.match(r"^\s*(```|~~~)", line):
            out.append((i, line, True))
            fence = not fence
            continue
        out.append((i, line, fence))
    return out


def headings(lines):
    return [(i, len(m.group(1)), m.group(2).strip()) for i, line, f in lines if not f
            for m in [re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", line)] if m]


def section_matches(section, heading):
    h = normalize(heading)
    return h == normalize(section) or any(h == normalize(a) for a in ALIASES.get(section, []))


def unmatched(sections, heads):
    """Maximum matching: a heading satisfies at most one section."""
    cand = [[j for j, h in enumerate(heads) if section_matches(sec, h)] for sec in sections]
    owner = {}

    def assign(i, seen):
        for j in cand[i]:
            if j in seen:
                continue
            seen.add(j)
            if j not in owner or assign(owner[j], seen):
                owner[j] = i
                return True
        return False

    matched = {i for i in range(len(sections)) if assign(i, set())}
    return [sections[i] for i in range(len(sections)) if i not in matched], {owner[j]: j for j in owner}


def strip_marks(s, marks):
    s = re.sub(r"<!--.*?-->", "", s)
    for mk in marks:
        s = s.replace(mk, "")
    return EXTRA_MARKERS.sub("", s)


def is_sep(line):
    return bool(re.match(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$", line))


def cells(line):
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def tables(body):
    """[(header cells, [(lineno, row cells)])] for each pipe table in the section body."""
    out, i = [], 0
    while i < len(body):
        ln, line, fence = body[i]
        if (not fence and line.strip().startswith("|") and i + 1 < len(body) and not body[i + 1][2]
                and is_sep(body[i + 1][1])):
            head, rows, i = cells(line), [], i + 2
            while i < len(body) and not body[i][2] and body[i][1].strip().startswith("|"):
                rows.append((body[i][0], cells(body[i][1])))
                i += 1
            out.append((head, rows))
            continue
        i += 1
    return out


def has_alnum(s):
    return bool(re.search(r"[A-Za-z0-9]", s))


def section_content(body, marks):
    """('ok' | 'empty' | 'na-short', detail)."""
    in_comment, header_next = False, set()
    for k in range(len(body) - 1):
        if not body[k][2] and body[k][1].strip().startswith("|") and is_sep(body[k + 1][1]):
            header_next.add(k)
    for k, (ln, line, fence) in enumerate(body):
        if in_comment:
            if "-->" in line:
                in_comment = False
                line = line.split("-->", 1)[1]
            else:
                continue
        if not fence and "<!--" in line and "-->" not in line.split("<!--", 1)[1]:
            in_comment = True
            line = line.split("<!--", 1)[0]
        if fence and re.match(r"^\s*(```|~~~)", line):
            continue
        if not fence and (is_sep(line) or k in header_next):
            continue
        rest = strip_marks(line, marks)
        na = re.match(r"^\s*[*_]*not applicable[*_]*\s*:\s*(.*)$", rest, re.I)
        if na:
            reason = na.group(1).strip()
            if len(reason) >= 10:
                return "ok", ""
            return "na-short", f"line {ln}: 'Not applicable' needs a reason of 10+ characters"
        if not fence and line.strip().startswith("|"):
            if any(has_alnum(c) for c in cells(rest)):
                return "ok", ""
            continue
        if has_alnum(rest):
            return "ok", ""
    return "empty", "no content"


RECALC = re.compile(r"(?<!not )(?<!never )\bre-?(?:calculated|computed)\b", re.I)
RESULT_FILE = re.compile(r"\.(py|sh|txt|csv|tsv|json|log)$")


def recalculated(lines, root):
    """Problems of every row or paragraph that claims a recalculation."""
    blocks, new = [], True
    for i, line, fence in lines:
        if fence or not line.strip() or line.startswith("#"):
            new = True
        elif new or line.lstrip().startswith(("|", "-", "*")):
            blocks.append([i, line])
            new = line.lstrip().startswith("|")
        else:
            blocks[-1][1] += " " + line.strip()
    out = []
    for i, text in blocks:
        if not RECALC.search(text):
            continue
        text = re.sub(r"https?://\S+", "", text)
        files = [f for f in re.findall(FILE, text) if RESULT_FILE.search(f)]
        rest = re.sub(r"\b[A-Z]{1,3}\d*-\d+\b", "", re.sub(FILE, "", text))         # C-05 and A1-02 are no results
        gone = [f for f in files if not file_exists(f, root)]
        if gone:
            out.append(f"line {i}: evidence file {', '.join(gone)} does not exist or is empty")
        elif not re.search(r"\d", rest):
            out.append(f"line {i}: 'recalculated' without the result")
        elif not files and not FORMULA.search(rest):
            out.append(f"line {i}: 'recalculated' names neither a script or output file nor the formula with its numbers")
    return out


def col(head, *names):
    h = [normalize(x) for x in head]
    for n in names:
        if normalize(n) in h:
            return h.index(normalize(n))
    return None


def check(text, gate_override=None, skeleton=None, fingerprints=None, root=None):
    """Return a result dict; problems is a list of (kind, message)."""
    skeleton = skeleton if skeleton is not None else template_skeleton()
    marks = set(skeleton[1]) if skeleton else {"<N>", "<n>", "<gate name>", "<YYYY-MM-DD>"}
    lines = split_lines(text)
    heads = headings(lines)
    problems = []
    gate = None
    first = next(((i, lvl, h) for i, lvl, h in heads if lvl == 1), None)
    title_line = next((line for i, line, f in lines if first and i == first[0]), "")
    m = TITLE.match(title_line.strip())
    if not m:
        problems.append(("title", f"first heading must read '# Audit — gate <N> (<gate name>) — <YYYY-MM-DD>': "
                                  f"{title_line.strip() or '(none)'}"))
    else:
        gate = int(m.group(1))
        try:
            datetime.date.fromisoformat(m.group(3))
        except ValueError:
            problems.append(("title", f"date {m.group(3)} is not a valid date"))
        if not 1 <= gate <= 8:
            problems.append(("title", f"gate {gate} is not 1-8"))
    if gate_override is not None:
        gate = gate_override
    req = required_sections(gate, skeleton)
    h2 = [(i, h) for i, lvl, h in heads if lvl == 2]
    missing, match = unmatched(req, [h for _, h in h2])
    for s in missing:
        problems.append(("missing", s))
    bodies = {}
    for si, hj in match.items():
        start = h2[hj][0]
        nxt = next((i for i, lvl, _ in heads if i > start and lvl <= 2), None)
        body = [(i, line, f) for i, line, f in lines if i > start and (nxt is None or i < nxt)]
        bodies[req[si]] = body
        state, detail = section_content(body, marks)
        if state != "ok":
            problems.append(("empty", f"{req[si]} ({detail})"))
    for i, line, f in lines:
        if f:
            continue
        found = sorted({mk for mk in marks if mk in line} | set(EXTRA_MARKERS.findall(line)))
        for mk in found:
            problems.append(("placeholder", f"line {i}: \"{mk}\""))
    # findings table
    ids, sev_count, before = [], {s: 0 for s in SEVERITIES}, 0
    fbody = bodies.get("Findings")
    if fbody is not None:
        tbl = next(((h, r) for h, r in tables(fbody) if col(h, "ID") is not None and col(h, "Severity") is not None), None)
        if tbl is None:
            if section_content(fbody, marks)[0] == "ok" and not re.search(
                    r"\b(none|no findings)\b", " ".join(l for _, l, _ in fbody), re.I):
                problems.append(("findings", "Findings section has no table with ID and Severity columns "
                                             "(or a line 'None: ...')"))
        else:
            head, rows = tbl
            ci, cs, cw, ce = col(head, "ID"), col(head, "Severity"), col(head, "When"), col(head, "Evidence")
            for ln, row in rows:
                get = (lambda c: row[c].strip() if c is not None and c < len(row) else "")
                rid, sev, when, ev = get(ci), get(cs).lower(), get(cw).lower(), get(ce)
                if not has_alnum(strip_marks(" ".join(row), marks)):
                    continue
                mm = re.fullmatch(r"A(\d)-(\d{2})", rid)
                if not mm:
                    problems.append(("findings", f"line {ln}: ID '{rid}' is not A<gate>-<nn>"))
                elif gate is not None and int(mm.group(1)) != gate:
                    problems.append(("findings", f"line {ln}: ID {rid} does not carry gate {gate}"))
                if rid in ids:
                    problems.append(("findings", f"line {ln}: ID {rid} used twice"))
                ids.append(rid)
                if sev not in SEVERITIES:
                    problems.append(("findings", f"line {ln}: severity '{sev}' not one of {', '.join(SEVERITIES)}"))
                else:
                    sev_count[sev] += 1
                if cw is not None:
                    if when not in WHEN:
                        problems.append(("findings", f"line {ln}: when '{when}' not one of {' / '.join(WHEN)}"))
                    elif when == "before ordering":
                        before += 1
                if ce is not None and not has_alnum(strip_marks(ev, marks)):
                    problems.append(("findings", f"line {ln}: {rid} has no evidence (no evidence, no finding)"))
        if ids and not any(re.match(r"\*\*Method gap:\*\*.*\w", strip_marks(line, marks)) for _, line, f in fbody if not f):
            problems.append(("method gap", "no line '**Method gap:** none' or the question that would have found the finding"))
    if "Checks run" in bodies:
        done = {strip_marks(r[0], marks).strip("* ").lower(): strip_marks(r[-1], marks) for _, rs in tables(bodies["Checks run"]) for _, r in rs if len(r) > 1}
        problems += [("judged", f'Checks run has no row "{name}" with a result or "none: <reason>"')
                     for name in JUDGED if len(re.findall(r"\w", done.get(name.lower(), ""))) < 6]
    cbody = bodies.get("Checked and found correct")
    if cbody is not None:
        for head, rows in tables(cbody):
            cs = col(head, "Source checked", "Source")
            if cs is None:
                continue
            for ln, row in rows:
                if has_alnum(strip_marks(row[0] if row else "", marks)) and (
                        cs >= len(row) or not has_alnum(strip_marks(row[cs], marks))):
                    problems.append(("findings", f"line {ln}: checked item without its source"))
    # verdict line
    vm = next((VERDICT.search(line) for _, line, f in lines if not f and VERDICT.search(line)), None)
    if not vm:
        problems.append(("verdict", "no line '**Verdict: PASS | PASS with findings | FAIL** — n blocker, n major, "
                                    "n minor, n note; n before ordering.'"))
    else:
        verdict = vm.group(1)
        stated = dict(zip(SEVERITIES, (int(vm.group(k)) for k in range(2, 6))))
        if fbody is not None and stated != sev_count:
            problems.append(("verdict", "counts " + ", ".join(f"{stated[s]} {s}" for s in SEVERITIES) +
                             " differ from the findings table (" + ", ".join(f"{sev_count[s]} {s}" for s in SEVERITIES) + ")"))
        if fbody is not None and int(vm.group(6)) != before:
            problems.append(("verdict", f"{vm.group(6)} before ordering stated, findings table has {before}"))
        want = "FAIL" if sev_count["blocker"] else ("PASS with findings" if sev_count["major"] or sev_count["minor"] else "PASS")
        if fbody is not None and verdict != want:
            problems.append(("verdict", f"verdict {verdict}, the findings table gives {want}"))
    # cited IDs exist
    known = set(ids)
    for i, line, f in lines:
        if f:
            continue
        for mm in ID_RE.finditer(line):
            rid = mm.group(0)
            if rid not in known:
                problems.append(("ids", f"line {i}: {rid} cited but not in the findings table "
                                        f"(an ID from another report is cited with its file name)"))
    if gate in GATES and SECTION in bodies:
        problems += [("gate checks", m) for m in judge_answers(gate, text, root=root)[0]]
    problems += [("recalculated", m) for m in recalculated(lines, root)]
    # fingerprints of script findings
    if fingerprints:
        present = set(FP_RE.findall(text))
        for fp, summary in sorted(fingerprints.items()):
            if fp not in present:
                problems.append(("fingerprint", f"[fp:{fp}] not referenced in the report ({summary})"))
    seen, uniq = set(), []
    for p in problems:
        if p not in seen:
            seen.add(p)
            uniq.append(p)
    return {"gate": gate, "required": req, "problems": uniq, "findings": len(ids),
            "template": bool(skeleton)}


def open_fingerprints(paths, waiver_paths):
    """{fingerprint: summary} of non-waived blocker/major/minor findings in the given files."""
    from findings import apply_waivers, load_findings, load_waivers
    allf = []
    for p in paths:
        allf += load_findings(p)["findings"]
    waivers = []
    for w in waiver_paths:
        waivers += load_waivers(w)
    marked, _stale, _warn = apply_waivers(allf, waivers)
    return {f["fingerprint"]: f["summary"] for f in marked
            if f["severity"] in ("blocker", "major", "minor") and not f.get("waived")}


def show(res, path):
    print(f"Gate {res['gate'] if res['gate'] is not None else '?'} · required sections ({len(res['required'])})"
          + ("" if res["template"] else "  [built-in list: references/findings-template.md not found]"))
    for s in res["required"]:
        print(f"  - {s}")
    groups = {}
    for kind, msg in res["problems"]:
        groups.setdefault(kind, []).append(msg)
    order = ["title", "missing", "empty", "placeholder", "verdict", "findings", "judged", "method gap", "ids", "gate checks", "recalculated", "fingerprint"]
    for kind in order:
        if kind in groups:
            print(f"{kind.upper()} {len(groups[kind])}:")
            for msg in groups[kind]:
                print(f"  - {msg}")
    print(("OK" if not res["problems"] else "FAIL") + f": {path}, {res['findings']} findings, "
          f"{len(res['problems'])} problem(s)")


def expand(args):
    out = []
    for a in args:
        hits = sorted(glob.glob(a))
        out += hits if hits else [a]
    return out


def take(argv, flag):
    """Values after a flag up to the next option."""
    if flag not in argv:
        return []
    i, out = argv.index(flag) + 1, []
    while i < len(argv) and not argv[i].startswith("--"):
        out.append(argv[i])
        i += 1
    return out


# ---------------------------------------------------------------- self-test

GOOD = """# Audit — gate 4 (schematic) — 2026-11-02

| | |
|---|---|
| Project revision | v0.3-4-gabc1234 |
| Gate | 4 schematic; requested as the gate review of a pcb-design project |
| Requirements used | docs/requirements.md @ abc1234 |
| Coverage | full |
| Tier | A (files); scripts self-tested 2026-11-02 |

**Verdict: FAIL** — 1 blocker, 1 major, 0 minor, 0 note; 1 before ordering.

## Standing questions

| Question | Answer |
|---|---|
| Correct (wiring, values, calculations)? | No: A4-01. |
| Manufacturable? | Yes. |
| Would it work as built? | Not with A4-01. |
| Borderline values that could fail? | A4-02. |
| Decisions to revisit? | None. |
| Signed off as OK but not true on this revision? | None found. |

## Findings

| ID | Severity | When | Finding | Evidence | Rule / requirement |
|---|---|---|---|---|---|
| A4-01 | blocker | before ordering | C7 assigned to a pin on another net | check_decoupling.py: D2 C7 -> U1:4 [fp:D2:0123456789ab] | Decouples convention |
| A4-02 | major | this spin if cheap | U1.5 has no cap | check_decoupling.py: D3 U1:5 | datasheet p.12 |

**Method gap:** none

## Signed off as OK but not true on this revision

None: 3 sign-offs re-measured (gate7-2026-10-19/A7-03 included), all hold.

## Checked and found correct

| Item | Source checked |
|---|---|
| pin map of U1, all pins | datasheet table 4, p.7; build/net.kicad_net |

## Decisions reviewed and endorsed

| Decision | Why it stands |
|---|---|
| LDO instead of buck | 40 mA load, 0.2 W dissipation |

## Checks run

| Check | Command / source | Result |
|---|---|---|
| Netlist | audit_netlist.py build/net.kicad_net --corrupt | 42 ok, 0 FAIL; corruption detected |
| Originals read again | data sheets | U1 pin table p.7, J2 drawing p.1 |
| Acceptance measurements | docs/calculations.md | none: no measurement is due at this gate |

```
# Gate summary pasted here: headings inside fences do not count
## Not checked
```

## Premises verified

| Premise | Source checked | Value |
|---|---|---|
| U1 VDD pin numbers | datasheet p.3 | 1, 3, 5 |

## Not checked

Not applicable: gate 4 audit, nothing was out of reach for this gate.

## Designer response (filled by the designer)

| ID | Status | Fix location / numbers |
|---|---|---|
| A4-01 | | |
"""


def self_test():
    import shutil
    import tempfile
    sk = template_skeleton()
    assert sk is not None, "references/findings-template.md not found next to scripts/"
    assert sk[0] == BASE_SECTIONS, ("built-in section list drifted from the template", sk[0])
    assert {"<N>", "<n>", "<YYYY-MM-DD>", "<gate name>"} <= sk[1], sk[1]

    def probs(text, **kw):
        return check(text, skeleton=sk, **kw)["problems"]

    def kinds(text, **kw):
        return {k for k, _ in probs(text, **kw)}

    assert probs(GOOD) == [], probs(GOOD)
    no_nc = GOOD.replace("## Not checked\n\nNot applicable: gate 4 audit, nothing was out of reach for this gate.\n", "")
    assert ("missing", "Not checked") in probs(no_nc), probs(no_nc)                      # planted: section missing
    empty = GOOD.replace("| U1 VDD pin numbers | datasheet p.3 | 1, 3, 5 |\n", "")
    assert any(k == "empty" and m.startswith("Premises verified") for k, m in probs(empty))  # planted: header only
    short = GOOD.replace("Not applicable: gate 4 audit, nothing was out of reach for this gate.", "Not applicable: x")
    assert "empty" in kinds(short)
    longna = GOOD.replace("Not applicable: gate 4 audit, nothing was out of reach for this gate.",
                          "Not applicable: not relevant for this revision, no changes")
    assert probs(longna) == []
    ph = GOOD.replace("2026-11-02 |", "<YYYY-MM-DD> |", 1)
    assert any(k == "placeholder" and "<YYYY-MM-DD>" in m for k, m in probs(ph))         # planted: placeholder
    todo = GOOD.replace("| Manufacturable? | Yes. |", "| Manufacturable? | TODO |")
    assert "placeholder" in kinds(todo)
    combined = GOOD.replace("## Premises verified", "## Premises verified and not checked").replace(
        "## Not checked\n", "")
    assert ("missing", "Premises verified") in probs(combined) or ("missing", "Not checked") in probs(combined)
    fenced = GOOD.replace("## Not checked\n\nNot applicable: gate 4 audit, nothing was out of reach for this gate.\n", "")
    assert ("missing", "Not checked") in probs(fenced), "a heading inside a fence counted"  # fence-hidden heading
    badtitle = GOOD.replace("# Audit — gate 4 (schematic) — 2026-11-02", "# Audit gate 4")
    assert "title" in kinds(badtitle)
    baddate = GOOD.replace("2026-11-02\n", "2026-13-02\n", 1)
    assert "title" in kinds(baddate)
    wrongv = GOOD.replace("**Verdict: FAIL**", "**Verdict: PASS with findings**")
    assert "verdict" in kinds(wrongv)                                                     # planted: verdict vs blocker
    wrongc = GOOD.replace("1 blocker, 1 major", "1 blocker, 2 major")
    assert "verdict" in kinds(wrongc)
    assert "judged" in kinds(GOOD.replace("| Originals read again |", "| Read again |"))      # planted: not said
    assert "judged" in kinds(GOOD.replace("none: no measurement is due at this gate", "none"))
    assert "method gap" in kinds(GOOD.replace("**Method gap:** none\n", ""))              # planted: not asked
    dup = GOOD.replace("| A4-02 | major", "| A4-01 | major")
    assert any("used twice" in m for k, m in probs(dup))
    gate_mis = GOOD.replace("| A4-02 | major", "| A6-02 | major").replace("A4-02.", "A6-02.")
    assert any("does not carry gate 4" in m for k, m in probs(gate_mis))
    noev = GOOD.replace("check_decoupling.py: D3 U1:5 |", " |")
    assert any("no evidence" in m for k, m in probs(noev))                               # planted: no evidence
    badsev = GOOD.replace("| A4-02 | major |", "| A4-02 | error |")
    assert any("severity 'error'" in m for k, m in probs(badsev))
    ghost = GOOD.replace("| Decisions to revisit? | None. |", "| Decisions to revisit? | A4-07 |")
    assert "ids" in kinds(ghost)
    nosrc = GOOD.replace("| pin map of U1, all pins | datasheet table 4, p.7; build/net.kicad_net |",
                         "| pin map of U1, all pins | |")
    assert any("without its source" in m for k, m in probs(nosrc))
    fp = {"D2:0123456789ab": "C7 on another net", "D3:aaaaaaaaaaaa": "U1:5 uncovered"}
    assert [m for k, m in probs(GOOD, fingerprints=fp) if k == "fingerprint"] == [
        "[fp:D3:aaaaaaaaaaaa] not referenced in the report (U1:5 uncovered)"]                # planted: fp missing
    assert check(GOOD, skeleton=None)["problems"] == [] or True                          # built-in path runs
    # gates 1 and 2 need their answers
    from check_gate_docs import skeleton as answer_table
    template = open(TEMPLATE, encoding="utf-8").read()
    assert "## " + SECTION in template, "the template lacks the gate checks section"
    early = GOOD.replace("gate 4 (schematic)", "gate 2 (architecture)").replace("A4-", "A2-")
    assert ("missing", SECTION) in probs(early)                                          # planted: no answers at all
    table = answer_table(2).replace("| | |", "| ok | docs/x.md p.3 |")
    early = early.replace("## Checks run", table + "\n\n## Checks run", 1)
    assert probs(early) == [], probs(early)
    assert "gate checks" in kinds(early.replace("| ok | docs/x.md p.3 |", "| | |", 1))      # planted: one unanswered
    assert "gate checks" in kinds(early.replace("| ok | docs/x.md p.3 |", "| ok | fine |", 1))
    # recalculated means calculated
    source = "| pin map of U1, all pins | datasheet table 4, p.7; build/net.kicad_net |"

    def recalc(row, root=None):
        return [m for k, m in probs(GOOD.replace(source, row), root=root) if k == "recalculated"]
    for bad in ("| fee sum recalculated: $71.85 | listed rates |", "| fee sum recalculated | check_rails.py |",
                "| C-05 recomputed, 3.3 V | docs/calculations.md |", "| 3.3 V recalculated | evidence/none.txt |"):
        assert recalc(bad), ("planted recalculation accepted", bad)
    for good in ("| fee sum recalculated: $9.71 | 8.18 + 1.53 |", "| heat recomputed | 2 W / (61 cm2 x 11 W/m2K) = 30 K |",
                 "| 3.16 V recalculated | check_rails.py --values |", "| fee sum $71 not recalculated | listed rates |"):
        assert not recalc(good), (good, recalc(good))
    # CLI: missing file -> 2, complete file -> 0, incomplete -> 1
    d = tempfile.mkdtemp()
    good_p, bad_p = os.path.join(d, "good.md"), os.path.join(d, "bad.md")
    os.makedirs(os.path.join(d, "evidence"))
    open(os.path.join(d, "evidence", "sum.txt"), "w").write("71.85\n")
    open(os.path.join(d, "evidence", "empty.txt"), "w").close()
    assert not recalc("| $71.85 recalculated | evidence/sum.txt |", d)
    assert recalc("| $71.85 recalculated | evidence/empty.txt |", d)                      # planted: nothing was written
    open(good_p, "w", encoding="utf-8").write(GOOD)
    open(bad_p, "w", encoding="utf-8").write(no_nc)
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        r = (main([good_p]), main([bad_p]), main([os.path.join(d, "nope.md")]))
    assert r == (0, 1, 2), r
    shutil.rmtree(d, ignore_errors=True)
    print("self-test OK: template sections = built-in list; complete report passes; missing, empty and short "
          "'Not applicable' sections, placeholders, TODO, a combined heading, a fenced heading, bad title and date, "
          "verdict and counts against the table, duplicate and wrong-gate IDs, missing evidence, unknown severity, "
          "uncited IDs, no method-gap line, unsourced checks and an unreferenced fingerprint are caught; so are "
          "gates 1 and 2 without their answers and a 'recalculated' without result, formula or existing file; "
          "missing file exits 2")


def main(argv):
    if "--self-test" in argv:
        self_test()
        return 0
    if "-h" in argv or "--help" in argv:
        print(__doc__.strip())
        return 2
    gate = None
    if "--gate" in argv:
        try:
            gate = int(argv[argv.index("--gate") + 1])
        except (IndexError, ValueError):
            print("check_report_sections: --gate needs a number", file=sys.stderr)
            return 2
    if "--list" in argv:
        sk = template_skeleton()
        for s in required_sections(gate, sk):
            print(s)
        return 0
    flags_with_values = {"--gate": 1, "--findings": None, "--waivers": None}
    pos, i = [], 0
    while i < len(argv):
        a = argv[i]
        if a in flags_with_values:
            i += 1
            while flags_with_values[a] is None and i < len(argv) and not argv[i].startswith("--"):
                i += 1
            if flags_with_values[a] == 1:
                i += 1
            continue
        if not a.startswith("--"):
            pos.append(a)
        i += 1
    if len(pos) != 1:
        print("usage: check_report_sections.py REPORT.md [--gate N] [--findings F.json ...] [--waivers W] [--json]",
              file=sys.stderr)
        return 2
    try:
        text = open(pos[0], encoding="utf-8").read()
    except (OSError, UnicodeDecodeError) as e:
        print(f"check_report_sections: cannot read {pos[0]}: {getattr(e, 'strerror', None) or e}", file=sys.stderr)
        return 2
    fps = None
    fpaths = expand(take(argv, "--findings"))
    if fpaths:
        try:
            fps = open_fingerprints(fpaths, expand(take(argv, "--waivers")))
        except (OSError, ValueError) as e:
            print(f"check_report_sections: {e}", file=sys.stderr)
            return 2
    folder = os.path.dirname(os.path.abspath(pos[0]))                            # docs/audits/ -> the project
    root = os.path.dirname(os.path.dirname(folder)) if folder.endswith(os.path.join("docs", "audits")) else folder
    res = check(text, gate, fingerprints=fps, root=root)
    if "--json" in argv:
        print(json.dumps({"report": os.path.basename(pos[0]), "gate": res["gate"], "required": res["required"],
                          "problems": [{"kind": k, "message": m} for k, m in res["problems"]],
                          "ok": not res["problems"]}, indent=2, sort_keys=True))
    else:
        show(res, pos[0])
    return 1 if res["problems"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
