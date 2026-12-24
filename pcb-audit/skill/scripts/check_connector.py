#!/usr/bin/env python3
"""Cable connector check: what meets what when the cable is mirrored or sits one contact off.

  python3 scripts/check_connector.py docs/interfaces.md [--connector J5] [--rows 1|2] [--supply REGEX]
  python3 scripts/check_connector.py pins.csv [--rows 1|2]
  python3 scripts/check_connector.py --self-test

Input: the pin tables of interfaces.md (a "## J5 ..." heading, then a table with a Pin or Contact
column, a Signal, Name or Net column and, if there is one, a Dir or Type column), or a CSV with the
same column names. "1, 2" and "1-4" are contacts with one signal; "4 / 5" with "TX / RX" is split.
A contact is GND, a supply (named after a voltage or VCC, VDD, VBUS, VBAT, VIN, VSYS, PWR; or Dir P),
not connected (NC, -, reserved) or a signal. The classes are printed, signals by name: read them. A
supply with an unusual name counts as a signal until --supply names it.
What the interface document may say, and what is printed as taken from it:
  "Keyed: <reason>" in a line under the heading (standard jack, polarised housing): no case is checked.
             A bare "Keyed: yes" is no reason and changes nothing.
  Dir SW     a switch or detect contact: it meets no contact of the cable. "closes to <contact>" in its row
             is printed, to be compared with the drawing; a missing one is printed as NOT STATED.
  Contacts with letters (SH, G1, A5) stand beside the numbered row and are listed, not compared.
Cases, for N contacts in --rows rows (default 1):
  mirrored   contact n meets n' = N+1-n (FFC of the wrong type, plug turned round). It does not matter
             which cable type is the intended one: the wrong type always gives these pairs.
  one off    contact n meets n + rows
Results: BAD    a supply meets a signal or another supply (names that differ are different rails)
         SHORT  a supply meets GND: fine only behind a current limit that recovers; name it
         TABLE  a contact between 1 and N is missing or listed twice
Not covered: signal against signal (two outputs), and which end is powered first.
Exit 0 no BAD and no TABLE, 1 otherwise, 2 input error (no pin table is an error, not a pass).
"""
import csv
import os
import re
import sys

SUPPLY = re.compile(r"^([+-]?\d+(\.\d+)?V\d*|V(CC|DD|BUS|BAT|IN|SYS)|PWR)([_+-]?(OUT|IN|[A-Z]?\d+(V\d*)?|IO|A|D))*$", re.I)
GROUND = re.compile(r"^([ADP]?GND|VSS|0V)\w*$", re.I)
SWITCH = ("sw", "switch", "detect")
KEYED = re.compile(r"\bKeyed:\s*([^·|\n]+)", re.I)
OPEN = re.compile(r"^(n\.?c\.?|dnc|reserved?|[-–—]*)$", re.I)


class InputError(ValueError):
    pass


def kind(signal, direction="", more=None):
    words = re.split(r"[\s,;(]+", signal.strip().strip("*`"))
    name = words[0]
    if re.fullmatch(r"[+-]?\d+([.,]\d+)?", name) and len(words) > 1 and words[1].upper() == "V":
        name += "V"                                              # "12 V supply"
    if OPEN.match(name) or signal.strip(" `*").lower() == "open":
        return "open", name
    if GROUND.match(name):
        return "gnd", name
    if SUPPLY.match(name) or (more and re.search(more, name, re.I)) or direction.strip().lower() in ("p", "pwr", "power", "supply"):
        return "supply", name.upper().lstrip("+")
    return "signal", signal.strip()


def contacts(cell):
    if re.search(r"[A-Za-z]", cell):
        return re.findall(r"[A-Za-z]+\d*", cell)
    out = []
    for a, b in re.findall(r"(\d+)(?:\s*[-–]\s*(\d+))?", cell):
        out += range(int(a), int(b or a) + 1)
    return out


def read_rows(rows):
    """[(contact, signal, direction)] of a table given as dicts, or None when it is no pin table. Contacts of the
    row are numbers, those beside it text; the signal of a switch says what it closes to."""
    def column(*names):
        return next((k for k in rows[0] if k and k.strip().lower() in names), None)
    if not rows:
        return None
    pin, sig, direction = column("pin", "pins", "contact", "contacts"), column("signal", "name", "net"), column("dir", "type")
    if not pin or not sig:
        return None
    out = []
    for r in rows:
        nums, text = contacts(r[pin] or ""), (r[sig] or "").strip()
        parts = [x.strip() for x in text.split("/")]
        if "/" not in (r[pin] or "") or len(parts) != len(nums):
            parts = [text] * len(nums)
        way = ((r.get(direction) or "") if direction else "").strip()
        if way.lower() in SWITCH:
            m = re.search(r"\bcloses? to ([^,;|]+)", " | ".join(str(v) for v in r.values()), re.I)
            parts = [f"{p.split(',')[0]} closes to {m.group(1).strip() if m else 'NOT STATED'}" for p in parts]
        out += [(n, p, way) for n, p in zip(nums, parts)]
    return out


