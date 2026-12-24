#!/usr/bin/env python3
"""Constraint register: was every net, every part and the board asked every question, and is each
answer a demand with a source, a check and, where it is due, evidence?

  python3 scripts/check_constraints.py --gate N [--project .] [--constraints docs/constraints.csv]
        [--asked docs/design-notes.md] [--parts docs/parts.csv] [--netlist build/net.kicad_net]
        [--pro hardware/<board>.kicad_pro] [--passive REGEX] [--wording]
  python3 scripts/check_constraints.py --questions | --self-test

Register, one line per demand (columns in this order, UTF-8, comma):
  id,object,question,demand,value,unit,source,check,gate,status,evidence
  id        K-nn, unique
  object    net, net class, part (U3, or U3:12 for a pin), area, or board
  question  a key from --questions
  source    page, formula with numbers, standard with its number, URL or fab page with date, owner with
            date, another row (K-nn, C-nn, R-nn), or "ASSUMPTION: <what changes if it is wrong>"
  check     the script or measurement that proves it
  gate      1-8, the gate at which it is due
  status    open / met / gated / accepted. met and accepted need evidence (accepted: who and when);
            gated needs the measurement in check and a number as limit
Table "asked": a section of --asked whose heading contains "asked", for groups and for questions that lead
to no demand. A group is "name: member, member" (nets, classes, parts, D1-D7, board; patterns with *);
after that its name is enough. Two forms, also mixed:
  short   columns Group | Question | Rows (keys and K-ids separated by commas), and for the rest lines
          "- none: <groups> | <keys> | <reason>", * for one of the two: all that the table does not list
  matrix  question keys as column heads and one group per row, or the other way round; a cell is K-nn or
          "none, because <reason>"
The auditor may pass a register and a table of his own for a project without.

FAIL  1 gaps: a part, a net group or, from gate 4 with a netlist, a net that a question was not asked of;
        the board questions
      2 rows: columns, ids, words, source, consequence of an assumption, check, evidence, a row still open
        at its gate
      3 wording, as a count: questions answered with neither K-nn nor a reason (--wording lists them)
WARN  to be read one by one: assumptions, measurements that shall close a claim (gated rows, question
      test: judge the measurement itself), demands without a number, "none" for everything
      (*), nets known only through class Default, objects that match nothing, lines of the parts list
      without a designator, and what was left out as passive (--passive, default printed)
Asked is not answered well: whether the demand is the right one is the auditor's reading.
Exit 0 no FAIL, 1 FAIL, 2 usage or no register.
"""
import csv
import fnmatch
import io
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from board_stats import netclasses  # noqa: E402
from check_gate_docs import CONCRETE, FILE, FORMULA, cells, file_exists, read, sections  # noqa: E402
from sexpr import find, first, parse  # noqa: E402

COLUMNS = "id,object,question,demand,value,unit,source,check,gate,status,evidence".split(",")
STATUS = ("open", "met", "gated", "accepted")
QUESTIONS = {                                       # keys of pcb-design's references/method.md, section 3
    "net": {"current": "Continuous, peak and for how long?",
            "voltage": "Highest voltage to each neighbour, transients included?",
            "edge": "Fastest edge or highest frequency; does length matter?",
            "error": "Allowed error; impedance and leakage it stands?",
            "disturbs": "How strongly does it disturb others?",
            "driver": "Who drives it in every state: off, reset, unplugged, before firmware?",
            "leaves": "Does it leave the board, and what can come back in?",
            "timing": "Relation in time to other nets?"},
    "part": {"supply": "Is its window inside the rail in every corner?",
             "absmax": "Every pin below its absolute maximum in every supply state?",
             "heat": "Does the junction stay below its limit?",
             "stability": "What keeps it stable?",
             "sequence": "Which order, ramp and delay does it need, also after a short dip?",
             "tolerance": "What is left at the worst corner, over drift and ageing?",
             "rating": "Do temperature, voltage and current ratings cover the use?",
             "layout": "What does its data sheet demand of the layout?",
             "assembly": "Can it be bought, placed, soldered, reached?",
             "needs": "What must its neighbours give it?"},
    "board": {"faults": "What does each single fault do, and whom can it hurt?",
              "energy": "Where does all energy come from, go to, and stay?",
              "return": "Does every current have its way back beside it?",
              "emission": "What does it radiate or let in, and which limit applies?",
              "limits": "What do fab and assembly allow?",
              "test": "How is each claim measured, and what is powered first?",
              "handling": "Mating, mis-mating, service, transport?"}}
