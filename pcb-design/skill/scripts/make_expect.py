#!/usr/bin/env python3
"""docs/netlist-expect.json from the pin tables, never from the schematic or its generator; and the netlist against the same tables.

  python3 make_expect.py <project>                         write docs/netlist-expect.json (read by pcb-audit's audit_netlist.py)
  python3 make_expect.py <project> --check build/net.kicad_net
  python3 make_expect.py --self-test

Read are docs/parts/*.md: "Reference: U1" (or "U1, U2" for equal parts wired alike), and below every heading "## Pinout ..." the first table with the
columns Pin, Name, Net (a reference in the heading, "## Pinout U2", wins); and docs/interfaces.md: "## J1 ..." with Pin and
Signal. Net is the exact net name ("CD, closes to GND" of a switch contact counts as CD); "open" (or NC, -) = this pin has to stay unconnected. "1, 2", "1-4" and "4 / 5" with "TX / RX" are split.
--check: a net that differs, a pin that should be open or is missing, a pin of the netlist without a row, a symbol whose pin name
is not the one in the table, and U, J and Q parts without any table (reported, no error for Q). Hierarchical prefixes are cut off.
Exit 0 written / no difference, 1 differences, 2 unusable input (a pin twice, a table without a Net column, no table at all).
"""
import glob
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sexpr import find, first, parse  # noqa: E402

OPEN = re.compile(r"^(open|n\.?c\.?|[-–—])$", re.I)
REF = r"[A-Z]{1,3}\d+"


class InputError(ValueError):
    pass


def tables(text, heading):
    """(heading, column names, rows) of the first table below every matching heading."""
    for m in re.finditer(rf"^##\s+({heading}.*)$", text, re.M):
        rows = []
        for line in text[m.end():].split("\n")[1:]:
            if line.startswith("## "):
                break
            if line.lstrip().startswith("|"):
                rows.append([c.strip().strip("`") for c in line.strip().strip("|").split("|")])
            elif rows:
                break
        if rows:
            yield m[1], [c.lower() for c in rows[0]], [r for r in rows[1:] if not all(re.fullmatch(r":?-+:?", c) for c in r)]


def split(pin, net):
    """[(pin, net)] of one row: "1, 2", "1-4", "4 / 5" with "TX / RX"."""
    r = re.fullmatch(r"(\d+)\s*[-–]\s*(\d+)", pin)
    pins = [str(i) for i in range(int(r[1]), int(r[2]) + 1)] if r else [p for p in re.split(r"\s*[,/]\s*|\s+", pin) if p]
    nets = re.split(r"\s+/\s+", net)
    return list(zip(pins, nets if len(nets) == len(pins) else [net] * len(pins)))


def collect(project):
    """({ref: {pin: net or None}}, {ref: {pin: name}})"""
    exp, names = {}, {}

    def add(where, refs, head, rows, column):
        if "pin" not in head or column not in head:
            raise InputError(f"{where}: the table needs the columns Pin and {column.capitalize()}, it has {', '.join(head)}")
        for ref in refs:
            for row in rows:
                if len(row) != len(head):
                    raise InputError(f"{where}: a row with {len(row)} cells under {len(head)} columns: {' | '.join(row)}")
                for pin, net in split(row[head.index("pin")], re.split(r",?\s*closes? to\b", row[head.index(column)])[0]):
                    if pin in exp.setdefault(ref, {}):
                        raise InputError(f"{where}: {ref} pin {pin} occurs twice")
                    if not net:
                        raise InputError(f"{where}: {ref} pin {pin} has no net; write open if it stays unconnected")
                    exp[ref][pin] = None if OPEN.match(net) else net
                    if "name" in head:
                        names.setdefault(ref, {})[pin] = row[head.index("name")]
    for f in sorted(glob.glob(os.path.join(project, "docs", "parts", "*.md"))):
        text, name = open(f, encoding="utf-8").read(), os.path.basename(f)
        line = re.search(r"^Reference:\s*(.+)$", text, re.M)
        for heading, head, rows in tables(text, "Pinout"):
            refs = re.findall(rf"\b{REF}\b", re.sub(r"\(.*?\)", "", heading)[len("Pinout"):]) or re.findall(rf"\b{REF}\b", line[1] if line else "")
            if not refs:
                raise InputError(f"{name}: no line 'Reference: U1' for '{heading}'")
            add(name, refs, head, rows, "net")
    f = os.path.join(project, "docs", "interfaces.md")
    if os.path.isfile(f):
        for heading, head, rows in tables(open(f, encoding="utf-8").read(), r"J\d"):
            add("interfaces.md", [re.match(REF, heading)[0]], head, rows, "signal")
    if not exp:
        raise InputError("no pin table found in docs/parts/*.md or docs/interfaces.md")
    return exp, names


