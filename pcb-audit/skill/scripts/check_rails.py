#!/usr/bin/env python3
"""Rail check: output voltage (or trip voltage) recomputed from the divider actually in the netlist,
worst case over every tolerance corner, against an expectation written from the datasheet.

  python3 scripts/check_rails.py build/net.kicad_net [--expect docs/rails-expect.json] [--discover]
        [--findings OUT.json] [--waivers hardware/waivers.txt ...] [--margin-pct 10]
        [--res-refs REGEX] [--corrupt] [--json] [--self-test]
  python3 scripts/check_rails.py --values [--expect docs/rails-expect.json] [--corrupt] ...

--values is for gates 2 and 3, before a netlist exists: each check carries its planned divider as
"rt": "68k", "rb": "15k" (series parts "68k+1k"), and ic, fb_pin and out_net may be left out. With a
netlist rt and rb are ignored: what is wired counts. A check that leaves its window also prints the
Rt/Rb ratios that would fit at its tolerance, or "none".

docs/rails-expect.json, written by the designer from docs/parts/ (never from the schematic):
  {"version": 1, "gnd_nets": "^(GND|AGND|PGND)$",
   "checks": [{"id": "U3-vout", "kind": "feedback", "ic": "U3", "fb_pin": "3", "out_net": "3V3",
               "vref_v": {"min": 0.788, "typ": 0.8, "max": 0.812},
               "vref_source": "docs/parts/<mpn>.md p.6, EC table, V_FB",
               "expect_v": {"min": 3.201, "typ": 3.3, "max": 3.399},
               "expect_source": "docs/requirements.md R-07 (3.3 V +-3 %)",
               "r_tol_pct": 1.0, "ifb_ua": {"min": -0.1, "max": 0.1}}]}
kind feedback   Vout = Vref (1 + Rt/Rb) + I_in Rt        I_in positive INTO the FB pin
kind adjust3    Vout = Vref (1 + Rb/Rt) + I_adj Rb       LM317 style: Rt = OUT-ADJ, Rb = ADJ-ground,
                                                         I_adj positive OUT of the ADJ pin into the node
kind threshold  Vtrip = Vth (1 + Rt/Rb)                  EN/UVLO/reset divider: vref_v is the pin's
                                                         threshold, expect_v the rail's trip window.
                For trip and release: "vref_v": {"rising": {...}, "falling": {...}}, expect_v likewise
load_reg_pct    {"min": 0, "max": 2.4}, or 1.5 for +-, with load_reg_source (page): change of Vout over load,
                light load included, that V_FB does not contain; widens a regulator's worst case
A string of three or more resistors with pins of the same IC at its inner nodes (one divider for under- and
over-voltage) is followed through those pins if they are inputs; pins of other parts: "taps": ["U4.2"].
Rt = resistors from the pin's net (mid) to out_net, Rb = resistors from mid to a ground net; several
per side are parallel, chains through pass-through nodes (two resistor pins, nothing else) are in
series. Tolerance per resistor from its Tolerance property or value text ("82k 0.1%"), else the check's r_tol_pct (default 1.0).
All corners (Vref min/max, each resistor -/+, I_in min/max) are evaluated: min and max are exact.
Findings (gate 4, with --values gate 2; schema findings/1 with --findings):
  RAIL-VOUT        blocker  nominal (Vref typ, nominal R) outside expect_v
  RAIL-BORDER      major    nominal inside, worst case outside
  RAIL-MARGIN      note     worst case inside, closer to a limit than --margin-pct of the window
  RAIL-NODIV       blocker  no Rt or no Rb at the declared pin (fail closed), or the pin is not there
  RAIL-DNP         major    a resistor of an arm is DNP (computed without it)
  RAIL-EXTRA       major    another resistor path at the node, to a net that is neither out nor ground
  RAIL-ONEWAY      note     a threshold with one direction only: trip or release is not checked
  RAIL-SOURCE      major    vref_source (or load_reg_source) without a page (p.6 / page 6) or expect_source without a page
                            or requirement ID (R-07)
  RAIL-IMPLAUSIBLE blocker  computed voltage below 0.3 V or above 100 V, or for a window outside these
                            below a third or above three times of it (an input error is likely)
  RAIL-UNVERIFIED  minor    --discover: a divider at a FB/VFB/ADJ pin that no check declares
--corrupt doubles the first Rt resistor of the first check in memory: the check must then fail
(exit 0 "corruption detected", exit 1 "verifier blind"). Discovery needs pin names (pinfunction)
in the netlist; kicad-cli and pcb_nets.py --write-net write them. Dividers at pins with other names (EN,
SENSE, SET ...) are no finding but listed, as is what was taken as ground and as a resistor.
Exit 0 no blocker/major (waived ones excluded), 1 otherwise, 2 input error (expectation file
invalid, value not parseable, min > max). The divider rules of --discover follow kicad-happy's
detect_voltage_dividers (MIT); the anchored detection, tolerance corners, source
rule and coverage list are this skill's. The name-based Vref guess of kicad-happy is not used:
it picks the Vref that confirms the rail name and so cannot fail.
"""
import copy
import itertools
import json
import math
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from audit_netlist import load_detail, rval  # noqa: E402

DEF_GND = r"^(A|D|P|S)?(GND|VSS)\w*$|^0V$"
DEF_RES = r"^R\d+$"
FB_FUNC = re.compile(r"(^|[^A-Z])(V?FB\d*|ADJ|COMP)([^A-Z]|$)", re.I)
PAGE = re.compile(r"\b(p|pp|page|s)\.?\s*\d+", re.I)
REQ = re.compile(r"\b[A-Z][A-Z0-9]*-\d+\b")
DRIVES = ("output", "power_out", "power_in", "bidirectional", "tri_state", "open_collector", "open_emitter")
KINDS = ("feedback", "adjust3", "threshold")
SEV = {"RAIL-VOUT": "blocker", "RAIL-BORDER": "major", "RAIL-MARGIN": "note", "RAIL-NODIV": "blocker",
       "RAIL-DNP": "major", "RAIL-EXTRA": "major", "RAIL-SOURCE": "major", "RAIL-IMPLAUSIBLE": "blocker",
       "RAIL-UNVERIFIED": "minor", "RAIL-ONEWAY": "note"}


class InputError(ValueError):
    pass


def short(net):
    return (net or "").split("/")[-1]


def tol_of(comp, default):
    t = comp["props"].get("Tolerance") or comp["props"].get("tolerance") or ""
    for text, where in ((t, "part"), (comp["value"], "value")):
        m = re.search(r"(\d+(?:[.,]\d+)?)\s*%", text)
        if m:
            return float(m.group(1).replace(",", ".")), where
    return default, "check"