KIND = {key: kind for kind, keys in QUESTIONS.items() for key in keys}
PASSIVE = r"^(R|RN|RP|RT|C|CP|L|FB|J|P|TP|H|MH|FID|NT|JP|G|LOGO)\d+[A-Z]?$"
RANGE = re.compile(r"^([A-Z]{1,4})(\d+)\s*[-–]\s*\1?(\d+)$")
DESIGNATOR = re.compile(r"^[A-Z]{1,4}\d+[A-Z]?$")
STANDARD = re.compile(r"\b(IPC|IEC|EN|ISO|UL|IEEE|JEDEC|JESD|USB|ETSI|CISPR|FCC|VDE|DIN|ANSI|AEC|MIL|SAE|TIA|EIA)\b[^,;]*\d")
OTHER_ROW = re.compile(r"\b[A-Z]{1,3}-\d+\b")
NUMBER = re.compile(r"\d")


class RegisterError(ValueError):
    pass


def load(path):
    text = read(path)
    if not text or not text.strip():
        raise RegisterError(f"no register {path}: derive one with pcb-design's method.md, or the auditor writes his own "
                            "and passes it with --constraints")
    rows = list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))
    head = [c.strip().lower() for c in rows[0]]
    if head != COLUMNS:
        raise RegisterError(f"{path}: columns are {','.join(head)}, expected {','.join(COLUMNS)}")
    out = []
    for n, r in enumerate(rows[1:], 2):
        if any(c.strip() for c in r) and not r[0].startswith("#"):
            d = dict(zip(COLUMNS, [c.strip() for c in r] + [""] * len(COLUMNS)))
            d["line"], d["width"] = n, len(r)
            out.append(d)
    return out


def limits(path, script, option):
    """{object: number} from rows whose check names script and option: how a script takes its limits from the register."""
    out = {}
    for r in load(path):
        if script in r["check"] and re.search(re.escape(option) + r"(?![\w-])", r["check"]):
            m = re.search(r"\d+(?:\.\d+)?", r["value"])
            if not m:
                raise RegisterError(f"{r['id']}: check names {script} {option}, but value '{r['value']}' is no number")
            out[r["object"]] = float(m.group())
    return out


def members(cell):
    """"motor: M_A, M_B" -> [motor:, M_A, M_B]; the title may be a net class, or the object of a row, or neither"""
    title, colon, rest = re.sub(r"[`*]{2,}|`", "", cell).strip().partition(": ")
    names = []
    for w in re.split(r"\s*[,;]\s*|\s+and\s+|<br>", rest if colon else title):
        m = RANGE.match(w)                                                              # D1-D7
        names += [f"{m[1]}{n}" for n in range(int(m[2]), int(m[3]) + 1)] if m else [w] if w else []
    return ([title + ":"] if colon else []) + names


def dismissed(body, ids):
    """The lines "- none: groups | keys | reason": ([(names, key)], problems, wording, to be read)"""
    given, bad, wording, look = [], [], [], []
    for line in re.findall(r"(?mi)^\s*[-*]\s*none:\s*(.+)$", body):
        part = [x.strip(" `") for x in line.split("|")]
        if len(part) != 3:
            bad.append(f"asked, 'none: {line[:60]}': expected <groups> | <keys> | <reason>")
            continue
        names, keys = members(part[0]), [k.strip("` ") for k in part[1].split(",")]
        wrong = [k for k in keys if k not in KIND and k != "*"]
        if wrong or (part[0] == "*" and "*" in keys):
            bad.append(f"asked, 'none: {line[:60]}': " + (f"no question {', '.join(wrong)}" if wrong else "everything for everything"))
            continue
        given += [(names, k) for k in (KIND if "*" in keys else keys)]
        if len(part[2]) < 8:
            wording.append(f"none: {part[0]} | {part[1]}: no reason")
        elif "*" in names or "*" in keys:
            look.append(f"asked: {'all other questions' if '*' in keys else ', '.join(keys)} declared none for "
                        f"{'everything' if '*' in names else part[0]}: {part[2]}")
    return given, bad, wording, look