def tables(path):
    """({connector: [(contact, signal, direction)]}, {connector: reason why it cannot be mis-plugged})"""
    keyed = {}
    if path.lower().endswith(".csv"):
        with open(path, encoding="utf-8-sig", newline="") as fh:
            found = {os.path.basename(path): read_rows(list(csv.DictReader(fh)))}
    else:
        found, name, block = {}, "?", []
        for line in open(path, encoding="utf-8").read().splitlines() + ["# end"]:
            if line.lstrip().startswith("|"):
                block.append([c.strip() for c in line.strip().strip("|").split("|")])
                continue
            if len(block) > 2:
                rows = [dict(zip(block[0], r)) for r in block[2:] if len(r) >= len(block[0])]
                more = read_rows(rows) or []
                if {n for n, _, _ in more} & {n for n, _, _ in found.get(name) or []}:
                    print(f"{name}: a further table lists the same contacts again; the first one counts")
                else:
                    found[name] = (found.get(name) or []) + more
            block = []
            said = KEYED.search(line)
            if said and said.group(1).strip(" .*").lower() not in ("", "yes", "no", "true", "-", "–"):
                keyed[name] = said.group(1).strip(" .*")
            if line.startswith("#"):
                m = re.search(r"\b[A-Z]{1,3}\d+\b", line)
                name = m.group(0) if m else line.strip("# ")
    return {k: v for k, v in found.items() if v}, keyed


def check(pins, rows=1, more=None, keyed=False):
    """(classes {contact: (kind, name)}, [(result, case, text)])"""
    numbers = [n for n, _, _ in pins if isinstance(n, int)]
    last, out = max(numbers, default=0), []
    if not numbers and not keyed:
        out.append(("TABLE", "table", "no numbered contact: order unknown, nothing compared"))
    gone = sorted(set(range(1, last + 1)) - set(numbers))
    twice = sorted({n for n in numbers if numbers.count(n) > 1})
    if gone:
        out.append(("TABLE", "table", f"contacts not listed: {gone}"))
    if twice:
        out.append(("TABLE", "table", f"contacts listed twice: {twice}"))
    cls = {n: ("switch", s) if d.lower() in SWITCH else kind(s, d, more) for n, s, d in pins}
    if keyed:
        return cls, out
    row = {n for n in cls if isinstance(n, int) and cls[n][0] != "switch"}
    for case, partner in (("mirrored", lambda n: last + 1 - n), ("one off", lambda n: n + rows)):
        for n in sorted(row):
            m = partner(n)
            if m not in row or (case == "mirrored" and m <= n):
                continue
            pair = {cls[n][0], cls[m][0]}
            if "supply" not in pair or "open" in pair or cls[n] == cls[m]:
                continue
            out.append(("SHORT" if "gnd" in pair else "BAD", case, f"{n} {cls[n][1]} meets {m} {cls[m][1]}"))
    return cls, out


