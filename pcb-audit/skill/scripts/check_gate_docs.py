#!/usr/bin/env python3
"""Gates 1 to 3, before a netlist exists: are the documents there, and (gates 1, 2) is every manual check answered?

  python3 scripts/check_gate_docs.py --gate 1|2 [--project .]
  python3 scripts/check_gate_docs.py --gate 1|2|3 [--project .] --documents   designer, before handover
  python3 scripts/check_gate_docs.py --gate 1|2 --list      paste-ready "Gate checks" table for the report
  python3 scripts/check_gate_docs.py --self-test

Documents (presence is not correctness, so this alone never makes a gate green):
  gate 1  docs/requirements.md has a parameter block, must/should/could, interfaces, rails, mechanical
          inputs and a single-fault table without empty cells, a dash being
          empty (FAIL). Rows that say TBD, open,
          assumption, provisional or unknown are listed (WARN): each is judged by what it changes; so is a
          missing board profile or list of killing risks (projects from before they were asked for)
  gate 2  docs/design-notes.md with a block diagram, a parts table with LCSC numbers (docs/*.md, *.csv)
          that has category, stock, assembly type and a date (FAIL); docs/parts.csv needs none of these,
          gate_summary.py reads them live; pin tables in docs/interfaces.md, a cost figure,
          operating_range and functions marked FIXED or FREE (WARN)
  gate 3  every active part of docs/parts.csv found by MPN, LCSC number or designator in a file of docs/parts/
          that cites a page; every C-nn of docs/calculations.md with a number and no TBD; a table "Absolute
          maximum" without empty cells (FAIL). Connectors, switches, inductors, transformers, crystals and
          fuses without an entry, cells that hold only a dash (WARN)
Gate checks: the rows "| G<gate>-<nn> | question | not needed when |" of references/audit-procedure.md. The
newest docs/audits/gate<N>-<date>.md answers each one in its section "Gate checks" with
  ok                     and evidence: a file (it has to exist and not be empty), a page (p.5), a URL, a
                         date, or a formula with numbers
  A<gate>-<nn>, ...      the findings it led to; one of an earlier gate with its report: gate1-<date>/A1-02
  n/a: <reason>          the "not needed when" case, with the reason
  open: <reason>         could not be checked; the gate stays INCOMPLETE
--documents checks the documents only and does not expect audit answers.
Exit 0 all documents there and all checks answered (rows to judge do not change it), 1 otherwise, 2 usage or no list of checks.
check_report_sections.py and gate_summary.py use the same functions.
"""
import csv
import glob
import io
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROCEDURE = os.path.join(HERE, "..", "references", "audit-procedure.md")
SECTION = "Gate checks (gates 1 and 2)"
GATES = (1, 2)
FILE = r"[\w./-]*\w\.(?:py|sh|txt|csv|tsv|json|log|md|pdf|net|svg|png|kicad_\w+)\b"
SPACED_OP = r"[\d)][^|=+]{0,12}\s[+*×·/x]\s\(?\d"
FORMULA = re.compile(SPACED_OP + r"|\d[^|=]*[-−–+*×·/][^|=]*\d[^|=]*=\s*[^|\d]{0,4}\d")
CONCRETE = re.compile(FILE + r"|\bp(?:p|age)?\.?\s?\d+|https?://|\b20\d\d-\d\d-\d\d\b")
PROVISIONAL = re.compile(r"\b(TBD|TBC|assum\w+|provisional|unknown|not stated|open(?![ -]?(drain|collector|circuit)))\b", re.I)
REQUIRED = {"parameter block": r"parameter", "must / should / could": r"\bmust\b", "interfaces": r"interface",
            "rails": r"\brails?\b|suppl", "mechanical inputs": r"mechanic", "single-fault table": r"fault"}

PROCESS = {"board profile": r"\bprofile\b", "risks that kill the project, with tests": r"\brisks?\b"}