def asked_table(text, ids):
    """([(names, key)], problems, wording, to be read) from the sections with "asked" in their heading."""
    given, bad, wording, look = [], [], [], []
    for heading, body in sections(text or ""):
        if not re.search(r"\basked\b", heading, re.I):
            continue
        for total, more in zip((given, bad, wording, look), dismissed(body, ids)):
            total += more
        table = [cells(x) for x in body.splitlines() if x.lstrip().startswith("|")]
        if len(table) < 3:
            continue
        head, rows = [c.strip("` ") for c in table[0]], table[2:]
        if [c.lower() for c in head[:3]] == ["group", "question", "rows"]:               # the short form
            for r in rows:
                r = r + [""] * (3 - len(r))
                keys, refs = [k.strip("` ") for k in r[1].split(",") if k.strip("` ")], re.findall(r"\bK-\d+\b", r[2])
                wrong = [f"no question {k}" for k in keys if k not in KIND] + [f"{k} is not in the register" for k in refs if k not in ids]
                if wrong or not refs or not keys:
                    bad.append(f"asked, {r[0]}, {r[1]}: {', '.join(wrong) or 'no question or no K-nn'}")
                given += [(members(r[0]), k) for k in keys if k in KIND and refs]
            continue
        if not any(c in KIND for c in head):                    # questions as rows, groups as columns
            rows = [list(r) for r in zip(*[r for r in [table[0]] + rows if len(r) == len(head)])]
            head, rows = [c.strip("` ") for c in rows[0]], rows[1:]
        for r in rows:
            for key, cell in zip(head, r):
                if key not in KIND or not re.search(r"\w", cell):
                    continue
                name, refs = members(r[0]), re.findall(r"\bK-\d+\b", cell)
                reason = re.match(r"none\W*(?:because)?\W*(.*)", cell, re.I)
                lost = [k for k in refs if k not in ids]
                if lost:
                    bad.append(f"asked, {r[0]}, {key}: {', '.join(lost)} is not in the register")
                elif not refs and not (reason and len(reason.group(1)) >= 8):
                    wording.append(f"asked, {r[0]}, {key}: '{cell}' is neither K-nn nor 'none, because <reason>'")
                    given.append((name, key))                    # asked, but not answered: no gap, a wording fault
                    if key == "test":
                        look.append(f"measurement, judge it: {cell[:110]}")
                else:
                    given.append((name, key))
                    if not refs and "*" in name:
                        look.append(f"asked: {key} declared none for everything: {cell}")
    return given, bad, wording, look


# ---------------------------------------------------------------- the rows

