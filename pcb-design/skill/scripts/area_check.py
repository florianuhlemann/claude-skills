#!/usr/bin/env python3
"""Gate-2 placement study: do the parts fit the outline, before there is a netlist?

  python3 -I scripts/area_check.py docs/area.json [--svg docs/evidence/area.svg] [--out placed.json]
        [--search N] [--seed S] [--fp-dir DIR]
  python3 -I scripts/area_check.py --self-test

Input (JSON, mm, x right, y down, angles as in KiCad; a key starting with "_" is a comment, an unknown key an error):
  {"title": "...", "outline": [[0,0],[48,0],[48,64],[0,64]],      any polygon, notches included
   "edge": 0.5, "pad_edge": 0.3, "gap": 0,                       courtyard to edge, pads to edge (more than), courtyard to courtyard
   "limits_source": "K-05, K-06",                                 rows of docs/constraints.csv the three come from; defaults are printed
   "keepouts": [{"name": "rest strip", "side": "bottom", "rect": [0,0,48,3], "source": "owner, <date>"}],
                 side top / bottom / both; "solid": true = the outline must not cut into it; "allow": ["U1"]
   "parts": [{"ref": "J1", "fp": "lib/x.pretty/j.kicad_mod", "at": [9,8], "rot": 90, "overhang": 0.5},
             {"ref": "U1", "size": [17.3,17.3], "at": [26,45], "pins": {"12": [-7.7,-1.8]}, "tht": []},
             {"ref": "C1", "fp": "Capacitor_SMD:C_0402_1005Metric", "near": {"part": "U1", "pin": "12", "within": 4}}],
   "channels": [{"name": "U1 to J5", "cut": [[35,30],[35,60]], "tracks": 25, "track": 0.1, "space": 0.1, "layers": ["top","bottom"]}]}
Part: "fp" is a .kicad_mod (path relative to the JSON) or Lib:Name from KiCad's library; its courtyard counts as its
bounding box. Without a footprint: "size" [w,h] or [x0,y0,x1,y1] from the drawing, "pins" {name: [x,y] or [x,y,w,h]},
"tht" [[x,y,pad diameter], ...] ([] = none). "side" top (default) or bottom. "overhang": how far the courtyard may pass
the outline (edge connectors). Position: "at" (fixed), or "near" a pin of a part ("part"+"pin") or a point ("at"), then
the script looks for the nearest free place; "within" is measured from there to the part's nearest pad (else its centre).
"move" [dx,dy]: --search may shift a fixed part by this much. "height": mm above its own face, "tail": how far its pins stick out on the
far one; with them, and "thickness" of the board (1.6), the output adds up what lies over each other on both faces. Reported, no finding.
Findings: overlap, edge, overhang, pad-edge, keepout (THT pins count on the far side), solid, reach, unplaced, channel.
--search N tries N variations (order of the small parts, "move" of the fixed ones), the same for the same seed; "not found"
is not a proof. One try takes a few seconds with 150 parts. --out writes the input with every position filled in, so that it can be checked without the search.
What it does NOT show: routability. A fill percentage proves nothing there. The channel count is a rough upper bound: tracks
that fit through a cut line past the courtyards, per layer, without vias, planes or fan-out.
Exit 0 no finding, 1 findings, 2 unreadable or incomplete input.
"""
import argparse
import copy
import functools
import glob
import html
import json
import math
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sexpr import find, first, parse  # noqa: E402

EPS = 1e-6
GRID = 0.2                                # mm, step of the search for a free place
KEYS = {"input": {"title", "outline", "edge", "pad_edge", "gap", "limits_source", "keepouts", "parts", "channels", "thickness"},
        "keep-out": {"name", "side", "rect", "source", "solid", "allow"},
        "part": {"ref", "fp", "size", "pins", "tht", "side", "at", "rot", "overhang", "near", "move", "height", "tail"},
        "near": {"part", "pin", "at", "within"},
        "channel": {"name", "cut", "tracks", "track", "space", "layers"}}
NEED = {"input": {"outline", "parts"}, "keep-out": {"name", "side", "rect", "source"}, "part": {"ref"}, "near": {"within"},
        "channel": {"name", "cut", "tracks", "track", "space"}}


class InputError(ValueError):
    pass


# ---------------------------------------------------------------- geometry

def turn(x, y, rot, mirror):
    """Footprint coordinates to board directions (KiCad: y down, positive angle counter-clockwise)."""
    a = math.radians(rot)
    x = -x if mirror else x
    return x * math.cos(a) + y * math.sin(a), -x * math.sin(a) + y * math.cos(a)


def moved(rect, at, rot, mirror):
    p = [turn(x, y, rot, mirror) for x in rect[::2] for y in rect[1::2]]
    return (at[0] + min(q[0] for q in p), at[1] + min(q[1] for q in p), at[0] + max(q[0] for q in p), at[1] + max(q[1] for q in p))


def rect_gap(a, b):
    """Distance between two rectangles, negative when they overlap."""
    dx, dy = max(a[0] - b[2], b[0] - a[2]), max(a[1] - b[3], b[1] - a[3])
    return math.hypot(dx, dy) if dx > 0 and dy > 0 else max(dx, dy)