class DocsError(ValueError):
    pass


def read(path):
    return open(path, encoding="utf-8").read() if path and os.path.isfile(path) else None


def cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def table_rows(text):
    """Cells of every table row that is neither header nor separator."""
    lines, out = text.splitlines(), []
    for k, line in enumerate(lines):
        sep = re.match(r"^\s*\|[\s:|-]+$", line)
        header = k + 1 < len(lines) and re.match(r"^\s*\|[\s:|-]*-{3}[\s:|-]*$", lines[k + 1])
        if line.lstrip().startswith("|") and not sep and not header:
            out.append(cells(line))
    return out


def sections(text):
    """[(heading, body)] split at every heading outside code fences."""
    out, fence = [("", [])], False
    for line in text.splitlines():
        fence ^= line.lstrip().startswith("```")
        m = None if fence else re.match(r"^#+\s+(.*)", line)
        if m:
            out.append((m.group(1), []))
        else:
            out[-1][1].append(line)
    return [(h, "\n".join(b)) for h, b in out]


# ---------------------------------------------------------------- the manual checks

def file_exists(name, root):
    """A non-empty file of that name or path end, in the project or in this skill's scripts/."""
    for top in (HERE, root):
        for folder, dirs, files in os.walk(top) if top else ():
            dirs[:] = [d for d in dirs if d not in (".git", "node_modules", "__pycache__")]
            if os.path.basename(name) in files:
                path = os.path.join(folder, os.path.basename(name))
                if path.replace(os.sep, "/").endswith("/" + name.lstrip("./")) and os.path.getsize(path):
                    return True
    return False


def catalog(gate, path=PROCEDURE):
    """{id: (question, not needed when)} from the procedure; an empty list is an error, never "all answered"."""
    found = {}
    for line in (read(path) or "").splitlines():
        if re.match(rf"^\|\s*G{gate}-\d\d\s*\|", line):
            c = cells(line)
            found[c[0]] = (c[1], c[2] if len(c) > 2 else "")
    if not found:
        raise DocsError(f"no G{gate}-nn rows in {path}")
    return found


def judge_answers(gate, text, path=PROCEDURE, root=None):
    """(problems, open ids, answered ids) for a report's text; with root, named files have to exist there."""
    body = next((b for h, b in sections(text) if re.match(r"gate checks\b", h, re.I)), "")
    given, problems, still_open = {}, [], []
    for row in table_rows(body):
        if re.fullmatch(r"G\d-\d\d", row[0]):
            if row[0] in given:
                problems.append(f"{row[0]} answered twice")
            given[row[0]] = row
    known = catalog(gate, path)
    problems += [f"{i} is not a check of gate {gate}" for i in given if i not in known]
    for i, (question, _) in known.items():
        row = given.get(i, [])
        answer, evidence = (row[-2].strip("`* "), row[-1]) if len(row) >= 3 else ("", "")
        reason = re.match(r"(n/a|open)\b[:\s]*(.*)", answer, re.I)
        if not answer:
            still_open.append(i)
            problems.append(f"{i} not answered: {question}")
        elif answer.lower() == "ok":
            if not (CONCRETE.search(evidence) or FORMULA.search(evidence)):
                problems.append(f"{i} 'ok' without evidence (file, page, URL, date or formula with numbers)")
            gone = [f for f in re.findall(FILE, re.sub(r"https?://\S+", "", evidence)) if root and not file_exists(f, root)]
            if gone:
                problems.append(f"{i} evidence file {', '.join(gone)} does not exist or is empty")
        elif reason:
            if len(reason.group(2)) < 10:
                problems.append(f"{i} '{reason.group(1)}' needs a reason")
            if reason.group(1).lower() == "open":
                still_open.append(i)
        else:
            for one in re.split(r"\s*,\s*", answer):
                m = re.fullmatch(r"(gate(\d)-20\d\d-\d\d-\d\d(?:-\d+)?)/(A(\d)-\d\d)", one)
                if m and m[2] == m[4] and int(m[2]) < gate:
                    if root and not re.search(rf"\|\s*{m[3]}\s*\|", read(os.path.join(root, "docs", "audits", m[1] + ".md")) or ""):
                        problems.append(f"{i} {one}: no such finding in docs/audits/")
                elif not re.fullmatch(rf"A{gate}-\d\d", one):
                    problems.append(f"{i} answer '{one}' is not ok / A{gate}-nn / gate<earlier>-<date>/A<n>-nn / n/a: reason / open: reason")
    return problems, still_open, [i for i in known if i in given and i not in still_open]


