#!/usr/bin/env python3
"""Check placed (and routed) blocks on a .kicad_pcb against the block plan written by block_plan.py. No pcbnew.

  python3 block_check.py <blocks.json> <board.kicad_pcb> [<block> ...] [--json out.json]
  python3 block_check.py --self-test

The board may be the whole board (default: every block) or a small board holding one block (name it).
Measured per block, one line each with the value:
  part     every part of the plan is on the board, once, and in one block only
  near     copper edge to copper edge of the two pads <= limit   (rotation, side, pad shape and offset included)
  apart    the same >= limit; an endpoint may be "net:<name>" = every pad on that net
  size     courtyards of all parts inside max_size [w, h]
  port     a track of the net crosses the promised side N/E/S/W of the block's outline, or a pad or track end lies within
           PORT_DEPTH of it; for a net without any track yet it is enough that this side is the pad's nearest.
           Sides are board directions (N = up); with "anchor_rot" they hold for the block with its anchor at that angle
           and turn with it, size included
  routed   every inner net (not a port, not a rail that leaves) joins all its pads through tracks, vias and fills
A block with "same_as" takes rules, ports and size from its source block through the part map ("mirror": E and W swap).
Status PASS / FAIL / OPEN (limit, side or size not set, or nothing to measure) / NOT ROUTED (no copper at the block).
A missing part or pad is a FAIL, never skipped. Exit 0 all PASS, 1 any FAIL, 3 no FAIL but OPEN or NOT ROUTED, 2 usage.

Plan format (block_plan.py writes it, the owner edits it):
  {"blocks": {"<name>": {"status": "proposed|confirmed|solved|frozen", "anchor": "U1", "anchor_rot": null,
     "parts": ["U1", "C1"], "max_size": [w, h] or null, "ports": {"<net>": "N|E|S|W" or null}, "rails": ["GND"],
     "rules": {"near": [{"a": "C1:1", "b": "U1:4", "limit": 2.0, "class": "hard", "source": "datasheet p. 12"}],
               "apart": [...]}, "same_as": null or {"block": "<name>", "map": {"<own ref>": "<source ref>"}, "mirror": false}}},
   "apart": [rules between blocks], "unassigned": [...]}
Pitfalls: trapezoid and chamfered pads count as rectangles; zone fills are read as stored, so refill before the check;
          fills do not count for a port.
"""
import argparse
import json
import math
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sexpr import Sym, find, first, parse  # noqa: E402

PORT_DEPTH = 2.0    # mm from the block's edge within which a pad counts as "on" that side
EPS = 1e-6
SIDES = ("N", "E", "S", "W")
STATUS = ("proposed", "confirmed", "solved", "frozen")
NOT_CHECKED = ("Not checked here: DRC (KiCad); the path of a decoupling connection, e.g. through a via (pcb-audit "
               "check_decoupling.py); connection of rails and of nets that leave the block; current paths, copper widths, silk.")


class PlanError(Exception):
    pass


def natural(s):
    return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", s)]

# ---------------------------------------------------------------- geometry
# A copper shape is a list of cores (points, radius): one point = disc, two = capsule, three or more = closed polygon,
# each grown by the radius. Rectangles, round rectangles, ovals and circles are exact this way.


def rot(x, y, deg):
    """Footprint frame to board frame for KiCad's angle (y points down)."""
    t = math.radians(deg)
    return x * math.cos(t) + y * math.sin(t), -x * math.sin(t) + y * math.cos(t)


def _pt_seg(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2))
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def _edges(pts):
    if len(pts) == 1:
        return [(pts[0], pts[0])]
    if len(pts) == 2:
        return [(pts[0], pts[1])]
    return [(pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts))]


def _inside(p, poly):
    if len(poly) < 3:
        return False
    x, y = p
    c = False
    for (x1, y1), (x2, y2) in _edges(poly):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            c = not c
    return c


