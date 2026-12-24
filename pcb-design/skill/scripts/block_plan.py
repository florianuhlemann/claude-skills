#!/usr/bin/env python3
"""Propose layout blocks from the netlist, keep the owner's plan in step, write one work package per block.

  python3 block_plan.py propose <net> [--plan hardware/blocks.json] [--overrides hardware/blocks-overrides.json]
                                [--pcb <board> | --lib <dir.pretty>] [--take-suggestions] [--replace] [--links]
  python3 block_plan.py package <blocks.json> <net> --out <dir> [--pcb <board> | --lib <dir.pretty>] [--pro <.kicad_pro>]
                                [--overrides ...] [--draft] [<block> ...]
  python3 block_plan.py --self-test

propose  Classifies links pad to pad by how SHORT they must be, groups by that, and ranks which blocks are neighbours by
         how MANY wires join them; the two are never mixed. Without --plan it only prints. With --plan it writes the file
         if there is none; an existing plan is never touched, the differences are printed instead (exit 1 if there are
         any). --replace writes over a plan as long as every block in it is still "proposed".
  hard     decoupling (Decouples field), crystal, switching node and bootstrap, feedback and compensation
  medium   clamp/ESD and termination at a connector, parts between one IC pin and a rail, cap at an IC pin, series
           resistor <= 100 ohm at its driver, parts on both nets of a differential pair
  weak     everything else; a discrete circuit without an owner so far goes as a whole to the connector or IC it serves
  Each link and each part carries its reason and its basis: field, override, structure (topology, pin type, reference
  letter) or name. "name?" means guessed from a net or pin name alone. All of it is a proposal; the owner confirms.
  Supply-only parts and parts between two blocks are listed as unassigned, with a suggestion where one stands out.
package  <dir>/<block>.md: parts, pads and nets, rules, ports, size, design rules, acceptance, what to return, and a JSON
         section with the pad geometry. Refuses a block that is still "proposed" unless --draft.

Overrides (JSON, all keys optional; a ref is "C5", a pad "U2:2", numbers never names):
  ground, supply, signal   [net]   force a net to be ground / a rail / neither ("signal" also answers "Look at" lines)
  decouple  {"limit": 1.5, "source": "K-07"}   distance for every Decouples cap; without it the default below, marked as such
  assign    {"C301": "U2:2", "U401": "J401"}   part goes to that part's block (with a pad: also a hard link to it, e.g. for
                           Decouples=bulk); an IC or connector with its parts is merged into the other block
  anchors   [ref]          part starts its own block
  exclude   [ref]          part stays out of every block (placed by the mechanics)
  links     [{"a": "R1:1", "b": "U1:3", "class": "hard|medium|weak", "limit": 3.0, "source": "..."}]
  repel     [{"a": "net:SW", "b": "U1:5", "limit": 5.0, "source": "..."}]   keep apart; never guessed by this script
  names     {"U3": "mcu"}  block name for an anchor
Pitfalls: references decide the kind of a part (C, R, L, D, Q, U, J, Y, K, TP ...); unusual letters need "anchors".
          Repeated channels are found only when parts, values, footprints and pad connections match exactly.
"Look at" lists nets and parts the names and pin types did not explain (a switching node of discrete transistors, a net with
          many parts, an unknown letter): the script gives them no hard rule, the owner does.
Tried on boards with integrated converters and controllers only. There is no solver here: placing and routing a block is the work the package describes.
"""
import argparse
import fnmatch
import json
import os
import re
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from block_check import Board, PlanError, effective, in_two_blocks, load_plan, natural, no_source, read_footprint  # noqa: E402
from sexpr import find, first, parse  # noqa: E402

GLUE_MAX = 6            # a net with more parts than this (test points not counted) does not make its parts one circuit
SERIES_MAX = 100.0      # ohm: a series resistor up to this value terminates a line and sits at the driver
TERM_MAX = 150.0        # ohm: resistor from a connector net to a rail up to this value is a termination
DECOUPLE = {"limit": 2.0, "source": "DEFAULT for fast logic, not derived for this part: see method.md, key needs"}
ANCHORS = ("ic", "conn")

GROUND = re.compile(r"^([ADPS]|SIG|CH|EARTH_?)?_?GND(\w*|\W.*)$|^V(SS|SSA)$|^EARTH$|^PE$|^CHASSIS$|^0V$", re.I)
SUPPLY = re.compile(r"^[+-]\d+(\.\d+)?V?\d*(_\w+)?$|^\d+V\d*(_\w+)?$|^[ADPV]?V(CC|DD|EE|BUS|BAT|IN|SYS|REF|PP|AA|M|DDA|DDIO|CCIO)(_\w+|\d*)$", re.I)
SW_PIN = re.compile(r"^(V?SW\d?|SW[ABN]|PH\d?|PHASE\d?|LX\d?)$", re.I)
FB_PIN = re.compile(r"^(V?FB\d?|FBX|ADJ|V?SENSE\d?|V?SNS\d?|COMP\d?|ITH|VC|EA_?(IN|OUT))$", re.I)
CLAMP = re.compile(r"\b(TVS|ESD)\b|surge|clamp array|SRV05|USBLC|PRTR|RCLAMP|\bTPD\d", re.I)
PAIRS = ((r"DP$", "DN"), (r"_?D\+$", None), (r"\+$", "-"), (r"P$", "N"))
KINDS = (("cap", ("C",)), ("res", ("R", "RN")), ("ind", ("L",)), ("diode", ("D", "LED", "TVS", "ZD", "DZ")), ("crystal", ("Y", "XTAL")),
         ("fet", ("Q",)), ("test", ("TP",)), ("mech", ("H", "MH", "FID")), ("conn", ("J", "P", "CN", "CON", "X", "BT")),
         ("ic", ("U", "IC", "M", "PS", "A", "MOD")), ("other", ("FB", "K", "T", "RV", "F", "SW", "S", "BTN", "JP", "NT", "LS", "BZ", "TH", "VR")))
PREFIX = {p: k for k, ps in KINDS for p in ps}

# ---------------------------------------------------------------- netlist


def ohms(v):
    m = re.match(r"^\s*(\d+(?:[.,]\d+)?)\s*([RrkKM]?)(\d*)", v)
    if not m:
        return None
    x = float(m.group(1).replace(",", ".") + (("" if "." in m.group(1) else ".") + m.group(3) if m.group(3) else ""))
    return x * {"": 1, "R": 1, "r": 1, "k": 1e3, "K": 1e3, "M": 1e6}[m.group(2)]


