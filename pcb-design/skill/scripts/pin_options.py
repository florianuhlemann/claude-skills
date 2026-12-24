#!/usr/bin/env python3
"""Freedom of connection: may each function sit where it sits, and which permitted pins untangle the board? No pcbnew.

  python3 scripts/pin_options.py docs/pin-options.json hardware/<board>.kicad_pcb [--turn REF,REF]
        [--crossing-mm 10] [--change-mm 1] [--json out.json]
  python3 scripts/pin_options.py docs/pin-options.json docs/area.json --nets docs/netlist-expect.json      gate 2, no board yet
  python3 scripts/pin_options.py --self-test

Measures the straight connections (shortest tree over the pads of each net): their crossings and total length now,
and with the best permitted assignment found; prints the changes. A second table turns each part of the file (or --turn U2,J3)
by 90, 180 and 270 degrees counter-clockwise, as wired and with its best pins. It proposes only: schematic and board are never written.
CROSSINGS ARE A PROXY, NOT ROUTABILITY: layers, widths, obstacles and the escape from a package are not seen.

Without a board: positions and pads from area_check.py's input (every part with "at", see its --out; pads from "fp" or "pins"), nets from
make_expect.py's file, {ref: {pad: net}}, or one written by hand for the large parts. Parts without a net are left out and named.

docs/pin-options.json (pads by number, never by name; net names as on the board; "SDA" finds "/MCU/SDA"):
  {"version": 1, "parts": {"U1": [
     {"function": "boot strap", "nets": ["BOOT0"], "pins": ["7"], "fixed": "strap, read at reset (p.31)"},
     {"function": "status LED", "nets": ["LED"], "pins": ["14", "15", "18"], "source": "p.40"},
     {"function": "debug UART", "nets": ["DBG_TX", "DBG_RX"], "source": "p.41",
      "pins": {"UART0": ["10", "11"], "UART3": [["20", "24"], ["21", "25"]]}}]}}
  pins    one net: list of the pads it may use. Several nets: they move together; {"<instance or group>": [one entry per
          net, in the order of "nets"]}, an entry being a pad or a list of pads. Never mixed between two instances.
  fixed   the reason why the function cannot move; then exactly one possibility is left (one net on several contacts, such as a
          supply: list them all).  Else "source" is required.
A rule across two functions (same port, different interrupt lines) = one group that lists only the pairs that keep it.
Elements of a resistor network, gates, op-amp units: one group per element, all with the same possibilities.
Contacts of an own connector whose far end is not built: the connector is a part like any other, each free signal may use
every free contact; supplies and their GND neighbours stay fixed (run pcb-audit's check_connector.py on the new order).
A pair whose data sheet allows swapped polarity: {"straight": ["1", "2"], "swapped": ["2", "1"]}.

VIOLATION (no proposal then): the net is not on the part, or sits on a pad or a mix of pads that is not permitted; a permitted
pad does not exist, or carries a net that the file does not list for that part. List such a net too, as fixed if it cannot move.
The search weighs one crossing as --crossing-mm of length and one moved function as --change-mm; it is a repeatable
search from STARTS starts, not a proof of the optimum. Turns look at pad positions only: whether the part still fits is not checked. Not counted: nets with a copper fill or more than MAX_PADS pads (named).
Exit 0 current assignment permitted (with or without a proposal), 1 violation, 2 unreadable or malformed input.
"""
import argparse
import itertools
import json
import math
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from block_check import Board, Pad, PlanError, _cross, natural, rot  # noqa: E402

MAX_PADS = 12       # a net with more pads is a rail or a ground: it is poured, not drawn as a line
STARTS = 10         # about 1 s each with 10 free functions on a 100-part board
KEYS = {"function", "nets", "pins", "fixed", "source"}


class InputError(ValueError):
    pass