def judge_rows(rows, gate, root=None):
    """(problems, to be read)"""
    bad, look, seen = [], [], set()
    ids = {r["id"] for r in rows}
    for r in rows:
        name = r["id"] or f"line {r['line']}"

        def fail(text, name=name):
            bad.append(f"{name}: {text}")
        if r["width"] != len(COLUMNS):
            fail(f"{r['width']} columns instead of {len(COLUMNS)} (a comma inside a cell needs quotes)")
        if not re.fullmatch(r"K-\d{2,}", r["id"]):
            fail("id is not K-nn")
        if r["id"] in seen:
            fail("id used twice")
        seen.add(r["id"])
        if not r["object"]:
            fail("no object")
        if r["question"] not in KIND:
            fail(f"question '{r['question']}' is not one of --questions")
        if not r["demand"]:
            fail("no demand")
        due = r["gate"].isdigit() and 1 <= int(r["gate"]) <= 8 and int(r["gate"]) <= gate
        if not re.fullmatch(r"[1-8]", r["gate"]):
            fail(f"gate '{r['gate']}' is not 1 to 8")
        status = r["status"].lower()
        if status not in STATUS:
            fail(f"status '{r['status']}' is not {' / '.join(STATUS)}")
        if status == "open" and due:
            fail(f"still open, due at gate {r['gate']}: {r['demand']}")
        src, assumed = r["source"], re.match(r"assum\w*\W*(.*)", r["source"], re.I)
        if assumed:
            if len(assumed.group(1)) < 12:
                fail("ASSUMPTION without its consequence")
            look.append(f"{name}: rests on an assumption: {assumed.group(1)[:90]}")
        elif not (CONCRETE.search(src) or FORMULA.search(src) or STANDARD.search(src) or OTHER_ROW.search(src)):
            fail(f"source '{src}' names no page, formula, standard, date or row")
        lost = [k for k in re.findall(r"\bK-\d+\b", src) if k not in ids]
        if lost:
            fail(f"source refers to {', '.join(lost)}, which is not in the register")
        if len(r["check"]) < 4:
            fail("no check named")
        if not NUMBER.search(r["value"]):
            look.append(f"{name}: demand without a number: {r['demand'][:90]}")
        ev = r["evidence"]
        if status in ("met", "accepted"):
            if not (CONCRETE.search(ev) or (status == "met" and FORMULA.search(ev))):
                fail(f"{status} without evidence" + (" (who and when)" if status == "accepted" else " (file, page, date, formula)"))
            gone = [f for f in re.findall(FILE, re.sub(r"https?://\S+", "", ev)) if root and not file_exists(f, root)]
            if gone:
                fail(f"evidence file {', '.join(gone)} does not exist or is empty")
        if status == "gated":
            if not NUMBER.search(r["value"]):
                fail("gated without a number as accept limit")
            look.append(f"{name}: gated, measurement to judge: {r['check'][:80]}, limit {r['value']} {r['unit']}")
        elif r["question"] == "test":
            look.append(f"{name}: measurement to judge: {r['check'][:80]}, limit {r['value']} {r['unit']}")
    return bad, look


# ---------------------------------------------------------------- coverage

def parts_list(path):
    """(designators, lines without one)"""
    refs, roles = [], []
    for r in csv.DictReader(io.StringIO((read(path) or "").lstrip("\ufeff"))):
        low = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if isinstance(v, str)}
        cell = next((low[k] for k in ("ref", "refs", "designator", "references", "role") if low.get(k)), "")
        cell = re.sub(r"\b([A-Z]{1,4})(\d+)\s*[-–]\s*\1?(\d+)\b", lambda m: " ".join(
            f"{m[1]}{n}" for n in range(int(m[2]), int(m[3]) + 1)), cell)                       # C1-C4
        words = [w for w in re.split(r"[\s,;]+", cell) if w]
        if words and all(DESIGNATOR.match(w) for w in words):
            refs += words
        elif cell:
            roles.append(cell)
    return refs, roles


def netlist(path, pro=None):
    """(designators, {net: class}, nets with one pin)"""
    t = parse(read(path))
    of_class = netclasses(pro)
    nets, single = {}, []
    for n in find(first(t, "nets") or [], "net"):
        name, cls = str(first(n, "name")[1]), first(n, "class")
        cls = of_class[1](name) if of_class else str(cls[1]) if cls and len(cls) > 1 else ""
        if len(find(n, "node")) < 2:
            single.append(name)
        else:
            nets[name] = cls
    return [str(first(c, "ref")[1]) for c in find(first(t, "components") or [], "comp")], nets, single


def matches(pattern, *names):
    return any(n and (n == pattern or fnmatch.fnmatchcase(n, pattern)) for n in names)


def grouped(missing):
    """{name: keys} -> one line per set of keys, every name listed"""
    by = {}
    for name, keys in missing.items():
        by.setdefault(tuple(keys), []).append(name)
    return [f"not asked {', '.join(k)}: {', '.join(sorted(v))}" for k, v in sorted(by.items(), key=lambda x: -len(x[1]))]