def newest_report(project, gate):
    hits = glob.glob(os.path.join(project, "docs", "audits", f"gate{gate}-20*.md"))
    return max(hits, key=lambda p: p[:-3]) if hits else None


def answers(project, gate):
    """(status, message, lines) for gate_summary: skip = a required answer is missing."""
    known, report = catalog(gate), newest_report(project, gate)
    todo = [f"{i} {q}" for i, (q, _) in known.items()]
    if not report:
        return "skip", f"0 of {len(known)} manual checks answered: no docs/audits/gate{gate}-<date>.md", todo
    problems, still_open, done = judge_answers(gate, read(report), root=project)
    name = os.path.basename(report)
    message = f"{len(done)} of {len(known)} manual checks answered in {name}"
    if still_open:
        return "skip", message, [f"{i} {known[i][0]}" for i in still_open]
    if problems:
        return "fail", message, problems
    later = [f for f in ("requirements.md", "design-notes.md", "interfaces.md")
             if os.path.isfile(os.path.join(project, "docs", f))
             and os.path.getmtime(os.path.join(project, "docs", f)) > os.path.getmtime(report) + 60]
    if later:
        return "warn", message, [f"docs/{f} is newer than {name}: the answers may describe an older state" for f in later]
    return "pass", message, []


# ---------------------------------------------------------------- the documents

def requirements(project):
    """(missing [..], doubtful [..]) or None without the file."""
    text = read(os.path.join(project, "docs", "requirements.md"))
    if text is None:
        return None
    secs, missing, doubtful = sections(text), [], []
    for name, pattern in REQUIRED.items():
        bodies = [b for h, b in secs if re.search(pattern, h, re.I)]
        if not any(re.search(r"\w", b) for b in bodies):
            missing.append(f"requirements.md: no section '{name}'")
        elif name == "single-fault table":
            rows = [r for b in bodies for r in table_rows(b)]
            if not rows:
                missing.append("requirements.md: single-fault table has no rows")
            missing += [f"single-fault table, '{r[0][:50]}': {n} empty cell(s); a dash is empty, say why the fault cannot happen"
                        for r in rows for n in [sum(not re.search(r"\w", c) for c in r)] if n]
        else:
            doubtful += [f"{name}: {' | '.join(r)[:110]}" for b in bodies for r in table_rows(b)
                         if PROVISIONAL.search(" ".join(r))]
    doubtful += [f"requirements.md: no section '{n}'" for n, pattern in PROCESS.items() if not any(
        re.search(pattern, h, re.I) and re.search(r"\w", b) for h, b in secs)]
    return missing, doubtful