class Net:
    def __init__(self, path, overrides=None):
        ov = self.ov = overrides or {}
        t = parse(open(path, encoding="utf-8").read())
        if not first(t, "components"):
            raise PlanError(f"{path}: not a KiCad netlist export")
        self.parts, self.pins, self.nets = {}, defaultdict(dict), {}
        for c in find(first(t, "components"), "comp"):
            ref = str(first(c, "ref")[1])
            f = {str(first(x, "name")[1]): str(x[2]) if len(x) > 2 else "" for x in find(first(c, "fields") or [], "field")}
            for p in find(c, "property"):
                n, v = first(p, "name"), first(p, "value")
                if n and v and len(v) > 1:
                    f.setdefault(str(n[1]), str(v[1]))
            sp = first(c, "sheetpath")
            self.parts[ref] = dict(value=str((first(c, "value") or [0, ""])[1]), footprint=str((first(c, "footprint") or [0, ""])[1]), fields=f,
                                   desc=" ".join([str((first(c, "description") or [0, ""])[-1]), f.get("Description", ""), f.get("ki_keywords", "")]),
                                   sheet=str(first(sp, "names")[1]) if sp and first(sp, "names") else "/")
        for n in find(first(t, "nets") or [], "net"):
            name, nodes = str(first(n, "name")[1]), []
            for x in find(n, "node"):
                ref, pad = str(first(x, "ref")[1]), str(first(x, "pin")[1])
                func, typ = (str((first(x, k) or [0, ""])[1]) if len(first(x, k) or []) > 1 else "" for k in ("pinfunction", "pintype"))
                func = func[:-len(pad) - 1] if func.endswith("_" + pad) else func      # KiCad 10 writes "<name>_<number>"
                nodes.append((ref, pad))
                self.pins[ref][pad] = dict(net=name, func=func, type=typ.split("+")[0])
            self.nets[name] = sorted(nodes, key=lambda q: (natural(q[0]), natural(q[1])))
        for ref, p in self.parts.items():
            p["kind"] = self._kind(ref, p)
        for key in ("exclude", "anchors"):
            for r in ov.get(key, []):
                if r not in self.parts:
                    raise PlanError(f"overrides: {key}: {r} is not in the netlist")
        for r in ov.get("anchors", []):
            self.parts[r]["kind"] = "ic"
        self._rails()

    def _kind(self, ref, p):
        k = PREFIX.get(re.match(r"[A-Za-z_]*", ref).group(0).upper())
        text = p["value"] + " " + p["desc"]
        if not self.pins.get(ref):
            return "mech"
        if ref.upper().startswith("X") and re.search(r"\d\s*[kM]Hz|crystal|resonator", text, re.I):
            k = "crystal"
        if k is None:
            k = "ic" if len(self.pins[ref]) > 3 else "other"
        if k == "ic" and CLAMP.search(text):
            k = "clamp"
        return k

    def kind(self, ref):
        return self.parts[ref]["kind"]

    def net(self, ref, pad):
        return self.pins.get(ref, {}).get(pad, {}).get("net")

    def on(self, net, *kinds):
        """Parts of these kinds on the net, natural order."""
        return sorted({r for r, _ in self.nets[net] if self.kind(r) in kinds}, key=natural)

    def _to_ground(self, ref, net):
        return any(p["net"] in self.ground for p in self.pins[ref].values() if p["net"] != net)

    def _rails(self):
        """Ground, supply (with the reason) and switching nets, no hand-written list."""
        ov = self.ov
        for key in ("ground", "supply", "signal"):
            for n in ov.get(key, []):
                if n not in self.nets:
                    raise PlanError(f"overrides: {key}: no net {n}")
        last = {n: n.split("/")[-1] for n in self.nets}
        self.ground = {n for n in self.nets if GROUND.match(last[n]) and n not in ov.get("signal", []) + ov.get("supply", [])} | set(ov.get("ground", []))
        for n, nodes in self.nets.items():          # an oddly named ground: most of its power pins are called GND/VSS
            f = [self.pins[r][p]["func"] for r, p in nodes if self.pins[r][p]["type"] == "power_in"]
            if len(f) > 1 and sum(bool(re.match(r"[ADP]?GND|V?SS", x, re.I)) for x in f) * 2 > len(f) and n not in ov.get("signal", []) + ov.get("supply", []):
                self.ground.add(n)
        self.switch, self.supply = {}, {}
        for n, nodes in sorted(self.nets.items(), key=lambda t: natural(t[0])):
            if n in self.ground or len(nodes) < 2 or n in ov.get("supply", []) or not self.on(n, "ind"):
                continue
            named = [(r, p) for r, p in nodes if self.kind(r) == "ic" and SW_PIN.match(self.pins[r][p]["func"])]
            out = [(r, p) for r, p in nodes if self.kind(r) == "ic" and self.pins[r][p]["type"] in ("output", "power_out")]
            cap = any(self._to_ground(r, n) for r in self.on(n, "cap"))
            if out and not cap:
                self.switch[n] = (*out[0], "structure")
            elif named:
                self.switch[n] = (*named[0], "name")
        fields = defaultdict(set)
        for r, p in self.parts.items():
            dec = p["fields"].get("Decouples", "").strip()
            pads = [q["net"] for q in self.pins[r].values() if q["net"] not in self.ground]
            for item in [x.strip() for x in dec.split(",") if ":" in x]:
                fields[self.net(*item.split(":", 1))].add(r)
            if dec.lower() == "bulk" and len(set(pads)) == 1:
                fields[pads[0]].add(r)
        for n, nodes in self.nets.items():
            if n in self.ground or n in self.switch or n in ov.get("signal", []) or len(nodes) < 2:
                continue
            caps = [r for r in self.on(n, "cap") if self._to_ground(r, n)]
            power = [(r, p) for r, p in nodes if self.pins[r][p]["type"] in ("power_in", "power_out")]
            named = bool(SUPPLY.match(last[n]))
            if n in ov.get("supply", []):
                self.supply[n] = ("overrides", "override")
            elif fields.get(n):
                self.supply[n] = ("Decouples of " + sorted(fields[n], key=natural)[0], "field")
            elif power and (caps or named):
                self.supply[n] = (f"power pin {power[0][0]}:{power[0][1]}" + (" and a cap to ground" if caps else ""), "structure")
            elif named:
                self.supply[n] = ("net name", "name")
            elif len(caps) >= 2 and len(nodes) >= 6:
                self.supply[n] = (f"{len(nodes)} pins, {len(caps)} caps to ground", "structure")
        self.rails = self.ground | set(self.supply)
        self.signals = sorted((n for n, q in self.nets.items() if n not in self.rails and len({r for r, _ in q}) > 1), key=natural)

    def doubts(self):
        """What the names and pin types did not explain; [text]. "signal" in the overrides answers a net."""
        out = [] if self.ground else ["no ground net found: caps to ground, rails and clamps are not recognised (override \"ground\")"]
        for n in self.signals:
            if n in self.ov.get("signal", []) or n in self.switch:
                continue
            fets, coil = self.on(n, "fet"), self.on(n, "ind")
            parts = {r for r, _ in self.nets[n] if self.kind(r) not in ("test", "mech")}
            power = [f"{r}:{p}" for r, p in self.nets[n] if self.pins[r][p]["type"] in ("power_in", "power_out")]
            if coil and fets or len(fets) > 1 and any(self.kind(r) in ("conn", "ind", "other") for r in parts):
                out.append(f"net {n}: {', '.join(fets + coil)} on it, a switching node or a load? No hard rule was made")
            elif coil:
                out.append(f"net {n}: {', '.join(coil)} on it, no switching pin recognised: filter, or a node to keep small?")
            elif power:
                out.append(f"net {n}: supply pin {power[0]}, but no cap to ground and no supply name: a rail?")
            elif len(parts) > GLUE_MAX:
                out.append(f"net {n}: {len(parts)} parts, taken as a signal: a rail or a second ground?")
        odd = [r for r in self.parts if self.pins.get(r) and PREFIX.get(re.match(r"[A-Za-z_]*", r).group(0).upper()) is None]
        if odd:
            out.append("unknown reference letters, kind guessed from the pin count: " + ", ".join(sorted(odd, key=natural)))
        return out

    def only_rails(self, ref, net):
        """Every other pin of the part is on a rail (or on this net, or open)."""
        return all(p["net"] == net or p["net"] in self.rails or len(self.nets[p["net"]]) < 2 for p in self.pins[ref].values())

# ---------------------------------------------------------------- links