def coverage(rows, gate, table=(), parts=None, net=None, pro=None, passive=PASSIVE):
    """(problems, to be read, scope line)"""
    bad, look, scope = [], [], []
    asked = [(r["object"], r["question"]) for r in rows] + [(o, k) for names, k in table for o in names]
    asked += [(o.split(":")[0], k) for o, k in asked if ":" in o]                      # U3:12 is a pin of U3
    groups = {n[0][:-1]: n[1:] for n, _ in table if n and n[0].endswith(":")}
    asked = [(o, k) for o, k in asked if not o.endswith(":")]
    asked += [(m, k) for o, k in asked for m in groups.get(o, [])]                     # a row for the group counts for its members

    def keys_of(kind, *names, but=()):
        got = {k for o, k in asked if o not in but and matches(o, *names)}
        return [k for k in QUESTIONS[kind] if k not in got]
    lack = keys_of("board", "board")
    if lack:
        bad.append(f"board, not asked: {', '.join(lack)}")
    refs, roles, nets, single = [], [], {}, []
    if net:
        refs, nets, single = netlist(net, pro)
    elif parts:
        refs, roles = parts_list(parts)
    left_out = [r for r in refs if re.match(passive, r)]
    active = [r for r in refs if r not in left_out]
    bad += ["part, " + x for x in grouped({r: k for r in active for k in [keys_of("part", r)] if k})]
    named = {o for o, _ in asked}
    unknown_roles = [r for r in roles if r not in named]
    if unknown_roles:
        look.append(f"lines of the parts list without a designator, not classified: {', '.join(unknown_roles)}")
    if left_out:
        look.append(f"{len(left_out)} parts left out as passive or mechanical ({passive}): {', '.join(sorted(left_out)[:12])}"
                    + (" ..." if len(left_out) > 12 else ""))
    # nets: groups named in the register always, the real nets from gate 4
    planned_nets = {o for o, k in asked if KIND.get(k) == "net" and "*" not in o and o not in groups}
    if gate >= 4 and net:
        bad += ["net, " + x for x in grouped({n: k for n, c in nets.items() for k in [keys_of("net", n, n.split("/")[-1], c)] if k})]
        by_default = [n for n, c in nets.items() if c == "Default" and keys_of("net", n, n.split("/")[-1], c, but=("Default", "*"))
                      and not keys_of("net", n, n.split("/")[-1], c)]
        if by_default:
            look.append(f"nets known only through class Default or '*': {', '.join(sorted(by_default))}")
        if single:
            look.append(f"{len(single)} nets with one pin, not asked: {', '.join(sorted(single)[:12])}" + (" ..." if len(single) > 12 else ""))
        everything = [*nets, *(n.split("/")[-1] for n in nets), *nets.values(), *refs, *single]
        lost = sorted({o for o, _ in asked if o != "board" and o not in groups
                       and not any(matches(o.split(":")[0], x) or matches(o, x) for x in everything)})
        if lost:
            look.append(f"objects that match no net, class or part (area, or a name that changed): {', '.join(lost)}")
    else:
        bad += ["net group, " + x for x in grouped({g: k for g in planned_nets for k in [keys_of("net", g)] if k})]
        scope.append("nets as named in the register" + (" (no netlist)" if gate >= 4 else ""))
    if not refs and not roles:
        look.append("no parts list and no netlist: parts not compared")
        active = []
    scope.insert(0, f"{len(active)} active parts" + (f", {len(nets)} nets" if nets else ""))
    return bad, look, "; ".join(scope)


def same_fault(lines):
    """'K-01: no check named', 'K-02: no check named' -> one line"""
    by = {}
    for x in lines:
        name, colon, text = x.partition(": ")
        by.setdefault(text if colon and re.fullmatch(r"K-\d+", name) else x, []).append(name if colon else x)
    return [f"{', '.join(v)}: {k}" if len(v) > 1 else (f"{v[0]}: {k}" if re.fullmatch(r"K-\d+", v[0]) else k) for k, v in by.items()]