def possibilities(where, e):
    """[(instance, (pad per net))] of one entry."""
    n = len(e["nets"])
    pins = e["pins"]
    if isinstance(pins, list):
        if n != 1:
            raise InputError(f"{where}: several nets need \"pins\" as {{\"<instance>\": [one entry per net]}}")
        table = {"": [pins]}
    elif isinstance(pins, dict):
        table = pins
    else:
        raise InputError(f"{where}: \"pins\" is a list or an object")
    out = []
    for name, row in table.items():
        if not isinstance(row, list) or len(row) != n:
            raise InputError(f"{where}: {name or 'pins'} needs one entry for each of the {n} nets")
        cols = [c if isinstance(c, list) else [c] for c in row]
        if not all(c and all(isinstance(p, str) and p for p in c) for c in cols):
            raise InputError(f"{where}: pads are non-empty strings (\"14\", \"A7\")")
        out += [(name, combo) for combo in itertools.product(*cols) if len(set(combo)) == n]
    if not out:
        raise InputError(f"{where}: no possibility left")
    return out


def load(path):
    """[{ref, function, nets, options, fixed}] from the file; everything unknown or missing is refused."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        raise InputError(f"cannot read {path}: {e}") from None
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("parts"), dict) or not data["parts"]:
        raise InputError(f"{path}: needs \"version\": 1 and \"parts\"")
    out = []
    for ref, rows in data["parts"].items():
        seen = set()
        for k, e in enumerate(rows, 1):
            where = f"{ref} entry {k}"
            if not isinstance(e, dict) or set(e) - KEYS or not {"function", "nets", "pins"} <= set(e):
                raise InputError(f"{where}: keys are {', '.join(sorted(KEYS))}; function, nets and pins are required")
            where += f" ({e['function']})"
            if not isinstance(e["nets"], list) or not e["nets"] or not all(isinstance(n, str) for n in e["nets"]):
                raise InputError(f"{where}: \"nets\" is a list of net names")
            if seen & set(e["nets"]) or len(set(e["nets"])) < len(e["nets"]):
                raise InputError(f"{where}: a net is listed twice for {ref}")
            seen |= set(e["nets"])
            if e.get("fixed") and len(e["nets"]) == 1 and isinstance(e["pins"], list):      # a supply holds all its contacts
                e = {**e, "nets": e["nets"] * len(e["pins"]), "pins": {"": e["pins"]}}
            opts = possibilities(where, e)
            if not (e.get("fixed") or e.get("source")):
                raise InputError(f"{where}: give \"fixed\" with the reason, or \"source\" for the alternatives")
            if e.get("fixed") and len(opts) != 1:
                raise InputError(f"{where}: fixed, but {len(opts)} possibilities")
            out.append({"ref": ref, "function": e["function"], "nets": e["nets"], "options": opts, "fixed": e.get("fixed")})
    return out


class Study:
    """Positions of area.json with the nets of a {ref: {pad: net}} file, as far as this script looks at a board."""

    def __init__(self, area, nets, fp_dir=None):
        import area_check
        try:
            with open(area, encoding="utf-8") as f, open(nets, encoding="utf-8") as g:
                b, self.nets = area_check.Board(json.load(f), os.path.dirname(os.path.abspath(area)), fp_dir), json.load(g)
        except (ValueError, KeyError, TypeError) as e:
            raise InputError(f"{area} or {nets}: {e}") from None
        self.parts, self.twice, self.copper, self.pads, self.blank = {}, set(), [], [], []
        for p in b.parts:
            if p.ref not in self.nets or not p.at:
                self.blank.append(p.ref + ("" if p.at else " (no position)"))
                continue
            mine = []
            for num, box, _ in p.pads:
                r = p.place(box)
                mine.append(Pad(p.ref, num, self.nets[p.ref].get(num) or "", [], ("F.Cu",), ((r[0] + r[2]) / 2, (r[1] + r[3]) / 2)))
            lost = sorted(set(self.nets[p.ref]) - {x.num for x in mine}, key=natural)
            if lost:
                raise InputError(f"{p.ref}: pads {', '.join(lost)} have a net but no place in {area} (use \"fp\", or add them to \"pins\")")
            self.parts[p.ref] = argparse.Namespace(x=p.at[0], y=p.at[1], pads=mine)
            self.pads += mine
        self.blank += [f"{r} (not in {os.path.basename(area)})" for r in self.nets if r not in b.by_ref]


def is_free(net):
    return not net or net.startswith("unconnected-")


def current(entries, board):
    """(index of the present possibility per entry, violations, nets of the parts that the file leaves out)."""
    now, bad, left_out = [], [], []
    on = {}                                     # ref -> pad -> net
    for ref in {e["ref"] for e in entries}:
        if ref not in board.parts or ref in board.twice:
            raise InputError(f"{ref} is {'on the board twice' if ref in board.twice else 'not on the board'}")
        on[ref] = {p.num: p.net for p in board.parts[ref].pads if p.num}
        for e in (e for e in entries if e["ref"] == ref):       # "SDA" stands for "/MCU/SDA" when only one net of the part ends so
            for j, n in enumerate(e["nets"]):
                full = {x for x in on[ref].values() if x.endswith("/" + n)}
                if n not in on[ref].values() and len(full) == 1:
                    e["nets"][j] = full.pop()
        listed = {n for e in entries if e["ref"] == ref for n in e["nets"]}
        left_out += [f"{ref}:{p} {n}" for p, n in sorted(on[ref].items(), key=lambda x: natural(x[0])) if not is_free(n) and n not in listed]
        wanted = {}
        for e in (e for e in entries if e["ref"] == ref):
            for p in {p for _, o in e["options"] for p in o}:
                wanted.setdefault(p, []).append(e["function"])
        for p in sorted(wanted, key=natural):
            if p not in on[ref]:
                bad.append(f"{ref}: pad {p} does not exist (permitted for {', '.join(wanted[p])})")
            elif not is_free(on[ref][p]) and on[ref][p] not in listed:
                bad.append(f"{ref}: pad {p} carries {on[ref][p]}, which the file does not list (permitted for {', '.join(wanted[p])})")
    for e in entries:
        pads, ref = on[e["ref"]], e["ref"]
        where = f"{ref} {e['function']}"
        at = [[p for p, n in pads.items() if n == net] for net in e["nets"]]
        if len(set(e["nets"])) < len(at) and set(at[0]) == set(e["options"][0][1]):
            now.append(0)
            continue
        if any(len(a) != 1 for a in at):
            bad += [f"{where}: {net} is on {'no pad' if not a else 'pads ' + ', '.join(a)} of {ref}" for net, a in zip(e["nets"], at) if len(a) != 1]
            now.append(None)
            continue
        have = tuple(a[0] for a in at)
        k = next((i for i, (_, o) in enumerate(e["options"]) if o == have), None)
        if k is None:
            bad.append(f"{where}: now on {', '.join(f'{n} = {p}' for n, p in zip(e['nets'], have))}; this is not a permitted "
                       f"{'combination' if len(have) > 1 else 'pad'}" + (f" (fixed: {e['fixed']})" if e["fixed"] else ""))
        now.append(k)
    return now, bad, left_out


def tree(points):
    """Segments of the shortest tree over the points."""
    if len(points) < 2:
        return []
    near = {i: (math.dist(points[0], points[i]), 0) for i in range(1, len(points))}
    out = []
    while near:
        i = min(near, key=lambda q: (near[q][0], q))
        out.append((points[near.pop(i)[1]], points[i]))
        for q in near:
            near[q] = min(near[q], (math.dist(points[i], points[q]), i))
    return out


class Wires:
    """Length and crossings of the straight connections for a choice of possibilities; everything asked twice is remembered."""

    def __init__(self, entries, board):
        self.entries = entries
        poured = {n for n, kind, _, _ in board.copper if kind == "fill"}
        pads = {}
        for p in board.pads:
            if not is_free(p.net):
                pads.setdefault(p.net, []).append(p)
        self.skipped = sorted((n for n in pads if n in poured or len(pads[n]) > MAX_PADS), key=natural)
        self.centre = {(p.ref, p.num): p.centre for p in board.pads}
        self.ends = {}                          # net -> [(entry, position in its nets)]
        for i, e in enumerate(entries):
            for j, n in enumerate(e["nets"]):
                if n not in self.skipped:
                    self.ends.setdefault(n, []).append((i, j))
        self.rest = {n: [p.centre for p in pads[n] if p.ref not in {entries[i]["ref"] for i, _ in ends}] for n, ends in self.ends.items()}
        still = {n: tree([p.centre for p in ps]) for n, ps in pads.items() if n not in self.ends and n not in self.skipped}
        self.still = [s for segs in still.values() for s in segs]
        self.base = (self.count(still), sum(math.dist(*s) for s in self.still))
        self.names, self.one, self.two = sorted(self.ends), {}, {}

    @staticmethod
    def between(a, b):
        return sum(_cross(p, q, r, s) for p, q in a for r, s in b)

    def count(self, nets):
        return sum(self.between(a, b) for a, b in itertools.combinations(nets.values(), 2))

    def measure(self, choice):
        """(crossings, length) over all counted nets."""
        cross, length = self.base
        keys = []
        for n in self.names:
            key = (n, tuple(self.entries[i]["options"][choice[i]][1][j] for i, j in self.ends[n]))
            if key not in self.one:
                segs = tree(self.rest[n] + [self.centre[self.entries[i]["ref"], pad] for (i, _), pad in zip(self.ends[n], key[1])])
                self.one[key] = segs, self.between(segs, self.still), sum(math.dist(*s) for s in segs)
            keys.append(key)
            cross, length = cross + self.one[key][1], length + self.one[key][2]
        for pair in itertools.combinations(keys, 2):
            if pair not in self.two:
                self.two[pair] = self.between(self.one[pair[0]][0], self.one[pair[1]][0])
            cross += self.two[pair]
        return cross, length


def best(entries, wires, now, crossing_mm, change_mm, starts=STARTS):
    """Best choice found: descent by moving one function, or one and those it pushes off their pads, from many starts."""
    free = [i for i, e in enumerate(entries) if len(e["options"]) > 1]
    pads = [[{(e["ref"], p) for p in o} for _, o in e["options"]] for e in entries]
    seen = {}

    def cost(c):
        if c not in seen:
            x, mm = wires.measure(c)
            seen[c] = x * crossing_mm + mm + change_mm * sum(a != b for a, b in zip(c, now))
        return seen[c]

    def moves(c, rng):
        order = [(i, k) for i in free for k in range(len(entries[i]["options"])) if k != c[i]]
        rng.shuffle(order)
        for i, k in order:
            hit = [j for j in range(len(c)) if j != i and pads[j][c[j]] & pads[i][k]]
            if len(hit) > 2:
                continue
            busy = pads[i][k].union(*(pads[j][c[j]] for j in range(len(c)) if j != i and j not in hit))
            rooms = [[r for r, p in enumerate(pads[j]) if not p & busy] for j in hit]
            for repl in itertools.product(*rooms):
                if len(hit) == 2 and pads[hit[0]][repl[0]] & pads[hit[1]][repl[1]]:
                    continue
                new = list(c)
                new[i] = k
                for j, r in zip(hit, repl):
                    new[j] = r
                yield tuple(new)

    top = tuple(now)
    for start in range(starts if free else 0):
        rng = random.Random(start)
        c = tuple(now)
        for _ in range(3 * len(free) if start else 0):          # the first start is the present assignment itself
            c = next(moves(c, rng), c)
        better = True
        while better:
            better = False
            for new in moves(c, rng):
                if cost(new) < cost(c) - 1e-9:
                    c, better = new, True
                    break
        if cost(c) < cost(top) - 1e-9:
            top = c
    return list(top)


class Turned:
    """The board with one part turned about its own origin, as far as Wires looks at it."""

    def __init__(self, board, ref, deg):
        o = board.parts[ref]

        def turn(p):
            dx, dy = rot(p.centre[0] - o.x, p.centre[1] - o.y, deg)
            return Pad(p.ref, p.num, p.net, p.cores, p.layers, (o.x + dx, o.y + dy))
        self.copper, self.pads = board.copper, [turn(p) if p.ref == ref else p for p in board.pads]


def analyse(entries, board, crossing_mm=10.0, change_mm=1.0, turn=()):
    now, bad, left_out = current(entries, board)
    res = {"violations": bad, "not_listed": left_out, "fixed": sum(len(e["options"]) == 1 for e in entries),
           "free": sum(len(e["options"]) > 1 for e in entries), "changes": []}
    if bad:
        return res
    w = Wires(entries, board)
    new = best(entries, w, now, crossing_mm, change_mm)
    res["not_counted"] = w.skipped
    for key, choice in (("now", now), ("proposed", new)):
        x, mm = w.measure(choice)
        res[key] = {"crossings": x, "length_mm": round(mm, 1)}
    for e, a, b in zip(entries, now, new):
        if a != b:
            (ia, pa), (ib, pb) = e["options"][a], e["options"][b]
            res["changes"].append({"ref": e["ref"], "function": e["function"], "from": ia, "to": ib,
                                   "nets": [{"net": n, "from": p, "to": q} for n, p, q in zip(e["nets"], pa, pb) if p != q]})
    res["turns"] = []
    for ref in turn or sorted({e["ref"] for e in entries}, key=natural):
        if ref not in board.parts:
            raise InputError(f"--turn: {ref} is not on the board")
        for deg in (0, 90, 180, 270):
            t = Wires(entries, Turned(board, ref, deg))
            (x, mm), (bx, bmm) = t.measure(now), t.measure(best(entries, t, now, crossing_mm, change_mm, 1))
            res["turns"].append({"ref": ref, "turn": deg, "as_wired": {"crossings": x, "length_mm": round(mm, 1)},
                                 "best_pins": {"crossings": bx, "length_mm": round(bmm, 1)}})
    return res


def report(res):
    print(f"{res['free']} functions with alternatives, {res['fixed']} fixed")
    if res["not_listed"]:
        print(f"not in the file, treated as fixed: {', '.join(res['not_listed'])}")
    for v in res["violations"]:
        print(f"VIOLATION  {v}")
    if res["violations"]:
        print("no proposal: correct the assignment or the file first")
        return
    if res["not_counted"]:
        print(f"nets not counted (poured or more than {MAX_PADS} pads): {', '.join(res['not_counted'])}")
    for key in ("now", "proposed"):
        print(f"{key:<9} {res[key]['crossings']:>4} crossings  {res[key]['length_mm']:>8.1f} mm")
    for c in res["changes"]:
        inst = f" [{c['from']} -> {c['to']}]" if c["from"] != c["to"] else ""
        print(f"  {c['ref']} {c['function']}{inst}: " + ", ".join(f"{n['net']} pad {n['from']} -> {n['to']}" for n in c["nets"]))
    print("no better permitted assignment found" if not res["changes"] else
          "Nothing was written. Order: schematic, netlist, board, pin table, interfaces.md, pin configuration of the firmware; then "
          "parity and the pin table check.")
    print("turn, counter-clockwise   as wired              with its best pins (quick search)")
    for t in res["turns"]:
        a, b = t["as_wired"], t["best_pins"]
        print(f"  {t['ref']:<8} {t['turn']:>4}   {a['crossings']:>4} / {a['length_mm']:>7.1f} mm      {b['crossings']:>4} / {b['length_mm']:>7.1f} mm")
    print("Crossings of straight lines are a proxy, not proof that the board can be routed.")


def main(argv):
    if "--self-test" in argv:
        return self_test()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("options")
    ap.add_argument("board", help=".kicad_pcb, or area.json with --nets")
    ap.add_argument("--nets", metavar="FILE", help="{ref: {pad: net}} for an area.json")
    ap.add_argument("--crossing-mm", type=float, default=10.0, help="length one crossing is worth (default 10)")
    ap.add_argument("--change-mm", type=float, default=1.0, help="length one moved function has to save (default 1)")
    ap.add_argument("--turn", metavar="REFS", default="", help="parts for the table of turns (default: the parts of the file)")
    ap.add_argument("--json", metavar="FILE")
    a = ap.parse_args(argv)
    try:
        if a.board.endswith(".json") != bool(a.nets):
            raise InputError("an area.json needs --nets, a board brings its own")
        board = Study(a.board, a.nets) if a.nets else Board(a.board)
        res = analyse(load(a.options), board, a.crossing_mm, a.change_mm, [r for r in a.turn.split(",") if r])
    except (InputError, PlanError, OSError, UnicodeDecodeError) as e:
        print(f"pin_options: {e}", file=sys.stderr)
        return 2
    if a.nets and board.blank:
        print(f"left out, their connections are not counted: {', '.join(board.blank)}")
    report(res)
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(res, f, indent=1)
    return 1 if res["violations"] else 0


# ---------------------------------------------------------------- self-test

def self_test():
    import contextlib
    import io
    import tempfile

    def part(ref, x, y, pads):
        rows = "".join(f'(pad "{n}" smd rect (at {px} {py}) (size 0.3 0.3) (layers "F.Cu"){f" (net {chr(34)}{net}{chr(34)})" if net else ""})'
                       for n, px, py, net in pads)
        return f'(footprint "x" (layer "F.Cu") (at {x} {y}) (property "Reference" "{ref}"){rows})\n'

    def board(nets):                            # U1: pads 1..10 in a column, partners to the right in the order wanted
        far = [("J1", str(i + 1), 20, i, n) for i, n in enumerate(["BOOT", "A", "B", "C", "TX", "RX"])]
        return ('(kicad_pcb (layers (0 "F.Cu" signal))\n' + part("U1", 0, 0, [(str(i + 1), 0, i, n) for i, n in enumerate(nets)])
                + part("J1", 0, 0, [(n, x, y, net) for _, n, x, y, net in far]) + ")")

    # pads:   1       2    3    4    5     6     7   8  9  10
    good = ["BOOT", "C", "B", "A", "", "RX", "TX", "", "unconnected-(U1-X-Pad9)", "AUX"]
    opts = {"version": 1, "parts": {"U1": [
        {"function": "strap", "nets": ["BOOT"], "pins": ["1"], "fixed": "strap (p.3)"},
        {"function": "a", "nets": ["A"], "pins": ["2", "3", "4"], "source": "p.4"},
        {"function": "b", "nets": ["B"], "pins": ["2", "3", "4"], "source": "p.4"},
        {"function": "c", "nets": ["C"], "pins": ["2", "3", "4", "5"], "source": "p.4"},
        {"function": "uart", "nets": ["TX", "RX"], "pins": {"UART0": ["7", "6"], "UART1": [["5", "8"], "9"]}, "source": "p.5"}]}}
    with tempfile.TemporaryDirectory() as d:
        fo, fb, fj = (os.path.join(d, n) for n in ("o.json", "b.kicad_pcb", "r.json"))

        def run(nets=good, o=opts, *more):
            with open(fb, "w") as f:
                f.write(board(nets))
            with open(fo, "w") as f:
                json.dump(o, f)
            before = open(fb).read()
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                rc = main([fo, fb, "--json", fj, *more])
            assert open(fb).read() == before
            return rc, out.getvalue()

        def changed(key, value, k=1):
            o = json.loads(json.dumps(opts))
            o["parts"]["U1"][k][key] = value
            return o
        rc, t = run()
        res = json.load(open(fj))
        assert rc == 0 and res["now"]["crossings"] == 4 and res["proposed"]["crossings"] == 0, t
        assert "UART0 -> UART1" in t and "proxy" in t and "U1:10 AUX" in t and "schematic, netlist, board" in t, t
        assert not any(c["function"] == "strap" for c in res["changes"])
        turns = {t["turn"]: t["as_wired"]["crossings"] for t in res["turns"] if t["ref"] == "U1"}
        assert turns[0] == 4 and turns[180] != 4 and run(good, opts, "--turn", "J7")[0] == 2, turns
        # the same places as area.json with a net file: same numbers; a pad without a place is refused
        fa, fn = os.path.join(d, "area.json"), os.path.join(d, "nets.json")
        json.dump({"outline": [[-5, -5], [30, -5], [30, 30], [-5, 30]], "parts": [
            {"ref": "U1", "size": [1, 12], "at": [0, 0], "pins": {str(i + 1): [0, i] for i in range(10)}},
            {"ref": "J1", "size": [1, 8], "at": [20, 0], "pins": {str(i + 1): [0, i] for i in range(6)}}, {"ref": "C9", "size": [1, 1], "at": [9, 9]}]}, open(fa, "w"))
        nets = {"U1": {str(i + 1): n for i, n in enumerate(good) if n}, "J1": dict(zip("123456", ["BOOT", "A", "B", "C", "TX", "RX"]))}
        for extra, want in (({}, 0), ({"44": "A"}, 2)):
            json.dump({**nets, "J1": {**nets["J1"], **extra}}, open(fn, "w"))
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                assert main([fo, fa, "--nets", fn, "--json", fj]) == want and main([fo, fa]) == 2, out.getvalue()
        same = json.load(open(fj))
        assert same["now"] == res["now"] and same["proposed"] == res["proposed"] and same["turns"] == res["turns"], same
        entries, brd = load(fo), Board(fb)      # the search against every possible assignment
        now, w = current(entries, brd)[0], Wires(entries, brd)

        def cost(c):
            x, mm = w.measure(c)
            return 10 * x + mm + sum(a != b for a, b in zip(c, now))
        legal = [c for c in itertools.product(*(range(len(e["options"])) for e in entries))
                 if len({p for e, k in zip(entries, c) for p in e["options"][k][1]}) == 6]
        assert len(legal) > 10 and abs(min(map(cost, legal)) - cost(best(entries, w, now, 10, 1))) < 1e-9
        assert run([f"/MCU/{n}" if n == "A" else n for n in good])[0] == 0
        rc, t = run(["BOOT", "A", "B", "C", "TX", "", "", "", "RX", ""])
        assert rc == 0 and "no better permitted" in t, t
        # planted violations
        rc, t = run(["", "C", "B", "A", "", "RX", "TX", "BOOT", "", ""])
        assert rc == 1 and "strap: now on BOOT = 8" in t and "fixed: strap" in t and "proposed" not in t, t
        rc, t = run(["BOOT", "C", "B", "A", "", "", "TX", "", "RX", ""])                       # TX of UART0 with RX of UART1
        assert rc == 1 and "not a permitted combination" in t, t
        rc, t = run(["BOOT", "C", "B", "A", "AUX", "RX", "TX", "", "", ""])                    # c may use pad 5, which AUX has
        assert rc == 1 and "pad 5 carries AUX" in t and "permitted for c, uart" in t, t
        assert "is on no pad" in run(["BOOT", "C", "B", "", "", "RX", "TX", "", "", ""])[1]
        rc, t = run(good, changed("pins", ["2", "3", "4", "44"]))
        assert rc == 1 and "pad 44 does not exist" in t, t
        two = {"function": "gnd", "nets": ["GND"], "pins": ["5", "8"], "fixed": "return"}
        supply = {"version": 1, "parts": {"U1": [two, *opts["parts"]["U1"][:3]]}}
        for nets, want in ((["BOOT", "A", "B", "", "GND", "", "", "GND", "", ""], 0), (["BOOT", "A", "B", "", "GND", "", "", "", "", ""], 1)):
            rc, t = run(nets, supply)
            assert rc == want, t                # a net on two contacts, then one contact lost (planted)
        # refused files
        for o, why in ((changed("pins", {"x": ["1"], "y": ["2"]}, 0), "fixed, but 2"), (changed("source", ""), "\"source\" for the alternatives"),
                       (changed("pin", "2"), "keys are"), (changed("nets", ["BOOT"]), "listed twice"),
                       (changed("pins", {"UART0": ["7"]}, 4), "one entry for each"), (changed("pins", [4]), "non-empty strings"),
                       ({"version": 1, "parts": {"U9": opts["parts"]["U1"]}}, "not on the board"), ({"parts": {}}, "version")):
            rc, t = run(good, o)
            assert rc == 2 and why in t, (why, t)
    print("self-test OK: 4 crossings removed by a permitted swap and a change of the UART instance, equal to the best of all "
          "assignments; fixed strap stays; turned parts measured; found: strap moved, mixed instances, permitted pad in use, missing net, missing pad; "
          "eight malformed files refused; area.json with a net file gives the same result; board never written")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
