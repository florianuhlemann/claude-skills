#!/usr/bin/env python3
"""Drawing helpers for a generated KiCad schematic: the general half; which part goes where is a script of the project.

  python3 sch_lib.py --example DIR      write a small project (two sheets, regulator with divider, LED) and print the script behind it
  python3 sch_lib.py --self-test        draws the example twice (no difference), and, when kicad-cli is found, compares KiCad's
                                        netlist with the intended one and runs ERC

  from sch_lib import Project
  p = Project("demo", "lib/demo.kicad_sym", parts, rails={"+5V", "GND"}, grounds={"GND"}, rev="A", date="2026-01-31")
  s = p.sheet("POWER", "5 V to 3.3 V")
  s.ic("U1", 40, 20, {"IN": "+5V", "OUT": "+3V3", "FB": "FB", "#7": None})      pin name or #number -> net, None = no connect
  s.vchain(60, 14, ["+3V3", ("R1", "1"), "FB", ("R2", "1"), "GND"])             net, (part, pin on top), net, ...; hchain: left to right
  s.row(20, 14, "+5V", ["C1", "C2"])                                             capacitors between a rail and ground
  p.write("hardware")                                                            -> warnings; SchError on a missing, doubled or unknown part or pin

parts: {ref: {"lib": symbol name, "fields": {"Value": ..., "Footprint": ..., "Decouples": ...}, "dnp": bool, "bom": bool}}.
rails run as power symbols: the library holds a symbol named like each (build_lib.py, power_derived). Other nets get a local label,
and a hierarchical one when a second sheet uses them. Coordinates in units of 2.54 mm. Fields, notes and frames are up to you.
What was learned: every UUID is derived from sheet and name, and KiCad wants the pins of ALL units with every unit, or it adds
random UUIDs at each run; the justification of a text turns with its symbol, not only its angle; PWR_FLAG stands on the sheet that
makes the rail. ERC sees neither overlapping text nor a wrong net: export the PDF and look at every sheet, compare the netlist
with docs/netlist-expect.json (make_expect.py). Files are written in KiCad 9's format; run `kicad-cli sch upgrade --force` on them.
"""
import os
import re
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sexpr import dump, find, first, parse  # noqa: E402

U = 2.54
STD = ("Reference", "Value", "Footprint", "Datasheet", "Description")
FLIP = {"left": "right", "right": "left"}


class SchError(ValueError):
    pass


def q(s):
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def n(v):
    return ("%.4f" % v).rstrip("0").rstrip(".") if abs(v) > 1e-9 else "0"


def turned(just, r):
    """Justification to write so that the text ends up where `just` says, for a symbol turned by r degrees."""
    return FLIP.get(just, just) if r in (90, 180) else just


def rot(x, y, r):
    """Library offset (y up) -> sheet offset (y down) for a symbol turned r degrees counter-clockwise."""
    x, y = {0: (x, y), 90: (-y, x), 180: (-x, -y), 270: (y, -x)}[r]
    return x, -y


class Lib:
    def __init__(self, path):
        self.nick = os.path.basename(path).rsplit(".", 1)[0]
        with open(path, encoding="utf-8") as f:
            self.sym = {s[1]: s for s in find(parse(f.read()), "symbol")}

    def units(self, name):
        if name not in self.sym:
            raise SchError(f"symbol {name} is not in the project library {self.nick}")
        return sorted({int(s[1].rsplit("_", 2)[1]) for s in find(self.sym[name], "symbol")} - {0}) or [1]

    def pins(self, name, unit=1):
        """[(number, name, x, y, angle)] of one unit, library coordinates (y up)."""
        out = []
        self.units(name)
        for sub in find(self.sym[name], "symbol"):
            if int(sub[1].rsplit("_", 2)[1]) in (0, unit):
                for p in find(sub, "pin"):
                    at = first(p, "at")
                    out.append((str(first(p, "number")[1]), str(first(p, "name")[1]), float(at[1]), float(at[2]), int(float(at[3]))))
        return out

    def embedded(self, name):
        s = parse(dump(self.sym[name]))
        s[1] = self.nick + ":" + name
        return s