def architecture(project):
    docs = os.path.join(project, "docs")
    text = read(os.path.join(docs, "design-notes.md"))
    if text is None:
        return None
    missing, doubtful = [], []
    if not (re.search(r"^#+ .*(block|architecture)", text, re.I | re.M) or "```" in text or "![" in text):
        missing.append("design-notes.md: no block diagram")
    lists = [t for t in map(read, sorted(glob.glob(os.path.join(docs, "*.md")) + glob.glob(os.path.join(docs, "*.csv"))))
             if len(re.findall(r"(?m)^.*[|,;]\s*\**C\d{3,}\b", t)) >= 1]
    if not lists:
        missing.append("no parts table with LCSC numbers in docs/*.md or docs/*.csv")
    elif not re.search(r"\bC\d{3,}\b", read(os.path.join(docs, "parts.csv")) or ""):
        best = max(lists, key=lambda t: len(re.findall(r"\bC\d{3,}\b", t)))
        for name, pattern in (("category", r"basic|preferred|extended"), ("stock", r"stock"),
                              ("assembly type", r"assembly|economic|standard"), ("date", r"20\d\d-\d\d-\d\d")):
            if not re.search(pattern, best, re.I):
                missing.append(f"parts table: no {name}")
    if not read(os.path.join(docs, "interfaces.md")):
        doubtful.append("no docs/interfaces.md: pin tables of the connectors")
    if not any(re.search(r"[$€]\s?\d|\d\s?(€|USD|EUR)", t) for t in [text] + lists):
        doubtful.append("no cost figure")
    if "operating_range" not in text + (read(os.path.join(docs, "requirements.md")) or ""):
        doubtful.append("no operating_range: highest minimum to lowest maximum of all parts, with the parts that set it")
    if not os.path.isfile(os.path.join(docs, "pin-options.json")) and not re.search(r"\b(FIXED|FREE)\b", text):
        doubtful.append("no function marked FIXED or FREE (pin table, docs/pin-options.json)")
    return missing, doubtful


def part_lines(text):
    """[(designators, words that identify the part)] of docs/parts.csv; a line without designator has its role instead."""
    out = []
    for r in csv.DictReader(io.StringIO((text or "").lstrip("\ufeff"))):
        low = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)}
        ref = next((low[k] for k in ("ref", "refs", "designator", "references", "role") if low.get(k)), "")
        if ref:
            out.append((ref, [low[k] for k in ("mpn", "lcsc", "value") if len(low.get(k, "")) > 3]))
    return out


def calculations(project):
    docs = os.path.join(project, "docs")
    text = read(os.path.join(docs, "calculations.md"))
    if text is None:
        return None
    missing, doubtful = [], []
    entries = {f: read(f) for f in sorted(glob.glob(os.path.join(docs, "parts", "*.md")))}
    parts = part_lines(read(os.path.join(docs, "parts.csv")))
    if not parts:
        doubtful.append("no docs/parts.csv: parts not compared with docs/parts/")
    none, passive = [], []
    for ref, words in parts:
        if re.match(r"(R|RN|C|TP|H|MH|FID|NT|JP|LOGO)\d", ref):
            continue
        names = words + re.findall(r"\b[A-Z]{1,4}\d+\b", ref)
        found = [f for f, t in entries.items() if any(re.search(rf"(?<!\w){re.escape(w)}(?!\w)", os.path.basename(f)[:-3] + " " + t, re.I) for w in names)]
        if not any(CONCRETE.search(entries[f]) and re.search(r"\bp(p|age)?\.?\s?\d", entries[f]) for f in found):
            (passive if re.match(r"(J|P|CN|SW|L|FB|T|TR|Y|X|F|K|BT)\d", ref) else none).append(ref)
    if none:
        missing.append(f"no entry with a page in docs/parts/ for: {', '.join(none)}")
    if passive:
        doubtful.append(f"connector, switch, magnetics, crystal or fuse without an entry with a page: {', '.join(passive)}")
    entry, empty, secs = 0, [], sections(text)
    for k, (h, b) in enumerate(secs):
        m = re.match(r"(C-\d+)", h)
        rows = [(m.group(1), h[len(m.group(1)):] + "\n" + b)] if m else [
            (r[0].strip("*` "), " ".join(r[1:])) for r in table_rows(b) if re.fullmatch(r"[*`]*C-\d+[*`]*", r[0])]
        entry += len(rows)
        empty += [i for i, t in rows if "(history)" not in t.split("\n")[0].lower() and (not re.search(r"\d", t) or re.search(r"\bTB[DC]\b|\bTODO\b", t))]
    if not entry:
        missing.append("calculations.md: no entry C-nn")
    if empty:
        missing.append(f"calculations.md, no result: {', '.join(empty)}")
    tables = [table_rows(b) for f in ("calculations.md", "design-notes.md") for h, b in sections(read(os.path.join(docs, f)) or "")
              if re.search(r"absolute.?max", h, re.I)]
    rows = [r for t in tables for r in t]
    if not rows:
        missing.append('no table under a heading "Absolute maximum" in calculations.md')
    blank = [r[0] for r in rows if any(not c for c in r)]
    dash = [r[0] for r in rows if any(c and not re.search(r"\w", c) for c in r)]
    if blank:
        missing.append(f"absolute-maximum table, empty cells: {', '.join(blank)}")
    if dash:
        doubtful.append(f"absolute-maximum table, only a dash (say why the state cannot occur): {', '.join(dash)}")
    return missing, doubtful