def inside(x, y, poly):
    hit = False
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            hit = not hit
    return hit


def edge_dist(x, y, poly):
    best = math.inf
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
        dx, dy = x2 - x1, y2 - y1
        t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy)))
        best = min(best, math.hypot(x - x1 - t * dx, y - y1 - t * dy))
    return best


def margin(rect, poly):
    """Distance from a rectangle to the outline, negative when it touches or crosses it."""
    x0, y0, x1, y1 = rect
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    if not all(inside(x, y, poly) for x, y in corners):
        return -1.0
    best = min(edge_dist(x, y, poly) for x, y in corners)
    for (ax, ay), (bx, by) in zip(poly, poly[1:] + poly[:1]):
        t0, t1 = 0.0, 1.0                 # does this edge cross the rectangle?
        for d, lo, hi in ((bx - ax, x0 - ax, x1 - ax), (by - ay, y0 - ay, y1 - ay)):
            if abs(d) < 1e-12:
                if lo >= 0 or hi <= 0:
                    t0, t1 = 1.0, 0.0
            else:
                t0, t1 = max(t0, min(lo / d, hi / d)), min(t1, max(lo / d, hi / d))
        if t0 < t1 - 1e-12:
            return -1.0
        best = min(best, math.hypot(max(x0 - ax, 0, ax - x1), max(y0 - ay, 0, ay - y1)))   # a corner of the outline
    return best


def samples(rect, step=0.2):
    nx, ny = (max(1, math.ceil((rect[i + 2] - rect[i]) / step)) for i in (0, 1))
    return [(rect[0] + (rect[2] - rect[0]) * i / nx, rect[1] + (rect[3] - rect[1]) * j / ny) for i in range(nx + 1) for j in range(ny + 1)]


# ---------------------------------------------------------------- input

def footprint(path):
    """Courtyard box and pads [(name, box, is THT)] of a .kicad_mod, in footprint coordinates."""
    try:
        t = parse(open(path, encoding="utf-8").read())
    except (OSError, UnicodeDecodeError, IndexError) as e:
        raise InputError(f"cannot read footprint {path}: {e}") from None
    pts, pads = [], []
    for g in t:
        if not isinstance(g, list) or not g:
            continue
        layer = first(g, "layer")
        if layer and str(layer[1]).endswith(".CrtYd"):
            xy = [p for k in ("start", "mid", "end", "center") for p in find(g, k)] + [p for q in find(g, "pts") for p in find(q, "xy")]
            xy = [(float(p[1]), float(p[2])) for p in xy]
            if g[0] == "fp_circle":
                r = math.dist(*xy)        # "end" and "center"
                cx, cy = float(first(g, "center")[1]), float(first(g, "center")[2])
                xy = [(cx - r, cy - r), (cx + r, cy + r)]
            pts += xy
        if g[0] == "pad":
            at, size = [float(v) for v in first(g, "at")[1:4]], [float(v) for v in first(g, "size")[1:3]]
            a = math.radians(at[2]) if len(at) > 2 else 0.0
            w, h = (abs(size[0] * f(a)) + abs(size[1] * k(a)) for f, k in ((math.cos, math.sin), (math.sin, math.cos)))
            pads.append((str(g[1]), (at[0] - w / 2, at[1] - h / 2, at[0] + w / 2, at[1] + h / 2), "thru_hole" in str(g[2])))
    if not pts:
        raise InputError(f"{path} has no courtyard; give the part a size from its drawing")
    return (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)), pads


def find_fp(name, base, fp_dir):
    if name.endswith(".kicad_mod"):
        return os.path.join(base, os.path.expandvars(name))
    lib, _, fp = name.partition(":")
    dirs = [fp_dir] if fp_dir else [os.environ.get("KICAD10_FOOTPRINT_DIR", ""), "/Applications/KiCad/KiCad.app/Contents/SharedSupport/footprints",
                                    "/usr/share/kicad/footprints", *glob.glob("C:/Program Files/KiCad/10*/share/kicad/footprints")]
    for d in filter(None, dirs):
        p = os.path.join(d, lib + ".pretty", fp + ".kicad_mod")
        if os.path.exists(p):
            return p
    raise InputError(f"footprint {name} not found (use a path to the .kicad_mod, or --fp-dir)")


def keys(obj, kind, name=""):
    extra = {k for k in obj if not k.startswith("_")} - KEYS[kind]
    if extra or NEED[kind] - set(obj):
        raise InputError(f"{kind} {name}: " + (f"unknown key {', '.join(sorted(extra))}" if extra else f"missing {', '.join(sorted(NEED[kind] - set(obj)))}"))