def classify(N):
    """[link] pad to pad, hard and medium; everything else is weak. link: a, b, cls, why, basis, limit, source.
    a is the part that moves to b. Returns (links, warnings)."""
    links, warn, seen = [], [], {}
    forced = {frozenset((x["a"], x["b"])): x for x in N.ov.get("links", [])}

    def pad_of(ref, net):
        return min((p for p, q in N.pins[ref].items() if q["net"] == net), key=natural)

    def add(a, b, cls, why, basis, limit=None, source=""):
        key = frozenset((a, b))
        if a.split(":")[0] == b.split(":")[0] or key in seen or key in forced and basis != "override":
            return
        seen[key] = True
        links.append(dict(a=a, b=b, cls=cls, why=why, basis=basis, limit=limit, source=source))

    def ic_pins(net):
        return [(r, p) for r, p in N.nets[net] if N.kind(r) == "ic"]

    def the_ic(net):
        """The one IC pin a small part on this net belongs to: only IC on the net, or the only one whose pin is an input."""
        pins = ic_pins(net)
        if len({r for r, _ in pins}) > 1:
            pins = [q for q in pins if N.pins[q[0]][q[1]]["type"] == "input"]
        return pins[0] if len({r for r, _ in pins}) == 1 else None

    for x in N.ov.get("links", []):
        for e in (x["a"], x["b"]):
            if N.net(*e.split(":", 1)) is None:
                raise PlanError(f"overrides: links: {e} is not a pad in the netlist")
        if x.get("class") not in ("hard", "medium", "weak"):
            raise PlanError(f"overrides: links: {x['a']} - {x['b']}: class {x.get('class')!r}")
        if x["class"] != "weak":
            add(x["a"], x["b"], x["class"], x.get("why", "set by the owner"), "override", x.get("limit"), x.get("source", ""))
    for r, tgt in sorted(N.ov.get("assign", {}).items(), key=lambda t: natural(t[0])):
        if r not in N.parts or tgt.split(":")[0] not in N.parts or ":" in tgt and N.net(*tgt.split(":", 1)) is None:
            raise PlanError(f"overrides: assign: {r} -> {tgt} is not in the netlist")
        if ":" in tgt:
            net = N.net(*tgt.split(":", 1))
            if not any(q["net"] == net for q in N.pins[r].values()):
                raise PlanError(f"overrides: assign: {r} has no pad on {net}, the net of {tgt}")
            add(f"{r}:{pad_of(r, net)}", tgt, "hard", "target set by the owner", "override")
    if not any(q["func"] or q["type"] not in ("", "passive") for r in N.parts if N.kind(r) == "ic" for q in N.pins[r].values()):
        warn.append("this netlist has no pin names and types: switching nodes, feedback and input pins are not recognised; "
                    "export it from the schematic (kicad-cli sch export netlist)")
    # hard: decoupling
    dec = N.ov.get("decouple") or DECOUPLE
    if not isinstance(dec.get("limit"), (int, float)) or not str(dec.get("source") or "").strip():
        raise PlanError("overrides: decouple needs a limit (mm) and a source")
    for r in sorted(N.parts, key=natural):
        for item in [x.strip() for x in N.parts[r]["fields"].get("Decouples", "").split(",") if x.strip() and x.strip().lower() != "bulk"]:
            net = N.net(*item.split(":", 1)) if ":" in item else None
            if net is None or not any(q["net"] == net for q in N.pins[r].values()):
                warn.append(f"{r}: Decouples={item} names no pin on a net of {r}; no link made (pcb-audit check_decoupling D2)")
                continue
            add(f"{r}:{pad_of(r, net)}", item, "hard", f"decoupling of {item}", "field", dec["limit"], dec["source"])
    # hard: crystal
    for y in [r for r in sorted(N.parts, key=natural) if N.kind(r) == "crystal"]:
        active = any(q["net"] in N.supply for q in N.pins[y].values())
        for pad, q in sorted(N.pins[y].items(), key=lambda t: natural(t[0])):
            net = q["net"]
            if net in N.rails:
                continue
            me = f"{y}:{pad}"
            for u, p in ic_pins(net):
                add(me, f"{u}:{p}", "medium" if active else "hard", "oscillator output" if active else "crystal at its pins", "structure")
            for c in N.on(net, "cap", "res"):
                end = f"{c}:{pad_of(c, net)}"
                add(end, me, "hard", "crystal load capacitor" if N.only_rails(c, net) else "part of the crystal circuit", "structure")
                if N.kind(c) == "res" and not N.only_rails(c, net):
                    for o in [v["net"] for v in N.pins[c].values() if v["net"] != net and v["net"] not in N.rails]:
                        for u, p in ic_pins(o):
                            add(f"{c}:{pad_of(c, o)}", f"{u}:{p}", "hard", "series resistor of the crystal", "structure")
    # hard: switching node and bootstrap
    for net, (u, p, basis) in N.switch.items():
        for r in N.on(net, "ind", "diode", "cap", "res", "fet", "other"):
            add(f"{r}:{pad_of(r, net)}", f"{u}:{p}", "hard", f"switching node {net}", basis)
            for o in sorted({v["net"] for v in N.pins[r].values()} - N.rails - {net}, key=natural):
                for q in [q for q in ic_pins(o) if q[0] == u and N.kind(r) in ("cap", "res")]:
                    add(f"{r}:{pad_of(r, o)}", f"{u}:{q[1]}", "hard", "bootstrap", basis)
    # hard: feedback and compensation, by pin name, and the R/C chain behind the pin
    for net in N.signals:
        for u, p in [q for q in ic_pins(net) if FB_PIN.match(N.pins[q[0]][q[1]]["func"])]:
            why, todo, done = f"at pin {N.pins[u][p]['func']} (feedback/compensation)", [(net, f"{u}:{p}")], {net}
            while todo:
                n, end = todo.pop(0)
                for r in N.on(n, "res", "cap"):
                    if f"{r}:{pad_of(r, n)}" == end:
                        continue
                    add(f"{r}:{pad_of(r, n)}", end, "hard", why, "name")
                    for o in sorted({v["net"] for v in N.pins[r].values()} - N.rails - done, key=natural):
                        if all(N.kind(z) in ("res", "cap", "test") for z, _ in N.nets[o]) and len(N.on(o, "res", "cap")) <= 3:
                            done.add(o)
                            todo.append((o, f"{r}:{pad_of(r, o)}"))
    # medium
    for net in N.signals:
        conn = [(r, p) for r, p in N.nets[net] if N.kind(r) == "conn"]
        ics, own = {r for r, _ in ic_pins(net)}, the_ic(net)
        small = N.on(net, "res", "cap", "diode", "ind", "other", "fet")
        for r in small:
            me, k = f"{r}:{pad_of(r, net)}", N.kind(r)
            if N.only_rails(r, net):
                if conn and k == "diode":
                    add(me, "%s:%s" % conn[0], "medium", f"diode from connector net {net} to a rail (clamp, ESD, reverse polarity)", "structure")
                elif conn and k == "res" and (ohms(N.parts[r]["value"]) or 1e9) <= TERM_MAX:
                    add(me, "%s:%s" % conn[0], "medium", f"termination of connector net {net}", "structure")
                elif own and k == "cap":
                    add(me, "%s:%s" % own, "medium", f"cap at the pin on {net}", "structure")
                elif conn and k == "cap" and not ics:
                    add(me, "%s:%s" % conn[0], "medium", f"cap at the connector on {net}", "structure")
                elif own and len(ics) == 1 and not conn and all(N.only_rails(z, net) for z in small):
                    add(me, "%s:%s" % own, "medium", f"between pin and rail, nothing else on {net}", "structure")
            elif k == "res" and len(N.pins[r]) == 2:
                o = next(v["net"] for v in N.pins[r].values() if v["net"] != net) if len({v["net"] for v in N.pins[r].values()}) == 2 else net
                far = [(q, p) for q, p in N.nets[o] if N.kind(q) == "conn"]
                if conn and {q for q, _ in conn} & {q for q, _ in far}:
                    add(me, "%s:%s" % conn[0], "medium", "between two pins of one connector", "structure")
                elif (ohms(N.parts[r]["value"]) or 1e9) <= SERIES_MAX and (ics or conn) and (ic_pins(o) or far) and natural(net) < natural(o):
                    rank = {"output": 3, "power_out": 3, "tri_state": 2, "bidirectional": 2, "input": 0}
                    ends = [(rank.get(N.pins[q][p]["type"], 1), N.kind(q) == "conn", n, q, p) for n in (net, o) for q, p in N.nets[n] if N.kind(q) in ANCHORS]
                    top = max(e[:2] for e in ends)
                    _, _, n, q, p = next(e for e in ends if e[:2] == top)
                    add(f"{r}:{pad_of(r, n)}", f"{q}:{p}", "medium", "series resistor at the driving end", "structure")
    # medium: clamp arrays, at the connector if one of their nets has one, else at the IC with most of their nets
    for c in [r for r in sorted(N.parts, key=natural) if N.kind(r) == "clamp"]:
        ends = [(k == "conn", q, p, pad) for pad, v in sorted(N.pins[c].items(), key=lambda t: natural(t[0])) if v["net"] in N.signals
                for q, p in N.nets[v["net"]] for k in [N.kind(q)] if k in ANCHORS]
        ends = [e for e in ends if e[0]] or ends
        if ends:
            n = Counter(e[1] for e in ends)
            best = min(n, key=lambda q: (-n[q], natural(q)))
            for _, q, p, pad in [e for e in ends if e[1] == best]:
                add(f"{c}:{pad}", f"{q}:{p}", "medium", "clamp array on this line", "structure")
    # medium: differential pairs
    for p_net, n_net in diff_pairs(N):
        a, b = ({r for r, _ in N.nets[n]} for n in (p_net, n_net))
        both = sorted(a & b, key=natural)
        ends = [r for r in both if N.kind(r) == "ic"] or [r for r in both if N.kind(r) == "conn"]
        for r in both:
            if ends and r != ends[0]:
                for n in (p_net, n_net):
                    add(f"{r}:{pad_of(r, n)}", f"{ends[0]}:{pad_of(ends[0], n)}", "medium",
                        f"differential pair {p_net.split('/')[-1]}/{n_net.split('/')[-1]}", "name")
    return links, warn


def diff_pairs(N):
    out = []
    names = set(N.signals)
    for n in N.signals:
        for pat, neg in PAIRS:
            if re.search(pat, n):
                m = n[:-2] + neg if neg == "DN" else n[:-1] + (neg or "-")
                if m in names and len({r for r, _ in N.nets[n]} & {r for r, _ in N.nets[m]}) >= 2:
                    out.append((n, m))
                break
    return out

# ---------------------------------------------------------------- grouping


class Groups:
    """Union of parts; a group has at most one anchor (parallel connectors count as one)."""

    def __init__(self, N):
        self.N, self.up = N, {r: r for r in N.parts}
        self.anchor = {r: r if N.kind(r) in ANCHORS else None for r in N.parts}

    def top(self, r):
        while self.up[r] != r:
            r = self.up[r]
        return r

    def owner(self, r):
        return self.anchor[self.top(r)]

    def join(self, a, b, force=False):
        """a goes to the group of b; False if both have different anchors already."""
        ta, tb = self.top(a), self.top(b)
        if ta == tb:
            return True
        if self.anchor[ta] and self.anchor[tb] and not force:
            return False
        keep = self.anchor[tb] or self.anchor[ta]
        self.up[ta] = tb
        self.anchor[tb] = keep
        return True