class Project:
    def __init__(self, name, lib, parts, rails=(), grounds=("GND",), title="", rev="", date="", shapes=None, paper="A4"):
        """shapes: {(net, sheet): "input" | "output"} of hierarchical labels, else bidirectional."""
        self.name, self.lib, self.parts, self.paper = name, Lib(lib), parts, paper
        self.rails, self.grounds, self.shapes = set(rails) | set(grounds), set(grounds), shapes or {}
        self.info, self.sheets, self.placed, self.count = (title or name, rev, date), [], {}, {"PWR": 0, "FLG": 0}

    def uid(self, *a):
        return str(uuid.uuid5(uuid.uuid5(uuid.NAMESPACE_URL, "sch_lib/" + self.name), "/".join(str(x) for x in a)))

    def sheet(self, name, title="", paper=None):
        if name in {s.name for s in self.sheets}:
            raise SchError(f"sheet {name} exists")
        self.sheets.append(Sheet(self, name, title, len(self.sheets) + 2, paper or self.paper))
        return self.sheets[-1]

    def part(self, ref):
        if ref not in self.parts:
            raise SchError(f"{ref} is not in the parts list")
        return self.parts[ref]

    def next_ref(self, kind):
        self.count[kind] += 1
        return "#%s%03d" % (kind, self.count[kind])

    def title(self, comment):
        t, rev, date = self.info
        return "(title_block (title %s) (date %s) (rev %s) (comment 1 %s) (comment 2 \"Generated file: change the script\"))" % (q(t), q(date), q(rev), q(comment))

    def write(self, folder):
        """Write the root and every sheet; returns the warnings."""
        want = {(r, u) for r, p in self.parts.items() for u in self.lib.units(p["lib"])}
        lost, twice = sorted(want - set(self.placed)), sorted(k for k, c in self.placed.items() if c > 1)
        if lost or twice:
            raise SchError("not placed (part, unit): %s; placed twice: %s" % (lost, twice))
        use = {}
        for s in self.sheets:
            for net in s.nets:
                use.setdefault(net, []).append(s)
        shared = {k for k, v in use.items() if len(v) > 1}
        os.makedirs(folder, exist_ok=True)
        for s in self.sheets:
            s.write(folder, shared)
        self._root(folder, shared)
        return ["%s: net %s is named once" % (s.name, k) for s in self.sheets for k, c in s.nets.items() if c < 2 and k not in shared]

    def _root(self, folder, shared):
        """One box per sheet; shared nets join by their name at each sheet pin."""
        out, x, root = [], 12, self.uid("root")
        for s in self.sheets:
            mine = sorted(shared & set(s.nets))
            w, h, y = 16, max(6, len(mine) + 4), 14
            b = ["(sheet (at %s %s) (size %s %s) (exclude_from_sim no) (in_bom yes) (on_board yes) (dnp no) (stroke (width 0.1524) (type solid)) (fill (color 0 0 0 0.0)) (uuid %s)"
                 % (n(x * U), n(y * U), n(w * U), n(h * U), q(s.block)),
                 '(property "Sheetname" %s (at %s %s 0) (effects (font (size 1.8 1.8)) (justify left bottom)))' % (q(s.name), n(x * U), n(y * U - 0.7)),
                 '(property "Sheetfile" %s (at %s %s 0) (effects (font (size 1.27 1.27)) (justify left top)))' % (q(s.file), n(x * U), n((y + h) * U + 0.6))]
            for i, net in enumerate(mine):
                px, py = (x + w) * U, (y + 2 + i) * U
                b.append("(pin %s %s (at %s %s 0) (uuid %s) (effects (font (size 1.27 1.27)) (justify right)))" % (q(net), self.shape(net, s.name), n(px), n(py), q(self.uid("root", s.name, net))))
                out.append("(wire (pts (xy %s %s) (xy %s %s)) (stroke (width 0) (type default)) (uuid %s))" % (n(px), n(py), n(px + U), n(py), q(self.uid("root", s.name, net, "wire"))))
                out.append("(label %s (at %s %s 0) (effects (font (size 1.27 1.27)) (justify left bottom)) (uuid %s))" % (q(net), n(px + U), n(py), q(self.uid("root", s.name, net, "label"))))
            b.append("(instances (project %s (path %s (page \"%d\")))))" % (q(self.name), q("/" + root), s.number))
            out.append("\n".join(b))
            x += w + 4 + max([len(net) for net in mine] + [0]) // 2
        head = '(kicad_sch (version 20250114) (generator "eeschema") (generator_version "9.0") (uuid %s) (paper "A3") %s (lib_symbols)' % (q(root), self.title("overview"))
        _save(os.path.join(folder, self.name + ".kicad_sch"), [head] + out + ['(sheet_instances (path "/" (page "1")))(embedded_fonts no))'])

    def shape(self, net, sheet):
        return self.shapes.get((net, sheet), "bidirectional")