class Part:
    def __init__(self, d, base, fp_dir):
        keys(d, "part", d.get("ref", "?"))
        self.ref, self.side, self.rot = d["ref"], d.get("side", "top"), d.get("rot", 0)
        self.at, self.near = d.get("at"), d.get("near")
        self.overhang, self.move, self.height, self.tail = d.get("overhang"), d.get("move"), d.get("height"), d.get("tail", 0)
        if ("fp" in d) == ("size" in d):
            raise InputError(f"part {self.ref}: give either fp or size")
        if self.side not in ("top", "bottom") or self.rot % 90:
            raise InputError(f"part {self.ref}: side is top or bottom, rot a multiple of 90")
        if not self.at and not self.near:
            raise InputError(f"part {self.ref}: needs a position: at or near")
        if self.near:
            keys(self.near, "near", self.ref)
            if ("at" in self.near) == ("part" in self.near) or ("part" in self.near) != ("pin" in self.near):
                raise InputError(f"part {self.ref}: near needs part and pin, or at")
        if "fp" in d:
            self.box, self.pads = footprint(find_fp(d["fp"], base, fp_dir))
            self.pads_known = True
        else:
            s = d["size"]
            self.box = tuple(s) if len(s) == 4 else (-s[0] / 2, -s[1] / 2, s[0] / 2, s[1] / 2)
            self.pads = [(str(n), (p[0] - w / 2, p[1] - h / 2, p[0] + w / 2, p[1] + h / 2), False)
                         for n, p in d.get("pins", {}).items() for w, h in [p[2:4] if len(p) == 4 else (0, 0)]]
            self.pads += [("", (x - q / 2, y - q / 2, x + q / 2, y + q / 2), True) for x, y, q in d.get("tht", [])]
            self.pads_known = "tht" in d
        self.area = (self.box[2] - self.box[0]) * (self.box[3] - self.box[1])

    def place(self, rect, at=None, rot=None):
        return moved(rect, at or self.at, self.rot if rot is None else rot, self.side == "bottom")

    def shapes(self, at=None, rot=None):
        """[(side, box, is courtyard)]: the courtyard on its own side, THT pads on the other one."""
        far = "bottom" if self.side == "top" else "top"
        return [(self.side, self.place(self.box, at, rot), True)] + [(far, self.place(b, at, rot), False) for _, b, tht in self.pads if tht]

    def distance(self, target, at=None, rot=None):
        """From the target to the nearest pad centre, or to the part's centre when no pads are known."""
        c = [self.place(b, at, rot) for _, b, _ in self.pads] or [self.place(self.box, at, rot)]
        return min(math.dist(target, ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)) for b in c)


class Board:
    def __init__(self, d, base=".", fp_dir=None):
        keys(d, "input")
        self.outline = [tuple(p) for p in d["outline"]]
        if len(self.outline) < 3:
            raise InputError("outline: at least three points")
        self.title, self.edge, self.pad_edge, self.gap = d.get("title", ""), d.get("edge", 0.5), d.get("pad_edge", 0.3), d.get("gap", 0)
        self.limits = ", ".join(f"{k} {getattr(self, k):g} mm" + ("" if k in d else " (DEFAULT)") for k in ("edge", "pad_edge", "gap"))
        self.limits += f"; source: {d.get('limits_source') or 'none given'}"
        self.keepouts, self.channels, self.thickness = d.get("keepouts", []), d.get("channels", []), d.get("thickness", 1.6)
        self.parts = [Part(p, base, fp_dir) for p in d["parts"]]
        self.by_ref = {p.ref: p for p in self.parts}
        if len(self.by_ref) != len(self.parts):
            raise InputError("a ref occurs twice")
        for k in self.keepouts:
            keys(k, "keep-out", k.get("name", "?"))
            if k["side"] not in ("top", "bottom", "both") or set(k.get("allow", [])) - set(self.by_ref):
                raise InputError(f"keep-out {k['name']}: side is top, bottom or both; allow names parts of this file")
        for c in self.channels:
            keys(c, "channel", c.get("name", "?"))
        for p in self.parts:
            if p.near and "part" in p.near:
                other = self.by_ref.get(p.near["part"])
                if not other or not any(n == str(p.near["pin"]) for n, _, _ in other.pads):
                    raise InputError(f"part {p.ref}: no pin {p.near['pin']} on {p.near['part']}")

    def target(self, p):
        """The point a part belongs to, or None while the other part has no place."""
        if "at" in p.near:
            return p.near["at"]
        other = self.by_ref[p.near["part"]]
        if not other.at:
            return None
        b = other.place(next(b for n, b, _ in other.pads if n == str(p.near["pin"])))
        return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2

    def keepout_hit(self, p, shape):
        side, box, _ = shape
        return [k for k in self.keepouts if k["side"] in (side, "both") and p.ref not in k.get("allow", []) and rect_gap(box, k["rect"]) < -EPS]


# ---------------------------------------------------------------- rules (they do not trust the search)