def _cross(a, b, c, d):
    def o(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    return (o(a, b, c) > 0) != (o(a, b, d) > 0) and (o(c, d, a) > 0) != (o(c, d, b) > 0)


def core_gap(A, B):
    """Edge-to-edge gap of two cores; negative or 0 = they overlap (only the sign and size of the growth are exact then)."""
    (pa, ra), (pb, rb) = A, B
    if _inside(pa[0], pb) or _inside(pb[0], pa):
        return -(ra + rb) - EPS
    ea, eb = _edges(pa), _edges(pb)
    d = float("inf")
    for a, b in ea:
        for c, e in eb:
            if a != b and c != e and _cross(a, b, c, e):
                return -(ra + rb) - EPS
            d = min(d, _pt_seg(a, c, e), _pt_seg(b, c, e), _pt_seg(c, a, b), _pt_seg(e, a, b))
    return d - ra - rb


def gap(cores_a, cores_b):
    return max(0.0, min(core_gap(a, b) for a in cores_a for b in cores_b))


def touch(cores_a, cores_b):
    return any(core_gap(a, b) <= 1e-3 for a in cores_a for b in cores_b)


def _val(e, key, default=None):
    n = first(e, key)
    return n[1] if n and len(n) > 1 else default


def _xy(e):
    return float(e[1]), float(e[2])


def _pts(e):
    return [_xy(p) for p in find(first(e, "pts") or [], "xy")]


def _rect_core(w, h, r):
    x, y = max(0.0, w / 2 - r), max(0.0, h / 2 - r)
    pts = [(-x, -y), (x, -y), (x, y), (-x, y)]
    if x < EPS or y < EPS:                  # round rectangle with full radius: a capsule or a disc
        pts = [(-x, -y), (x, y)] if max(x, y) > EPS else [(0.0, 0.0)]
    return pts, r


def pad_cores(p):
    """Cores of a pad in its own frame (origin = pad position, angle 0)."""
    shape = str(p[3]) if len(p) > 3 and not isinstance(p[3], list) else "rect"
    w, h = float(first(p, "size")[1]), float(first(p, "size")[2])
    if shape == "circle":
        out = [([(0.0, 0.0)], w / 2)]
    elif shape == "oval":
        out = [_rect_core(w, h, min(w, h) / 2)]
    elif shape == "roundrect":
        out = [_rect_core(w, h, float(_val(p, "roundrect_rratio", 0.25)) * min(w, h))]
    elif shape == "custom":
        opt = first(p, "options") or []
        out = [([(0.0, 0.0)], w / 2)] if str(_val(opt, "anchor", "rect")) == "circle" else [_rect_core(w, h, 0.0)]
        for g in (first(p, "primitives") or [])[1:]:
            if not isinstance(g, list):
                continue
            r = float(_val(g, "width", 0) or 0) / 2
            if g[0] == "gr_poly":
                out.append((_pts(g), r))
            elif g[0] == "gr_line":
                out.append(([_xy(first(g, "start")), _xy(first(g, "end"))], r))
            elif g[0] == "gr_rect":
                (x0, y0), (x1, y1) = _xy(first(g, "start")), _xy(first(g, "end"))
                out.append(([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], r))
            elif g[0] == "gr_circle":
                c, e = _xy(first(g, "center")), _xy(first(g, "end"))
                out.append(([c], math.dist(c, e) + r))
            elif g[0] == "gr_arc" and first(g, "mid"):
                q = [_xy(first(g, k)) for k in ("start", "mid", "end")]
                out += [([q[0], q[1]], r), ([q[1], q[2]], r)]
    else:                                   # rect, trapezoid, chamfered
        out = [_rect_core(w, h, 0.0)]
    dr = first(p, "drill")
    off = first(dr, "offset") if dr else None
    if off:
        ox, oy = _xy(off)
        out = [([(x + ox, y + oy) for x, y in pts], r) for pts, r in out]
    return out

# ---------------------------------------------------------------- board


class Pad:
    def __init__(self, ref, num, net, cores, layers, centre):
        self.ref, self.num, self.net, self.cores, self.layers, self.centre = ref, num, net, cores, layers, centre

    def on(self, layer):
        return layer in self.layers or "*.Cu" in self.layers or ("F&B.Cu" in self.layers and layer in ("F.Cu", "B.Cu"))

    def extent(self):
        return [(x + sx * r, y + sy * r) for pts, r in self.cores for x, y in pts for sx, sy in ((-1, 0), (1, 0), (0, -1), (0, 1))]


class Part:
    def __init__(self, ref, value, lib, side, x, y, deg):
        self.ref, self.value, self.lib, self.side, self.x, self.y, self.deg = ref, value, lib, side, x, y, deg
        self.pads, self.court, self.court_from = [], [], "courtyard"
        self.same_number, self.jumpers = False, []      # pads the part itself joins

    def joins(self, p, q):
        return p.num == q.num if self.same_number and p.num else any(p.num in g and q.num in g for g in self.jumpers)

    def pad(self, num):
        return [p for p in self.pads if p.num == num]


def read_footprint(fp, net_name=lambda n: "", placed=True):
    """Part from a (footprint ...) of a board, or of a .kicad_mod (placed=False: origin, angle 0)."""
    props = {str(p[1]): str(p[2]) for p in find(fp, "property") if len(p) > 2}
    for p in find(fp, "fp_text"):
        if len(p) > 2 and str(p[1]) in ("reference", "value"):
            props.setdefault(str(p[1]).capitalize(), str(p[2]))
    at = (first(fp, "at") if placed else None) or [Sym("at"), 0, 0]
    x, y, deg = float(at[1]), float(at[2]), float(at[3]) if len(at) > 3 else 0.0
    part = Part(props.get("Reference", ""), props.get("Value", ""), str(fp[1]) if len(fp) > 1 and not isinstance(fp[1], list) else "",
                "B" if str(_val(fp, "layer", "F.Cu")) == "B.Cu" else "F", x, y, deg)

    part.same_number = str(_val(fp, "duplicate_pad_numbers_are_jumpers", "no")) == "yes"
    part.jumpers = [{str(n) for n in g} for g in (first(fp, "jumper_pad_groups") or [])[1:] if isinstance(g, list)]

    def board(q, turn=deg):
        dx, dy = rot(q[0], q[1], turn)
        return x + dx, y + dy
    for p in find(fp, "pad"):
        lay = [str(v) for v in (first(p, "layers") or [])[1:]]
        if str(p[2]) == "np_thru_hole" or not any(v.endswith(".Cu") for v in lay):
            continue
        pat = first(p, "at")
        cx, cy = board(_xy(pat))
        pdeg = float(pat[3]) if len(pat) > 3 else 0.0       # a board stores the absolute pad angle
        cores = [([(cx + rot(u, v, pdeg)[0], cy + rot(u, v, pdeg)[1]) for u, v in pts], r) for pts, r in pad_cores(p)]
        num = str(p[1]) if not isinstance(p[1], list) else ""
        part.pads.append(Pad(part.ref, num, net_name(first(p, "net")), cores, lay, (cx, cy)))
    for g in fp:
        if not (isinstance(g, list) and g and str(g[0]).startswith("fp_") and str(_val(g, "layer", "")).endswith(".CrtYd")):
            continue
        if g[0] == "fp_circle":
            c, e = _xy(first(g, "center")), _xy(first(g, "end"))
            r = math.dist(c, e)
            part.court += [board((c[0] + r * math.cos(math.pi * k / 16), c[1] + r * math.sin(math.pi * k / 16))) for k in range(32)]
        elif g[0] == "fp_rect":
            (x0, y0), (x1, y1) = _xy(first(g, "start")), _xy(first(g, "end"))
            part.court += [board(q) for q in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
        else:
            part.court += [board(_xy(first(g, k))) for k in ("start", "mid", "end") if first(g, k)] + [board(q) for q in _pts(g)]
    if not part.court:
        part.court, part.court_from = [q for p in part.pads for q in p.extent()], "pads"
    return part


class Board:
    def __init__(self, path):
        t = parse(open(path, encoding="utf-8").read())
        if not (isinstance(t, list) and t and t[0] == "kicad_pcb"):
            raise PlanError(f"{path}: not a .kicad_pcb")
        table = {str(n[1]): str(n[2]) for n in find(t, "net") if len(n) > 2}

        def net_name(e):                    # KiCad <= 9: (net 3 "GND"), KiCad 10: (net "GND")
            if not e or len(e) < 2:
                return ""
            if len(e) > 2:
                return str(e[2])
            return table.get(str(e[1]), str(e[1])) if isinstance(e[1], Sym) else str(e[1])
        self.parts, self.twice, self.pads = {}, set(), []
        for fp in find(t, "footprint"):
            p = read_footprint(fp, net_name)
            if p.ref in self.parts:
                self.twice.add(p.ref)
            self.parts[p.ref] = p
            self.pads += p.pads
        self.copper = []                    # (net, kind, layers or None = all, cores)
        for s in find(t, "segment") + find(t, "arc"):
            q = [_xy(first(s, k)) for k in ("start", "mid", "end") if first(s, k)]
            r = float(_val(s, "width", 0)) / 2
            self.copper.append((net_name(first(s, "net")), "track", (str(_val(s, "layer")),), [([a, b], r) for a, b in zip(q, q[1:])]))
        cu = [str(e[1]) for e in (first(t, "layers") or [])[1:] if isinstance(e, list) and str(e[1]).endswith(".Cu")]
        order = [n for n in ["F.Cu"] + sorted((c for c in cu if c.startswith("In")), key=natural) + ["B.Cu"] if n in cu] or ["F.Cu", "B.Cu"]
        for v in find(t, "via"):
            ends = [str(z) for z in (first(v, "layers") or [None, "F.Cu", "B.Cu"])[1:]]
            i = [order.index(z) for z in ends if z in order] or [0, len(order) - 1]
            self.copper.append((net_name(first(v, "net")), "via", tuple(order[min(i):max(i) + 1]), [([_xy(first(v, "at"))], float(_val(v, "size")) / 2)]))
        for z in find(t, "zone"):
            net = str(_val(z, "net_name", "") or net_name(first(z, "net")))
            for f in find(z, "filled_polygon"):
                pts = _pts(f)
                if len(pts) > 2:
                    self.copper.append((net, "fill", (str(_val(f, "layer", _val(z, "layer", ""))),), [(pts, 0.0)]))

    def islands(self, net, pads):
        """Groups of `pads` joined by the copper of `net` (tracks, vias, fills, other pads) or inside a part (jumper pads)."""
        items = [((None if p.on("F.Cu") and p.on("B.Cu") else tuple(z for z in p.layers if z.endswith(".Cu"))), p.cores, p) for p in self.pads if p.net == net]
        items += [(lay, cores, None) for n, _, lay, cores in self.copper if n == net]
        root = list(range(len(items)))

        def top(i):
            while root[i] != i:
                root[i] = root[root[i]]
                i = root[i]
            return i
        for i in range(len(items)):
            for j in range(i):
                a, b = items[i], items[j]
                if top(i) == top(j):
                    continue
                inside = a[2] and b[2] and a[2].ref == b[2].ref and self.parts[a[2].ref].joins(a[2], b[2])
                if inside or (a[0] is None or b[0] is None or set(a[0]) & set(b[0])) and touch(a[1], b[1]):
                    root[top(i)] = top(j)
        out = {}
        for i, it in enumerate(items):
            if it[2] is not None and any(it[2] is p for p in pads):
                out.setdefault(top(i), []).append(it[2])
        return sorted(out.values(), key=lambda g: (-len(g), natural(g[0].ref + ":" + g[0].num)))

# ---------------------------------------------------------------- plan


def load_plan(path):
    try:
        plan = json.load(open(path, encoding="utf-8"))
    except ValueError as e:
        raise PlanError(f"{path}: {e}")
    if not isinstance(plan, dict) or not isinstance(plan.get("blocks"), dict):
        raise PlanError(f"{path}: no \"blocks\"")
    for name, b in plan["blocks"].items():
        if not isinstance(b.get("parts"), list) or not b["parts"]:
            raise PlanError(f"block {name}: no parts")
        if b.get("anchor") not in b["parts"]:
            raise PlanError(f"block {name}: anchor {b.get('anchor')} is not one of its parts")
        if b.get("status", "proposed") not in STATUS:
            raise PlanError(f"block {name}: status {b['status']!r}, expected one of {', '.join(STATUS)}")
        for net, side in (b.get("ports") or {}).items():
            if side is not None and side not in SIDES:
                raise PlanError(f"block {name}: port {net}: side {side!r}, expected N, E, S, W or null")
        ms = b.get("max_size")
        if ms is not None and not (isinstance(ms, list) and len(ms) == 2 and all(isinstance(v, (int, float)) and v > 0 for v in ms)):
            raise PlanError(f"block {name}: max_size is [width, height] in mm or null")
        sa = b.get("same_as")
        if sa:
            src = plan["blocks"].get(sa.get("block"))
            if not src or src.get("same_as"):
                raise PlanError(f"block {name}: same_as names {sa.get('block')!r}, which is not a block with rules of its own")
            m = sa.get("map") or {}
            if sorted(m) != sorted(b["parts"]) or sorted(m.values()) != sorted(src["parts"]):
                raise PlanError(f"block {name}: same_as map does not pair every part with one part of {sa['block']}")
        for kind, rules in (b.get("rules") or {}).items():
            _rules_ok(kind, rules, f"block {name}")
    _rules_ok("apart", plan.get("apart") or [], "plan")
    return plan


def _rules_ok(kind, rules, where):
    if kind not in ("near", "apart"):
        raise PlanError(f"{where}: unknown rule list {kind!r}")
    for r in rules:
        for k in ("a", "b"):
            v = r.get(k)
            if not isinstance(v, str) or ":" not in v or (kind == "near" and v.startswith("net:")):
                raise PlanError(f"{where}: {kind} rule needs {k} = \"<ref>:<pad>\"" + (" or \"net:<name>\"" if kind == "apart" else "") + f", got {v!r}")
        if r.get("limit") is not None and not isinstance(r["limit"], (int, float)):
            raise PlanError(f"{where}: {kind} {r['a']} - {r['b']}: limit {r['limit']!r} is not a number")


def in_two_blocks(plan):
    where = {}
    for name, b in plan["blocks"].items():
        for ref in b["parts"]:
            where.setdefault(ref, []).append(name)
    return {r: n for r, n in sorted(where.items(), key=lambda t: natural(t[0])) if len(n) > 1}


def no_source(rules):
    return [r for k in ("near", "apart") for r in rules.get(k, []) if r.get("class", "hard") == "hard" and not str(r.get("source") or "").strip()]


def effective(plan, name, net_of):
    """(rules, ports, rails, max_size) of a block; a same_as block takes them from its source.
    net_of(ref, pad) gives the net of a pad (to translate the ports of the source)."""
    b = plan["blocks"][name]
    sa = b.get("same_as")
    rules = {k: list((b.get("rules") or {}).get(k) or []) for k in ("near", "apart")}
    if not sa:
        return rules, dict(b.get("ports") or {}), list(b.get("rails") or []), b.get("max_size")
    src = plan["blocks"][sa["block"]]
    back = {v: k for k, v in sa["map"].items()}
    swap = {"E": "W", "W": "E"} if sa.get("mirror") else {}

    def pads_on(net):
        return [(r, n) for r in src["parts"] for n in net_of(r, None) if net_of(r, n) == net]

    def own_net(net):
        nets = {net_of(back[r], n) for r, n in pads_on(net)}
        return nets.pop() if len(nets) == 1 else None

    def end(v):
        if v.startswith("net:"):
            n = own_net(v[4:])
            return "net:" + (n if n else v[4:])
        ref, pad = v.split(":", 1)
        return f"{back.get(ref, ref)}:{pad}"
    for k in ("near", "apart"):
        rules[k] = [dict(r, a=end(r["a"]), b=end(r["b"])) for r in (src.get("rules") or {}).get(k) or []] + rules[k]
    ports = {}
    for net, side in (src.get("ports") or {}).items():
        n = own_net(net)
        ports[n if n else net] = swap.get(side, side)
    for net, side in (b.get("ports") or {}).items():        # the block's own entries win
        if side is not None or net not in ports:
            ports[net] = side
    return rules, ports, list(b.get("rails") or src.get("rails") or []), b.get("max_size") or src.get("max_size")

# ---------------------------------------------------------------- check


def _find_pads(board, end, refs=None):
    """(pads, problem) of "ref:pad" or "net:name" (refs limits a net to the block's parts)."""
    if end.startswith("net:"):
        pads = [p for p in board.pads if p.net == end[4:] and (refs is None or p.ref in refs)]
        return pads, None if pads else f"no pad on net {end[4:]}"
    ref, num = end.split(":", 1)
    if ref not in board.parts:
        return [], f"part {ref} is not on the board"
    pads = board.parts[ref].pad(num)
    return pads, None if pads else f"{ref} has no copper pad {num}"


def _measure(board, kind, r, refs=None):
    lim = r.get("limit")
    what = f"{r['a']} - {r['b']}"
    pa, ea = _find_pads(board, r["a"], refs)
    pb, eb = _find_pads(board, r["b"], refs)
    sign = "<=" if kind == "near" else ">="
    want = f"{sign} {lim:g}" if lim is not None else f"{sign} ?"
    if ea or eb:
        return dict(status="FAIL", check=kind, what=what, value=None, limit=want, note=ea or eb)
    pairs = [(gap(p.cores, q.cores), i, j) for i, p in enumerate(pa) for j, q in enumerate(pb) if p is not q]
    if not pairs:
        return dict(status="FAIL", check=kind, what=what, value=None, limit=want, note="both ends are the same pad")
    d, i, j = min(pairs)
    p, q = pa[i], pb[j]
    note = str(r.get("source") or "")
    if not any(p.on(z) and q.on(z) for z in ("F.Cu", "B.Cu")):
        note = "opposite sides of the board, distance in the plane only; " + note
    if r in no_source({kind: [r]}):
        note = "HARD RULE WITHOUT SOURCE" + ("; " + note if note else "")
    if r["a"].startswith("net:") or r["b"].startswith("net:"):
        what += f" ({p.ref}:{p.num} - {q.ref}:{q.num})"
    if lim is None:
        st = "OPEN"
        note = "limit not set; " + note
    else:
        st = "PASS" if (d <= lim + EPS if kind == "near" else d >= lim - EPS) else "FAIL"
    return dict(status=st, check=kind, what=what, value=round(d, 3), limit=want, note=note.strip("; "))


def check_block(board, plan, name):
    b, rows = plan["blocks"][name], []

    def add(status, check, what, value=None, limit="", note=""):
        rows.append(dict(status=status, check=check, what=what, value=value, limit=limit, note=note))
    refs = set(b["parts"])
    double = in_two_blocks(plan)
    for r in sorted(refs, key=natural):
        if r in double:
            add("FAIL", "part", r, note="in two blocks: " + ", ".join(double[r]))
        if r not in board.parts:
            add("FAIL", "part", r, note="not on the board")
        elif r in board.twice:
            add("FAIL", "part", r, note="on the board twice")
    have = [board.parts[r] for r in sorted(refs, key=natural) if r in board.parts]
    if not have:
        return rows
    if not any(x["check"] == "part" for x in rows):
        add("PASS", "part", f"{len(have)} parts on the board, each in one block")

    def net_of(ref, num):
        p = board.parts.get(ref)
        if num is None:
            return [q.num for q in p.pads] if p else []
        q = p.pad(num) if p else []
        return q[0].net if q else None
    rules, ports, rails, size = effective(plan, name, net_of)
    for kind in ("near", "apart"):
        rows += [_measure(board, kind, r, refs) for r in rules[kind]]
    if not rules["near"] and not rules["apart"]:
        add("OPEN", "near", "no distance rule in the plan", note="nothing was measured")

    # block frame: undo the turn of the block since the plan was written
    anchor, turn = board.parts.get(b["anchor"]), 0.0
    if b.get("anchor_rot") is not None and anchor:
        turn = anchor.deg - float(b["anchor_rot"])

    def frame(q):
        return rot(q[0], q[1], -turn) if turn % 360 else q
    court = [frame(q) for p in have for q in p.court]
    x0, x1 = min(q[0] for q in court), max(q[0] for q in court)
    y0, y1 = min(q[1] for q in court), max(q[1] for q in court)
    w, h = x1 - x0, y1 - y0
    from_pads = [p.ref for p in have if p.court_from == "pads"]
    note = "no courtyard, pads used: " + ", ".join(from_pads) if from_pads else ""
    dims = f"{w:.2f} x {h:.2f}"
    if size:
        add("PASS" if w <= size[0] + 1e-3 and h <= size[1] + 1e-3 else "FAIL", "size", "courtyards", dims, f"<= {size[0]:g} x {size[1]:g}", note)
    else:
        add("OPEN", "size", "courtyards", dims, "", "max_size not set" + ("; " + note if note else ""))

    mine = [p for q in have for p in q.pads]
    for net in sorted(ports, key=natural):
        side, pads = ports[net], [p for p in mine if p.net == net]
        if not pads:
            add("FAIL", "port", net, limit=str(side or "?"), note="no pad of the block is on this net")
            continue
        if side is None:
            add("OPEN", "port", net, limit="?", note="side not set")
            continue
        lines = [(frame(a), frame(b)) for n, k, _, cores in board.copper if n == net and k == "track" for (a, b), _ in cores]
        out = {z for z, (a, b) in dict(N=((x0, y0), (x1, y0)), E=((x1, y0), (x1, y1)), S=((x0, y1), (x1, y1)), W=((x0, y0), (x0, y1))).items()
               if any(_cross(a, b, c, d) for c, d in lines if c != d)}

        def depth(q):
            return {k: max(0.0, v) for k, v in dict(W=q[0] - x0, E=x1 - q[0], N=q[1] - y0, S=y1 - q[1]).items()}
        ends = [(depth(frame(q)), f"{p.ref}:{p.num}") for p in pads for q in p.extent()]
        tracks = [(depth(q), "its track") for c in lines for q in c if x0 <= q[0] <= x1 and y0 <= q[1] <= y1]
        ends += tracks
        d, who = min(ends, key=lambda t: t[0][side])
        near = min(SIDES, key=lambda k: d[k])
        if side in out:
            add("PASS", "port", net, 0.0, side, "a track crosses this side")
        elif d[side] <= PORT_DEPTH or not out and not tracks and d[side] <= d[near] + EPS:
            add("PASS", "port", net, round(d[side], 2), side, who)
        else:
            why = f"the net leaves through {', '.join(sorted(out))}" if out else "the track stops inside the block" if tracks else f"it faces {near}"
            add("FAIL", "port", net, round(d[side], 2), side, f"closest: {who}; {why}")

    skip = set(ports) | set(rails) | {""}
    inner = sorted({p.net for p in mine if sum(1 for q in mine if q.net == p.net) > 1} - skip, key=natural)
    leaving = [n for n in inner if any(p.net == n and p.ref not in refs for p in board.pads)]
    for n in leaving:
        add("OPEN", "routed", n, note="leaves the block but is neither a port nor a rail in the plan: " +
            ", ".join(sorted({p.ref for p in board.pads if p.net == n and p.ref not in refs}, key=natural)[:6]))
    inner = [n for n in inner if n not in leaving]
    nets = {p.net for p in mine if p.net}
    # copper of the block = copper on one of its inner nets, or a track or via that touches one of its pads
    copper = any(n in inner for n, *_ in board.copper) or any(
        n in nets and k != "fill" and any(p.net == n and (any(p.on(z) for z in lay)) and touch(c, p.cores) for p in mine) for n, k, lay, c in board.copper)
    for n in inner:
        if not copper:
            continue
        g = board.islands(n, [p for p in mine if p.net == n])
        if len(g) == 1:
            add("PASS", "routed", n, note=f"{len(g[0])} pads joined")
        else:
            add("FAIL", "routed", n, note=f"{len(g)} separate pieces: " + " | ".join(" ".join(f"{p.ref}:{p.num}" for p in q[:4]) for q in g[:4]))
    if inner and not copper:
        add("NOT ROUTED", "routed", f"{len(inner)} inner nets", note="no copper at this block yet: placement checked only")
    return rows


def verdict(rows):
    st = {r["status"] for r in rows}
    return "FAIL" if "FAIL" in st else "NOT ROUTED" if "NOT ROUTED" in st else "OPEN" if "OPEN" in st or not rows else "PASS"


def check(board, plan, names=None):
    out = {}
    for name in names or list(plan["blocks"]):
        if name not in plan["blocks"]:
            raise PlanError(f"no block {name} in the plan; it has: {', '.join(plan['blocks'])}")
        out[name] = check_block(board, plan, name)
    if not names and plan.get("apart"):
        out["(between blocks)"] = [_measure(board, "apart", r) for r in plan["apart"]]
    return out


def show(result, plan, board=None):
    for name, rows in result.items():
        b = plan["blocks"].get(name)
        print(f"\n== {name}: {verdict(rows)}" + (f"   ({b.get('status', 'proposed')}, anchor {b['anchor']}, {len(b['parts'])} parts)" if b else ""))
        for r in rows:
            v = "-" if r["value"] is None else f"{r['value']:.2f}" if isinstance(r["value"], float) else str(r["value"])
            print(f"  {r['status']:<10} {r['check']:<6} {r['what']:<34} {v:>13} {r['limit']:<14} {r['note']}".rstrip())
    n = {s: sum(r["status"] == s for rows in result.values() for r in rows) for s in ("PASS", "FAIL", "OPEN", "NOT ROUTED")}
    print("\n" + ", ".join(f"{v} {k}" for k, v in n.items()))
    if board:
        loose = sorted((r for r, p in board.parts.items() if p.pads and not any(r in b["parts"] for b in plan["blocks"].values())), key=natural)
        if loose:
            print(f"{len(loose)} parts on the board are in no block and were not checked: {' '.join(loose)}")
    print(NOT_CHECKED)

# ---------------------------------------------------------------- self-test


def _t_part(ref, x, y, deg, pads, side="F", half=1.5):
    """pads: (num, x, y, w, h, net[, shape])"""
    out = [f'(footprint "lib:{ref}" (layer "{side}.Cu") (at {x} {y} {deg}) (property "Reference" "{ref}") (property "Value" "v")',
           f'(fp_rect (start {-half} {-half / 2}) (end {half} {half / 2}) (layer "{side}.CrtYd"))']
    for num, px, py, w, h, net, *sh in pads:
        out.append(f'(pad "{num}" smd {sh[0] if sh else "rect"} (at {px} {py} {deg}) (size {w} {h}) (layers "{side}.Cu") (net "{net}"))')
    return " ".join(out) + ")"


def _t_board(path, c1=(3.0, 0.0, 90), track=True, r1_side="F", extra="", u1=None):
    parts = [u1 or _t_part("U1", 0, 0, 0, [("1", 1.0, 0, 0.4, 0.4, "VCC"), ("2", -1.0, 0, 0.4, 0.4, "SIG"), ("3", 0, 0.4, 0.3, 0.3, "FB")]),
             _t_part("C1", *c1, [("1", -0.8, 0, 0.8, 0.4, "VCC"), ("2", 0.8, 0, 0.8, 0.4, "GND")]),
             _t_part("R1", 0, 3, 0, [("1", -0.8, 0, 0.8, 0.8, "FB", "circle"), ("2", 0.8, 0, 0.8, 0.8, "GND")], r1_side), extra]
    if track:
        parts.append('(segment (start 0 0.4) (end 0 2) (width 0.2) (layer "F.Cu") (net "FB"))'
                     '(segment (start 0 2) (end -0.8 3) (width 0.2) (layer "F.Cu") (net "FB"))')
    with open(path, "w") as f:
        f.write('(kicad_pcb (version 20260101) (layers (0 "F.Cu" signal) (2 "B.Cu" signal)) ' + " ".join(parts) + ")")
    return Board(path)


def self_test():
    import copy
    import tempfile
    tmp = tempfile.mkdtemp()
    pcb = os.path.join(tmp, "t.kicad_pcb")
    plan = {"blocks": {"A": {"status": "confirmed", "anchor": "U1", "parts": ["U1", "C1", "R1"], "max_size": [8, 8],
                             "ports": {"SIG": "W"}, "rails": ["VCC", "GND"],
                             "rules": {"near": [{"a": "C1:1", "b": "U1:1", "limit": 1.7, "class": "hard", "source": "test"}],
                                       "apart": [{"a": "net:FB", "b": "C1:1", "limit": 1.0, "source": "test"}]}}}}

    def run(p=plan, **kw):
        path = os.path.join(tmp, "p.json")
        json.dump(p, open(path, "w"))
        q = load_plan(path)
        return check(_t_board(pcb, **kw), q, ["A"])["A"]

    def row(rows, kind, text=""):
        return next(r for r in rows if r["check"] == kind and text in r["what"])
    # C1 at (3, 0) turned by 90: pad 1 is at (3, 0.8), 0.4 wide and 0.8 high. Gap to U1:1 (edge at x 1.2, y 0.2): dx 1.6, dy 0.2.
    ok = run()
    assert verdict(ok) == "PASS", ok
    assert abs(row(ok, "near")["value"] - math.hypot(1.6, 0.2)) < 2e-3, row(ok, "near")
    # planted: over the limit only because the part is turned (at 0 degrees the same position gives 0.6 mm)
    assert abs(row(run(c1=(3.0, 0.0, 0)), "near")["value"] - 0.6) < 2e-3
    p = copy.deepcopy(plan)
    p["blocks"]["A"]["rules"]["near"][0]["limit"] = 1.0
    assert verdict(run(p, c1=(3.0, 0.0, 0))) == "PASS" and row(run(p), "near")["status"] == "FAIL"
    # exact round shapes, 45 degrees, apart
    disc, sq = [([(0.0, 0.0)], 0.5)], [([rot(x, y, 45) for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1))], 0.0)]
    assert abs(gap(disc, [([(x + 3, y) for x, y in sq[0][0]], 0.0)]) - (3 - math.sqrt(2) - 0.5)) < 1e-9 and gap(disc, sq) == 0
    p = copy.deepcopy(plan)
    p["blocks"]["A"]["rules"]["apart"][0]["limit"] = 4.0
    assert row(run(p), "apart")["status"] == "FAIL"
    # planted: missing pad, missing part, part in two blocks, wrong port side, unknown net at a port
    for change, kind, word in (
            (lambda b: b["rules"]["near"][0].update(b="U1:9"), "near", "no copper pad 9"),
            (lambda b: b["parts"].append("C9"), "part", "not on the board"),
            (lambda b: b["ports"].update(SIG="E"), "port", "faces W"),
            (lambda b: b["ports"].update(NOPE="E"), "port", "no pad of the block"),
            (lambda b: b.update(max_size=[3, 3]), "size", "")):
        p = copy.deepcopy(plan)
        change(p["blocks"]["A"])
        bad = [r for r in run(p) if r["status"] == "FAIL"]
        assert [r["check"] for r in bad] == [kind] and word in bad[0]["note"], (kind, bad)
    p = copy.deepcopy(plan)
    p["blocks"]["B"] = {"anchor": "C1", "parts": ["C1"]}
    assert any(r["status"] == "FAIL" and "in two blocks" in r["note"] for r in run(p))
    # planted: unrouted inner net (copper elsewhere at the block), and no copper at all
    gnd = '(segment (start 1 0) (end 2 0) (width 0.2) (layer "F.Cu") (net "VCC"))'
    assert row(run(track=False, extra=gnd), "routed")["status"] == "FAIL"
    assert verdict(run(track=False)) == "NOT ROUTED"
    # planted: the track ends on the top while the part sits on the bottom; a via repairs it
    assert row(run(r1_side="B"), "routed")["status"] == "FAIL"
    via = '(via (at -0.8 3) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "FB"))'
    assert row(run(r1_side="B", extra=via), "routed")["status"] == "PASS"
    # a second pad 3 far from the first: open, unless the footprint says that equal numbers are joined in the part
    leg = _t_part("U1", 0, 0, 0, [("1", 1.0, 0, 0.4, 0.4, "VCC"), ("2", -1.0, 0, 0.4, 0.4, "SIG"), ("3", 0, 0.4, 0.3, 0.3, "FB"),
                                  ("3", 0, -0.4, 0.3, 0.3, "FB")])
    two = leg.replace('"3" smd rect (at 0 -0.4', '"4" smd rect (at 0 -0.4')
    for text, want in ((leg, "FAIL"), (leg[:-1] + " (duplicate_pad_numbers_are_jumpers yes))", "PASS"),
                       (two[:-1] + ' (jumper_pad_groups ("3" "4")))', "PASS")):
        assert row(run(u1=text), "routed")["status"] == want, (want, text)
    # limit, side and rules not set are OPEN, never PASS; a hard rule without a source is named
    p = copy.deepcopy(plan)
    p["blocks"]["A"]["rules"] = {"near": [{"a": "C1:1", "b": "U1:1", "limit": None}]}
    r = run(p)
    assert verdict(r) == "OPEN" and "WITHOUT SOURCE" in row(r, "near")["note"]
    p["blocks"]["A"]["rules"] = {}
    assert verdict(run(p)) == "OPEN"
    # a track that leaves through the east: E holds, N is close enough, S does not
    east = '(segment (start -1 0) (end 9 -0.9) (width 0.2) (layer "F.Cu") (net "SIG"))'
    for side, want in (("E", "PASS"), ("N", "PASS"), ("S", "FAIL")):
        p = copy.deepcopy(plan)
        p["blocks"]["A"]["ports"] = {"SIG": side}
        assert row(run(p, extra=east), "port")["status"] == want, (side, row(run(p, extra=east), "port"))
    # sides turn with the block when anchor_rot is given: the block turned by 180 has SIG in the east
    p = copy.deepcopy(plan)
    p["blocks"]["A"].update(anchor_rot=180, ports={"SIG": "E"})
    assert row(run(p), "port")["status"] == "PASS"
    p["blocks"]["A"].update(anchor_rot=0)
    assert row(run(p), "port")["status"] == "FAIL"
    # same_as: the rules reach the copy through the map
    p = copy.deepcopy(plan)
    p["blocks"]["A2"] = {"anchor": "U2", "parts": ["U2", "C2", "R2"], "same_as": {"block": "A", "map": {"U2": "U1", "C2": "C1", "R2": "R1"}, "mirror": True}}
    two = " ".join([_t_part("U2", 20, 0, 0, [("1", 1.0, 0, 0.4, 0.4, "VCC"), ("2", -1.0, 0, 0.4, 0.4, "SIG2"), ("3", 0, 0.4, 0.3, 0.3, "FB2")]),
                    _t_part("C2", 29, 0, 0, [("1", -0.8, 0, 0.8, 0.4, "VCC"), ("2", 0.8, 0, 0.8, 0.4, "GND")]),
                    _t_part("R2", 20, 3, 0, [("1", -0.8, 0, 0.8, 0.8, "FB2"), ("2", 0.8, 0, 0.8, 0.8, "GND")])])
    path = os.path.join(tmp, "p2.json")
    json.dump(p, open(path, "w"))
    r = check(_t_board(pcb, extra=two), load_plan(path))["A2"]
    assert row(r, "near", "C2:1")["status"] == "FAIL" and row(r, "port", "SIG2")["limit"] == "E", r
    # a broken plan is refused
    p["blocks"]["A"]["ports"]["SIG"] = "left"
    json.dump(p, open(path, "w"))
    try:
        load_plan(path)
        raise AssertionError("bad side accepted")
    except PlanError:
        pass
    print("self-test ok")


def main():
    ap = argparse.ArgumentParser(description="Check blocks on a board against the block plan (see the header).")
    ap.add_argument("plan", nargs="?")
    ap.add_argument("board", nargs="?")
    ap.add_argument("blocks", nargs="*")
    ap.add_argument("--json", metavar="OUT")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if not (a.plan and a.board):
        ap.error("plan and board are needed")
    try:
        plan = load_plan(a.plan)
        board = Board(a.board)
        res = check(board, plan, a.blocks)
    except (PlanError, OSError) as e:
        print(f"block_check: {e}", file=sys.stderr)
        sys.exit(2)
    show(res, plan, None if a.blocks else board)
    if a.json:
        json.dump({n: dict(verdict=verdict(r), rows=r) for n, r in res.items()}, open(a.json, "w"), indent=1)
    v = {verdict(r) for r in res.values()}
    sys.exit(1 if "FAIL" in v else 0 if v == {"PASS"} else 3)


if __name__ == "__main__":
    main()