def group(N, links):
    """Returns dict(groups {anchor: parts}, why {ref: reason}, unassigned [...], crossing [links], circuits [[refs]])."""
    G, why, cross = Groups(N), {}, []
    skip = {r for r in N.parts if N.kind(r) in ("mech", "test")}
    # connectors wired in parallel are one interface
    conn = [r for r in sorted(N.parts, key=natural) if N.kind(r) == "conn"]
    for i, a in enumerate(conn):
        for b in conn[:i]:
            common = [n for n in N.signals if {a, b} <= {r for r, _ in N.nets[n]}]
            if len(common) >= 2 and G.owner(a) != G.owner(b) and G.join(a, b, force=True):
                why[a] = f"in parallel with {b} on {len(common)} nets [structure]"
                break
    for r, tgt in sorted(N.ov.get("assign", {}).items(), key=lambda t: natural(t[0])):
        G.join(r, tgt.split(":")[0], force=True)
        why[r] = f"assigned to {tgt} [override]"
    for cls in ("hard", "medium"):
        for x in [x for x in links if x["cls"] == cls]:
            a, b = x["a"].split(":")[0], x["b"].split(":")[0]
            was = G.top(a) == G.top(b)
            if a in skip or b in skip:
                continue
            if not G.join(a, b):
                cross.append(x)
            elif not was:
                new = a if a not in why and N.kind(a) not in ANCHORS else b
                why.setdefault(new, f"{cls}: {x['why']} [{x['basis']}{'?' if x['basis'] == 'name' else ''}]")
    # what is left without an owner: parts joined by small signal nets are one circuit and stay together
    free = [r for r in sorted(N.parts, key=natural) if r not in skip and not G.owner(r)]
    for n in N.signals:
        on = [r for r in dict.fromkeys(r for r, _ in N.nets[n]) if r not in skip]
        if len(on) <= GLUE_MAX:
            mine = [r for r in on if r in free]
            for r in mine[1:]:
                G.join(r, mine[0])
    circuits = {}
    for r in free:
        circuits.setdefault(G.top(r), []).append(r)
    circuits = list(circuits.values())
    undecided = {}
    moved = True
    left = list(circuits)
    while moved:
        moved = False
        for c in list(left):
            score, hint = claims(N, G, c, skip)
            if not score:
                continue
            best = max(score.values())
            win = [a for a in score if score[a] == best]
            if len(win) > 1:
                conns = [a for a in win if N.kind(a) == "conn"]
                win = conns if len(conns) == 1 else win
            if len(win) == 1:
                G.join(c[0], win[0])
                for r in c:
                    why.setdefault(r, f"weak: {hint[win[0]]}" + (f", with its circuit of {len(c)} parts" if len(c) > 1 else "") + " [structure]")
                left.remove(c)
                undecided.pop(c[0], None)
                moved = True
            else:
                undecided[c[0]] = sorted(win, key=natural)
    unassigned = []
    for c in left:
        cand, suggest, text = undecided.get(c[0]), None, "between blocks"
        if cand:
            same = [a for a in cand if N.parts[a]["sheet"] == N.parts[c[0]]["sheet"]]
            twin = next((d for d in circuits if len(d) > 2 and d not in left and G.owner(d[0]) in cand and same_circuit(N, d, c)), None)
            suggest = G.owner(twin[0]) if twin else same[0] if len(same) == 1 else None
            text += f", same circuit as {' '.join(twin)}" if twin else ", same sheet as the suggestion" if suggest else ""
        else:
            cand, suggest, text = rail_owner(N, G, c)
        unassigned += [dict(ref=r, suggested=suggest, candidates=cand, why=text) for r in c]
    # test points follow the net they probe
    for t in [r for r in sorted(N.parts, key=natural) if N.kind(r) == "test"]:
        nets = {q["net"] for q in N.pins[t].values()}
        own = sorted({G.owner(r) for n in nets if n not in N.rails for r, _ in N.nets[n] if N.kind(r) not in ("test", "mech")} - {None}, key=natural)
        if len(own) == 1:
            G.join(t, own[0])
            why[t] = f"weak: probes a net of {own[0]} only [structure]"
        elif own:
            unassigned.append(dict(ref=t, suggested=None, candidates=own, why="test point on a net between blocks"))
        else:
            cand, suggest, text = rail_owner(N, G, [t])
            unassigned.append(dict(ref=t, suggested=suggest, candidates=cand, why="test point, " + text))
    groups = {}
    for r in sorted(N.parts, key=natural):
        if N.kind(r) != "mech" and G.owner(r):
            groups.setdefault(G.owner(r), []).append(r)
    return dict(groups=groups, why=why, unassigned=sorted(unassigned, key=lambda u: natural(u["ref"])), crossing=cross, circuits=circuits)


def claims(N, G, circuit, skip):
    """Which anchors a discrete circuit serves: a net it shares with a connector alone counts most (it is that connector's
    interface circuit), then IC pins, input pins double; without either, the owner of the neighbouring parts."""
    score, hint, me = Counter(), {}, set(circuit)
    nets = sorted({q["net"] for r in circuit for q in N.pins[r].values()} & set(N.signals), key=natural)
    for n in nets:
        others = [(r, p) for r, p in N.nets[n] if r not in me and r not in skip]
        conn = {G.owner(r) for r, _ in others if N.kind(r) == "conn"} - {None}
        ics = {G.owner(r): 1 + any(N.pins[q][p]["type"] == "input" for q, p in others if G.owner(q) == G.owner(r))
               for r, _ in others if N.kind(r) == "ic" and G.owner(r)}
        if conn or ics:
            got = {a: 1 if ics else 3 for a in conn}
            for a, v in ics.items():
                got[a] = got.get(a, 0) + v
        else:
            got = {G.owner(r): 1 for r, _ in others if G.owner(r)}
        for a, v in got.items():
            score[a] += v
            hint.setdefault(a, f"joined to {a} by {n}")
    return score, hint


def rail_owner(N, G, circuit):
    """(candidates, suggestion, why) for parts that only touch rails: one IC/connector on the rail in the same sheet, else the
    one that feeds the rail there."""
    sheet = N.parts[circuit[0]]["sheet"]
    rails = sorted({q["net"] for r in circuit for q in N.pins[r].values()} & set(N.supply), key=natural)
    if not rails:
        return [], None, "ground or open pins only"
    all_c, single = set(), {}
    for n in rails:
        cand, src = {}, set()
        for r, p in N.nets[n]:
            k, a = N.kind(r), G.owner(r)
            if r in circuit or not a or k not in ("ic", "conn", "ind"):
                continue
            feeds = N.pins[r][p]["type"] == "power_out" or k == "ind" and any(q["net"] in N.switch for q in N.pins[r].values())
            if k == "ind" and not feeds:
                continue
            cand.setdefault(a, set()).add(N.parts[r]["sheet"])
            if feeds and N.parts[r]["sheet"] == sheet:
                src.add(a)
        near = sorted((a for a in cand if sheet in cand[a]), key=natural) or sorted(cand, key=natural)
        all_c |= set(near)
        if len(near) == 1:
            single[near[0]] = f"rail {n}, {near[0]} is the only block on it" + (" in this sheet" if sheet in cand[near[0]] else "")
        elif len(src) == 1:
            single[min(src)] = f"rail {n}, fed by {min(src)}"
    if len(single) == 1:
        a, text = next(iter(single.items()))
        return sorted(all_c, key=natural), a, "supply only: " + text
    return sorted(all_c, key=natural), None, "supply only: rail " + ", ".join(rails) + (", several blocks use it" if all_c else ", no block on it")

# ---------------------------------------------------------------- repeated channels


def same_circuit(N, A, B, limit=20000):
    """{ref of B: ref of A} if both part sets have the same parts, values, footprints and pad connections, else None."""
    if len(A) != len(B):
        return None
    sets = (set(A), set(B))

    def label(r):
        p = N.parts[r]
        return (p["kind"], "" if p["kind"] in ("test", "conn") else p["value"], p["footprint"], tuple(sorted(N.pins[r])))

    def where(n, s):
        if n in N.rails:
            return n
        inside = sum(1 for r, _ in N.nets[n] if r in s)
        return (inside, inside < len(N.nets[n]))
    if Counter(map(label, A)) != Counter(map(label, B)):
        return None
    order, seen = [], set()                         # connected order: mismatches show early
    for s in sorted(A, key=lambda r: (-len(N.pins[r]), natural(r))):
        todo = [s]
        while todo:
            r = todo.pop(0)
            if r in seen:
                continue
            seen.add(r)
            order.append(r)
            todo += sorted({q for p in N.pins[r].values() if p["net"] not in N.rails for q, _ in N.nets[p["net"]] if q in sets[0]} - seen, key=natural)
    steps = [0]

    def step(i, parts, nets, used):
        steps[0] += 1
        if steps[0] > limit:
            return None
        if i == len(order):
            return {v: k for k, v in parts.items()}
        a = order[i]
        for b in sorted(sets[1] - used, key=natural):
            if label(a) != label(b):
                continue
            new, ok = dict(nets), True
            taken = set(new.values())
            for pad, p in N.pins[a].items():
                x, y = p["net"], N.pins[b][pad]["net"]
                if x in new:
                    ok = new[x] == y
                else:
                    ok = y not in taken and where(x, sets[0]) == where(y, sets[1])
                    new[x] = y
                    taken.add(y)
                if not ok:
                    break
            if ok:
                r = step(i + 1, {**parts, a: b}, new, used | {b})
                if r:
                    return r
        return None
    return step(0, {}, {}, set())

# ---------------------------------------------------------------- proposal


def boundary(N, parts):
    """(ports, rails) of a part set: signal nets and rails that also reach parts outside."""
    s = set(parts)
    leave = {n for r in parts for n in [p["net"] for p in N.pins[r].values()] if any(q not in s for q, _ in N.nets[n])}
    return sorted(leave - N.rails, key=natural), sorted(leave & N.rails, key=natural)


def neighbours(N, blocks, links):
    """Pairs of blocks by number of signal nets between them; next to it the short links that cross the border."""
    at = {r: name for name, b in blocks.items() for r in b["parts"]}
    wires, tight = Counter(), Counter()
    for n in N.signals:
        on = sorted({at[r] for r, _ in N.nets[n] if r in at}, key=natural)
        for i, a in enumerate(on):
            for b in on[i + 1:]:
                wires[a, b] += 1
    for x in links:
        a, b = (at.get(x[k].split(":")[0]) for k in ("a", "b"))
        if a and b and a != b:
            tight[tuple(sorted((a, b), key=natural))] += 1
    order = sorted(set(wires) | set(tight), key=lambda p: (-wires[p], -tight[p], natural(p[0]), natural(p[1])))
    return [dict(blocks=list(p), wires=wires[p], short_links=tight[p]) for p in order]


def new_anchor(N, parts):
    """Anchor for a block whose own anchor is placed by the mechanics: the part with most signal pins, transistors first."""
    return max(parts, key=lambda r: (N.kind(r) in ANCHORS, sum(p["net"] in N.signals for p in N.pins[r].values()), N.kind(r) == "fet", [-ord(c) for c in r]))