def _save(path, lines):
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


class Sheet:
    def __init__(self, proj, name, title, number, paper):
        self.p, self.name, self.title, self.number, self.paper = proj, name, title, number, paper
        self.uuid, self.block, self.file = proj.uid("file", name), proj.uid("block", name), re.sub(r"\W+", "_", name.lower()) + ".kicad_sch"
        self.path = "/%s/%s" % (proj.uid("root"), self.block)
        self.body, self.used, self.nets, self.k = [], set(), {}, 0

    # ---- primitives, mm

    def _id(self, kind):
        self.k += 1
        return q(self.p.uid(self.name, kind, self.k))

    def wire(self, x1, y1, x2, y2):
        if (x1, y1) != (x2, y2):
            self.body.append("(wire (pts (xy %s %s) (xy %s %s)) (stroke (width 0) (type default)) (uuid %s))" % (n(x1), n(y1), n(x2), n(y2), self._id("wire")))

    def junction(self, x, y):
        self.body.append("(junction (at %s %s) (diameter 0) (color 0 0 0 0) (uuid %s))" % (n(x), n(y), self._id("junction")))

    def symbol(self, lib, ref, x, y, r=0, unit=1, fields=None, show=None, dnp=False, bom=True, size=1.27):
        """show: {field: (dx, dy, justify)} of the visible fields; the text always reads horizontally."""
        L, show = self.p.lib, show or {}
        self.used.add(lib)
        fields = {**dict.fromkeys(STD, ""), **(fields or {})}
        out = ["(symbol (lib_id %s) (at %s %s %d) (unit %d) (exclude_from_sim no) (in_bom %s) (on_board yes) (dnp %s) (uuid %s)"
               % (q(L.nick + ":" + lib), n(x), n(y), r, unit, "yes" if bom else "no", "yes" if dnp else "no", q(self.p.uid(self.name, ref, unit)))]
        for k, v in fields.items():
            dx, dy, just = show.get(k, (0, 0, ""))
            out.append("(property %s %s (at %s %s %d) (effects (font (size %s %s))%s%s))" % (
                q(k), q(v), n(x + dx), n(y + dy), 90 if r in (90, 270) else 0, size, size, " (justify %s)" % turned(just, r) if just else "", "" if k in show else " (hide yes)"))
        for num in dict.fromkeys(p[0] for u in L.units(lib) for p in L.pins(lib, u)):
            out.append("(pin %s (uuid %s))" % (q(num), q(self.p.uid(self.name, ref, unit, num))))
        out.append("(instances (project %s (path %s (reference %s) (unit %d)))))" % (q(self.p.name), q(self.path), q(ref), unit))
        self.body.append("\n".join(out))

    def _place(self, ref, unit=1):
        part = self.p.part(ref)
        self.p.placed[ref, unit] = self.p.placed.get((ref, unit), 0) + 1
        return part, {"Reference": ref, **part.get("fields", {})}, dict(dnp=part.get("dnp", False), bom=part.get("bom", True))

    # ---- nets

    def mark(self, net, x, y, d):
        """Name the wire end x, y (mm) that points to d (up, down, left, right): power symbol or label."""
        if net in self.p.rails:
            ground = net in self.p.grounds
            r = ({"down": 0, "right": 90, "up": 180, "left": 270} if ground else {"up": 0, "left": 90, "down": 180, "right": 270})[d]
            at = {"up": (0, -4.0, ""), "down": (0, 4.2, ""), "left": (-3.4, 0, "right"), "right": (3.4, 0, "left")}[d]
            ref = self.p.next_ref("PWR")
            return self.symbol(net, ref, x, y, r, fields={"Reference": ref, "Value": net}, show={"Value": at}, bom=False, size=1.1)
        a, just = {"right": (0, "left"), "left": (180, "right"), "up": (90, "left"), "down": (270, "right")}[d]
        self.nets[net] = self.nets.get(net, 0) + 1
        self.body.append((net, x, y, a, just, self._id("label")))

    # ---- drawing, units of 2.54 mm

    def text(self, x, y, s, size=1.27, bold=False):
        self.body.append("(text %s (exclude_from_sim no) (at %s %s 0) (effects (font (size %s %s)%s) (justify left top)) (uuid %s))"
                         % (q(s), n(x * U), n(y * U), size, size, " (bold yes)" if bold else "", self._id("text")))

    def frame(self, x, y, w, h, title, note=""):
        self.body.append("(rectangle (start %s %s) (end %s %s) (stroke (width 0.15) (type dash)) (fill (type none)) (uuid %s))"
                         % (n(x * U), n(y * U), n((x + w) * U), n((y + h) * U), self._id("frame")))
        self.text(x + 0.5, y + 0.4, title, 1.8, True)
        if note:
            self.text(x + 0.5, y + 1.7, note, 1.1)

    def flag(self, net, x, y):
        ref = self.p.next_ref("FLG")
        self.wire(x * U, y * U, x * U, (y + 1) * U)
        self.symbol("PWR_FLAG", ref, x * U, y * U, fields={"Reference": ref, "Value": "PWR_FLAG"}, show={"Value": (0, -4.2, "")}, bom=False)
        self.mark(net, x * U, (y + 1) * U, "down")

    def ic(self, ref, x, y, nets, unit=1, stub=2):
        """Any part, unturned: a stub with the net name at every pin. Every pin has to be named, or the run stops."""
        part, f, kw = self._place(ref, unit)
        pins, X, Y = self.p.lib.pins(part["lib"], unit), x * U, y * U
        left, top = min(p[2] for p in pins), -max(p[3] for p in pins) - (stub + 1) * U
        self.symbol(part["lib"], ref, X, Y, 0, unit, f, {"Reference": (left + U, top, "left"), "Value": (left + U, top + 1.9, "left")}, **kw)
        open_, seen = dict(nets), {}
        for num, name, px, py, ang in pins:
            key = "#" + num if "#" + num in nets else name
            if key not in nets:
                raise SchError(f"{ref}: pin {num} {name} has no net and no None")
            open_.pop(key, None)
            net, pos = nets[key], (X + px, Y - py)
            if pos in seen:                                                     # stacked pins
                if seen[pos] != net:
                    raise SchError(f"{ref}: stacked pins with two nets at {num}")
                continue
            seen[pos] = net
            if net is None:
                self.body.append("(no_connect (at %s %s) (uuid %s))" % (n(pos[0]), n(pos[1]), self._id("nc")))
                continue
            d, vx, vy = {0: ("left", -1, 0), 180: ("right", 1, 0), 90: ("down", 0, 1), 270: ("up", 0, -1)}[ang]
            end = pos[0] + vx * stub * U, pos[1] + vy * stub * U
            self.wire(*pos, *end)
            self.mark(net, *end, d)
        if open_:
            raise SchError(f"{ref} unit {unit}: names without a pin: {', '.join(open_)}")

    def two(self, ref, x, y, first_pin, d, gap=0):
        """Two-pin part from x, y (mm) to the right (d = "h") or down ("v"), first_pin first; -> position of its second pin."""
        part, f, kw = self._place(ref)
        P = {p[0]: p for p in self.p.lib.pins(part["lib"])}
        if len(P) != 2 or first_pin not in P:
            raise SchError(f"{ref}: a chain needs a two-pin part, and {first_pin} as one of its pins")
        other = next(k for k in P if k != first_pin)
        for r in (0, 90, 180, 270):
            a, b = rot(P[first_pin][2], P[first_pin][3], r), rot(P[other][2], P[other][3], r)
            if (d == "h" and a[0] < b[0] and abs(a[1] - b[1]) < 1e-6) or (d == "v" and a[1] < b[1] and abs(a[0] - b[0]) < 1e-6):
                break
        cx, cy = x - a[0], y - a[1]
        if d == "h":
            show = {"Reference": (0, -2.5, ""), "Value": (0, 2.7, "")}
        else:
            show = {"Reference": (2.3, -1.9, "left"), "Value": (2.3, 0, "left")}
            if f.get("Decouples"):
                show["Decouples"] = (2.3, 1.9, "left")
        self.symbol(part["lib"], ref, cx, cy, r, 1, f, show, size=1.0, **kw)
        return cx + b[0], cy + b[1]

    def _chain(self, x, y, items, d):
        X, Y = x * U, y * U
        dx, dy = (U, 0) if d == "h" else (0, U)
        for i, it in enumerate(items):
            if isinstance(it, tuple):
                X, Y = self.two(it[0], X, Y, it[1], d)
            elif i in (0, len(items) - 1):
                end = X + dx, Y + dy
                self.wire(X, Y, *end)
                self.mark(it, *((X, Y) if i == 0 else end), {"h": ("left", "right"), "v": ("up", "down")}[d][i > 0])
                X, Y = end
            else:                                                               # inner net: a tap with its name
                self.wire(X, Y, X + 2 * dx, Y + 2 * dy)
                X, Y = X + dx, Y + dy
                tap = (X, Y - U) if d == "h" else (X - U, Y)
                self.wire(X, Y, *tap)
                self.junction(X, Y)
                self.mark(it, *tap, "up" if d == "h" else "left")
                if it in self.nets:                                             # joins two parts already, no second label needed
                    self.nets[it] += 1
                X, Y = X + dx, Y + dy

    def hchain(self, x, y, items):
        self._chain(x, y, items, "h")

    def vchain(self, x, y, items):
        self._chain(x, y, items, "v")

    def row(self, x, y, rail, refs, gnd="GND", pitch=6, pin="1"):
        """Two-pin parts side by side between rail and gnd, each drawn with both wires."""
        X, Y, cols = x * U, y * U, []
        self.mark(rail, X, Y, "up" if rail in self.p.rails else "left")
        for i, ref in enumerate(refs):
            cx = X + (i * pitch + 1) * U
            self.wire(cx, Y, cx, Y + U)
            bx, by = self.two(ref, cx, Y + U, pin, "v")
            cols.append((cx, by + U))
            self.wire(bx, by, cx, by + U)
        low, last = max(b for _, b in cols), X
        for i, (cx, b) in enumerate(cols):
            self.wire(cx, b, cx, low)
            self.wire(last, Y, cx, Y)
            self.wire(last, low, cx, low)
            if i < len(cols) - 1:
                self.junction(cx, Y)
                self.junction(cx, low)
            last = cx
        self.mark(gnd, X, low, "down")

    # ---- output

    def write(self, folder, shared):
        out = ['(kicad_sch (version 20250114) (generator "eeschema") (generator_version "9.0") (uuid %s) (paper %s) %s' % (q(self.uuid), q(self.paper), self.p.title(f"Sheet {self.name}: {self.title}")), "(lib_symbols"]
        out += [dump(self.p.lib.embedded(s), 1) for s in sorted(self.used)] + [")"]
        for b in self.body:
            if isinstance(b, tuple):
                net, x, y, a, just, u = b
                kind = "hierarchical_label %s (shape %s)" % (q(net), self.p.shape(net, self.name)) if net in shared else "label %s" % q(net)
                b = "(%s (at %s %s %d) (effects (font (size 1.27 1.27)) (justify %s%s)) (uuid %s))" % (kind, n(x), n(y), a, just, "" if net in shared else " bottom", u)
            out.append(b)
        _save(os.path.join(folder, self.file), out + ["(embedded_fonts no))"])