class Net:
    """Netlist view: resistors (two pins) by net, pass-through nodes, pin functions."""

    def __init__(self, comps, res_refs=DEF_RES):
        self.comps = comps
        rr = re.compile(res_refs)
        self.res = {r for r, c in comps.items() if rr.match(r) and len(c["pins"]) == 2}
        self.by_net = {}
        for r, c in comps.items():
            for p, i in c["pins"].items():
                self.by_net.setdefault(short(i["net"]), []).append((r, p))

    def ohms(self, r):
        v = self.comps[r]["value"]
        try:
            return rval(v)
        except ValueError:
            raise InputError(f"{r} value '{v}' is not a resistance") from None

    def other(self, r, net):
        nets = [short(i["net"]) for i in self.comps[r]["pins"].values()]
        return nets[1] if nets[0] == net else nets[0]

    def passthrough(self, net):
        members = self.by_net.get(net, [])
        return len(members) == 2 and all(r in self.res for r, _ in members)

    def chains(self, mid):
        """[(end net, [resistor refs in series])] for every resistor leaving mid."""
        out = []
        for r, _ in self.by_net.get(mid, []):
            if r not in self.res:
                continue
            chain, prev, node = [r], mid, self.other(r, mid)
            while self.passthrough(node) and node != mid:
                nxt = [x for x, _ in self.by_net[node] if x not in chain]
                if not nxt:
                    break
                prev, node = node, self.other(nxt[0], node)
                chain.append(nxt[0])
            if node != mid:
                out.append((node, chain))
        return out

    def string(self, mid, ic, taps, stop):
        """({end net: chain}, [tap pins]) when mid sits in one string of resistors whose other inner nodes hold
        only sensing pins of the same IC or declared taps (capacitors aside); else (None, []). stop(net): a rail."""
        def members(node):
            here = [(r, p) for r, p in self.by_net.get(node, []) if not (re.match(r"C\d", r) and len(self.comps[r]["pins"]) == 2)]
            return [r for r, _ in here if r in self.res], [(r, p) for r, p in here if r not in self.res]

        def senses(r, p):
            return f"{r}.{p}" in taps or (r == ic and self.comps[r]["pins"][p].get("type", "") not in DRIVES)
        arms, seen = {}, []
        if len(members(mid)[0]) != 2:
            return None, []                    # a third resistor at the pin: something is injected there
        for r in members(mid)[0]:
            chain, node = [r], self.other(r, mid)
            while node != mid and not stop(node):
                rs, pins = members(node)
                if len(rs) != 2 or not all(senses(*p) for p in pins):
                    break
                seen += [f"{a}.{b}" for a, b in pins]
                nxt = next((x for x in rs if x not in chain), None)
                if nxt is None:
                    break
                chain.append(nxt)
                node = self.other(nxt, node)
            arms[node] = chain
        return (arms, sorted(set(seen))) if seen and len(arms) == 2 else (None, [])


def planned(checks):
    """(checks, comps): the checks' own rt/rb as a netlist, so that evaluate() needs no second formula."""
    out, comps = [], {}
    for i, c in enumerate(checks):
        for k in ("id", "rt", "rb"):
            if not c.get(k):
                raise InputError(f"check {i + 1}: '{k}' missing (--values needs the planned divider)")
        c = {"ic": c["id"], "fb_pin": "FB", "out_net": f"out{i}", **c}
        ic = comps.setdefault(str(c["ic"]), {"value": "", "props": {}, "dnp": False, "pins": {}})
        if str(c["fb_pin"]) in ic["pins"]:
            raise InputError(f"{c['id']}: {c['ic']} pin {c['fb_pin']} has two checks")
        ic["pins"][str(c["fb_pin"])] = {"net": f"mid{i}", "func": ""}
        ic["pins"].update({f"out#{i}": {"net": c["out_net"], "func": ""}, "gnd#": {"net": "GND", "func": ""}})
        for arm, end in (("Rt", c["out_net"]), ("Rb", "GND")):
            parts, node = str(c[arm.lower()]).split("+"), f"mid{i}"
            for k, val in enumerate(parts, 1):
                nxt = end if k == len(parts) else f"{arm}{i}-{k}"
                comps[f"{arm}{k}@{c['id']}"] = {"value": val.strip(), "props": {}, "dnp": False, "pins": {
                    "1": {"net": node, "func": ""}, "2": {"net": nxt, "func": ""}}}
                node = nxt
        out.append(c)
    return out, comps


def ratio_that_fits(spec, tol_pct):
    """(lowest, highest) Rt/Rb whose worst case stays in the window, FB current left out; None if none does."""
    (v_lo, _, v_hi), (e_lo, _, e_hi), t = spec["vref"], spec["expect"], tol_pct / 100
    v_lo, v_hi = v_lo * (1 + spec["reg"][0] / 100), v_hi * (1 + spec["reg"][1] / 100)
    lo, hi = (e_lo / v_lo - 1) * (1 + t) / (1 - t), (e_hi / v_hi - 1) * (1 - t) / (1 + t)
    return (lo, hi) if 0 < lo <= hi else None


def window(d, what):
    if not isinstance(d, dict) or "min" not in d or "max" not in d:
        raise InputError(f"{what} needs min and max")
    lo, hi = float(d["min"]), float(d["max"])
    typ = float(d.get("typ", (lo + hi) / 2))
    if lo > hi or not lo <= typ <= hi:
        raise InputError(f"{what}: min {lo} <= typ {typ} <= max {hi} does not hold")
    return lo, typ, hi


WAYS = ("rising", "falling")


def directions(c):
    """A check whose vref_v and expect_v hold rising and falling windows, as one check per direction."""
    both = [isinstance(c.get(k), dict) and any(w in c[k] for w in WAYS) for k in ("vref_v", "expect_v")]
    if not any(both):
        return [c]
    if not all(both) or c.get("kind") != "threshold" or any(w not in c[k] for k in ("vref_v", "expect_v") for w in WAYS):
        raise InputError(f"check {c.get('id')}: rising and falling need kind threshold and both words in vref_v and expect_v")
    if window(c["vref_v"]["falling"], "falling")[1] >= window(c["vref_v"]["rising"], "rising")[1]:
        raise InputError(f"check {c.get('id')}: the falling threshold is not below the rising one")
    return [{**c, "id": f"{c['id']} {w}", "vref_v": c["vref_v"][w], "expect_v": c["expect_v"][w], "way": w} for w in WAYS]