def documents(project, gate):
    """(status, message, lines) for gate_summary."""
    name, res = (("docs/requirements.md", requirements(project)) if gate == 1 else ("docs/design-notes.md", architecture(project))
                 if gate == 2 else ("docs/calculations.md", calculations(project)))
    if res is None:
        return "skip", f"no {name}", []
    missing, doubtful = res
    return ("fail" if missing else "warn" if doubtful else "pass",
            f"{len(missing)} missing, {len(doubtful)} to judge" if missing or doubtful else "sections present (content not judged)",
            missing + doubtful)


def skeleton(gate):
    out = [f"## {SECTION}", "", "| ID | Question | Answer | Evidence |", "|---|---|---|---|"]
    return "\n".join(out + [f"| {i} | {q} | | |" for i, (q, _) in catalog(gate).items()])


# ---------------------------------------------------------------- self-test

REQ = """# Requirements
## Board profile
Energy: 12 V, 1 A
## Risks first
| It fits | larger case | sketch |
## Parameter block
| Parameter | Value | Source |
|---|---|---|
| supply | 12 V +-10 % | owner |
## Must / should / could
- Must: works
## Interfaces and rails
| Ref | What |
|---|---|
| J1 | 12 V in, open drain alarm |
## Mechanical inputs
40 x 40 mm, owner
## Single-fault table
| Path | Switch shorts | Fuse |
|---|---|---|
| 12 V in | F1 opens | 10 ms at 8 A |
"""