def netlist(path):
    """{ref: {pin: (net, pin name)}}; {} for a part without pins"""
    t = parse(open(path, encoding="utf-8").read())
    if not first(t, "components"):
        raise InputError(f"{path} is not a KiCad netlist")
    out = {str(first(c, "ref")[1]): {} for c in find(first(t, "components"), "comp")}
    for n in find(first(t, "nets") or [], "net"):
        net = str(first(n, "name")[1])
        for k in find(n, "node"):
            pin, func = str(first(k, "pin")[1]), first(k, "pinfunction")
            out.setdefault(str(first(k, "ref")[1]), {})[pin] = (net if net.startswith("unconnected-") else net.split("/")[-1], re.sub(rf"_{re.escape(pin)}$", "", str(func[1])) if func else "")
    return out


def plain(s):
    return re.sub(r"[^A-Z0-9+]", "", re.sub(r"~\{(.*?)\}", r"\1", s).upper())


def check(real, exp, names):
    """(differences, notes)"""
    bad, notes = [], []
    for ref, pins in exp.items():
        if ref not in real:
            bad.append(f"{ref} is in the tables, not in the netlist")
            continue
        for pin, want in pins.items():
            if pin not in real[ref]:
                bad.append(f"{ref}.{pin}: no such pin in the netlist")
                continue
            net, func = real[ref][pin]
            if want is None and not net.startswith("unconnected-"):
                bad.append(f"{ref}.{pin} should be open, is on {net}")
            elif want is not None and net != want:
                bad.append(f"{ref}.{pin}: {net} in the netlist, {want} in the table")
            name = names.get(ref, {}).get(pin, "")
            a, b = ({plain(x) for x in [s, *re.split(r"[/,(]", s)]} - {""} for s in (func, name))
            if a and b and not a & b and not ("NC" in b and plain(func).startswith("NC")):
                bad.append(f"{ref}.{pin}: the symbol calls it {func}, the table {name}")
        bad += [f"{ref}.{pin} ({real[ref][pin][0]}) has no row in the table" for pin in real[ref] if pin not in pins]
    for ref in sorted(set(real) - set(exp)):
        if re.match(r"[UJ]\d", ref):
            bad.append(f"{ref} has no pin table")
        elif re.match(r"Q\d", ref):
            notes.append(f"{ref} has no pin table: gate, source and drain not compared")
    return bad, notes