# ---------------------------------------------------------------- example and self-test

def _pin(num, name, typ, x, y, a):
    return f'(pin {typ} line (at {x} {y} {a}) (length 1.27) (name "{name}" (effects (font (size 1.27 1.27)))) (number "{num}" (effects (font (size 1.27 1.27)))))'


def _sym(name, ref, units, half=0.0, extra=""):
    """Box of half width `half`; without one a short bar (power symbols), pin names and numbers hidden for both small kinds."""
    box = (f'(rectangle (start -{half} 3.81) (end {half} -3.81) (stroke (width 0.2) (type default)) (fill (type none)))' if half > 1 else
           f'(rectangle (start -{half} 2.54) (end {half} -2.54) (stroke (width 0.2) (type default)) (fill (type none)))' if half else
           '(polyline (pts (xy -1.27 1.27) (xy 1.27 1.27)) (stroke (width 0.2) (type default)) (fill (type none)))')
    if name == "GND":
        box = box.replace(" 1.27)", " -1.27)")
    body = "".join(f'(symbol "{name}_{u}_1" {box} {" ".join(p)})' for u, p in units.items())
    props = "".join(f'(property "{k}" "{v}" (at 0 0 0) (effects (font (size 1.27 1.27))))' for k, v in (("Reference", ref), ("Value", name), ("Footprint", ""), ("Datasheet", ""), ("Description", "")))
    hide = "" if half > 1 else "(pin_numbers (hide yes)) (pin_names (hide yes))"
    return f'(symbol "{name}" {extra} {hide} (exclude_from_sim no) (in_bom yes) (on_board yes) {props} {body})'