def capacity(b, c, layer):
    """Tracks that fit through the cut line on one layer."""
    (x1, y1), (x2, y2) = c["cut"]
    n = max(1, round(math.hypot(x2 - x1, y2 - y1) / 0.05))
    if layer in ("top", "bottom"):
        blocks = [r for p in b.parts if p.at for s, r, _ in p.shapes() if s == layer]
    else:                                 # inner layer: only the THT pads are in the way
        blocks = [p.place(q) for p in b.parts if p.at for _, q, tht in p.pads if tht]
    total = run = 0
    for i in range(n + 2):
        x, y = x1 + (x2 - x1) * i / n, y1 + (y2 - y1) * i / n
        if i <= n and inside(x, y, b.outline) and edge_dist(x, y, b.outline) >= b.pad_edge and not any(r[0] < x < r[2] and r[1] < y < r[3] for r in blocks):
            run += 1
        else:
            total += max(0, math.floor(((run - 1) * math.hypot(x2 - x1, y2 - y1) / n - c["space"]) / (c["track"] + c["space"]) + EPS))
            run = 0
    return total


def check(b, only_fixed=False):
    """Findings [(rule, message)] and the number of comparisons per rule: a rule with 0 did not check anything."""
    bad, done = [], dict.fromkeys(("overlap", "edge", "overhang", "pad-edge", "keepout", "solid", "reach", "channel"), 0)
    parts = [p for p in b.parts if p.at]
    shapes = {p.ref: p.shapes() for p in parts}
    for i, p in enumerate(parts):
        for q in parts[i + 1:]:
            done["overlap"] += 1
            gaps = [rect_gap(r, s) for sr, r, cr in shapes[p.ref] for ss, s, cs in shapes[q.ref] if sr == ss and (cr or cs)]
            if gaps and min(gaps) < b.gap - EPS:
                bad.append(("overlap", f"{p.ref} and {q.ref}: {'overlap' if min(gaps) < 0 else 'gap'} {abs(min(gaps)):.2f} mm (wanted gap {b.gap:g})"))
        box = shapes[p.ref][0][1]
        if p.overhang is None:
            done["edge"] += 1
            m = margin(box, b.outline)
            if m < b.edge - EPS:
                bad.append(("edge", f"{p.ref}: " + ("crosses the outline" if m < 0 else f"{m:.2f} mm to the edge") + f" (wanted {b.edge:g})"))
        else:
            done["overhang"] += 1
            out = max([edge_dist(x, y, b.outline) for x, y in samples(box) if not inside(x, y, b.outline)] or [0])
            if out > p.overhang + EPS:
                bad.append(("overhang", f"{p.ref}: {out:.2f} mm over the edge (allowed {p.overhang:g})"))
        for name, pad, _ in p.pads:
            done["pad-edge"] += 1
            m = margin(p.place(pad), b.outline)
            if m <= b.pad_edge + EPS:
                bad.append(("pad-edge", f"{p.ref} pad {name or '(THT)'}: " + ("on or over the edge" if m < 0 else f"{m:.2f} mm to the edge") + f" (more than {b.pad_edge:g})"))
        for s in shapes[p.ref]:
            done["keepout"] += sum(k["side"] in (s[0], "both") for k in b.keepouts)
            for k in b.keepout_hit(p, s):
                bad.append(("keepout", f"{p.ref} {'courtyard' if s[2] else 'THT pad'} in '{k['name']}' ({k['side']}; {k['source']})"))
        if p.near and (t := b.target(p)):
            done["reach"] += 1
            if (d := p.distance(t)) > p.near["within"] + EPS:
                bad.append(("reach", f"{p.ref}: {d:.2f} mm from {p.near.get('part', 'its point')} {p.near.get('pin', '')} (allowed {p.near['within']:g})"))
    if only_fixed:
        return bad, done
    for k in b.keepouts:
        if k.get("solid"):
            done["solid"] += 1
            if any(not inside(x, y, b.outline) and edge_dist(x, y, b.outline) > EPS for x, y in samples(k["rect"])):
                bad.append(("solid", f"the outline cuts into '{k['name']}' ({k['source']})"))
    for p in b.parts:
        if not p.at:
            bad.append(("unplaced", f"{p.ref}: no free place within {p.near['within']:g} mm of {p.near.get('part', 'its point')} {p.near.get('pin', '')}"))
    for c in b.channels:
        done["channel"] += 1
        fit = {layer: capacity(b, c, layer) for layer in c.get("layers", ["top", "bottom"])}
        c["_fit"] = f"{c['tracks']} tracks needed, room for {sum(fit.values())} (" + ", ".join(f"{k} {v}" for k, v in fit.items()) + ")"
        if c["tracks"] > sum(fit.values()):
            bad.append(("channel", f"{c['name']}: {c['_fit']}"))
    return bad, done


# ---------------------------------------------------------------- search for places

@functools.lru_cache(maxsize=None)
def ring(reach):
    m = math.ceil(reach / GRID)
    return sorted((round(math.hypot(i, j) * GRID, 4), i * GRID, j * GRID) for i in range(-m, m + 1) for j in range(-m, m + 1) if math.hypot(i, j) * GRID <= reach)


def clash(old, new, gap):
    side, r, court = old
    return any(side == s and (court or c) and r[0] < n[2] + gap - EPS and n[0] < r[2] + gap - EPS and r[1] < n[3] + gap - EPS and n[1] < r[3] + gap - EPS
               for s, n, c in new)