def check(project, gate, path=None, parts=None, net=None, pro=None, passive=PASSIVE, notes=None, spell=False):
    """(status, message, lines) for gate_summary; skip = no register."""
    path = path or os.path.join(project, "docs", "constraints.csv")
    try:
        rows = load(path)
    except RegisterError as e:
        return ("fail" if read(path) else "skip"), str(e), []
    if gate < 4:
        net = None
    text = read(notes or os.path.join(project, "docs", "design-notes.md"))
    table, bad_cells, wording, look_cells = asked_table(text, {r["id"] for r in rows})
    bad, look, scope = coverage(rows, gate, table, parts, net, pro, passive)
    bad_rows, look_rows = judge_rows(rows, gate, project)
    bad_rows, look_rows = bad_cells + bad_rows, look_cells + look_rows
    n = {s: sum(r["status"].lower() == s for r in rows) for s in STATUS}
    message = (f"{len(rows)} rows ({', '.join(f'{v} {k}' for k, v in n.items())}); {scope}; "
               f"{len(bad)} gaps in coverage, {len(bad_rows)} faulty rows, {len(wording)} answers without K-nn or reason, "
               f"{len(look) + len(look_rows)} to read")
    lines = ["FAIL  " + x for x in bad + same_fault(bad_rows)]
    if wording:
        lines += ["FAIL  " + x for x in wording] if spell else [
            f"FAIL  wording: {len(wording)} questions answered with neither K-nn nor a reason, e.g. {wording[0]} (--wording lists all)"]
    lines += ["WARN  " + x for x in look + look_rows]
    return "fail" if bad + bad_rows + wording else "warn" if lines else "pass", message, lines


# ---------------------------------------------------------------- self-test

NET = """(export (components (comp (ref "U1")) (comp (ref "Q1")) (comp (ref "R1")) (comp (ref "J1")))
 (nets (net (code "1") (name "/SW") (class "power") (node (ref "U1") (pin "1")) (node (ref "Q1") (pin "1")))
  (net (code "2") (name "/ctl/SENSE") (class "Default") (node (ref "U1") (pin "2")) (node (ref "R1") (pin "1")))
  (net (code "3") (name "unconnected-(U1-3)") (class "Default") (node (ref "U1") (pin "3")))))"""


REGISTER = ",".join(COLUMNS) + """
K-01,power,current,peak in the switch node,<= 12,A,data sheet p.7,net_path.py,6,open,
K-03,SENSE,current,leakage,< 1,uA,U = 1 uA * 10 kOhm = 10 mV,recalculated,3,met,1 uA * 10 kOhm = 10 mV
K-05,U1,heat,junction,<= 125,degC,"ASSUMPTION: 2 W loss; wrong: a larger package",thermocouple on the tab,8,gated,
K-07,board,limits,track and gap,0.1,mm,fab page 2026-01-02,board_stats.py,6,open,
"""


def notes():
    """An "asked" table in both directions: groups as rows for the nets, as columns for parts and board."""
    net, rest = list(QUESTIONS["net"]), [k for kind in ("part", "board") for k in QUESTIONS[kind]]
    why = "none, because the example says so"
    out = ["# Notes", "## Nets: what was asked", "| Group | " + " | ".join(net) + " |", "|---" * (len(net) + 1) + "|",
           "| fast: power | K-01 |" + f" {why} |" * (len(net) - 1), "| SENSE | K-03 |" + f" {why} |" * (len(net) - 1),
           "## Parts and board: what was asked", "| Question | switches: U1, Q1 | board |", "|---|---|---|"]
    return "\n".join(out + [f"| `{k}` | {'K-05' if k == 'heat' else why if k in QUESTIONS['part'] else ''} | "
                            f"{'K-07' if k == 'limits' else why if k in QUESTIONS['board'] else ''} |" for k in rest])