def example(folder):
    """Regulator with a feedback divider on one sheet, a dual switch with an LED on the other."""
    power = [_sym(k, "#PWR", {1: [_pin("1", k, "power_in", 0, 0, 270 if k == "GND" else 90)]}, extra="(power)") for k in ("GND", "+5V", "+3V3")]
    lib = power + [
        _sym("PWR_FLAG", "#FLG", {1: [_pin("1", "pwr", "power_out", 0, 0, 90)]}, extra="(power)"),
        _sym("TWO", "R", {1: [_pin("1", "~", "passive", 0, 3.81, 270), _pin("2", "~", "passive", 0, -3.81, 90)]}, 0.9),
        _sym("REG", "U", {1: [_pin("1", "IN", "power_in", -8.89, 2.54, 0), _pin("2", "GND", "power_in", -8.89, 0, 0), _pin("5", "NC", "no_connect", -8.89, -2.54, 0),
                              _pin("4", "OUT", "power_out", 8.89, 2.54, 180), _pin("3", "FB", "input", 8.89, 0, 180)]}, 7.62),
        _sym("DUAL", "U", {1: [_pin("1", "A", "input", -8.89, 0, 0), _pin("2", "YA", "output", 8.89, 0, 180)], 2: [_pin("3", "B", "input", -8.89, 0, 0), _pin("4", "YB", "output", 8.89, 0, 180)]}, 7.62)]
    for d in ("lib", "hardware"):
        os.makedirs(os.path.join(folder, d), exist_ok=True)
    path = os.path.join(folder, "lib", "demo.kicad_sym")
    _save(path, ['(kicad_symbol_lib (version 20241209) (generator "sch_lib")'] + lib + [")"])
    parts = {r: {"lib": "TWO", "fields": {"Value": v, **more}} for r, v, more in (
        ("C1", "10u", {"Decouples": "U1:1"}), ("C2", "100n", {"Decouples": "U1:1"}), ("R1", "31k6", {"Tolerance": "1%"}), ("R2", "10k", {"Tolerance": "1%"}), ("R3", "1k", {}), ("D1", "LED", {}))}
    parts.update(U1={"lib": "REG", "fields": {"Value": "REG"}}, U2={"lib": "DUAL", "fields": {"Value": "DUAL"}})
    p = Project("demo", path, parts, rails={"+5V", "+3V3"}, title="sch_lib example", rev="A", date="2026-01-31", shapes={("PGOOD", "POWER"): "output", ("PGOOD", "LOGIC"): "input"})
    s = p.sheet("POWER", "5 V to 3.3 V")
    s.frame(8, 8, 60, 22, "Regulator", "Output from Vref and R1, R2: name the calculation here.")
    s.row(14, 14, "+5V", ["C1", "C2"])
    s.ic("U1", 38, 18, {"IN": "+5V", "GND": "GND", "NC": None, "OUT": "+3V3", "FB": "PGOOD"})
    s.vchain(56, 13, ["+3V3", ("R1", "1"), "PGOOD", ("R2", "1"), "GND"])
    s.flag("+5V", 14, 34)
    s.flag("GND", 20, 34)
    s = p.sheet("LOGIC", "status")
    s.ic("U2", 20, 20, {"A": "PGOOD", "YA": "LED"})
    s.ic("U2", 20, 30, {"#3": "GND", "#4": None}, unit=2)
    s.hchain(32, 20, ["LED", ("R3", "1"), "LED_K", ("D1", "2"), "+3V3"])
    return p, p.write(os.path.join(folder, "hardware"))