def propose(N, take=False):
    links, warn = classify(N)
    g = group(N, links)
    ov, out = N.ov, {}
    names, drop = ov.get("names", {}), set(ov.get("exclude", []))
    groups, single, free = {a: list(p) for a, p in g["groups"].items()}, [], []
    for u in g["unassigned"]:
        if u["ref"] in drop:
            continue
        if take and u["suggested"] in groups:
            groups[u["suggested"]].append(u["ref"])
            g["why"][u["ref"]] = f"suggested: {u['why']} [structure]"
        else:
            free.append(u)
    for a in sorted(groups, key=natural):
        parts = sorted((r for r in groups[a] if r not in drop), key=natural)
        if len(parts) < 2:
            single += parts
            continue
        anchor = a if a in parts else new_anchor(N, parts)
        name = names.get(a, a)
        if name in out:
            raise PlanError(f"overrides: names: two blocks called {name}")
        ports, rails = boundary(N, parts)
        out[name] = dict(status="proposed", anchor=anchor, anchor_rot=None, parts=parts, max_size=None, ports={n: None for n in ports}, rails=rails,
                         rules=dict(near=[], apart=[]), same_as=None, why={r: g["why"].get(r, "anchor" if r in (a, anchor) else "") for r in parts})
    at = {r: n for n, b in out.items() for r in b["parts"]}
    apart = []
    for x in links:
        a, b = (at.get(x[k].split(":")[0]) for k in ("a", "b"))
        if x["cls"] == "hard" and a and a == b:
            out[a]["rules"]["near"].append(near_rule(x))
    for x in ov.get("repel", []):
        rule = {k: x[k] for k in ("a", "b", "limit", "source") if k in x}
        rule.setdefault("limit", None)
        rule.setdefault("class", "hard")
        ends = []
        for k in ("a", "b"):
            if str(x.get(k, "")).startswith("net:"):
                if x[k][4:] not in N.nets:
                    raise PlanError(f"overrides: repel: no net {x[k][4:]}")
                ends.append({at.get(r) for r, _ in N.nets[x[k][4:]]})
            elif N.net(*(str(x.get(k, "")) + ":").split(":")[:2]) is None:
                raise PlanError(f"overrides: repel: {x.get(k)} is not a pad in the netlist")
            else:
                ends.append({at.get(x[k].split(":")[0])})
        common = sorted((ends[0] & ends[1]) - {None}, key=natural)
        for n in common:
            out[n]["rules"]["apart"].append(dict(rule))
        if not common or len(ends[0] | ends[1]) > 1:
            apart.append(rule)
    done = []
    for name in sorted(out, key=natural):           # repeated blocks point at the first of their kind
        for src in done:
            m = same_circuit(N, out[src]["parts"], out[name]["parts"])
            if m:
                out[name].update(same_as=dict(block=src, map=dict(sorted(m.items(), key=lambda t: natural(t[0]))), mirror=False), rules=dict(near=[], apart=[]))
                break
        else:
            done.append(name)
    order = sorted(out, key=lambda n: (-len(out[n]["parts"]), natural(n)))
    plan = dict(note="Proposed by block_plan.py from the netlist; the owner confirms. Format: block_check.py header.",
                blocks={n: out[n] for n in order}, apart=apart, unassigned=free, single=single, excluded=sorted(drop, key=natural))
    twins, circ = [], [c for c in g["circuits"] if len(c) > 2]
    while circ:
        c, circ = circ[0], circ[1:]
        same = [d for d in circ if same_circuit(N, c, d)]
        if same:
            twins.append([c] + same)
            circ = [d for d in circ if d not in same]
    crossing = [x for x in links if at.get(x["a"].split(":")[0]) != at.get(x["b"].split(":")[0])]
    near = neighbours(N, dict(plan["blocks"], **{r: dict(parts=[r]) for r in single}), links)
    return plan, dict(links=links, warnings=warn, twins=twins, crossing=crossing, neighbours=near)


def near_rule(x):
    return {"a": x["a"], "b": x["b"], "limit": x["limit"], "class": "hard", "source": x["source"], "why": x["why"],
            "basis": x["basis"] + ("?" if x["basis"] == "name" else "")}


def compare(N, plan, new):
    """Differences between the owner's plan and the netlist/proposal: (what must be answered, what is only worth knowing)."""
    must, info = [], []
    known = {r: n for n, b in plan["blocks"].items() for r in b["parts"]}
    aside = {u["ref"] for u in plan.get("unassigned", [])} | set(plan.get("single", [])) | set(plan.get("excluded", []))
    prop = {r: n for n, b in new["blocks"].items() for r in b["parts"]}
    hint = {u["ref"]: u["suggested"] for u in new["unassigned"]}
    pair = {}                                       # block of the proposal -> block of the plan with the same anchor or most parts
    for n, b in new["blocks"].items():
        c = Counter(known[r] for r in b["parts"] if r in known)
        pair[n] = known.get(b["anchor"]) or (min(c, key=lambda k: (-c[k], natural(k))) if c else None)
    for r in sorted(N.parts, key=natural):
        if N.kind(r) != "mech" and r not in known and r not in aside:
            to = pair.get(prop.get(r)) or prop.get(r) or hint.get(r)
            must.append(f"added: {r} ({N.parts[r]['value']}) is in the netlist but not in the plan" + (f"; proposal: {to}" if to else ""))
    for r in sorted((set(known) | aside) - set(N.parts), key=natural):
        must.append(f"removed: {r} is in the plan ({known.get(r, 'not in a block')}) but not in the netlist")
    for r, names in in_two_blocks(plan).items():
        must.append(f"in two blocks: {r} is in {' and '.join(names)}")
    for r in sorted(known, key=natural):
        if r in prop and pair[prop[r]] != known[r]:
            info.append(f"placed differently: {r} is in {known[r]}, the proposal puts it with {pair[prop[r]] or prop[r]}: "
                        + new["blocks"][prop[r]]["why"].get(r, ""))
    hard = {frozenset((x["a"], x["b"])): x for x in classify(N)[0] if x["cls"] == "hard"}
    for n, b in plan["blocks"].items():
        mine = [r for r in b["parts"] if r in N.parts]
        ports, rails = boundary(N, mine)
        if b.get("same_as"):
            src = [r for r in plan["blocks"][b["same_as"]["block"]]["parts"] if r in N.parts]
            m = b["same_as"]["map"]
            if not (same_circuit(N, src, mine) and _map_holds(N, m)):
                must.append(f"{n}: no longer the same circuit as {b['same_as']['block']}")
            continue
        for x in sorted(set(ports) - set(b.get("ports") or {}), key=natural):
            must.append(f"{n}: net {x} leaves the block but is not among its ports")
        for x in sorted(set(b.get("ports") or {}) - set(ports), key=natural):
            must.append(f"{n}: port {x} no longer leaves the block")
        if set(rails) != set(b.get("rails") or []):
            must.append(f"{n}: rails are {', '.join(rails)}, the plan has {', '.join(b.get('rails') or []) or 'none'}")
        rules = (b.get("rules") or {}).get("near") or []
        have = {frozenset((r["a"], r["b"])): r for r in rules}
        for k, x in hard.items():
            if k not in have and all(e.split(":")[0] in mine for e in k):
                must.append(f"{n}: no rule for {x['a']} - {x['b']} ({x['why']}, {x['basis']})")
        for r in rules + ((b.get("rules") or {}).get("apart") or []):
            for e in (r["a"], r["b"]):
                gone = e[4:] not in N.nets if e.startswith("net:") else N.net(*e.split(":", 1)) is None
                if gone:
                    must.append(f"{n}: rule {r['a']} - {r['b']}: {e} is not in the netlist")
        for k, r in have.items():
            if r.get("basis") == "field" and k not in hard:
                must.append(f"{n}: rule {r['a']} - {r['b']} came from a Decouples field that now says something else")
    return must, info


def _map_holds(N, m):
    nets = {}
    for b, a in m.items():
        if a not in N.parts or b not in N.parts or set(N.pins[a]) != set(N.pins[b]):
            return False
        for pad, p in N.pins[a].items():
            if nets.setdefault(p["net"], N.pins[b][pad]["net"]) != N.pins[b][pad]["net"]:
                return False
    return len(set(nets.values())) == len(nets)


def geometry(N, pcb=None, lib=None):
    """{ref: Part} from the board, or from the .kicad_mod files of a library folder."""
    if pcb:
        return Board(pcb).parts
    out, cache = {}, {}
    for r, p in N.parts.items() if lib else ():
        f = os.path.join(lib, p["footprint"].split(":")[-1] + ".kicad_mod")
        if f not in cache:
            cache[f] = read_footprint(parse(open(f, encoding="utf-8").read()), placed=False) if os.path.exists(f) else None
        if cache[f]:
            out[r] = cache[f]
    return out


def court(part):
    xs, ys = [q[0] for q in part.court], [q[1] for q in part.court]
    if not xs:
        return 0.0, 0.0, 0.0, 0.0
    return min(xs) - part.x, min(ys) - part.y, max(xs) - part.x, max(ys) - part.y