def self_test():
    import contextlib
    import shutil
    import tempfile
    method = os.path.join(os.path.dirname(os.path.abspath(__file__)), *[".."] * 3, "pcb-design", "skill", "references", "method.md")
    if os.path.isfile(method):                         # both skills side by side: the same keys
        found = re.findall(r"(?m)^\| `(\w+)` \|", "".join(re.findall(r"(?ms)^\| Key \|.*?\n\n", read(method))))
        assert sorted(found) == sorted(KIND), sorted(set(found) ^ set(KIND))
    d = tempfile.mkdtemp()
    try:
        assert check(d, 2)[0] == "skip" and "method.md" in check(d, 2)[1]               # an older project: a hint, no crash
        os.makedirs(os.path.join(d, "docs"))
        csv_path, net_path = os.path.join(d, "docs", "constraints.csv"), os.path.join(d, "net.kicad_net")
        parts = os.path.join(d, "docs", "parts.csv")
        open(net_path, "w").write(NET)
        open(parts, "w").write('ref,lcsc,qty\n"U1",C1,1\nQ1,C2,1\nR1-R3,C3,3\nCrystal,C4,1\n')

        def go(register=REGISTER, asked=notes(), gate=4):
            open(csv_path, "w", encoding="utf-8").write(register)
            open(os.path.join(d, "docs", "design-notes.md"), "w", encoding="utf-8").write(asked)
            return check(d, gate, parts=parts, net=net_path)
        status, message, lines = go()
        text = "\n".join(lines)
        assert status == "warn" and "2 active parts, 2 nets" in message, (message, lines)
        assert "K-05: rests on an assumption" in text and "K-05: gated" in text and "R1" in text and "unconnected-(U1-3)" in text, text
        status, message, lines = go(gate=2)
        assert status == "warn" and "Crystal" in "\n".join(lines) and "R1, R2, R3" in "\n".join(lines), lines                   # no designator: listed
        good, table, met = REGISTER, notes(), ",3,met,1 uA * 10 kOhm = 10 mV"
        none = "none, because the example says so"
        planted = [
            (table, "| SENSE |", "| OTHER |", "net, not asked voltage"), (table, "switches: U1, Q1", "switches: U1", "part, not asked supply"),
            (table, "K-07", "", None), (table, none, "none", "neither K-nn nor"), (table, none, "yes", "neither K-nn nor"),
            (table, "K-05", "K-55", "K-55 is not in the register"),
            (good, "K-07", "K-05", "id used twice"), (good, "K-07", "7", "id is not K-nn"),
            (good, ",limits,", ",layers,", "question 'layers'"), (good, "fab page 2026-01-02", "experience", "source 'experience'"),
            (good, "fab page 2026-01-02", "", "source ''"), (good, "fab page 2026-01-02", "K-99", "K-99, which is not in the register"),
            (good, "ASSUMPTION: 2 W loss; wrong: a larger package", "ASSUMPTION", "without its consequence"),
            (good, "board_stats.py", "", "no check named"), (good, ",6,open,", ",4,open,", "still open, due at gate 4"),
            (good, ",6,open,", ",9,open,", "gate '9'"), (good, ",8,gated,", ",8,ok,", "status 'ok'"),
            (good, "<= 125", "low", "gated without a number"), (good, met, ",3,met,", "met without evidence"),
            (good, met, ",3,met,build/none.txt", "does not exist"), (good, met, ",3,accepted,by the designer", "who and when"),
            (good, "peak in the switch node", "peak, in the switch node", "columns instead of"), (good, "evidence", "proof", "expected id,object")]
        for text, old, new, want in planted:
            assert old in text, old
            changed = text.replace(old, new, 1)
            status, message, lines = go(changed) if text is good else go(asked=changed)
            if want is None:                                   # the row itself still shows that it was asked
                assert status == "warn", lines
            else:
                assert status == "fail" and any(want in x for x in [message] + lines), (new, want, lines)
        assert any("board, not asked: faults" in x for x in go(asked="")[2]) and go(asked="")[0] == "fail"        # planted: no table
        # the short form of the same table, and what may not pass in it
        short = """## Asked: nets, parts, board
| Group | Question | Rows |
|---|---|---|
| fast: power | current | K-01 |
| SENSE | current | K-03 |
| switches: U1, Q1-Q1 | `heat` | K-05 |
| board | limits | K-07 |

- none: fast | edge, disturbs, voltage | slowed on purpose, 100 ns
- none: fast, SENSE | error, driver, leaves, timing | one chip drives both nets
- none: SENSE | * | below 1 MHz and 5 mA
- none: switches | * | the example says so
- none: board | * | nothing else on this board
"""
        status, message, lines = go(asked=short)
        assert status == "warn" and any("all other questions declared none for SENSE" in x for x in lines), lines
        for old, new, want in (("edge, disturbs", "edge", "net, not asked disturbs: /SW"), ("K-05 |", "K-55 |", "K-55 is not in the register"),
                               ("| limits |", "| limit |", "no question limit"), ("slowed on purpose, 100 ns", "slow", "wording: 1 "),
                               ("- none: board | *", "- none: * | *", "everything for everything"), ("K-01 |", "yes |", "no question or no K-nn"),
                               ("- none: switches | * |", "- none: switches |", "expected <groups>")):
            assert old in short, old
            status, message, lines = go(asked=short.replace(old, new, 1))
            assert status == "fail" and any(want in x for x in lines), (new, want, lines)
        assert members("D1–D3, V_HV") == ["D1", "D2", "D3", "V_HV"]
        status, message, lines = go(asked=table.replace(none, "no"))                       # wording is a count, not a list
        assert status == "fail" and " 0 gaps" in message and len([x for x in lines if x.startswith("FAIL")]) == 1, lines
        assert len(check(d, 4, parts=parts, net=net_path, spell=True)[2]) > 20
        two = go(good.replace("board_stats.py", "").replace("net_path.py", ""))[2]
        assert "FAIL  K-01, K-07: no check named" in two, two
        lines = go(asked=table.replace("fast: power", "power, OLD_NAME").replace("| SENSE |", "| Default |"))[2]
        assert any("OLD_NAME" in x for x in lines) and any("only through class Default" in x for x in lines), lines
        assert any("none for everything" in x for x in go(asked=table.replace("fast: power", "*"))[2])
        assert go(good.replace("K-01,power", "K-01,fast"), gate=2)[0] == "warn"                                 # a row for the group
        go(good.replace("board_stats.py", "check_decoupling.py --max-dist"))
        assert limits(csv_path, "check_decoupling.py", "--max-dist") == {"board": 0.1}
        assert limits(csv_path, "check_decoupling.py", "--gnd-via-dist") == {}
        go()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            assert main(["--project", d, "--gate", "4"]) == 0 and main(["--project", d]) == 2
            assert main(["--project", d, "--gate", "4", "--constraints", os.path.join(d, "none.csv")]) == 2
    finally:
        shutil.rmtree(d, ignore_errors=True)
    print(f"self-test OK: {len(planted) - 1} planted faults caught (net, part or board question not asked, 'none' without a reason, ids, words, "
          "weak source, assumption without consequence, no check, open at its gate, missing evidence, columns); no register is a hint, "
          "not a crash; short and matrix form; equal faults in one line; unclassified lines, single-pin nets, passives, stale names and class Default are listed")