def place(b, rnd=None):
    """Put every part without a position on the nearest free place; the ones with the least freedom first."""
    taken = [s for p in b.parts if p.at for s in p.shapes()]
    todo = [p for p in b.parts if not p.at]
    order = {p.ref: p.near["within"] - 1.2 * math.sqrt(p.area) + (rnd.uniform(-3, 3) if rnd else 0) for p in todo}
    todo.sort(key=lambda p: order[p.ref])
    lim = [f(p[k] for p in b.outline) + e for f, e in ((min, b.edge), (max, -b.edge)) for k in (0, 1)]
    while todo:
        p = next((q for q in todo if b.target(q)), None)
        if p is None:                     # the rest hangs on parts that found no place
            return
        todo.remove(p)
        t, half = b.target(p), math.hypot(p.box[2] - p.box[0], p.box[3] - p.box[1])
        reach = round(p.near["within"] + half, 1)
        zone = (t[0] - reach - half, t[1] - reach - half, t[0] + reach + half, t[1] + reach + half)
        near = [s for s in taken if rect_gap(s[1], zone) < b.gap]
        turned = [(rot, p.shapes((0, 0), rot)) for rot in (p.rot, p.rot + 90)]
        for _, dx, dy in ring(reach):
            x, y = (round(round(t[k] / GRID) * GRID + d, 3) for k, d in ((0, dx), (1, dy)))
            for rot, shapes in turned:
                box = shapes[0][1]
                if box[0] + x < lim[0] or box[1] + y < lim[1] or box[2] + x > lim[2] or box[3] + y > lim[3]:
                    continue
                new = [(side, (r[0] + x, r[1] + y, r[2] + x, r[3] + y), c) for side, r, c in shapes]
                hit = next((i for i, o in enumerate(near) if clash(o, new, b.gap)), None)
                if hit is not None:       # the neighbouring place is mostly blocked by the same part: test that one first
                    near.insert(0, near.pop(hit))
                    continue
                if p.distance((t[0] - x, t[1] - y), (0, 0), rot) > p.near["within"] or margin(new[0][1], b.outline) < b.edge - EPS or any(b.keepout_hit(p, n) for n in new):
                    continue
                p.at, p.rot = (x, y), rot
                taken += new
                break
            if p.at:
                break


def search(b, rounds, seed):
    """Best of the plain run and `rounds` variations; the same seed gives the same result."""
    def cost(x):
        lost = [p for p in x.parts if not p.at]
        dist = [p.distance(x.target(p)) for p in x.parts if p.at and p.near]
        return 100 * len(lost) + sum(p.area for p in lost) + (sum(dist) / len(dist) if dist else 0)
    start = {p.ref: p.at for p in b.parts}
    best = copy.deepcopy(b)
    place(best)
    best_cost = (len(check(b, True)[0]), cost(best))
    for i in range(rounds):
        rnd, x = random.Random(f"{seed}:{i}"), copy.deepcopy(b)
        for p, q in zip(x.parts, best.parts):
            if p.move and rnd.random() < 0.5:
                p.at = tuple(round(min(max(q.at[k] + rnd.gauss(0, p.move[k] / 3), start[p.ref][k] - p.move[k]), start[p.ref][k] + p.move[k]), 1) for k in (0, 1))
            elif p.move:
                p.at = q.at
        wrong = len(check(x, True)[0])
        if wrong > best_cost[0]:
            continue
        place(x, rnd)
        if (wrong, cost(x)) < best_cost:
            best, best_cost = x, (wrong, cost(x))
    return best


def stacks(b, thickness):
    """[(total height, text)], highest first: every part with a height alone, and every pair that lies over each other on the two faces."""
    tall, out = [p for p in b.parts if p.at and p.height is not None], []
    for p in tall:
        out.append((p.height + thickness + p.tail, f"{p.ref} alone ({p.side} {p.height:g}, pins {p.tail:g})"))
        for q in tall:
            if p.side == "top" and q.side == "bottom" and rect_gap(p.place(p.box), q.place(q.box)) < -EPS:
                lift = [a.tail if any(tht and rect_gap(a.place(r), c.place(c.box)) < -EPS for _, r, tht in a.pads) else 0 for a, c in ((q, p), (p, q))]
                out.append((p.height + lift[0] + thickness + lift[1] + q.height, f"{p.ref} (top {p.height:g}) over {q.ref} (bottom {q.height:g})"
                            + (f", lifted {sum(lift):g} by the pins of the other" if any(lift) else "")))
    return sorted(out, key=lambda x: (-x[0], x[1]))


# ---------------------------------------------------------------- output