def parse_check(c, i):
    for k in ("id", "ic", "fb_pin", "out_net", "vref_v", "expect_v"):
        if k not in c:
            raise InputError(f"check {i + 1}: '{k}' missing")
    kind = c.get("kind", "feedback")
    if kind not in KINDS:
        raise InputError(f"check {c['id']}: kind '{kind}' not one of {', '.join(KINDS)}")
    out = {"id": str(c["id"]), "kind": kind, "ic": str(c["ic"]), "pin": str(c["fb_pin"]),
           "out_net": short(str(c["out_net"])), "vref": window(c["vref_v"], f"{c['id']} vref_v"),
           "expect": window(c["expect_v"], f"{c['id']} expect_v"), "vref_source": str(c.get("vref_source", "")),
           "expect_source": str(c.get("expect_source", "")), "r_tol": float(c.get("r_tol_pct", 1.0)), "i": (0.0, 0.0),
           "reg": (0.0, 0.0), "reg_source": str(c.get("load_reg_source", "")), "way": c.get("way", ""),
           "taps": [str(t).replace(":", ".") for t in c.get("taps", [])]}
    if "load_reg_pct" in c:
        x = c["load_reg_pct"]
        if kind == "threshold":
            raise InputError(f"{c['id']}: load_reg_pct belongs to a regulator output, not to a threshold")
        out["reg"] = (-abs(float(x)), abs(float(x))) if isinstance(x, (int, float)) else window(x, f"{c['id']} load_reg_pct")[::2]
    if out["r_tol"] < 0:
        raise InputError(f"{c['id']}: r_tol_pct < 0")
    if "ifb_ua" in c:
        lo, _, hi = window(c["ifb_ua"], f"{c['id']} ifb_ua")
        out["i"] = (lo * 1e-6, hi * 1e-6)
    return out


def formula(kind, vref, rt, rb, i):
    if kind == "adjust3":
        return vref * (1 + rb / rt) + i * rb
    return vref * (1 + rt / rb) + (i * rt if kind == "feedback" else 0.0)


def parallel(vals):
    return 1.0 / sum(1.0 / v for v in vals)


def arm_value(chains, ohm):
    """Parallel of series chains; ohm maps ref -> ohms."""
    return parallel([sum(ohm[r] for r in ch) for ch in chains])


def evaluate(spec, net, gnd_re, margin_pct=10.0):
    """One check -> result dict with findings [(rule, message)]."""
    res = {"id": spec["id"], "ic": spec["ic"], "pin": spec["pin"], "kind": spec["kind"], "out_net": spec["out_net"],
           "findings": [], "rt": [], "rb": [], "nominal": None, "wc": None, "expect": spec["expect"],
           "vref": spec["vref"], "vref_source": spec["vref_source"], "expect_source": spec["expect_source"]}
    f = res["findings"]
    if not PAGE.search(spec["vref_source"]):
        f.append(("RAIL-SOURCE", f"vref_source names no page: '{spec['vref_source'] or '(empty)'}'"))
    if not (PAGE.search(spec["expect_source"]) or REQ.search(spec["expect_source"])):
        f.append(("RAIL-SOURCE", f"expect_source names no page or requirement ID: '{spec['expect_source'] or '(empty)'}'"))
    if spec["reg"] != (0.0, 0.0) and not PAGE.search(spec["reg_source"]):
        f.append(("RAIL-SOURCE", f"load_reg_source names no page: '{spec['reg_source'] or '(empty)'}'"))
    if spec["kind"] == "threshold" and not spec["way"]:
        f.append(("RAIL-ONEWAY", "one direction only: give vref_v and expect_v as rising and falling, so that trip and release are both checked"))
    pin = net.comps.get(spec["ic"], {}).get("pins", {}).get(spec["pin"])
    if not pin:
        f.append(("RAIL-NODIV", f"{spec['ic']} pin {spec['pin']} is not in the netlist"))
        return res
    mid = short(pin["net"])
    res["mid"], res["func"] = mid, pin["func"]
    rt_ch, rb_ch, extra, dnp = [], [], [], []
    arms, res["taps"] = net.string(mid, spec["ic"], spec["taps"], lambda n: n == spec["out_net"] or gnd_re.search(n))
    for end, ch in (list(arms.items()) if arms else net.chains(mid)):
        live = [r for r in ch if not net.comps[r]["dnp"]]
        dead = [r for r in ch if net.comps[r]["dnp"]]
        side = "rt" if end == spec["out_net"] else ("rb" if gnd_re.search(end) else None)
        if dead:
            dnp += dead
            if len(live) < len(ch):
                continue                      # a DNP part in a series chain opens the chain
        if side == "rt":
            rt_ch.append(ch)
        elif side == "rb":
            rb_ch.append(ch)
        else:
            extra.append((end, ch))
    if dnp:
        f.append(("RAIL-DNP", f"DNP in the divider at {spec['ic']}.{spec['pin']}: {', '.join(sorted(dnp))} "
                              f"(computed without it)"))
    for end, ch in extra:
        f.append(("RAIL-EXTRA", f"{'+'.join(ch)} joins {mid} to {end}, which is neither {spec['out_net']} nor ground: "
                                f"not in the formula (a pin there that only senses: name it in taps)"))
    if not rt_ch or not rb_ch:
        miss = " and ".join(x for x, ok in (("Rt (to " + spec["out_net"] + ")", rt_ch), ("Rb (to ground)", rb_ch)) if not ok)
        f.append(("RAIL-NODIV", f"no {miss} at {spec['ic']}.{spec['pin']} (net {mid})"))
        return res
    refs = sorted({r for ch in rt_ch + rb_ch for r in ch})
    ohm = {r: net.ohms(r) for r in refs}
    tol = {r: tol_of(net.comps[r], spec["r_tol"]) for r in refs}
    res["rt"], res["rb"] = rt_ch, rb_ch
    res["rt_ohm"], res["rb_ohm"] = arm_value(rt_ch, ohm), arm_value(rb_ch, ohm)
    res["tol"] = {r: t for r, (t, _) in tol.items()}
    res["tol_src"] = sorted({s for _, s in tol.values()})
    v_lo, v_typ, v_hi = spec["vref"]
    nominal = formula(spec["kind"], v_typ, res["rt_ohm"], res["rb_ohm"], (spec["i"][0] + spec["i"][1]) / 2)
    res["nominal"] = nominal
    if not min(0.3, spec["expect"][0] / 3) <= nominal <= max(100, spec["expect"][2] * 3):
        f.append(("RAIL-IMPLAUSIBLE", f"computed {nominal:.4f} V: check values and units"))
        return res
    axes = [(v_lo, v_hi)] + [(ohm[r] * (1 - tol[r][0] / 100), ohm[r] * (1 + tol[r][0] / 100)) for r in refs]
    if spec["kind"] == "feedback" or spec["kind"] == "adjust3":
        axes.append(spec["i"])
    lo, hi = math.inf, -math.inf
    for corner in itertools.product(*axes):
        o = dict(zip(refs, corner[1:1 + len(refs)]))
        i = corner[-1] if len(axes) > len(refs) + 1 else 0.0
        v = formula(spec["kind"], corner[0], arm_value(rt_ch, o), arm_value(rb_ch, o), i)
        lo, hi = min(lo, v), max(hi, v)
    lo, hi = lo * (1 + spec["reg"][0] / 100), hi * (1 + spec["reg"][1] / 100)
    res["reg"] = spec["reg"]
    res["wc"] = (lo, hi)
    e_lo, _, e_hi = spec["expect"]
    width = e_hi - e_lo
    if spec["kind"] != "adjust3" and (lo < e_lo or hi > e_hi):
        t = max(res["tol"].values())
        fit = ratio_that_fits(spec, t)
        res["fit"] = (f"Rt/Rb that fits at {t:g} %: " + (f"{fit[0]:.3f} .. {fit[1]:.3f}" if fit else "none") +
                      f" (now {res['rt_ohm'] / res['rb_ohm']:.3f})")
    if not e_lo <= nominal <= e_hi:
        f.append(("RAIL-VOUT", f"nominal {nominal:.4f} V outside {e_lo:g} .. {e_hi:g} V"))
    elif lo < e_lo or hi > e_hi:
        side = []
        if hi > e_hi:
            side.append(f"top by {hi - e_hi:.4f} V")
        if lo < e_lo:
            side.append(f"bottom by {e_lo - lo:.4f} V")
        f.append(("RAIL-BORDER", f"worst case {lo:.4f} .. {hi:.4f} V exceeds the window at the {' and '.join(side)}"))
    else:
        gap = min(e_hi - hi, lo - e_lo)
        res["gap"] = gap
        if width > 0 and gap < margin_pct / 100 * width:
            where = "top" if e_hi - hi <= lo - e_lo else "bottom"
            f.append(("RAIL-MARGIN", f"worst case {gap:.4f} V from the {where} limit, under {margin_pct:g} % of the "
                                     f"{width:.4f} V window"))
    return res