WANT = {"+5V": "C1.1 C2.1 U1.1", "GND": "C1.2 C2.2 R2.2 U1.2 U2.3", "+3V3": "D1.1 R1.1 U1.4", "PGOOD": "R1.2 R2.1 U1.3 U2.1", "LED": "R3.1 U2.2", "LED_K": "D1.2 R3.2"}


def self_test():
    import subprocess
    import tempfile
    from route_board import kicad_env
    with tempfile.TemporaryDirectory() as t:
        def run(name):
            d = os.path.join(t, name)
            p, warn = example(d)
            assert not warn, warn
            hw = os.path.join(d, "hardware")
            return p, hw, {f: open(os.path.join(hw, f), encoding="utf-8").read() for f in sorted(os.listdir(hw))}
        p, hw, a = run("a")
        _, hw2, b = run("b")
        assert a == b and len(a) == 3, "two runs differ"
        ids = re.findall(r'\(uuid "([^"]+)"\)', "".join(a.values()))
        assert len(ids) == len(set(ids)), "a UUID occurs twice"
        assert all(t_.count('(pin "4" (uuid') >= 2 for k, t_ in a.items() if k == "logic.kicad_sch"), "pins of the other unit are missing"
        assert turned("left", 90) == "right" and turned("left", 180) == "right" and turned("left", 270) == "left" and turned("", 90) == ""
        # planted: unknown net name, pin without a net, part not placed, placed twice, not in the list, chain with an IC
        s = p.sheets[0]
        for f, text in ((lambda: s.ic("U1", 1, 1, {"IN": "+5V"}), "has no net"), (lambda: s.ic("U2", 1, 1, {"A": "X", "YA": None, "Q": "Y"}), "without a pin"),
                        (lambda: s.vchain(1, 1, ["+5V", ("U1", "1"), "GND"]), "two-pin"), (lambda: s.ic("U9", 1, 1, {}), "not in the parts list"),
                        (lambda: p.write(t), "placed twice"), (lambda: p.lib.pins("NOPE"), "not in the project library")):
            try:
                f()
                raise AssertionError("accepted: " + text)
            except SchError as e:
                assert text in str(e), (text, e)
        q2 = Project("x", os.path.join(t, "a", "lib", "demo.kicad_sym"), {"R1": {"lib": "TWO"}})
        try:
            q2.write(os.path.join(t, "x"))
            raise AssertionError("a part that was never placed passed")
        except SchError:
            pass
        cli = kicad_env()[0]
        if not cli:
            print("self-test OK for the files; the drawing itself was NOT compared with KiCad's netlist (no kicad-cli)")
            return 0
        nets = []
        for h in (hw, hw2):
            for f in a:
                subprocess.run([cli, "sch", "upgrade", "--force", os.path.join(h, f)], capture_output=True, check=True)
            net = os.path.join(h, "x.net")
            subprocess.run([cli, "sch", "export", "netlist", "-o", net, os.path.join(h, "demo.kicad_sch")], capture_output=True, check=True)
            got = parse(open(net, encoding="utf-8").read())
            nets.append({str(first(x, "name")[1]).split("/")[-1]: " ".join(sorted(f"{first(k, 'ref')[1]}.{first(k, 'pin')[1]}" for k in find(x, "node"))) for x in find(first(got, "nets"), "net")})
        nets[0] = {k: v for k, v in nets[0].items() if not k.startswith("unconnected-")}
        assert nets[0] == WANT, (nets[0], WANT)
        for f in a:
            assert open(os.path.join(hw, f), "rb").read() == open(os.path.join(hw2, f), "rb").read(), f"{f}: KiCad added something random"
        rep = os.path.join(t, "erc.json")
        subprocess.run([cli, "sch", "erc", "--severity-error", "--format", "json", "-o", rep, os.path.join(hw, "demo.kicad_sch")], capture_output=True, check=True)
        import json
        err = [v["type"] + " " + v["description"] for x in json.load(open(rep, encoding="utf-8"))["sheets"] for v in x["violations"]]
        assert not err, err
    print("self-test OK: two runs identical, also after KiCad's upgrade; KiCad's netlist as intended; ERC without errors; six planted mistakes stop the run")
    return 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        sys.exit(self_test())
    if len(sys.argv) == 3 and sys.argv[1] == "--example":
        import inspect
        for w in example(sys.argv[2])[1]:
            print("WARNING " + w)
        print(inspect.getsource(example))
        sys.exit(0)
    print(__doc__)
    sys.exit(2)