def show(N, plan, x, geo, all_links):
    print("Rails (reason):")
    for n in sorted(N.ground, key=natural):
        print(f"  {n:<28} ground")
    for n in sorted(N.supply, key=natural):
        print(f"  {n:<28} {N.supply[n][0]} [{N.supply[n][1]}{'?' if N.supply[n][1] == 'name' else ''}]")
    for w in x["warnings"]:
        print("WARNING " + w)
    d = N.doubts()
    print(f"\nLook at ({len(d)}), not classified by this script:" + "".join(f"\n  {q}" for q in d) if d else "\nLook at: nothing left unexplained")
    dec = N.ov.get("decouple") or DECOUPLE
    print(f"\nLimits used: decoupling {dec['limit']:g} mm ({dec['source']}); series resistor <= {SERIES_MAX:g} ohm, termination <= {TERM_MAX:g} ohm "
          f"(this script's guess); all other limits are empty and come from the register")
    c = Counter(k["cls"] for k in x["links"])
    guess = sum(k["basis"] == "name" for k in x["links"])
    print(f"\nLinks: {c['hard']} hard, {c['medium']} medium, {guess} of them guessed from a net or pin name (name?); the rest is weak")
    if all_links:
        for k in x["links"]:
            print(f"  {k['cls']:<7}{k['a']:<10} -> {k['b']:<10} {k['why']} [{k['basis']}{'?' if k['basis'] == 'name' else ''}]")
    print(f"\nProposed blocks ({len(plan['blocks'])}):")
    for n, b in plan["blocks"].items():
        area = sum((q[2] - q[0]) * (q[3] - q[1]) for q in (court(geo[r]) for r in b["parts"] if r in geo))
        extra = f", same circuit as {b['same_as']['block']}" if b["same_as"] else ""
        print(f"  {n:<10} {N.parts[b['anchor']]['value'][:20]:<21}{len(b['parts']):>3} parts" + (f", courtyards {area:.0f} mm2" if area else "") +
              f", {len(b['ports'])} ports, {len(b['rules']['near'])} hard rules{extra}")
        print("             " + " ".join(b["parts"]))
    if plan["single"]:
        print("  alone: " + " ".join(plan["single"]))
    if plan["unassigned"]:
        print(f"\nUnassigned ({len(plan['unassigned'])}), to be placed by the owner:")
        for u in plan["unassigned"]:
            to = f"-> {u['suggested']}" if u["suggested"] else ("candidates " + ", ".join(u["candidates"]) if u["candidates"] else "no candidate")
            print(f"  {u['ref']:<7}{N.parts[u['ref']]['value'][:16]:<17}{to:<28} {u['why']}")
    if x["crossing"]:
        print("\nShort links between two blocks (merge them with \"assign\", or accept the length):")
        for k in x["crossing"]:
            print(f"  {k['cls']:<7}{k['a']:<10} -> {k['b']:<10} {k['why']}")
    if x["twins"]:
        print("\nRepeated circuits (solve one, repeat it):")
        for t in x["twins"]:
            print(f"  {len(t)} x {len(t[0])} parts: " + " | ".join(" ".join(c) for c in t))
    print("\nNeighbours by number of wires (which blocks stand side by side; says nothing about length):")
    for p in x["neighbours"][:25]:
        print(f"  {p['wires']:>3} wires  {p['blocks'][0]} - {p['blocks'][1]}" + (f"   ({p['short_links']} short links cross)" if p["short_links"] else ""))
    if len(x["neighbours"]) > 25:
        print(f"  ... {len(x['neighbours']) - 25} more pairs")
    rules = [r for b in plan["blocks"].values() for r in no_source(b["rules"])]
    if rules:
        print(f"\n{len(rules)} hard rules have no limit and source yet: take them from the datasheets' layout sections.")

# ---------------------------------------------------------------- package


def design_rules(pro, nets):
    """({class: values}, {net: class}) from the .kicad_pro, or (None, None)."""
    if not pro or not os.path.exists(pro):
        return None, None
    s = json.load(open(pro, encoding="utf-8")).get("net_settings", {})
    keys = ("clearance", "track_width", "via_diameter", "via_drill", "diff_pair_width", "diff_pair_gap")
    cls = {c["name"]: {k: c.get(k) for k in keys} for c in s.get("classes", [])}
    of = {}
    for n in nets:
        hit = [p["netclass"] for p in s.get("netclass_patterns") or [] if p["pattern"] == n or fnmatch.fnmatchcase(n, p["pattern"])]
        hit += [c for c in ((s.get("netclass_assignments") or {}).get(n) or [])]
        of[n] = hit[0] if hit else "Default"
    return cls, of


def package(N, plan, name, geo, pro, links, plan_path="hardware/blocks.json"):
    b = plan["blocks"][name]
    parts, s = [r for r in b["parts"] if r in N.parts], set(b["parts"])
    rules, ports, rails, size = effective(plan, name, lambda r, p: list(N.pins[r]) if p is None else N.net(r, p))
    nets = sorted({p["net"] for r in parts for p in N.pins[r].values()}, key=natural)
    inner = [n for n in nets if n not in ports and n not in rails and sum(r in s for r, _ in N.nets[n]) > 1]
    cls, of = design_rules(pro, nets)
    todo = [f"port {n}: no side yet" for n, side in ports.items() if side is None] + ([] if size else ["no maximum size yet"])
    todo += [f"rule {r['a']} - {r['b']}: no limit yet" for k in rules for r in rules[k] if r.get("limit") is None]
    todo += [f"rule {r['a']} - {r['b']}: hard, but without a source" for r in no_source(rules) if r.get("limit") is not None]
    todo += [f"{r}: no footprint geometry" for r in parts if r not in geo]
    o = [f"# Block {name}", "", f"Status in the plan: **{b.get('status', 'proposed')}**. Anchor {b['anchor']} "
         f"({N.parts[b['anchor']]['value']}), {len(parts)} parts, {len(inner)} inner nets.", "",
         "Place and route these parts as one unit, against the rules below, without the rest of the board. Work only on this block and write",
         "only its own files; do not change parts, values, nets, footprints, limits, the plan or another block.", ""]
    if todo:
        o += ["## Open: settle these with the owner first", ""] + [f"- {t}" for t in todo] + [""]
    o += ["## Frame", "", "- Sides are board directions seen from the top, N up"
          + (f", with {b['anchor']} at {b['anchor_rot']:g} degrees." if b.get("anchor_rot") is not None else "."),
          "- Maximum size (all courtyards): " + (f"{size[0]:g} x {size[1]:g} mm" if size else "NOT SET") + ".", "",
          "## Parts", "", "| Ref | Value | Footprint | Courtyard mm | Pads: net |", "|---|---|---|---|---|"]
    for r in parts:
        q = local(geo[r])["courtyard"] if r in geo else None
        pads = "; ".join(f"{p}: {v['net']}" for p, v in sorted(N.pins[r].items(), key=lambda t: natural(t[0])) if not v["net"].startswith("unconnected-"))
        dims = f"{q[2] - q[0]:.1f} x {q[3] - q[1]:.1f}" if q else "?"
        o.append(f"| {r} | {N.parts[r]['value']} | {N.parts[r]['footprint'].split(':')[-1]} | {dims} | {pads} |")
    o += ["", "## Rules (copper edge to copper edge of the two pads, mm)", "", "| Rule | From | To | Limit | Class | Source |", "|---|---|---|---|---|---|"]
    for k, sign in (("near", "<="), ("apart", ">=")):
        for r in rules[k]:
            limit = f"{sign} {r['limit']:g}" if r.get("limit") is not None else "NOT SET"
            why = f" ({r['why']})" if r.get("why") else ""
            o.append(f"| {k} | {r['a']} | {r['b']} | {limit} | {r.get('class', 'hard')} | {r.get('source') or 'MISSING'}{why} |")
    have = {frozenset((r["a"], r["b"])) for r in rules["near"]}
    med = [x for x in links if x["cls"] == "medium" and {x["a"].split(":")[0], x["b"].split(":")[0]} <= s and frozenset((x["a"], x["b"])) not in have]
    if med:
        o += ["", "Keep short as well, no limit given:", ""] + [f"- {x['a']} to {x['b']}: {x['why']}" for x in med]
    o += ["", "## Nets", "", "Routed inside the block: " + (", ".join(inner) or "none") + ".", "",
          "Ports (the net leaves the block on this side; bring a pad or its track there, unobstructed):", ""]
    o += [f"- {n}: {ports[n] or 'SIDE NOT SET'}, from " + ", ".join(f"{r}:{p}" for r, p in N.nets.get(n, []) if r in s)
          for n in sorted(ports, key=natural)] or ["- none"]
    o += ["", "Rails (poured or joined at board level; leave room for the vias): " + (", ".join(rails) or "none") + ".", ""]
    if cls is not None:
        o += ["Design rules:", ""]
        for c in sorted(set(of.values())):
            values = ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in cls.get(c, {}).items() if v is not None)
            o.append(f"- {c}: {values}" + ("" if c == "Default" else "; nets " + ", ".join(n for n in nets if of[n] == c)))
        o.append("")
    else:
        o += ["Design rules: no .kicad_pro given; take track widths, clearance and vias from the project's net classes.", ""]
    o += ["## Accepted when", "", f"- `block_check.py {plan_path} <your board> {name}` ends with PASS: every rule, size, ports, every inner net routed.",
          "- KiCad's DRC with the project's rules shows no error inside the block.",
          "- Decoupling caps reach their pins on copper without a via (pcb-audit's `check_decoupling.py`; not part of block_check).",
          "- No two-pin part is entered from the side or from behind, no track detours around its own part.", "",
          "A limit that cannot be met is reported with the best value reached and what stands in the way; it is not rounded or left out.", "",
          "## Return", "", f"- `{name}.kicad_pcb`: only this block's parts, tracks, vias and pours, references and net names unchanged.",
          "- The output of block_check.py on that file, and one line per rule that is not met.",
          "- What the arrangement needs from the board: free lanes in front of the ports, copper to keep clear on the other side.", "",
          "## Geometry", "", "Bounding box of each pad (centre x/y, w, h) relative to the footprint origin, footprint at 0 degrees, y down, mm;",
          "side B is stored mirrored, as in the board file.", "", "```json"]
    data = dict(block=name, anchor=b["anchor"], max_size=size, ports=ports, rails=rails, inner_nets=inner, rules=rules, parts={})
    for r in parts:
        nets_of = {p: v["net"] for p, v in sorted(N.pins[r].items(), key=lambda t: natural(t[0]))}
        d = dict(value=N.parts[r]["value"], footprint=N.parts[r]["footprint"], nets=nets_of)
        if r in geo:
            d.update(local(geo[r]))
        data["parts"][r] = d
    o += [json.dumps({k: v for k, v in data.items() if k != "parts"})[:-1] + ', "parts": {']
    o += [f"{json.dumps(r)}: {json.dumps(d)}" + ("," if i < len(parts) - 1 else "") for i, (r, d) in enumerate(data["parts"].items())] + ["}}", "```", ""]
    return "\n".join(o), todo