def discover(net, declared, gnd_re, taps=()):
    """Dividers at FB/VFB/ADJ/COMP pins that no check declares: [(ic, pin, func, mid, rt, rb)]; those at other pins as text."""
    out, other, have_func = [], [], False
    for ref, c in sorted(net.comps.items()):
        if ref in net.res:
            continue
        for pin, info in sorted(c["pins"].items()):
            if info["func"]:
                have_func = True
            mid = short(info["net"])
            arms = net.string(mid, ref, taps, gnd_re.search)[0]
            ch = [(e, x) for e, x in (arms.items() if arms else net.chains(mid)) if not any(net.comps[r]["dnp"] for r in x)]
            gnd = [x for e, x in ch if gnd_re.search(e)]
            top = [(e, x) for e, x in ch if not gnd_re.search(e)]
            if not gnd or not top:
                continue
            try:
                rb = arm_value(gnd, {r: net.ohms(r) for x in gnd for r in x})
                rt = arm_value([x for _, x in top], {r: net.ohms(r) for _, x in top for r in x})
            except InputError:
                continue
            if max(rt, rb) / min(rt, rb) > 1000:
                continue                       # pull-up or pull-down, not a divider
            if (ref, pin) in declared or f"{ref}.{pin}" in taps:
                continue
            if not FB_FUNC.search(info["func"] or ""):
                if len(c["pins"]) > 2:
                    other.append(f"{ref}.{pin} ({info['func'] or 'no name'}) net {mid}: {fmt_r(rt)} to "
                                 f"{', '.join(sorted({e for e, _ in top}))}, {fmt_r(rb)} to ground")
            else:
                out.append((ref, pin, info["func"], mid, sorted({e for e, _ in top}), rt, rb))
    return out, other, have_func


def fmt_r(v):
    for div, suf in ((1e6, "M"), (1e3, "k")):
        if v >= div:
            return f"{v / div:.4g}{suf}"
    return f"{v:.4g}"


def arm_text(chains, net):
    parts = ["+".join(f"{r} ({net.comps[r]['value']})" for r in ch) for ch in chains]
    return " ∥ ".join(parts)


def run(net_path, expect_path, do_discover=False, margin_pct=10.0, res_refs=DEF_RES, corrupt=False):
    """net_path None: the planned dividers of the expectation file (--values)."""
    try:
        doc = json.load(open(expect_path, encoding="utf-8")) if expect_path and os.path.exists(expect_path) else None
    except ValueError as e:
        raise InputError(f"{expect_path}: {e}") from None
    if doc is not None and not isinstance(doc.get("checks", None), list):
        raise InputError(f"{expect_path}: needs a 'checks' list")
    gnd_re = re.compile((doc or {}).get("gnd_nets", DEF_GND), re.I)
    checks = (doc or {}).get("checks", [])
    if net_path is None:
        if not checks:
            raise InputError(f"--values: no checks in {expect_path}")
        checks, comps = planned(checks)
        gnd_re, res_refs = re.compile(DEF_GND, re.I), r"^R[tb]\d+@"
    else:
        comps = load_detail(net_path)
    specs = [parse_check(d, i) for i, c in enumerate(checks) for d in directions(c)]
    if len({s["id"] for s in specs}) != len(specs):
        raise InputError("check ids are not unique")
    net = Net(comps, res_refs)
    results = [evaluate(s, net, gnd_re, margin_pct) for s in specs]
    disc, other, have_func = discover(net, {(s["ic"], s["pin"]) for s in specs}, gnd_re,
                                       {t for s in specs for t in s["taps"]}) if do_discover else ([], [], True)
    blind = None
    if corrupt:
        target = next((r for r in results if r["rt"]), None)
        if target is None:
            raise InputError("--corrupt needs at least one check with a divider")
        bad = copy.deepcopy(comps)
        ref = target["rt"][0][0]
        bad[ref]["value"] = str(rval(bad[ref]["value"]) * 2)
        spec = next(s for s in specs if s["id"] == target["id"])
        r2 = evaluate(spec, Net(bad, res_refs), gnd_re, margin_pct)
        blind = not any(rule in ("RAIL-VOUT", "RAIL-BORDER", "RAIL-IMPLAUSIBLE") for rule, _ in r2["findings"])
        target["corrupted"] = ref
    return {"results": results, "discovered": disc, "other": other, "have_func": have_func, "blind": blind,
            "read_as": f"ground: {', '.join(sorted(n for n in net.by_net if gnd_re.search(n))) or 'NONE (gnd_nets)'}; "
                       f"{len(net.res)} resistors ({res_refs})",
            "expect": expect_path if doc is not None else None}, net


def flat_findings(out):
    rows = []
    for r in out["results"]:
        for rule, msg in r["findings"]:
            rows.append({"rule": rule, "severity": SEV[rule], "check": r["id"], "ic": r["ic"], "pin": r["pin"],
                         "net": r.get("mid", ""), "out_net": r["out_net"], "message": msg})
    for ref, pin, func, mid, tops, rt, rb in out["discovered"]:
        rows.append({"rule": "RAIL-UNVERIFIED", "severity": "minor", "check": "-", "ic": ref, "pin": pin, "net": mid,
                     "out_net": ",".join(tops), "message": f"divider at {ref}.{pin} ({func}, net {mid}): Rt {fmt_r(rt)} to "
                     f"{', '.join(tops)}, Rb {fmt_r(rb)}; no check in rails-expect.json"})
    return rows