def usage(b, step=0.2):
    """Board area, and per side the area under courtyards and under keep-outs (mm2)."""
    x0, y0, x1, y1 = (f(p[i] for p in b.outline) for f, i in ((min, 0), (min, 1), (max, 0), (max, 1)))
    boxes = {s: ([r for p in b.parts if p.at for q, r, _ in p.shapes() if q == s], [k["rect"] for k in b.keepouts if k["side"] in (s, "both")]) for s in ("top", "bottom")}
    n, res = 0, {s: [0, 0] for s in boxes}
    for i in range(int((x1 - x0) / step + 0.5)):
        for j in range(int((y1 - y0) / step + 0.5)):
            x, y = x0 + (i + 0.5) * step, y0 + (j + 0.5) * step
            if not inside(x, y, b.outline):
                continue
            n += 1
            for s, (parts, keep) in boxes.items():
                if any(r[0] < x < r[2] and r[1] < y < r[3] for r in parts):
                    res[s][0] += 1
                elif any(r[0] < x < r[2] and r[1] < y < r[3] for r in keep):
                    res[s][1] += 1
    return n * step * step, {s: [v * step * step for v in r] for s, r in res.items()}


def svg(b, bad, path):
    s, o = 14, 30
    X, Y = min(p[0] for p in b.outline), min(p[1] for p in b.outline)
    W, H = (max(p[i] for p in b.outline) - m for i, m in ((0, X), (1, Y)))
    colour = {"top": "#c00", "bottom": "#06c", "both": "#808"}
    legend = [(colour[k["side"]], f"keep-out {k['name']}: side {k['side']}, source: {k['source']}") for k in b.keepouts]
    legend += [("#a60", f"channel {c['name']}: {c.get('_fit', '')}") for c in b.channels] + [("#000", f"FINDING {r}: {m}") for r, m in bad]
    legend += [("#555", "Courtyards to scale. A full or empty picture proves nothing about routability.")]
    e = html.escape
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{max(W * s + 2 * o, 760):.0f}" height="{H * s + 2 * o + 16 * len(legend) + 20:.0f}" font-family="sans-serif">'
           '<defs>' + "".join(f'<pattern id="{k}" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate({a})"><path d="M0 0V8" stroke="{colour[k]}" stroke-width="1.5"/></pattern>'
                              for k, a in (("top", 45), ("bottom", -45), ("both", 0))) + f'</defs><rect width="100%" height="100%" fill="#fff"/><text x="{o}" y="18" font-size="13">{e(b.title)}</text>']

    def xy(x, y):
        return o + (x - X) * s, o + (y - Y) * s

    def rect(r, fill, stroke, extra=""):
        x, y = xy(r[0], r[1])
        out.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{(r[2] - r[0]) * s:.1f}" height="{(r[3] - r[1]) * s:.1f}" fill="{fill}" stroke="{stroke}" {extra}/>')

    def text(x, y, t, size, col="#000", anchor="middle"):
        out.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{col}" text-anchor="{anchor}">{e(t)}</text>')
    out.append('<polygon points="' + " ".join("%.1f,%.1f" % xy(*p) for p in b.outline) + '" fill="#eef5ea" stroke="#070" stroke-width="2"/>')
    for p in b.parts:
        if p.at:
            r = p.place(p.box)
            rect(r, "#fd9" if p.side == "top" else "#bdf", "#333", 'fill-opacity="0.8"' + ("" if p.side == "top" else ' stroke-dasharray="3 2"'))
            for _, q, tht in p.pads:
                if tht:
                    rect(p.place(q), "#fff", "#c00")
            x, y = xy((r[0] + r[2]) / 2, (r[1] + r[3]) / 2)
            text(x, y + 3, p.ref, max(5, min(13, (r[2] - r[0]) * s / max(3, len(p.ref)) * 1.4)))
    for k in b.keepouts:
        rect(k["rect"], f"url(#{k['side']})", colour[k["side"]], 'fill-opacity="0.35" stroke-dasharray="7 4"')
        x, y = xy(k["rect"][0], k["rect"][3])
        text(x + 3, y - 4, f"{k['name']} | {k['side']} | {k['source']}", 9, colour[k["side"]], "start")
    for c in b.channels:
        (x1, y1), (x2, y2) = (xy(*p) for p in c["cut"])
        out.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="#a60" stroke-width="3" stroke-dasharray="2 3"/>')
    for i, (col, t) in enumerate(legend):
        text(o, H * s + 2 * o + 16 * i, t, 11, col, "start")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out + ["</svg>\n"]))


def report(b, bad, done):
    area, use = usage(b)
    placed = [p for p in b.parts if p.at]
    print(f"{b.title or 'placement study'}: {len(placed)} of {len(b.parts)} parts have a place, {len(bad)} findings")
    print(f"limits: {b.limits}")
    for r, m in bad:
        print(f"  {r:<9} {m}")
    print("comparisons made: " + ", ".join(f"{k} {v}" for k, v in done.items()))
    idle = [k for k, v in done.items() if not v]
    if idle:
        print(f"NOT CHECKED, nothing declared for it: {', '.join(idle)}")
    blind = [p.ref for p in b.parts if not p.pads_known]
    if blind:
        print(f"no 'tht' given, so their pins were not held against the edge or bottom keep-outs: {', '.join(blind)}")
    for s, (parts, keep) in use.items():
        print(f"{s}: courtyards {parts:.0f} + keep-outs {keep:.0f} of {area:.0f} mm2 = {100 * (parts + keep) / area:.0f} %")
    for c in b.channels:
        print(f"channel {c['name']}: {c['_fit']}")
    high = stacks(b, b.thickness)
    if high:
        print(f"height over both faces, board {b.thickness:g} mm included: " + "; ".join(f"{h:.1f} mm {t}" for h, t in high[:4]))
        print(f"  no height given: {sum(p.height is None for p in b.parts)} parts; springs, plugs, tolerances and the case are not in it")
    print("This shows whether the parts fit. It does NOT prove that the board can be routed: no fill percentage does, and the "
          "channel count leaves out vias, planes and fan-out."
          + ("" if b.channels else " No critical channel is declared: declare the narrow ones (processor to memory, to connectors)."))