def self_test():
    import contextlib
    import io
    import tempfile
    md = """# Interfaces
## J5 - cable
| Pin | Signal | Dir |
|---|---|---|
| 1, 2 | +12V_OUT, 0.3 A together | P |
| 3 | GND | |
| 4 / 5 | UART1 TX / RX | O / I |
| 6 | nRESET, 1.8 V open drain | IO |
| 7-8 | %s | %s |
"""
    with tempfile.TemporaryDirectory() as d:
        def go(text, rows=1, name="i.md"):
            path = os.path.join(d, name)
            open(path, "w", encoding="utf-8").write(text)
            pins, keyed = tables(path)
            return check(next(iter(pins.values())), rows, None, bool(keyed))
        cls, res = go(md % ("+3V3_OUT", "P"))                                     # planted: rails at both ends
        assert [cls[n][0] for n in range(1, 9)] == ["supply", "supply", "gnd"] + ["signal"] * 3 + ["supply"] * 2, cls
        assert ("BAD", "mirrored", "1 12V_OUT meets 8 3V3_OUT") in res, res
        assert ("BAD", "one off", "6 nRESET, 1.8 V open drain meets 7 3V3_OUT") in res, res
        assert ("SHORT", "one off", "2 12V_OUT meets 3 GND") in res, res
        assert [r for r in go(md % ("GND", ""))[1] if r[0] == "BAD"] == []            # the cure: GND opposite 12 V
        assert any(r[0] == "BAD" for r in go(md % ("LED", "O"))[1])                   # planted: a signal opposite 12 V
        assert ("TABLE", "table", "contacts not listed: [3]") in go(md.replace("| 3 | GND | |\n", "") % ("GND", ""))[1]
        assert ("TABLE", "table", "contacts listed twice: [5]") in go((md % ("GND", "")).replace("| 6 |", "| 5 |"))[1]
        two = "pin,signal\n1,5V\n2,5V\n3,GND\n4,GND\n5,TX\n6,RX\n"
        assert {r[0] for r in go(two, 1, "a.csv")[1]} == {"BAD", "SHORT"}              # 5V opposite RX
        assert not [r for r in go(two, 2, "a.csv")[1] if r[1] == "one off" and r[0] == "BAD"]
        jack = md.replace("## J5 - cable\n", "## J5 - cable\nFar end: switch · Keyed: KEY · Edge: top\n")
        assert not go(jack.replace("KEY", "standard jack") % ("+3V3_OUT", "P"))[1]              # cannot be mis-plugged
        assert any(r[0] == "BAD" for r in go(jack.replace("KEY", "yes") % ("+3V3_OUT", "P"))[1])   # planted: no reason
        gap = jack.replace("KEY", "standard jack").replace("| 3 | GND | |\n", "")
        assert [r[0] for r in go(gap % ("GND", ""))[1]] == ["TABLE"]                         # planted: keyed, but a gap
        cls, res = go(md % ("GND", "") + "| G1 | CD, closes to GND | SW |\n| 9 | WP | SW |\n| SH | CHASSIS | |\n")
        assert cls["G1"] == ("switch", "CD closes to GND") and "NOT STATED" in cls[9][1] and cls["SH"][0] == "signal", cls
        assert not [r for r in res if r[0] == "TABLE" or " 9 " in r[2] or "WP" in r[2]], res
        assert go("## J2\n| Pin | Signal |\n|---|---|\n| A1 | GND |\n| B1 | GND |\n")[1][0][0] == "TABLE"    # planted
        with contextlib.redirect_stdout(io.StringIO()) as said:
            res = go(md % ("GND", "") + "\n| Contact | Signal |\n|---|---|\n| 1 | after reset |\n")[1]
        assert not [r for r in res if r[0] == "TABLE"] and "first one counts" in said.getvalue()
        assert kind("open")[0] == "open" and kind("open drain reset")[0] == "signal"
        for s, k in (("VBUS", "supply"), ("12 V supply", "supply"), ("VCC_3V3", "supply"), ("VBUS_DET", "signal"),
                     ("3V3_EN", "signal"), ("AGND", "gnd"), ("NC", "open"), ("–", "open"), ("VREF", "signal"),
                     ("-12V", "supply"), ("-5 V bias", "supply"), ("HV", "signal")):
            assert kind(s)[0] == k, (s, kind(s))
        assert kind("HV", "", "^HV$") == ("supply", "HV")
        good, bad, none = (os.path.join(d, x) for x in ("good.md", "bad.md", "none.md"))
        open(good, "w").write(md % ("GND", ""))
        open(bad, "w").write(md % ("+3V3_OUT", "P"))
        open(none, "w").write("# Interfaces\nno table here\n")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            got = [main([x]) for x in (good, bad, none)] + [main([good, "--connector", "J9"])]
        assert got == [0, 1, 2, 2], got
    print("self-test OK: a mirrored cable putting 12 V on 3.3 V or on a signal, a supply one contact off on a signal, "
          "missing and doubled contacts are caught; keyed jacks, switches, lettered contacts, a second table; GND opposite the supply passes; two-row shift; no table exits 2")


def main(argv):
    if "--self-test" in argv:
        self_test()
        return 0
    pos, opts, i = [], {"--connector": None, "--rows": "1", "--supply": None}, 0
    while i < len(argv):
        if argv[i] in opts and i + 1 < len(argv):
            opts[argv[i]] = argv[i + 1]
            i += 1
        else:
            pos.append(argv[i])
        i += 1
    if len(pos) != 1 or pos[0].startswith("-") or opts["--rows"] not in ("1", "2"):
        print(__doc__.strip(), file=sys.stderr)
        return 2
    try:
        found, keyed = tables(pos[0])
        if opts["--connector"]:
            found = {k: v for k, v in found.items() if k == opts["--connector"]}
        if not found:
            raise InputError("no pin table" + (f" for {opts['--connector']}" if opts["--connector"] else "") +
                             " (columns Pin and Signal)")
    except (OSError, UnicodeDecodeError, InputError) as e:
        print(f"check_connector: {pos[0]}: {e}", file=sys.stderr)
        return 2
    failed = False
    for name, pins in found.items():
        cls, res = check(pins, int(opts["--rows"]), opts["--supply"], name in keyed)
        by = {}
        for n, (k, label) in sorted(cls.items(), key=lambda x: (isinstance(x[0], str), x[0])):
            by.setdefault(k if k != "supply" else label, []).append(f"{n} {label}" if k in ("signal", "switch") else str(n))
        print(f"{name}: {len(cls)} contacts; " + "; ".join(f"{k} {','.join(v)}" for k, v in by.items()))
        if name in keyed:
            print(f"  taken from the document: keyed, {keyed[name]}; mirrored and one off not checked")
        for r in res:
            print("  {:<6}{:<9} {}".format(*r))
        bad = [r for r in res if r[0] != "SHORT"]
        failed = failed or bool(bad)
        print(f"  {name}: {'FAIL' if bad else 'ok'}, {len(bad)} bad, {len(res) - len(bad)} supply to GND")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