def to_schema(rows, net_path, expect_path):
    from findings import PIN_RE, make_finding, rel
    out = []
    ref = "check_rails.py " + (rel(net_path) if net_path else "--values") + (" --expect " + rel(expect_path) if expect_path else "")
    seen = {}
    for x in rows:
        calc = x["rule"] in ("RAIL-VOUT", "RAIL-BORDER", "RAIL-MARGIN", "RAIL-IMPLAUSIBLE")
        conf = "datasheet-backed" if calc else ("heuristic" if x["rule"] == "RAIL-UNVERIFIED" else "deterministic")
        k = (x["rule"], x["ic"], x["pin"], x["check"])
        seen[k] = seen.get(k, 0) + 1
        key = x["check"] if x["check"] != "-" else ""
        if seen[k] > 1:                       # e.g. two RAIL-SOURCE lines for one check
            key += f"#{'expect' if 'expect_source' in x['message'] else 'vref'}"
        out.append(make_finding(rule_id=x["rule"], source="check_rails.py", gate=4 if net_path else 2, severity=x["severity"],
                                confidence=conf, summary=x["message"],
                                evidence=[{"kind": "script_output", "ref": ref, "value": f"{x['rule']} {x['ic']}:{x['pin']}"}],
                                components=[x["ic"]], nets=[n for n in (x["net"], x["out_net"]) if n],
                                pins=[f"{x['ic']}:{x['pin']}"] if PIN_RE.match(f"{x['ic']}:{x['pin']}") else [], key=key))
    return out