def main(argv):
    if "--self-test" in argv:
        self_test()
        return 0
    if "--questions" in argv:
        for kind, keys in QUESTIONS.items():
            print("\n".join([f"{kind}:"] + [f"  {k:<11}{q}" for k, q in keys.items()]))
        return 0
    opts = {"--gate": "", "--project": ".", "--passive": PASSIVE, **dict.fromkeys(("--constraints", "--asked", "--parts", "--netlist", "--pro"))}
    spell, argv, i = "--wording" in argv, [a for a in argv if a != "--wording"], 0
    while i < len(argv):
        if argv[i] not in opts or i + 1 >= len(argv):
            print(f"check_constraints: unknown or incomplete argument {argv[i]}", file=sys.stderr)
            return 2
        opts[argv[i]] = argv[i + 1]
        i += 2
    if not re.fullmatch(r"[1-8]", opts["--gate"]):
        print(__doc__.strip(), file=sys.stderr)
        return 2
    project = opts["--project"]
    net, parts = opts["--netlist"] or os.path.join(project, "build", "net.kicad_net"), opts["--parts"] or os.path.join(project, "docs", "parts.csv")
    status, message, lines = check(project, int(opts["--gate"]), opts["--constraints"], parts if os.path.isfile(parts) else None,
                                   net if os.path.isfile(net) else None, opts["--pro"], opts["--passive"], opts["--asked"], spell)
    print(f"{status.upper()}  {message}")
    print("".join(f"  {x}\n" for x in lines), end="")
    return {"skip": 2, "fail": 1}.get(status, 0)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
