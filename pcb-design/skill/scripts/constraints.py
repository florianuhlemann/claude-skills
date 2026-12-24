#!/usr/bin/env python3
"""Do the project's limits agree with the constraint register (docs/constraints.csv)?

  python3 constraints.py <project> [--rows] compare every limit that names a K-id as its source; --rows lists the rows no file names
  python3 constraints.py --self-test

A file that holds a limit names the register row it came from:
  *.json in docs/ and hardware/   "source": "K-07, p.12" beside "limit", "within" ...; "expect_source" goes with "expect_v",
                                  "limits_source" (area.json) and "source" with the numbers of the same object
  hardware/*.kicad_dru            the id in the rule's name: (rule "K-07 motor to logic" (constraint clearance (min 1.5mm)))
FAIL  an id that is not in the register; a value of the register that does not occur beside its id
Listed, not failed: rows not compared (no number, or a unit other than mm, V, ohm, %), hard limits without a K-id; the number of
rows no file names (normal at gates 1 and 2). NOT compared: net classes (a .kicad_pro has no field for a source), and whether the demand itself is right. Completeness
of the register is checked by pcb-audit's check_constraints.py.
Exit 0 no difference, or a project without a register (hint only); 1 differences; 2 unreadable input.
"""
import csv
import glob
import json
import os
import re
import sys

ID = re.compile(r"\bK-\d+\b")
NUM = re.compile(r"(?<![\w.])[-+]?\d+(?:\.\d+)?")
UNITS = {"mm", "v", "ohm", "ω", "%", ""}


def load(path):
    """{id: row}; ValueError when the columns are not those of method.md section 4"""
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = csv.DictReader(line for line in f if line.strip() and not line.startswith("#"))
        out = {(r.get("id") or "").strip(): r for r in rows}
        lack = {"id", "object", "value", "unit"} - set(rows.fieldnames or [])
    if lack:
        raise ValueError(f"columns missing: {', '.join(sorted(lack))}")
    return out


def scalars(v):
    if isinstance(v, bool):
        return []
    if isinstance(v, (int, float)):
        return [float(v)]
    return [n for x in (v.values() if isinstance(v, dict) else v) for n in scalars(x)] if isinstance(v, (dict, list)) else []


def from_json(node, where=""):
    """[(where, text of the source, numbers it stands for)] and the limits that name no row"""
    cited, loose = [], []
    if isinstance(node, dict):
        for k, v in node.items():
            if k.endswith("source") and isinstance(v, str) and ID.search(v):
                own = node.get(k[:-len("source")] + "v") if k not in ("source", "limits_source") else None
                nums = scalars(own) if own is not None else [n for x in node.values() if isinstance(x, (int, float)) for n in scalars(x)]
                cited.append((where, v, nums))
        if isinstance(node.get("limit"), (int, float)) and not ID.search(str(node.get("source", ""))):
            loose.append(where)
    for k, v in node.items() if isinstance(node, dict) else enumerate(node) if isinstance(node, list) else ():
        c, m = from_json(v, f"{where}/{k}")
        cited, loose = cited + c, loose + m
    return cited, loose


def from_dru(text):
    text = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    out = []
    for rule in re.split(r"(?=\(rule\b)", text)[1:]:
        name = re.match(r'\(rule\s+("[^"]*"|\S+)', rule).group(1)
        if ID.search(name):
            out.append((f"rule {name}", name, [float(x) for x in re.findall(r"\((?:min|opt|max)\s+([\d.]+)", rule)]))
    return out


def compare(project, list_rows=False):
    """(problems, notes); None without a register"""
    path = os.path.join(project, "docs", "constraints.csv")
    if not os.path.isfile(path):
        return None
    reg, bad, notes, used, loose, seen = load(path), [], [], set(), [], 0
    for f in sorted(glob.glob(os.path.join(project, "docs", "*.json")) + glob.glob(os.path.join(project, "hardware", "*.json"))
                    + glob.glob(os.path.join(project, "hardware", "*.kicad_dru"))):
        name = os.path.relpath(f, project)
        with open(f, encoding="utf-8") as fh:
            text = fh.read()
        try:
            cited, more = (from_dru(text), []) if f.endswith(".kicad_dru") else from_json(json.loads(text))
        except ValueError as e:
            raise ValueError(f"{name}: {e}") from None
        loose += [f"{name}{w}" for w in more]
        for where, source, have in cited:
            for k in ID.findall(source):
                used.add(k)
                if k not in reg:
                    bad.append(f"{name} {where}: {k} is not in the register")
                    continue
                want = [float(x) for x in NUM.findall(re.sub(r"(?<=\d)\s*(?:\.\.+|…|-|–)\s*(?=[-+\d])", " ", reg[k]["value"] or ""))]
                unit = (reg[k]["unit"] or "").strip().lower()
                if not want or unit not in UNITS or not have:
                    notes.append(f"{name} {where}: {k} not compared ({'unit ' + unit if unit not in UNITS else 'no number on one side'})")
                    continue
                seen += 1
                gone = [w for w in want if not any(abs(w - h) < 1e-6 for h in have)]
                if gone:
                    bad.append(f"{name} {where}: {k} says {reg[k]['value']} {reg[k]['unit']}, here " + ", ".join(f"{h:g}" for h in have))
    notes.insert(0, f"{len(reg)} rows in the register, {seen} limits compared")
    if loose:
        notes.append(f"{len(loose)} limits name no K-id: " + ", ".join(loose[:12]) + (" ..." if len(loose) > 12 else ""))
    rest = [k for k in reg if k not in used]
    if rest:
        notes.append(f"{len(rest)} rows no file names (proved another way, or their file comes at a later gate)" + (f": {', '.join(rest)}" if list_rows else "; --rows lists them"))
    return bad, notes