def local(part):
    """Pads and courtyard in the footprint's own frame (undoes position and angle on the board)."""
    from block_check import rot

    def back(q):
        x, y = rot(q[0] - part.x, q[1] - part.y, -part.deg)
        return x, y
    c = [back(q) for q in part.court]
    pads = []
    for p in part.pads:
        e = [back(q) for pts, r in p.cores for q in pts]
        r = max(k[1] for k in p.cores)
        x0, x1, y0, y1 = min(q[0] for q in e) - r, max(q[0] for q in e) + r, min(q[1] for q in e) - r, max(q[1] for q in e) + r
        pads.append(dict(pad=p.num, x=round((x0 + x1) / 2, 3) + 0.0, y=round((y0 + y1) / 2, 3) + 0.0, w=round(x1 - x0, 3), h=round(y1 - y0, 3),
                         layers=[z for z in p.layers if z.endswith(".Cu")]))
    xs, ys = [q[0] for q in c], [q[1] for q in c]
    return dict(side=part.side, courtyard=[round(v, 3) for v in (min(xs), min(ys), max(xs), max(ys))] if c else None, pads=pads)

# ---------------------------------------------------------------- self-test


def _netlist(path, parts, nets):
    """parts: {ref: (value, sheet, Decouples)}; nets: {name: "U1.1/VDD/power_in R1.1"}"""
    o = ['(export (version "E") (components']
    for r, (v, sheet, dec) in parts.items():
        lib = re.sub("[0-9]", "", r)
        o.append(f'(comp (ref "{r}") (value "{v}") (footprint "lib:{lib}") (fields (field (name "Decouples") "{dec}"))'
                 f' (sheetpath (names "{sheet}")))')
    o.append(") (nets")
    for n, nodes in nets.items():
        o.append(f'(net (code "1") (name "{n}")')
        for x in nodes.split():
            pin, func, typ = (x.split("/") + ["", "passive"])[:3] if x.count("/") >= 2 else (x, "", "passive")
            r, p = pin.split(".")
            o.append(f'(node (ref "{r}") (pin "{p}") (pinfunction "{func + "_" + p if func else ""}") (pintype "{typ}"))')
        o.append(")")
    with open(path, "w") as f:
        f.write(" ".join(o) + "))")
    return path


def _demo(decouples="U2:1"):
    """Converter U1, MCU U2 with crystal, two identical transistor channels at J1 and J2, a clamp and bulk caps."""
    P = {"U1": ("BUCK", "/p", ""), "L1": ("10u", "/p", ""), "C1": ("10u", "/p", "U1:1"), "C2": ("100n", "/p", ""),
         "C3": ("22u", "/p", "bulk"), "R1": ("12k", "/p", ""), "R2": ("3k9", "/p", ""),
         "U2": ("MCU", "/c", ""), "C4": ("100n", "/c", decouples), "Y1": ("8MHz", "/c", ""), "C5": ("12p", "/c", ""),
         "C6": ("12p", "/c", ""), "U3": ("RADIO", "/c", ""),
         "C7": ("10u", "/c", "bulk"), "R9": ("10k", "/c", ""), "J3": ("DC", "/p", ""), "TP1": ("IRQ", "/c", ""), "H1": ("M3", "/", "")}
    N = {"GND": "U1.2/GND/power_in U2.2/VSS/power_in U3.2/GND/power_in C1.2 C2.9 C3.2 R2.2 C4.2 C5.2 C6.2 C7.2 J3.2 Q1.2 Q2.2",
         "VIN": "U1.1/VIN/power_in C1.1 J3.1", "Net-(U1-SW)": "U1.3/SW/passive L1.1 C2.1", "Net-(U1-BST)": "U1.4/BST/passive C2.2",
         "+3V3": "L1.2 C3.1 R1.1 U2.1/VDD/power_in U3.1/VCC/power_in C4.1 C7.1 R9.1",
         "Net-(U1-FB)": "U1.5/FB/input R1.2 R2.1", "XI": "U2.3/PF0/bidirectional Y1.1 C5.1", "XO": "U2.4/PF1/bidirectional Y1.2 C6.1",
         "TXD": "U2.5/PA2/bidirectional U3.3/RX/bidirectional", "RXD": "U2.6/PA3/bidirectional U3.4/TX/bidirectional",
         "IRQ": "U2.7/PB0/bidirectional U3.5/IRQ/bidirectional R9.2 TP1.1"}
    N["GND"] = N["GND"].replace(" C2.9", "")
    for i in (1, 2):
        P.update({f"J{i}0": ("BUS", f"/s{i}", ""), f"Q{i}": ("NPN", f"/s{i}", ""), f"R{i}1": ("2k2", f"/s{i}", ""),
                  f"R{i}2": ("51", f"/s{i}", ""), f"D{i}": ("GBLC12", f"/s{i}", "")})
        N.update({f"DRV{i}": f"U2.{10 + i}/PB{i}/bidirectional R{i}1.1", f"B{i}": f"R{i}1.2 Q{i}.1", f"C{i}": f"Q{i}.3 R{i}2.1",
                  f"BUS{i}": f"R{i}2.2 J{i}0.1 D{i}.1"})
        N["GND"] += f" J{i}0.2 D{i}.2"
    return P, N