def report(out, net, margin_pct):
    for r in out["results"]:
        print(f"RAIL CHECK  {r['ic']} pin {r['pin']}{' (' + r['func'] + ')' if r.get('func') else ''} -> "
              f"{r['out_net']}   [{r['id']}, {r['kind']}]")
        if r["rt"]:
            tols = sorted(set(r["tol"].values()))
            print(f"  Rt = {arm_text(r['rt'], net)} = {fmt_r(r['rt_ohm'])}, Rb = {arm_text(r['rb'], net)} = "
                  f"{fmt_r(r['rb_ohm'])}; {'/'.join(f'{t:g}' for t in tols)} % ({' and '.join(r['tol_src'])})")
        if r.get("taps"):
            print(f"  string with other pins at its inner nodes: {', '.join(r['taps'])}, taken as inputs without current")
        if r.get("reg", (0, 0)) != (0, 0):
            print(f"  load regulation {r['reg'][0]:+g} .. {r['reg'][1]:+g} % included in the worst case")
        v = r["vref"]
        print(f"  Vref {v[0]:g} / {v[1]:g} / {v[2]:g} V   ({r['vref_source'] or 'no source'})")
        if r["nominal"] is not None:
            wc = f" · worst case {r['wc'][0]:.4f} .. {r['wc'][1]:.4f} V" if r["wc"] else ""
            print(f"  V nominal {r['nominal']:.4f} V{wc}")
        e = r["expect"]
        print(f"  window {e[0]:g} .. {e[2]:g} V   ({r['expect_source'] or 'no source'})")
        if r.get("fit"):
            print(f"  {r['fit']}")
        for rule, msg in r["findings"]:
            print(f"  {rule} {SEV[rule]}: {msg}" + ("  (waived)" if (rule, msg) in out.get("waived", set()) else ""))
        if not r["findings"]:
            print("  ok")
        print()
    if out["discovered"] or out.get("discover"):
        print("Coverage (--discover):")
        if not out["have_func"]:
            print("  no pin names (pinfunction) in the netlist: discovery not possible, say so in the report")
        for ref, pin, func, mid, tops, rt, rb in out["discovered"]:
            print(f"  RAIL-UNVERIFIED minor: {ref}.{pin} ({func}) net {mid}: Rt {fmt_r(rt)} to {', '.join(tops)}, "
                  f"Rb {fmt_r(rb)}; no check declared")
        if out["have_func"] and not out["discovered"]:
            print("  every divider at a FB/VFB/ADJ/COMP pin is declared")
        for x in out["other"]:
            print(f"  pin name says nothing, threshold or feedback? {x}")
        print(f"  read as {out['read_as']}")
        print()
    print("| Check | IC.Pin | Rt | Rb | Vref | V nom | V worst case | Window | Margin | Finding |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for r in out["results"]:
        rt = fmt_r(r["rt_ohm"]) if r["rt"] else "-"
        rb = fmt_r(r["rb_ohm"]) if r["rb"] else "-"
        nom = f"{r['nominal']:.4f}" if r["nominal"] is not None else "-"
        wc = f"{r['wc'][0]:.4f} .. {r['wc'][1]:.4f}" if r["wc"] else "-"
        gap = f"{r['gap']:.4f}" if "gap" in r else "-"
        fl = ", ".join(sorted({rule for rule, _ in r["findings"]})) or "ok"
        print(f"| {r['id']} | {r['ic']}.{r['pin']} | {rt} | {rb} | {r['vref'][1]:g} | {nom} | {wc} | "
              f"{r['expect'][0]:g} .. {r['expect'][2]:g} | {gap} | {fl} |")
    rows = flat_findings(out)
    n = {s: sum(1 for x in rows if x["severity"] == s) for s in ("blocker", "major", "minor", "note")}
    print(f"\n{len(out['results'])} checks; blocker {n['blocker']}, major {n['major']}, minor {n['minor']}, "
          f"note {n['note']}  (margin {margin_pct:g} %)")
    if out["blind"] is not None:
        print("negative control:", "PASS (corruption detected)" if not out["blind"] else "FAIL (verifier blind)")


# ---------------------------------------------------------------- self-test

def fixture(rt="100k", rb="31.6k", extra_comp="", extra_mid="", extra_nets="", rt_ref="R12", tol=""):
    t = f' (property (name "Tolerance") (value "{tol}"))' if tol else ""
    return f"""(export (version "E")
 (components
  (comp (ref "U3") (value "BUCK") (footprint "lib:SOT-23-6"))
  (comp (ref "U5") (value "LDO-ADJ") (footprint "lib:SOT-23-5"))
  (comp (ref "{rt_ref}") (value "{rt}") (footprint "lib:R_0402"){t})
  (comp (ref "R13") (value "{rb}") (footprint "lib:R_0402"){t})
  (comp (ref "R20") (value "100k") (footprint "lib:R_0402"))
  (comp (ref "R21") (value "47k") (footprint "lib:R_0402")){extra_comp})
 (nets
  (net (code "1") (name "/pwr/3V3") (node (ref "U3") (pin "5") (pinfunction "SW") (pintype "output")) (node (ref "{rt_ref}") (pin "1")){'' if 'R14' not in extra_comp else ' (node (ref "R14") (pin "1"))'})
  (net (code "2") (name "/pwr/FB3") (node (ref "U3") (pin "3") (pinfunction "FB") (pintype "input")) (node (ref "{rt_ref}") (pin "2")) (node (ref "R13") (pin "1")){extra_mid})
  (net (code "3") (name "GND") (node (ref "U3") (pin "2") (pinfunction "GND") (pintype "power_in")) (node (ref "R13") (pin "2")) (node (ref "R21") (pin "2")) (node (ref "U5") (pin "2") (pinfunction "GND") (pintype "power_in")))
  (net (code "4") (name "/1V8") (node (ref "U5") (pin "5") (pinfunction "OUT") (pintype "power_out")) (node (ref "R20") (pin "1")))
  (net (code "5") (name "/ADJ5") (node (ref "U5") (pin "4") (pinfunction "ADJ") (pintype "input")) (node (ref "R20") (pin "2")) (node (ref "R21") (pin "1"))){extra_nets}))
"""


REF_CHECK = {"id": "U3-vout", "kind": "feedback", "ic": "U3", "fb_pin": "3", "out_net": "3V3",
             "vref_v": {"min": 0.788, "typ": 0.8, "max": 0.812}, "vref_source": "docs/parts/buck.md p.6, V_FB",
             "expect_v": {"min": 3.201, "typ": 3.3, "max": 3.399}, "expect_source": "docs/requirements.md R-07",
             "r_tol_pct": 1.0}


def self_test():
    import contextlib
    import io
    import shutil
    import tempfile
    d = tempfile.mkdtemp()

    def go(net_text, checks, discover_=False, corrupt=False, gnd=None):
        np_, ep = os.path.join(d, "net.kicad_net"), os.path.join(d, "rails.json")
        open(np_, "w").write(net_text)
        doc = {"version": 1, "checks": checks}
        if gnd:
            doc["gnd_nets"] = gnd
        open(ep, "w").write(json.dumps(doc))
        out, _ = run(np_, ep, discover_, corrupt=corrupt)
        return out

    def rules(out, i=0):
        return {r for r, _ in out["results"][i]["findings"]}

    r = go(fixture(), [REF_CHECK])["results"][0]
    assert round(r["nominal"], 4) == 3.3316 and tuple(round(x, 4) for x in r["wc"]) == (3.2323, 3.4335), r
    assert rules({"results": [r]}) == {"RAIL-BORDER"} and "top by 0.0345 V" in r["findings"][0][1], r["findings"]
    r = go(fixture(), [dict(REF_CHECK, ifb_ua={"min": -0.1, "max": 0.1})])["results"][0]
    assert tuple(round(x, 4) for x in r["wc"]) == (3.2224, 3.4436), r["wc"]
    r = go(fixture(), [dict(REF_CHECK, r_tol_pct=0.1)])["results"][0]
    assert tuple(round(x, 4) for x in r["wc"]) == (3.2767, 3.3868) and {f for f, _ in r["findings"]} == {"RAIL-MARGIN"}, r
    r = go(fixture(tol="0.1%"), [REF_CHECK])["results"][0]                       # Tolerance property wins
    assert tuple(round(x, 4) for x in r["wc"]) == (3.2767, 3.3868) and r["tol_src"] == ["part"], r
    r = go(fixture(rt="31.6k", rb="100k"), [REF_CHECK])["results"][0]              # planted: Rt and Rb swapped
    assert round(r["nominal"], 4) == 1.0528 and "RAIL-VOUT" in {f for f, _ in r["findings"]}, r
    par = fixture(rt="200k", extra_comp='\n  (comp (ref "R14") (value "200k") (footprint "lib:R_0402"))',
                  extra_mid=' (node (ref "R14") (pin "2"))')
    r = go(par, [REF_CHECK])["results"][0]
    assert round(r["rt_ohm"]) == 100000 and round(r["nominal"], 4) == 3.3316 and len(r["rt"]) == 2, r
    assert tuple(round(x, 4) for x in r["wc"]) == (3.2323, 3.4335), r["wc"]
    ser = fixture(rt="90k", rt_ref="R12", extra_comp='\n  (comp (ref "R15") (value "10k") (footprint "lib:R_0402"))')
    ser = ser.replace('(net (code "1") (name "/pwr/3V3") (node (ref "U3") (pin "5") (pinfunction "SW") (pintype "output")) (node (ref "R12") (pin "1"))',
                      '(net (code "1") (name "/pwr/3V3") (node (ref "U3") (pin "5") (pinfunction "SW") (pintype "output")) (node (ref "R15") (pin "1")))\n'
                      '  (net (code "9") (name "Net-(R12-Pad1)") (node (ref "R12") (pin "1")) (node (ref "R15") (pin "2"))')
    r = go(ser, [REF_CHECK])["results"][0]
    assert r["rt"] == [["R12", "R15"]] and round(r["rt_ohm"]) == 100000 and round(r["nominal"], 4) == 3.3316, r
    nod = fixture().replace(' (node (ref "R12") (pin "1"))', "", 1)
    assert "RAIL-NODIV" in rules(go(nod, [REF_CHECK]))                              # planted: Rt missing
    try:
        go(fixture(), [dict(REF_CHECK, vref_v={"min": 0.9, "typ": 0.8, "max": 0.812})])
        raise AssertionError("vref min > max accepted")
    except InputError:
        pass
    assert "RAIL-SOURCE" in rules(go(fixture(), [dict(REF_CHECK, vref_source="")]))
    dnp = fixture(rt="200k", extra_comp='\n  (comp (ref "R14") (value "200k") (footprint "lib:R_0402") (property (name "dnp")))',
                  extra_mid=' (node (ref "R14") (pin "2"))')
    o = go(dnp, [REF_CHECK])
    assert "RAIL-DNP" in rules(o) and round(o["results"][0]["rt_ohm"]) == 200000, o["results"][0]
    adj = {"id": "U5-vout", "kind": "adjust3", "ic": "U5", "fb_pin": "4", "out_net": "1V8",
           "vref_v": {"min": 1.225, "typ": 1.25, "max": 1.275}, "vref_source": "ldo.md p.3",
           "expect_v": {"min": 1.0, "typ": 1.84, "max": 3.0}, "expect_source": "R-09", "ifb_ua": {"min": 0, "max": 0}}
    r = go(fixture(), [adj])["results"][0]
    assert abs(r["nominal"] - 1.25 * (1 + 47000 / 100000)) < 1e-9, r
    o = go(fixture(), [REF_CHECK], discover_=True)                                   # U5 ADJ divider undeclared
    assert [x[:2] for x in o["discovered"]] == [("U5", "4")], o["discovered"]
    o = go(fixture(), [REF_CHECK, adj], discover_=True)
    assert not o["discovered"] and not o["other"] and "ground: GND; 4 resistors" in o["read_as"], o
    o = go(fixture().replace('"ADJ"', '"SENSE"'), [REF_CHECK], discover_=True)       # planted: a name nobody knows
    assert not o["discovered"] and "U5.4 (SENSE)" in o["other"][0], o
    high = dict(REF_CHECK, expect_v={"min": 300, "typ": 320, "max": 340})             # a 320 V rail is not implausible
    assert not rules(go(fixture(rt="12.6M"), [high])) - {"RAIL-VOUT", "RAIL-BORDER", "RAIL-MARGIN"}
    o = go(fixture(), [REF_CHECK], corrupt=True)
    assert o["blind"] is False, "corruption not detected"                            # negative control
    wide = dict(REF_CHECK, expect_v={"min": 0.5, "typ": 3.3, "max": 50}, expect_source="R-07")
    o = go(fixture(), [wide], corrupt=True)
    assert o["blind"] is True                                                        # a window that sees nothing
    imp = fixture(rt="100M", rb="1")
    assert "RAIL-IMPLAUSIBLE" in rules(go(imp, [dict(REF_CHECK)]))
    ext = fixture(extra_comp='\n  (comp (ref "R30") (value "1M") (footprint "lib:R_0402"))',
                  extra_mid=' (node (ref "R30") (pin "1"))',
                  extra_nets='\n  (net (code "7") (name "/DAC") (node (ref "R30") (pin "2")))')
    assert "RAIL-EXTRA" in rules(go(ext, [REF_CHECK]))
    # one string for two thresholds: R1 VIN-UV, R2 UV-OV, R3 OV-GND, values with tolerance in the text
    def triple(ov_type="input", r2="8.2k 0.1%"):
        return ('(export (components ' + "".join(f'(comp (ref "{r}") (value "{v}"))' for r, v in (
            ("U9", "SWITCH"), ("R1", "100k 0.1%"), ("R2", r2), ("R3", "9.1k/0.1%"), ("C5", "10n"))) + ") (nets " + "".join(
            f'(net (name "{n}") ' + "".join(f'(node (ref "{r}") (pin "{p}") (pinfunction "{f}") (pintype "{t}"))' for r, p, f, t in x) + ")"
            for n, x in (("VIN", (("U9", "1", "IN", "power_in"), ("R1", "1", "", "passive"))),
                         ("UV", (("U9", "2", "UVLO", "input"), ("R1", "2", "", "passive"), ("R2", "1", "", "passive"))),
                         ("OV", (("U9", "3", "OVP", ov_type), ("R2", "2", "", "passive"), ("R3", "1", "", "passive"), ("C5", "1", "", "passive"))),
                         ("GND", (("U9", "4", "GND", "power_in"), ("R3", "2", "", "passive"), ("C5", "2", "", "passive"))))) + "))")
    uv = {"id": "uv", "kind": "threshold", "ic": "U9", "fb_pin": "2", "out_net": "VIN", "vref_source": "p.7", "expect_source": "R-02",
          "vref_v": {"rising": {"min": 1.18, "typ": 1.2, "max": 1.22}, "falling": {"min": 1.08, "typ": 1.1, "max": 1.12}},
          "expect_v": {"rising": {"min": 7.8, "max": 8.7}, "falling": {"min": 7.1, "max": 8.0}}}
    ov = {"id": "ov", "kind": "threshold", "ic": "U9", "fb_pin": "3", "out_net": "VIN", "vref_source": "p.7", "expect_source": "R-02",
          "vref_v": {"min": 1.18, "typ": 1.2, "max": 1.22}, "expect_v": {"min": 15, "max": 16}}
    o = go(triple(), [uv, ov], discover_=True)
    rise, fall, over = o["results"]
    assert [r["id"] for r in o["results"]] == ["uv rising", "uv falling", "ov"], o["results"]
    assert abs(rise["nominal"] - 1.2 * 117.3 / 17.3) < 1e-6 and abs(over["nominal"] - 1.2 * 117.3 / 9.1) < 1e-6, (rise, over)
    assert rise["rb"] == [["R2", "R3"]] and rise["taps"] == ["U9.3"] and set(rise["tol"].values()) == {0.1}, rise
    assert not rise["findings"] and not fall["findings"] and [r for r, _ in over["findings"]] == ["RAIL-ONEWAY"], o["results"]
    assert len(go(triple(), [ov], discover_=True)["other"]) == 1                      # the undeclared pin of the string is listed
    assert "RAIL-VOUT" in rules(go(triple(r2="82k"), [uv]))                             # planted: wrong part in the string
    assert {"RAIL-NODIV", "RAIL-EXTRA"} <= rules(go(triple("output"), [uv]))              # planted: the inner pin drives
    assert not rules(go(triple("output"), [dict(uv, taps=["U9.3"])]))                      # declared as sensing
    stuck = dict(uv, expect_v={"rising": {"min": 7.8, "max": 8.7}, "falling": {"min": 7.8, "max": 8.7}})
    o = go(triple(), [stuck])
    assert not rules(o) and "RAIL-VOUT" in rules(o, 1)                                    # planted: trips, releases too low
    reg = dict(REF_CHECK, r_tol_pct=0.1, load_reg_pct={"min": 0, "max": 2.4}, load_reg_source="p.9")
    r = go(fixture(), [reg])["results"][0]
    assert abs(r["wc"][1] - 3.3868 * 1.024) < 1e-3 and "RAIL-BORDER" in {f for f, _ in r["findings"]}, r    # planted: light load
    assert "RAIL-SOURCE" in rules(go(fixture(), [dict(reg, load_reg_source="")]))
    for wrong in (dict(uv, expect_v=ov["expect_v"]), dict(uv, kind="feedback"), dict(ov, load_reg_pct=1),
                  dict(uv, vref_v={"rising": uv["vref_v"]["falling"], "falling": uv["vref_v"]["rising"]})):
        try:
            go(triple(), [wrong])
            raise AssertionError(f"accepted: {wrong}")
        except InputError:
            pass
    for text, ohm in (("82k 0.1%", 82e3), ("4k7", 4700), ("10 kOhm 1%", 1e4), ("10 k", 1e4), ("0R", 0), ("4,7k", 4700), ("100R/1%", 100),
                      ("0.1", 0.1), ("2M2", 2.2e6), ("1kΩ", 1000), ("33 Ohm", 33)):
        assert abs(rval(text) - ohm) < 1e-6 * max(ohm, 1), (text, rval(text))
    assert abs(rval("100n/50V") - 1e-7) < 1e-12 and abs(rval("10uF 25V") - 1e-5) < 1e-10 and abs(rval("22pF") - 22e-12) < 1e-16
    # --values: planned dividers, no netlist (a 3.3 V rail whose window 1 % parts can never meet)
    plan = {"id": "3V3", "rt": "68k", "rb": "15k", "vref_v": {"min": 0.581, "typ": 0.596, "max": 0.611},
            "vref_source": "p.5", "expect_v": {"min": 3.2, "typ": 3.3, "max": 3.45}, "expect_source": "R-03"}

    def go_plan(*checks, **kw):
        path = os.path.join(d, "plan.json")
        open(path, "w").write(json.dumps({"checks": list(checks)}))
        return run(None, path, **kw)[0]["results"], path

    r = go_plan(plan)[0][0]
    assert tuple(round(x, 3) for x in r["wc"]) == (3.163, 3.437) and rules({"results": [r]}) == {"RAIL-BORDER"}, r
    assert "at 1 %: none" in r["fit"], r["fit"]
    r = go_plan(dict(plan, r_tol_pct=0.5))[0][0]
    assert "RAIL-BORDER" in rules({"results": [r]}) and "4.553 .. 4.600 (now 4.533)" in r["fit"], r
    r = go_plan(dict(plan, r_tol_pct=0.5, rt="68k+680"))[0][0]                        # series part, ratio 4.579
    assert rules({"results": [r]}) == {"RAIL-MARGIN"} and "fit" not in r, r
    two = go_plan(plan, dict(plan, id="1V5", rt="15k", rb="10k", expect_v={"min": 1.4, "max": 1.6}))[0]
    assert [len(r["rb"]) for r in two] == [1, 1] and not two[1]["findings"], two      # dividers do not mix at GND
    assert run(None, go_plan(plan)[1], corrupt=True)[0]["blind"] is False
    for wrong in ({k: v for k, v in plan.items() if k != "rb"}, dict(plan, rt="lots")):  # planted: no value, no number
        try:
            go_plan(wrong)
            raise AssertionError("unusable planned divider accepted")
        except InputError:
            pass
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        assert main(["--values", "--expect", go_plan(plan)[1]]) == 1
        assert main(["--values", "some.kicad_net", "--expect", go_plan(plan)[1]]) == 2
        assert main(["--values", "--expect", os.path.join(d, "nope.json")]) == 2
    # findings schema and CLI
    np_, ep = os.path.join(d, "net.kicad_net"), os.path.join(d, "rails.json")
    open(np_, "w").write(fixture())
    open(ep, "w").write(json.dumps({"version": 1, "checks": [REF_CHECK, dict(adj, id="U5-v", vref_source="")]}))
    f1, f2 = os.path.join(d, "f1.json"), os.path.join(d, "f2.json")
    with contextlib.redirect_stdout(io.StringIO()):
        assert main([np_, "--expect", ep, "--findings", f1, "--discover"]) == 1
        assert main([np_, "--expect", ep, "--findings", f2, "--discover"]) == 1
    assert open(f1, "rb").read() == open(f2, "rb").read()
    from findings import load_findings
    got = {x["rule_id"] for x in load_findings(f1)["findings"]}
    assert got == {"RAIL-BORDER", "RAIL-SOURCE"}, got
    bp = os.path.join(d, "bad.json")
    open(bp, "w").write("{")
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        assert main([np_, "--expect", bp]) == 2
    shutil.rmtree(d, ignore_errors=True)
    print("self-test OK: reference 3.3316 V, worst case 3.2323..3.4335 V -> RAIL-BORDER (top 0.0345 V); I_in +-0.1 uA "
          "3.2224..3.4436 V; 0.1 % (check or Tolerance property) 3.2767..3.3868 V -> RAIL-MARGIN; swapped Rt/Rb 1.0528 V "
          "-> RAIL-VOUT; parallel 2x200k and series 90k+10k equal 100k; missing Rt -> RAIL-NODIV; vref min > max exits 2; "
          "missing source, DNP arm, extra path, implausible value caught; adjust3 formula; discovery lists the undeclared "
          "ADJ divider; --corrupt detected and a blind window reported; findings byte-identical; --values: planned "
          "68k/15k leaves 3.20..3.45 V at 1 % (no ratio fits) and 0.5 % (4.553 .. 4.600 fits), a missing or "
          "unreadable value exits 2; a string of three resistors, trip and release, load regulation, value texts")


def main(argv):
    if "--self-test" in argv:
        self_test()
        return 0
    if not argv or "-h" in argv or "--help" in argv:
        print(__doc__.strip())
        return 2
    vals = {"--expect": "docs/rails-expect.json", "--findings": None, "--margin-pct": "10", "--res-refs": DEF_RES}
    pos, wpaths, i = [], [], 0
    while i < len(argv):
        a = argv[i]
        if a in vals:
            if i + 1 >= len(argv):
                print(f"check_rails: {a} needs a value", file=sys.stderr)
                return 2
            vals[a] = argv[i + 1]
            i += 2
        elif a == "--waivers":
            i += 1
            while i < len(argv) and not argv[i].startswith("--"):
                wpaths.append(argv[i]); i += 1
        elif a.startswith("--"):
            i += 1
        else:
            pos.append(a); i += 1
    values = "--values" in argv
    if len(pos) != (0 if values else 1):
        print("check_rails: give one netlist, or --values without one", file=sys.stderr)
        return 2
    source = None if values else pos[0]
    from findings import FindingsError, apply_waivers, load_waivers, write_findings
    try:
        margin = float(vals["--margin-pct"])
        if not os.path.exists(vals["--expect"]) and (values or "--discover" not in argv):
            print(f"check_rails: no expectations at {vals['--expect']}; write them from docs/parts/ "
                  f"(or run --discover for the coverage list)", file=sys.stderr)
            return 2
        out, net = run(source, vals["--expect"], "--discover" in argv and not values, margin, vals["--res-refs"], "--corrupt" in argv)
        out["discover"] = "--discover" in argv and not values
        rows = flat_findings(out)
        schema = to_schema(rows, source, out["expect"])
        if wpaths:
            ws = []
            for w in wpaths:
                ws += load_waivers(w)
            schema, _, _ = apply_waivers(schema, ws)
        waived = {i for i, s in enumerate(schema) if s.get("waived")}
        out["waived"] = {(rows[i]["rule"], rows[i]["message"]) for i in waived}
        if vals["--findings"]:
            write_findings(vals["--findings"], schema, "check_rails.py", [p for p in (source, out["expect"]) if p])
    except (InputError, FindingsError, OSError, ValueError) as e:
        print(f"check_rails: {e}", file=sys.stderr)
        return 2
    if "--json" in argv:
        js = {"results": [{k: v for k, v in r.items() if k not in ("findings",)} | {
            "findings": [{"rule": a, "severity": SEV[a], "message": b} for a, b in r["findings"]]} for r in out["results"]],
            "discovered": [dict(zip(("ic", "pin", "func", "net", "out_nets", "rt_ohm", "rb_ohm"), x)) for x in out["discovered"]],
            "negative_control": None if out["blind"] is None else ("blind" if out["blind"] else "detected")}
        print(json.dumps(js, indent=1, sort_keys=True, default=list))
    else:
        report(out, net, margin)
    if "--corrupt" in argv:
        return 1 if out["blind"] else 0
    bad = [i for i, x in enumerate(rows) if x["severity"] in ("blocker", "major") and i not in waived]
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