def main(argv):
    if "--self-test" in argv:
        return self_test()
    list_rows, argv = "--rows" in argv, [a for a in argv if a != "--rows"]
    if len(argv) != 1 or argv[0].startswith("-"):
        print(__doc__)
        return 2
    try:
        got = compare(argv[0], list_rows)
    except (OSError, ValueError) as e:
        print(f"constraints: {e}", file=sys.stderr)
        return 2
    if got is None:
        print("no docs/constraints.csv: an older project, nothing compared. The register is described in references/method.md, section 4.")
        return 0
    bad, notes = got
    print("".join(f"FAIL {b}\n" for b in bad) + "".join(f"  - {n}\n" for n in notes) + ("DIFFERENCES" if bad else "no difference"))
    return 1 if bad else 0


def self_test():
    import contextlib
    import io
    import tempfile
    with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()):
        for s in ("docs", "hardware"):
            os.mkdir(os.path.join(d, s))

        def put(name, text):
            with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                f.write(text if isinstance(text, str) else json.dumps(text))
        assert main([d]) == 0 and compare(d) is None                                  # an older project: a hint, no crash
        head = "id,object,question,demand,value,unit,source,check,gate,status,evidence\n"
        put("docs/constraints.csv", head + 'K-01,C1,needs,at most,1.5,mm,"p.12, layout",block_check,6,open,\nK-02,+5V,voltage,inside,4.75..5.25,V,p.3,check_rails,4,open,\n'
            "K-03,class HV,voltage,at least,3.2,mm,IPC-2221,DRC,6,open,\nK-04,U1,heat,below,125,degC,p.5,C-01,3,open,\nK-05,board,limits,more than,0.3,mm,fab,area_check,2,open,\n")
        good = {"blocks": {"A": {"rules": {"near": [{"a": "C1:1", "b": "U1:1", "limit": 1.5, "source": "K-01"}, {"limit": 2.0, "source": "p.4"}]}}}}
        put("hardware/blocks.json", good)
        put("docs/rails-expect.json", {"checks": [{"expect_v": {"min": 4.75, "typ": 5, "max": 5.25}, "expect_source": "K-02", "r_tol_pct": 1}]})
        put("docs/area.json", {"edge": 0.5, "pad_edge": 0.3, "limits_source": "K-05", "parts": []})
        put("hardware/b.kicad_dru", '# (rule "K-99 comment"\n(version 1)\n(rule "K-03 HV" (constraint clearance (min 3.2mm)))\n(rule "x" (constraint clearance (min 1mm)))')
        bad, notes = compare(d)
        assert not bad and "4 limits compared" in notes[0], (bad, notes)
        assert any("1 limits name no K-id" in n for n in notes) and any("1 rows no file names" in n and "K-04" not in n for n in notes), notes
        assert any("K-04" in n for n in compare(d, True)[1])
        # planted: another value in each file, an id that does not exist, wrong columns
        for name, text, want in (
                ("hardware/blocks.json", {"x": {"limit": 2.0, "source": "K-01"}}, "K-01 says 1.5"),
                ("hardware/blocks.json", {"x": {"limit": 1.5, "source": "K-77"}}, "K-77 is not in"),
                ("docs/rails-expect.json", {"c": [{"expect_v": {"min": 4.5, "max": 5.25}, "expect_source": "K-02"}]}, "K-02 says"),
                ("docs/area.json", {"edge": 0.5, "pad_edge": 0.2, "limits_source": "K-05"}, "K-05 says"),
                ("hardware/b.kicad_dru", '(rule "K-03 HV" (constraint clearance (min 0.2mm)))', "K-03 says")):
            old = open(os.path.join(d, name), encoding="utf-8").read()
            put(name, text)
            assert any(want in b for b in compare(d)[0]) and main([d]) == 1, (name, want)
            put(name, old)
        assert main([d]) == 0
        put("docs/constraints.csv", "id,net\nK-01,A\n")
        with contextlib.redirect_stderr(io.StringIO()):
            assert main([d]) == 2
    print("self-test OK: other value (blocks, rails, area, design rules), unknown id, wrong columns, project without a register")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