def self_test():
    import copy
    import tempfile
    tmp = tempfile.mkdtemp()
    f = os.path.join(tmp, "t.net")

    def run(ov=None, take=False, **kw):
        N = Net(_netlist(f, *_demo(**kw)), ov)
        return (N,) + propose(N, take)
    N, plan, x = run()
    B = plan["blocks"]
    assert set(N.supply) == {"VIN", "+3V3"} and N.ground == {"GND"} and set(N.switch) == {"Net-(U1-SW)"}, (N.supply, N.switch)
    assert B["U1"]["parts"] == ["C1", "C2", "L1", "R1", "R2", "U1"], B["U1"]["parts"]
    assert B["U2"]["parts"] == ["C4", "C5", "C6", "U2", "Y1"], B["U2"]["parts"]
    assert B["J10"]["parts"] == ["D1", "J10", "Q1", "R11", "R12"], B["J10"]      # the discrete channel is not cut in two
    assert B["J20"]["same_as"]["block"] == "J10" and B["J20"]["same_as"]["map"]["R21"] == "R11"
    link = {(k["a"], k["b"]): k for k in x["links"]}
    assert link["C4:1", "U2:1"]["cls"] == "hard" and link["C4:1", "U2:1"]["basis"] == "field"
    assert link["R1:2", "U1:5"]["basis"] == "name" and link["D1:1", "J10:1"]["cls"] == "medium"
    # nothing vanishes; many wires between U2 and U3 make them neighbours, not one block
    listed = [r for b in B.values() for r in b["parts"]] + [u["ref"] for u in plan["unassigned"]] + plan["single"]
    assert sorted(listed) == sorted(r for r in N.parts if r != "H1"), set(N.parts) ^ set(listed)
    free = {u["ref"]: u for u in plan["unassigned"]}
    assert free["C3"]["suggested"] == "U1" and free["C7"]["suggested"] is None and free["C7"]["candidates"] == ["U2", "U3"], free
    top = x["neighbours"][0]
    assert top["blocks"] == ["U2", "U3"] and top["wires"] == 3 and top["short_links"] == 0
    assert "U1" in {b for u in [run(take=True)[1]] for b, v in u["blocks"].items() if "C3" in v["parts"]}
    # overrides: target of a bulk cap, merge, exclude (new anchor), repel, forced class
    ov = {"assign": {"C7": "U3:1", "J3": "U1"}, "exclude": ["J10", "J20"], "names": {"U2": "mcu"},
          "repel": [{"a": "net:Net-(U1-SW)", "b": "R1:2", "limit": 3, "source": "t"}],
          "links": [{"a": "R11:1", "b": "U2:11", "class": "medium"}]}
    _, p2, x2 = run(ov)
    assert "C7" in p2["blocks"]["U3"]["parts"] and p2["blocks"]["U3"]["rules"]["near"][0]["b"] == "U3:1" and "J3" in p2["blocks"]["U1"]["parts"]
    assert p2["blocks"]["U1"]["rules"]["apart"][0]["limit"] == 3 and "mcu" in p2["blocks"] and "R11" in p2["blocks"]["mcu"]["parts"]
    assert p2["blocks"]["J20"]["anchor"] == "Q2" and "J20" not in p2["blocks"]["J20"]["parts"], p2["blocks"]["J20"]
    for bad in ({"assign": {"C7": "U3:77"}}, {"exclude": ["U99"]}, {"supply": ["NOPE"]}, {"decouple": {"limit": 2}}):
        try:
            run(bad)
            raise AssertionError(f"accepted {bad}")
        except PlanError:
            pass
    # same input, other order: same output
    P, M = _demo()
    P, M = dict(reversed(P.items())), {k: " ".join(reversed(v.split())) for k, v in reversed(M.items())}
    assert json.dumps(propose(Net(_netlist(f, P, M)))[0]) == json.dumps(plan)
    # planted: a Decouples field that names a pin on another net makes a warning, not a link
    _, _, x3 = run(decouples="U2:5")
    assert x3["warnings"] and not any(k["a"].startswith("C4:") and k["basis"] == "field" for k in x3["links"])
    # planted: a netlist without pin names and types says what it cannot see
    P, M = _demo()
    bare = Net(_netlist(f, P, {k: " ".join(q.split("/")[0] for q in v.split()) for k, v in M.items()}))
    assert any("no pin names" in w for w in classify(bare)[1]) and not x["warnings"]
    # planted: nets and parts of another kind of board are listed, not passed over
    assert N.doubts() == [], N.doubts()
    P, M = _demo()
    P.update({"Q8": ("NFET", "/m", ""), "Q9": ("NFET", "/m", ""), "J9": ("MOTOR", "/m", ""), "ZZ1": ("?", "/m", "")})
    M.update({"M_A": "Q8.1 Q9.3 J9.1 ZZ1.1", "BUSBAR": "Q8.3 J9.2 ZZ1.2"})
    odd = Net(_netlist(f, P, M)).doubts()
    assert any("net M_A" in t and "Q8, Q9" in t for t in odd) and any("ZZ1" in t for t in odd) and len(odd) == 2, odd
    assert len(Net(_netlist(f, P, M), {"signal": ["M_A"]}).doubts()) == 1
    lost = Net(_netlist(f, *[P, {("RETURN" if k == "GND" else k): " ".join(q.split("/")[0] for q in v.split()) for k, v in M.items()}]))
    assert not lost.ground and "no ground net" in lost.doubts()[0]
    assert Net(f, {"ground": ["RETURN"]}).ground == {"RETURN"}
    _, _, x4 = run({"decouple": {"limit": 1.2, "source": "K-07"}})
    assert {(k["limit"], k["source"]) for k in x4["links"] if k["basis"] == "field"} == {(1.2, "K-07")}
    run()
    # differences: none for the fresh plan; then part added, removed, in two blocks, moved, Decouples changed, port gone
    assert compare(N, plan, plan) == ([], [])
    q = copy.deepcopy(plan)
    q["blocks"]["U2"]["parts"] = ["C4", "C5", "R1", "U2", "Y1", "C99"]
    must, info = compare(N, q, plan)
    text = "\n".join(must)
    for t in ("added: C6", "removed: C99", "in two blocks: R1"):
        assert t in text, (t, must)
    q = copy.deepcopy(plan)
    q["blocks"]["U1"]["parts"].remove("R2")
    q["blocks"]["U2"]["parts"].append("R2")
    must, info = compare(N, q, plan)
    assert any("placed differently: R2" in t for t in info) and any("Net-(U1-FB) leaves the block" in t for t in must), (must, info)
    N4 = Net(_netlist(f, *_demo(decouples="bulk")))
    assert any("Decouples field that now says something else" in t for t in compare(N4, plan, propose(N4)[0])[0])
    # propose never writes over a plan
    pf = os.path.join(tmp, "blocks.json")
    q = copy.deepcopy(plan)
    q["blocks"]["U1"]["status"] = "confirmed"
    json.dump(q, open(pf, "w"))
    before = open(pf).read()
    _netlist(f, *_demo())
    assert cmd_propose(f, pf, quiet=True) == 0 and open(pf).read() == before
    try:
        cmd_propose(f, pf, replace=True, quiet=True)
        raise AssertionError("confirmed plan replaced")
    except PlanError:
        assert open(pf).read() == before
    # package: complete, machine-readable, open points named
    text, todo = package(N, plan, "U1", {}, None, x["links"])
    data = json.loads(text.split("```json")[1].split("```")[0])
    assert set(data["parts"]) == set(B["U1"]["parts"]) and data["parts"]["R1"]["nets"]["2"] == "Net-(U1-FB)" and "Net-(U1-SW)" in data["inner_nets"]
    assert any("no maximum size" in t for t in todo) and "MISSING" in text
    assert ohms("4.7k") == 4700 and ohms("4k7") == 4700 and ohms("22") == 22 and ohms("DNP") is None
    print("self-test ok")

# ---------------------------------------------------------------- commands


def read_overrides(path):
    if not path:
        return {}
    ov = json.load(open(path, encoding="utf-8"))
    bad = set(ov) - {"ground", "supply", "signal", "decouple", "assign", "anchors", "exclude", "links", "repel", "names", "note"}
    if bad:
        raise PlanError(f"{path}: unknown key {', '.join(sorted(bad))}")
    return ov


def cmd_propose(net, plan_path=None, overrides=None, pcb=None, lib=None, take=False, replace=False, links=False, quiet=False):
    N = Net(net, read_overrides(overrides))
    new, x = propose(N, take)
    say = (lambda *a: None) if quiet else print
    if not quiet:
        show(N, new, x, geometry(N, pcb, lib), links)
    if not plan_path:
        return 0
    if os.path.exists(plan_path):
        old = load_plan(plan_path)
        fixed = [n for n, b in old["blocks"].items() if b.get("status", "proposed") != "proposed"]
        if replace and fixed:
            raise PlanError(f"{plan_path}: not replaced, already confirmed: {', '.join(fixed)}")
        if not replace:
            must, info = compare(N, old, new)
            say(f"\n{plan_path} exists and was not changed. {len(must)} differences to answer, {len(info)} where the plan deviates from the proposal:")
            for t in must + info:
                say("  " + t)
            return 1 if must else 0
    with open(plan_path, "w", encoding="utf-8") as f:
        json.dump(new, f, indent=1, ensure_ascii=False)
        f.write("\n")
    say(f"\nwrote {plan_path}: every block is \"proposed\" until the owner confirms it")
    return 0


def cmd_package(a):
    plan, N = load_plan(a.plan_file), Net(a.net, read_overrides(a.overrides))
    names = a.blocks or [n for n, b in plan["blocks"].items() if b.get("status") == "confirmed" or a.draft and b.get("status", "proposed") == "proposed"]
    if not names:
        raise PlanError("no confirmed block; confirm one in the plan or use --draft")
    dup = in_two_blocks(plan)
    if dup:
        raise PlanError("part in two blocks: " + ", ".join(f"{r} ({' and '.join(n)})" for r, n in dup.items()))
    links, geo = classify(N)[0], geometry(N, a.pcb, a.lib)
    pro = a.pro or (os.path.splitext(a.pcb)[0] + ".kicad_pro" if a.pcb else None)
    os.makedirs(a.out, exist_ok=True)
    for n in names:
        if n not in plan["blocks"]:
            raise PlanError(f"no block {n} in the plan")
        b = plan["blocks"][n]
        gone = [r for r in b["parts"] if r not in N.parts]
        if gone:
            raise PlanError(f"block {n}: not in the netlist: {', '.join(gone)}; run propose --plan first")
        if b.get("status", "proposed") == "proposed" and not a.draft:
            raise PlanError(f"block {n} is still \"proposed\"; the owner confirms it first (--draft writes a package anyway)")
        if b.get("same_as"):
            print(f"{n}: repeats {b['same_as']['block']}, no package; solve that one and apply the part map")
            continue
        text, todo = package(N, plan, n, geo, pro, links, a.plan_file)
        path = os.path.join(a.out, re.sub(r"[^\w.+-]", "_", n) + ".md")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"{path}: {len(b['parts'])} parts" + (f", {len(todo)} open points" if todo else ", complete"))
    return 0


def main():
    if "--self-test" in sys.argv:
        return self_test()
    ap = argparse.ArgumentParser(description="Layout blocks from the netlist (see the header).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("propose")
    p.add_argument("net")
    p.add_argument("--plan")
    p.add_argument("--take-suggestions", action="store_true")
    p.add_argument("--replace", action="store_true")
    p.add_argument("--links", action="store_true")
    q = sub.add_parser("package")
    q.add_argument("plan_file")
    q.add_argument("net")
    q.add_argument("blocks", nargs="*")
    q.add_argument("--out", required=True)
    q.add_argument("--pro")
    q.add_argument("--draft", action="store_true")
    for s in (p, q):
        s.add_argument("--overrides")
        g = s.add_mutually_exclusive_group()
        g.add_argument("--pcb")
        g.add_argument("--lib")
    a = ap.parse_args()
    try:
        if a.cmd == "propose":
            sys.exit(cmd_propose(a.net, a.plan, a.overrides, a.pcb, a.lib, a.take_suggestions, a.replace, a.links))
        sys.exit(cmd_package(a))
    except (PlanError, OSError, ValueError) as e:
        print(f"block_plan: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