def self_test():
    import contextlib
    import shutil
    import tempfile
    for g in GATES:
        assert len(catalog(g)) >= 8, g
    try:
        catalog(1, os.devnull)
        raise AssertionError("an empty list of checks was accepted")
    except DocsError:
        pass
    ids = list(catalog(2))
    good = skeleton(2).replace("| | |", "| ok | evidence/pins.txt |")
    assert judge_answers(2, good)[:2] == ([], []), judge_answers(2, good)

    def first(answer, evidence):
        return judge_answers(2, good.replace("| ok | evidence/pins.txt |", f"| {answer} | {evidence} |", 1))
    for a, e in (("A2-01, A2-07", ""), ("gate1-2026-01-02/A1-02, A2-01", ""), ("n/a: no processor on this board", ""), ("ok", "data sheet p.33"),
                 ("ok", "8 A x 8 A x 0.1 s = 6.4 A2s")):
        assert first(a, e)[0] == [], (a, e, first(a, e))
    for a, e in (("ok", ""), ("ok", "looks fine"), ("ok", "checked 3 times"), ("n/a", ""), ("yes", "p.3"), ("A6-01", ""), ("", "p.3"),
                 ("A1-02", ""), ("gate6-2026-01-02/A6-01", ""), ("gate1-2026-01-02/A2-01", "")):
        assert first(a, e)[0], ("planted answer accepted", a, e)
    assert first("open: data sheet page not readable", "")[1] == [ids[0]]                 # honest, still open
    assert len(judge_answers(2, "# report without the section")[1]) == len(ids)
    d = tempfile.mkdtemp()
    try:
        assert documents(d, 1)[0] == documents(d, 2)[0] == answers(d, 2)[0] == "skip"    # nothing there: never green
        os.makedirs(os.path.join(d, "docs", "audits"))

        def put(name, text):
            open(os.path.join(d, "docs", name), "w", encoding="utf-8").write(text)
        put("requirements.md", REQ)
        assert documents(d, 1)[0] == "pass", documents(d, 1)
        put("requirements.md", REQ.replace("| owner |", "| ASSUMPTION |"))
        assert documents(d, 1)[0] == "warn"                                             # planted: provisional value
        put("requirements.md", REQ.replace("## Board profile", "## Board"))
        assert documents(d, 1)[0] == "warn" and "board profile" in documents(d, 1)[2][0]    # planted: no profile
        put("requirements.md", REQ.replace("| F1 opens |", "| – |"))
        assert documents(d, 1)[0] == "fail", documents(d, 1)                             # planted: only a dash
        put("requirements.md", REQ.replace("| F1 opens |", "| |"))
        assert "empty cell" in documents(d, 1)[2][0] and documents(d, 1)[0] == "fail"        # planted: empty fault cell
        put("requirements.md", REQ.replace("## Mechanical inputs", "## Other"))
        assert "mechanical" in documents(d, 1)[2][0]                                    # planted: section missing
        with contextlib.redirect_stdout(io.StringIO()):
            handover = ["--gate", "1", "--project", d, "--documents"]
            assert main(handover) == 1                                                  # planted: the same gap
            put("requirements.md", REQ)
            assert (main(handover), main(handover[:-1])) == (0, 1)                       # complete; no audit yet
            assert main(["--gate", "2", "--project", d, "--documents"]) == 1             # planted: no design notes
        notes = "# Notes\n## Block diagram\nA to B, $12\n"
        put("design-notes.md", notes)
        assert documents(d, 2)[0] == "fail"                                             # planted: no parts table
        put("bom.md", "2026-01-02\n| Part | LCSC | Category | Stock | Assembly |\n|---|---|---|---|---|\n| U1 | C1234 | Basic | 9 | eco |\n")
        put("interfaces.md", "x")
        assert documents(d, 2)[0] == "warn" and len(documents(d, 2)[2]) == 2                # planted: no range, no freedom
        put("design-notes.md", notes + "operating_range: -25..85, set by U1\nLED: FREE (14, 15)\n")
        assert documents(d, 2)[0] == "pass", documents(d, 2)
        put("bom.md", "| Part | LCSC |\n|---|---|\n| U1 | C1234 |\n")
        assert documents(d, 2)[0] == "fail"                                             # planted: no stock, no date
        put("parts.csv", "role,lcsc,qty\nPHY,C1234,1\n")
        assert documents(d, 2)[0] == "pass", documents(d, 2)                              # read live instead
        # gate 3: parts, results, absolute maximum
        assert documents(d, 3)[0] == "skip"
        os.makedirs(os.path.join(d, "docs", "parts"))
        put("parts.csv", "ref,lcsc,qty,mpn\nU1,C1234,1,ABC123\nR1,C1,1,\nJ1,C55555,1,PLUG-2\n")
        put("parts/ABC123.md", "# Maker ABC123\n## Absolute maximum (p.4)\n| VIN | 30 V |\n")
        put("parts/PLUG-2.md", "C55555, drawing p.1\n")
        calc = ("### C-01 loss\n2 W\n### C-02 first value (history)\nfailed\n## Absolute-maximum table\n"
                "| Pin | Limit | Normal | Off |\n|---|---|---|---|\n| U1 VIN | 30 V | 13 | 0 |\n")
        put("calculations.md", calc)
        assert documents(d, 3)[0] == "pass", documents(d, 3)
        for old, new, status, want in (("2 W", "not yet", "fail", "no result: C-01"), ("2 W", "2 W, TBD", "fail", "no result: C-01"),
                                       ("| 13 | 0 |", "| 13 | |", "fail", "empty cells: U1 VIN"), ("| 13 | 0 |", "| 13 | – |", "warn", "only a dash"),
                                       ("## Absolute-maximum table", "## Limits", "fail", 'heading "Absolute maximum"')):
            put("calculations.md", calc.replace(old, new))
            assert documents(d, 3)[0] == status and want in documents(d, 3)[2][0], (new, documents(d, 3))        # planted
        put("calculations.md", calc)
        put("parts/ABC123.md", "# Maker ABC123, from memory\n")
        put("parts/PLUG-2.md", "PLUG-20\n")
        out = documents(d, 3)
        assert out[0] == "fail" and "for: U1" in out[2][0] and "without an entry with a page: J1" in out[2][1], out    # planted
        put("parts.csv", "role,lcsc,qty\nPHY,C1234,1\n")
        put("audits/gate2-2026-01-02.md", good)
        assert answers(d, 2)[0] == "fail" and "does not exist" in answers(d, 2)[2][0]        # planted: no such file
        os.makedirs(os.path.join(d, "docs", "audits", "evidence"))
        put("audits/evidence/pins.txt", "55 of 55 pins agree\n")
        assert answers(d, 2)[0] == "pass", answers(d, 2)
        cites = good.replace("| ok | evidence/pins.txt |", "| gate1-2026-01-02/A1-02 | |", 1)
        assert judge_answers(2, cites, root=d)[0]                                         # planted: no such finding there
        put("audits/gate1-2026-01-02.md", "| ID | Finding |\n|---|---|\n| A1-02 | supply unknown |\n")
        assert judge_answers(2, cites, root=d)[0] == []
        put("audits/gate2-2026-01-02-2.md", good.replace("| ok |", "| |", 1))              # a later one counts, and is open
        assert answers(d, 2)[0] == "skip" and answers(d, 2)[2][0].startswith(ids[0])
        put("audits/gate2-2026-01-03.md", good)
        os.utime(os.path.join(d, "docs", "audits", "gate2-2026-01-03.md"), (1, 1))
        assert answers(d, 2)[0] == "warn"                                               # documents changed since
    finally:
        shutil.rmtree(d, ignore_errors=True)
    print("self-test OK: missing files and unanswered checks never pass; a missing section, an empty fault cell or one with a dash, a "
          "provisional value, no parts table, a part without an entry, a calculation without a result, an empty absolute-maximum cell, 'ok' without evidence, 'n/a' without a reason, an unknown answer, a finding "
          "of another gate, a missing list of checks and evidence files that do not exist and answers older than the documents are caught")


def main(argv):
    if "--self-test" in argv:
        self_test()
        return 0
    opts = {"--gate": "", "--project": "."}
    for k in opts:
        if k in argv and argv.index(k) + 1 < len(argv):
            opts[k] = argv[argv.index(k) + 1]
    if opts["--gate"] not in ("1", "2") and not (opts["--gate"] == "3" and "--documents" in argv):
        print(__doc__.strip(), file=sys.stderr)
        return 2
    gate = int(opts["--gate"])
    try:
        if "--list" in argv:
            print(skeleton(gate))
            return 0
        results = [("documents", documents(opts["--project"], gate))]
        if "--documents" not in argv:
            results.append(("gate checks", answers(opts["--project"], gate)))
    except DocsError as e:
        print(f"check_gate_docs: {e}", file=sys.stderr)
        return 2
    for name, (status, message, lines) in results:
        print(f"{status.upper():<5}{name}: {message}")
        print("".join(f"    {x}\n" for x in lines), end="")
    return 0 if all(r[0] in ("pass", "warn") for _, r in results) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