def main(argv):
    if argv == ["--self-test"]:
        return self_test()
    if len(argv) not in (1, 3) or argv[0].startswith("-") or len(argv) == 3 and argv[1] != "--check":
        print(__doc__)
        return 2
    try:
        exp, names = collect(argv[0])
        pins, still = sum(map(len, exp.values())), sum(n is None for p in exp.values() for n in p.values())
        if len(argv) == 1:
            path = os.path.join(argv[0], "docs", "netlist-expect.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({r: {p: n for p, n in v.items() if n is not None} for r, v in sorted(exp.items())}, f, indent=1)
            print(f"{len(exp)} parts, {pins - still} connected pins -> {path}; {still} open pins are tested by --check")
            return 0
        bad, notes = check(netlist(argv[2]), exp, names)
    except (OSError, ValueError, IndexError) as e:
        print(f"make_expect: {e}", file=sys.stderr)
        return 2
    print("".join(f"FAIL {b}\n" for b in bad) + "".join(f"  - {n}\n" for n in notes) + f"{len(exp)} parts, {pins} pins, {still} of them open, {len(bad)} differences")
    return 1 if bad else 0


def self_test():
    import contextlib
    import io
    import tempfile
    part = "# x\nReference: U1\n\n## Pinout (p.2)\n| Pin | Name | Function | Net |\n|---|---|---|---|\n| 1 | IN | | +5V |\n| 2 | GND/EP | | GND |\n| 3 | NC | unused | open |\n| 4 | ~{RST} | | RESET |\n"
    jack = "## J1 — cable\nfar end\n| Pin | Signal | Dir |\n|---|---|---|\n| 1, 2 | +5V | P |\n| 3 / 4 | RESET / GND | I |\n| G1 | GND, closes to 4 | SW |\n"
    good = {"+5V": "U1.1.IN J1.1 J1.2", "/A/RESET": "U1.4.RST J1.3", "GND": "U1.2.GND J1.4 J1.G1", "unconnected-(U1-NC-Pad3)": "U1.3.NC"}

    def net(nets, refs="U1 J1"):
        nodes = "".join(f'(net (name "{n}") {"".join("(node (ref {}) (pin {}) (pinfunction {}))".format(*(json.dumps(x) for x in (p.split(".") + [""])[:3])) for p in v.split())})' for n, v in nets.items())
        return "(export (components " + "".join(f'(comp (ref "{r}"))' for r in refs.split()) + f") (nets {nodes}))"
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "docs", "parts"))

        def run(p=part, j=jack, n=None, *a):
            for name, text in (("docs/parts/x.md", p), ("docs/interfaces.md", j), ("x.net", n or net(good))):
                with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                    f.write(text)
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                rc = main([d, "--check", os.path.join(d, "x.net")] if n != "write" else [d])
            return rc, out.getvalue()
        rc, t = run()
        assert rc == 0 and "2 parts, 9 pins, 1 of them open" in t, t
        assert run(n="write")[0] == 0 and json.load(open(os.path.join(d, "docs", "netlist-expect.json"))) == {
            "J1": {"1": "+5V", "2": "+5V", "3": "RESET", "4": "GND", "G1": "GND"}, "U1": {"1": "+5V", "2": "GND", "4": "RESET"}}
        for change, want in (({"unconnected-(U1-NC-Pad3)": "", "GND": "U1.2.GND J1.4 J1.G1 U1.3.NC"}, "U1.3 should be open"),
                             ({"/A/RESET": "U1.4.RST", "GND": "U1.2.GND J1.4 J1.G1 J1.3"}, "J1.3: GND in the netlist, RESET"),
                             ({"+5V": "U1.1.OUT J1.1 J1.2"}, "calls it OUT"), ({"+5V": "J1.1 J1.2"}, "U1.1: no such pin"),
                             ({"GND": "U1.2.GND J1.4 J1.G1 U1.9.X"}, "U1.9 (GND) has no row")):
            rc, t = run(n=net({**good, **change}))
            assert rc == 1 and want in t, (want, t)
        rc, t = run(n=net(good, "U1 J1 U7 Q1"))
        assert rc == 1 and "U7 has no pin table" in t and "Q1 has no pin table: gate" in t and "1 differences" in t, t
        for p, j, want in ((part.replace("| 4 |", "| 1 |"), jack, "pin 1 occurs twice"), (part.replace("| Net |", "| Note |"), jack, "needs the columns"),
                           (part.replace("| GND |\n", "|  |\n"), jack, "has no net"), (part.replace("Reference: U1", ""), jack, "no line"), ("", "", "no pin table found")):
            rc, t = run(p, j)
            assert rc == 2 and want in t, (want, t)
    print("self-test OK: tables written; five planted differences and a part without a table found; five unusable inputs refused")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