def main(argv):
    if "--self-test" in argv:
        return self_test()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input")
    ap.add_argument("--svg", metavar="FILE")
    ap.add_argument("--out", metavar="FILE")
    ap.add_argument("--search", type=int, default=0, metavar="N")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--fp-dir", metavar="DIR")
    a = ap.parse_args(argv)
    try:
        with open(a.input, encoding="utf-8") as f:
            d = json.load(f)
        b = search(Board(d, os.path.dirname(os.path.abspath(a.input)), a.fp_dir), a.search, a.seed)
        bad, done = check(b)
    except (InputError, OSError, ValueError, TypeError, KeyError, IndexError) as e:
        print(f"area_check: {a.input}: {type(e).__name__ if not isinstance(e, InputError) else ''} {e}", file=sys.stderr)
        return 2
    report(b, bad, done)
    if a.svg:
        svg(b, bad, a.svg)
    if a.out:
        for q in d["parts"]:
            p = b.by_ref[q["ref"]]
            if p.at:
                q["at"], q["rot"] = list(p.at), p.rot
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(d, f, indent=1, ensure_ascii=False)
    return 1 if bad else 0


def self_test():
    import contextlib
    import io
    import tempfile
    # 40 x 30 mm with a notch 4 x 10 in the right edge
    base = {"title": "t", "outline": [[0, 0], [40, 0], [40, 10], [36, 10], [36, 20], [40, 20], [40, 30], [0, 30]], "edge": 0.5, "pad_edge": 0.3, "gap": 0.1,
            "keepouts": [{"name": "strip", "side": "bottom", "rect": [0, 0, 40, 3], "source": "owner", "solid": True},
                         {"name": "clip", "side": "top", "rect": [0, 26, 6, 30], "source": "case"}],
            "parts": [{"ref": "U1", "size": [10, 10], "at": [15, 15], "pins": {"1": [-4.5, 0]}, "tht": []},
                      {"ref": "J1", "size": [8, 6], "at": [30, 2.5], "overhang": 0.5, "tht": [[0, 2, 1.5]]},
                      {"ref": "C1", "size": [2, 1], "near": {"part": "U1", "pin": "1", "within": 3}}],
            "channels": [{"name": "left", "cut": [[0, 15], [10, 15]], "tracks": 40, "track": 0.1, "space": 0.1}]}

    def rules(change=lambda d: None, placed=True):
        d = copy.deepcopy(base)
        change(d)
        b = Board(d)
        if placed:
            place(b)
        return sorted({r for r, _ in check(b)[0]}), b

    def part(i, **kw):
        return lambda d: d["parts"][i].update(kw)
    ok, b = rules()
    assert ok == [] and b.by_ref["C1"].at, ok
    assert all(v for v in check(b)[1].values()), check(b)[1]                              # every rule compared something
    # one planted case per rule
    assert rules(part(1, at=[21, 7.5]))[0] == ["overlap"]
    assert rules(lambda d: d["parts"].append({"ref": "D9", "size": [2, 2], "at": [21.05, 15]}))[0] == ["overlap"]  # gap 0.05 < 0.1
    assert rules(lambda d: d["parts"].append({"ref": "D9", "size": [2, 2], "at": [30, 4.5], "side": "bottom"}))[0] == ["overlap"]   # on J1's pin
    assert rules(lambda d: d["parts"].append({"ref": "D9", "size": [2, 2], "at": [1.4, 20]}))[0] == ["edge"]
    assert rules(lambda d: d["parts"].append({"ref": "D9", "size": [2, 2], "at": [34.8, 15]}))[0] == ["edge"]     # 0.2 mm to the notch
    assert rules(lambda d: d["parts"].append({"ref": "D9", "size": [3, 14], "at": [38, 15]}))[0] == ["edge"]      # corners inside, body over the notch
    assert rules(part(1, at=[30, 2.4]))[0] == ["overhang"]
    assert rules(lambda d: d["parts"].append({"ref": "J9", "size": [3, 14], "at": [38, 15], "overhang": 1}))[0] == ["overhang"]
    assert rules(part(1, tht=[[0, 2, 1.5], [0, -1.45, 1.5]]))[0] == ["keepout", "pad-edge"]
    assert rules(part(1, tht=[[0, 1.2, 1.5]]))[0] == ["keepout"]                          # THT pin in the bottom strip, body on top is fine
    assert rules(lambda d: d["parts"].append({"ref": "D9", "size": [2, 2], "at": [5, 27]}))[0] == ["keepout"]
    assert rules(lambda d: (d["parts"].append({"ref": "D9", "size": [2, 2], "at": [5, 27]}), d["keepouts"][1].update(allow=["D9"])))[0] == []
    assert rules(lambda d: d["keepouts"][0].update(rect=[0, 0, 40, 10.5]) or d["parts"].pop(1))[0] == ["solid"]
    assert rules(part(2, at=[7, 10]))[0] == ["reach"]
    assert rules(part(2, near={"part": "U1", "pin": "1", "within": 0.5}))[0] == ["unplaced"]
    assert rules(lambda d: d["channels"][0].update(tracks=200))[0] == ["channel"]
    # channel: 0..10 mm at y=15, 0.3 to the edge, no part: (9.7 - 0.1) / 0.2 = 48 tracks on the bottom; C1 stands in the way on top
    assert capacity(b, b.channels[0], "bottom") == 48 and capacity(b, b.channels[0], "top") < 48 and capacity(b, b.channels[0], "in1") == 48
    # input that would switch a rule off without a word
    for change in (part(1, overhng=1), part(2, near={"part": "U1", "pin": "77", "within": 3}), lambda d: d["keepouts"][0].pop("source"),
                   part(2, near={"within": 3}), part(0, rot=45), lambda d: d["parts"].append(dict(d["parts"][0])), part(2, near=None)):
        try:
            rules(change)
        except InputError:
            continue
        raise AssertionError("bad input accepted")
    # heights: display with 3 mm pins above a battery holder, the pins lift the holder (planted); beside it they do not
    pair = [{"ref": "DS1", "size": [10, 6], "at": [15, 15], "tht": [[0, 0, 1]], "height": 8, "tail": 3}, {"ref": "BT1", "size": [12, 8], "at": [15, 15], "side": "bottom", "height": 11}]
    assert stacks(Board({**base, "parts": pair}), 1.6)[0][0] == 8 + 1.6 + 3 + 11 and stacks(Board({**base, "parts": [{**pair[0], "tht": []}, pair[1]]}), 1.6)[0][0] == 8 + 1.6 + 11
    assert stacks(Board({**base, "parts": [pair[0], {**pair[1], "at": [30, 24]}]}), 1.6)[0][0] == 12.6
    # rotation as in KiCad: +90 turns the pin on the left to the bottom (y down)
    q = Board({**base, "parts": [{"ref": "U1", "size": [10, 4], "at": [15, 15], "rot": 90, "pins": {"1": [-4, 0]}}]}).parts[0]
    assert [round(v, 6) for v in q.place(q.pads[0][1])] == [15, 19, 15, 19] and [round(v, 6) for v in q.place(q.box)] == [13, 10, 17, 20]
    with tempfile.TemporaryDirectory() as t:
        with open(os.path.join(t, "x.kicad_mod"), "w") as f:
            f.write('(footprint "x" (fp_rect (start -1 -2) (end 3 2) (layer "F.CrtYd")) (fp_line (start 9 9) (end 8 8) (layer "F.Fab"))'
                    ' (fp_circle (center 0 0) (end 2.5 0) (layer "F.CrtYd"))'
                    ' (pad "1" smd rect (at 0 0 90) (size 2 1) (layers "F.Cu")) (pad "" np_thru_hole circle (at 1 0) (size 1 1) (drill 1)))')
        box, pads = footprint(os.path.join(t, "x.kicad_mod"))
        assert box == (-2.5, -2.5, 3, 2.5) and [round(v, 6) for v in pads[0][1]] == [-0.5, -1, 0.5, 1] and pads[1][2], (box, pads)
        # a search that has to move U1 away from a blocked pin, twice with the same result, then checked again from --out
        d = copy.deepcopy(base)
        d["parts"][0].update(at=[7, 15], move=[4, 2])
        d["parts"].append({"ref": "D9", "size": [1, 12], "at": [1.1, 15]})
        d["parts"][2]["near"]["within"] = 1.6
        src, o1, o2, pic = (os.path.join(t, n) for n in ("in.json", "1.json", "2.json", "a.svg"))
        json.dump(d, open(src, "w"))
        sink = io.StringIO()
        with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
            assert main([src]) == 1
            assert main([src, "--search", "40", "--seed", "3", "--out", o1, "--svg", pic]) == 0, sink.getvalue()
            main([src, "--search", "40", "--seed", "3", "--out", o2])
            assert open(o1).read() == open(o2).read()
            assert main([o1]) == 0
            json.dump({"parts": []}, open(src, "w"))
            assert main([src]) == 2
        assert "does NOT prove" in sink.getvalue() and "strip | bottom | owner" in open(pic, encoding="utf-8").read()
    print("self-test OK: overlap, gap, edge, notch, overhang, pad-edge, keep-out (courtyard and THT pin on the far side), solid, reach, "
          "unplaced and channel each fire on a planted case and stay quiet without it; unknown keys and pins refused; KiCad rotation; "
          "heights add up over both faces; search repeatable and confirmed by a check of its output")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
