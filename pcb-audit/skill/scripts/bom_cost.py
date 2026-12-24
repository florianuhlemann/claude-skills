#!/usr/bin/env python3
# Copy of pcb-design/scripts/bom_cost.py (pcb-design 1.0.0); keep identical.
"""BOM cost gate for JLCPCB assembly: category mix, assembly fees, and where lines can be saved.

  python3 scripts/bom_cost.py docs/parts.csv --live [--qty 5] ...          before a netlist exists (gate 2)
  python3 scripts/bom_cost.py build/net.kicad_net [--pcb hardware/<board>.kicad_pcb] [--qty 5]
        [--merge-pct 5] [--max-extended N] [--max-age 30] [--fees fees.json] [--live]
        [--markdown OUT] [--json] [--strict] [--today YYYY-MM-DD]
  python3 scripts/bom_cost.py --self-test

Input: the netlist export (kicad-cli sch export netlist), or pcb-audit's pcb_nets.py --write-net
output; it carries the symbol fields LCSC, JLC_Category (with its date), JLC_Assembly, Fit,
Tolerance, Decouples and the pins. --pcb adds what only the board knows: side, SMD/THT pads, DNP.
Or a plain parts list: CSV (comma, semicolon or tab) with the columns ref (or role), lcsc, qty (per
board) and, if known, value, package, category ("Basic 2026-12-24"), assembly, joints, tht_joints (per
piece), xray (yes), fit, temp ("-40..85 Ta p.5": range, Ta / Tc / Tj, note, from the data sheet), voltage,
dielectric, tolerance, power, and source and price (per piece in $) of a part the assembler does not supply. A ref
like "R1" or "R1 R2" lets the passive checks work, a role like "PHY" is fine otherwise. With --live, category and assembly come from JLC where the list has none.
A BOM line is one LCSC number (else value + footprint) placed by JLC: Fit=hand, parts with a Source other than
JLC or LCSC (field or column), DNP and exclude_from_bom parts are counted apart; the output names what the total leaves out.
Report:
  mix          lines and placements per category (Basic / Preferred / Extended / unknown),
               standard-only lines, hand-fit lines, parts on each side, THT parts JLC solders
  fees         assembly fees per order for --qty boards, Economic and Standard PCBA, from FEES below
               (or --fees): setup, stencil, feeder loading per line, joints, X-ray (parts JLC flags,
               known with --live). The bare PCB is not included. Which one applies: Standard if any
               line is standard-only.
  parts        with --live: price of all parts for --qty boards, JLC's attrition included
  temperature  with --live or a temp column (netlist: field Temp): the board's range = highest minimum and lowest
               maximum of all fitted parts, hand-fitted ones included, with the parts that set it. temp wins over JLC's
               record, which is only a hint. A junction rating (Tj) is no ambient limit: that part is calculated at
               the board's upper limit
Findings (with the fee each one costs per order):
  STD-ONLY     a standard-only part forces the whole order to Standard PCBA
  EXT-PASSIVE  an Extended resistor, ceramic capacitor or ferrite bead of an ordinary value (ORDINARY below)
  NO-LCSC      a JLC-placed part without LCSC number, or without JLC_Category: cannot be costed
  STOCK        --live: less in stock than --qty boards need, attrition included
  NO-TEMP      parts without a temperature range (or with "not stated"): never guessed, closed by the data sheet or
               by another part; the board's range is not final before
  STALE        JLC_Category recorded more than --max-age days ago (or without a date): re-check live
Suggestions (lines that could go; the designer decides). Two capacitors are compared in voltage, dielectric and tolerance, two
resistors in voltage, power and tolerance, from the fields, the value text or, with --live, JLC's record. A part that is
worse than the one it would replace is not suggested but named in a note; what could not be compared is named in the suggestion:
  PACKAGE      the same value in two packages
  NEAR-VALUE   resistors of one package within --merge-pct % of each other (not for parts with a
               Tolerance <= 0.5 % or a pin on a FB/ADJ/SENSE net: those set a voltage or a current)
  DECOUPLING   decoupling caps (Decouples set) of two values in one package within a factor 2.2
  SINGLE-EXT   an Extended line used once: its feeder fee is paid for one placement
--live looks each LCSC number up with jlc_search.py (pcb-design) and reports where the recorded
category or assembly type differs; without network or that script it says so, goes on with the
recorded fields and exits 1.
--markdown writes the counts table for production/README.md.
Exit 0 (the report is read at gates 2, 4 and 7), 1 when --live found no JLC, with --strict on any finding or with
--max-extended exceeded, 2 on usage or unreadable input.
FEES are JLCPCB's published assembly prices as of the date in FEES["source"]; they change, so
the report prints that date and the quote on jlcpcb.com is the authority.
"""
import csv
import datetime
import json
import math
import os
import re
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sexpr import find, first, parse  # noqa: E402

FEES = {
    "source": "jlcpcb.com/help/article/pcb-assembly-price, updated 2026-10-22",
    "economic": {"setup": 8.18, "stencil": 1.53, "feeder_extended": 3.07, "joint": 0.0016},
    "standard": {"setup_single": 25.56, "setup_double": 51.12, "stencil_single": 8.21, "stencil_double": 16.42,
                 "feeder_all": 1.53, "joint": 0.0016},
    "manual_joint": 0.0164, "hand_soldering": 3.58,
    "xray": [[10, 1.64], [50, 0.82], [200, 0.49], [500, 0.33], [1000, 0.25], [3000, 0.16], [99999, 0.082]],   # up to n pieces, each
}
KIND = re.compile(r"^(R|C|L|FB)(?=\d)")             # not LED1, RN1, or a role such as "Reset"
PRECISE_NET = re.compile(r"(^|[^A-Z])(V?FB\d*|ADJ|SENSE|SNS|ISET|PROG|RT|RSET|ILIM|CS)([^A-Z]|$)", re.I)
MULT = {"p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "m": 1e-3, "k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9}


class InputError(ValueError):
    pass


def value_of(v):
    """'4k7', '10k', '100n', '0.1uF', '2.2uF/16V', '10R', '1M' -> float, or None."""
    s = (v or "").strip().replace("Ω", "").replace("ohm", "").replace(" ", "")
    s = re.split(r"[/,;@]", s)[0]
    m = re.match(r"^(\d+)([pnuµmkKMGR])(\d+)", s)
    if m:
        s = f"{m.group(1)}.{m.group(3)}{m.group(2)}"
    m = re.match(r"^(\d+(?:\.\d+)?)([pnuµmkKMG]?)", s)
    if not m:
        return None
    return float(f"{float(m.group(1)) * MULT.get(m.group(2), 1.0):.6g}")   # 100n == 0.1u as a key


def package_of(fp):
    name = (fp or "").split(":")[-1]
    m = re.search(r"(?<!\d)(0201|0402|0603|0805|1206|1210|1812|2010|2512)(?!\d)", name)
    return m.group(1) if m else name


def category_of(text):
    t = (text or "").lower()
    cat = "Basic" if "basic" in t else ("Preferred" if "prefer" in t else ("Extended" if "exten" in t else "unknown"))
    m = re.search(r"(\d{4}-\d{2}-\d{2})", text or "")
    return cat, m.group(1) if m else None


# What JLC's Basic list held on 2026-12-24 in 0402 to 1206: resistors 10 Ohm to 1 MOhm, 1 %, up to 1/4 W; ceramics 10 pF to 10 uF up to 50 V
ORDINARY = {"R": (10.0, 1e6), "C": (10e-12, 10.01e-6)}
CLASS = ["Y5V", "Z5U", "X5R", "X6S", "X7S", "X7T", "X7R", "X8R", "C0G"]        # rising stability
RATINGS = {"C": ("voltage", "dielectric", "tolerance"), "R": ("voltage", "power", "tolerance")}
UNIT = {"voltage": " V", "power": " W", "tolerance": " %"}


def ratings(c):
    """{voltage, power, dielectric, tolerance} as far as fields or the value text give them (V, W, class, %)."""
    p, out = {k.lower().replace("_", " "): str(v) for k, v in c["props"].items()}, {}
    text = " ".join([c["value"]] + [p.get(k, "") for k in ("voltage", "voltage rating", "rating", "power", "power(watts)", "dielectric",
                                                           "temperature coefficient", "tolerance")])
    v = re.search(r"(?<![\w.])(\d+(?:\.\d+)?)\s*(k?)V\b", text)
    w = re.search(r"(?<![\w.])(?:(\d+)/(\d+)|(\d+(?:\.\d+)?)\s*(m?))\s*W\b", text)
    d, t = re.search(r"\b(C0G|COG|NP0|NPO|X[5-8][RST]|Y5V|Z5U)\b", text, re.I), re.search(r"(\d+(?:\.\d+)?)\s*%", text)
    if v:
        out["voltage"] = float(v[1]) * (1000 if v[2] else 1)
    if w:
        out["power"] = float(w[1]) / float(w[2]) if w[1] else float(w[3]) * (1e-3 if w[4] else 1)
    if d:
        out["dielectric"] = "C0G" if d[1][0] in "cCnN" else d[1].upper()
    if t:
        out["tolerance"] = float(t[1])
    return out


def ordinary(kind, value, package, rate):
    if kind == "FB":
        return True
    low, high = ORDINARY.get(kind, (1, 0))
    v = value_of(value)
    return (v is not None and low <= v <= high and package in ("", "0402", "0603", "0805", "1206") and rate.get("tolerance", 1) >= 1
            and rate.get("power", 0) <= 0.25 and (kind != "C" or rate.get("voltage", 0) <= 50))


def compare(kind, keep, drop):
    """(what is worse in keep than in drop, what could not be compared)"""
    worse, blank = [], []
    for k in RATINGS.get(kind, ()):
        a, b = keep["ratings"].get(k), drop["ratings"].get(k)
        if a is None or b is None:
            blank.append(k)
            continue
        rank = [CLASS.index(x) if x in CLASS else -1 for x in (a, b)] if k == "dielectric" else [-a, -b] if k == "tolerance" else [a, b]
        if rank[0] < rank[1]:
            worse.append(k + " {}{u} instead of {}{u}".format(*(x if isinstance(x, str) else f"{x:g}" for x in (a, b)), u=UNIT.get(k, "")))
    return worse, blank


def elsewhere(c):
    """Hand-fitted, or bought somewhere else."""
    src = (c["props"].get("Source") or "").strip()
    return (c["props"].get("Fit", "") or "").strip().lower() == "hand" or bool(src and not re.search(r"\b(jlc\w*|lcsc)\b", src, re.I))


def std_only(text):
    t = (text or "").lower().replace("-", " ")
    return "standard only" in t or "std only" in t or t.strip() == "standard"


def load_netlist(path):
    try:
        t = parse(open(path, encoding="utf-8").read())
    except (OSError, UnicodeDecodeError) as e:
        raise InputError(f"cannot read {path}: {getattr(e, 'strerror', None) or e}") from None
    except Exception as e:                      # malformed S-expression
        raise InputError(f"{path} is not a KiCad netlist: {e}") from None
    if not first(t, "components"):
        raise InputError(f"{path} has no components (not a kicad-cli netlist export?)")
    comps = {}
    for c in find(first(t, "components"), "comp"):
        ref = str(first(c, "ref")[1])
        v, fp = first(c, "value"), first(c, "footprint")
        props = {}
        for pr in find(c, "property"):
            n, val = first(pr, "name"), first(pr, "value")
            if n and len(n) > 1:
                props[str(n[1])] = str(val[1]) if val and len(val) > 1 else ""
        for f in find(first(c, "fields") or [], "field"):
            n = first(f, "name")
            vals = [x for x in f[1:] if not isinstance(x, list)]
            if n and len(n) > 1:
                props.setdefault(str(n[1]), str(vals[-1]) if vals else "")
        low = {k.lower(): val for k, val in props.items()}
        comps[ref] = {"value": str(v[1]) if v and len(v) > 1 else "", "footprint": str(fp[1]) if fp and len(fp) > 1 else "",
                      "props": props, "pins": {}, "side": None, "smd_pads": None, "tht_pads": None,
                      "dnp": ("dnp" in props and props["dnp"].lower() not in ("no", "false", "0"))
                      or low.get("dnp", "").lower() in ("yes", "true", "1", "dnp", "x"),
                      "no_bom": "exclude_from_bom" in props}
    for n in find(first(t, "nets") or [], "net"):
        name = str(first(n, "name")[1])
        for nd in find(n, "node"):
            ref, pin = str(first(nd, "ref")[1]), str(first(nd, "pin")[1])
            pf = first(nd, "pinfunction")
            if ref in comps:
                comps[ref]["pins"][pin] = {"net": name, "func": str(pf[1]) if pf and len(pf) > 1 else ""}
    return comps


LIST_COLUMNS = {"ref": ("ref", "role", "refs", "designator"), "lcsc": ("lcsc", "lcsc part #"), "qty": ("qty", "quantity"),
                "value": ("value",), "package": ("package", "footprint"), "category": ("category", "jlc_category"),
                "assembly": ("assembly", "jlc_assembly"), "joints": ("joints",), "tht_joints": ("tht_joints",),
                "xray": ("xray",), "fit": ("fit",), "temp": ("temp", "temperature"),
                "voltage": ("voltage", "rating"), "dielectric": ("dielectric",), "tolerance": ("tolerance",), "power": ("power",),
                "source": ("source",), "price": ("price",)}


def load_list(path):
    """A parts list as the same structure a netlist gives, one entry per piece."""
    try:
        with open(path, encoding="utf-8-sig", newline="") as f:
            text = f.read()
    except (OSError, UnicodeDecodeError) as e:
        raise InputError(f"cannot read {path}: {getattr(e, 'strerror', None) or e}") from None
    head = text.split("\n", 1)[0]
    rows = list(csv.reader(text.splitlines(), delimiter=max(",;\t", key=head.count)))
    names = [c.strip().lower() for c in rows[0]] if rows else []
    col = {k: next((names.index(a) for a in al if a in names), None) for k, al in LIST_COLUMNS.items()}
    if None in (col["ref"], col["lcsc"], col["qty"]):
        raise InputError(f"{path} is neither a KiCad netlist nor a parts list (columns ref or role, lcsc, qty)")
    comps = {}
    for n, row in enumerate(rows[1:], 2):
        if not any(c.strip() for c in row):
            continue
        g = {k: row[i].strip() if i is not None and i < len(row) else "" for k, i in col.items()}
        try:
            qty, joints, tht = int(g["qty"]), int(g["joints"] or -1), int(g["tht_joints"] or 0)
        except ValueError:
            raise InputError(f"{path} line {n}: qty and joints are whole numbers") from None
        if qty < 1 or not g["ref"]:
            raise InputError(f"{path} line {n}: needs a ref or role and a qty of at least 1")
        refs = re.split(r"[,;\s]+", g["ref"])
        if len(refs) != qty or not all(re.match(r"^[A-Z]+\d+$", r) for r in refs):
            refs = [g["ref"] + (f" #{i + 1}" if i else "") for i in range(qty)]
        for r in refs:
            if r in comps:
                raise InputError(f"{path} line {n}: '{r}' occurs twice")
            comps[r] = {"value": g["value"] or g["ref"], "footprint": g["package"], "pins": {}, "side": None, "dnp": False, "no_bom": False,
                        "smd_pads": joints if joints >= 0 else (0 if tht else None), "tht_pads": tht,
                        "props": {"LCSC": g["lcsc"], "JLC_Category": g["category"], "JLC_Assembly": g["assembly"], "Fit": g["fit"],
                                  "JLC_Xray": g["xray"], "Temp": g["temp"], "Voltage": g["voltage"], "Dielectric": g["dielectric"],
                                  "Tolerance": g["tolerance"], "Power": g["power"], "Source": g["source"], "Price": g["price"]}}
    if not comps:
        raise InputError(f"{path}: no parts")
    return comps


def add_board(comps, path):
    """Side, SMD/THT pad counts, DNP and BOM exclusion from the board's footprints."""
    try:
        t = parse(open(path, encoding="utf-8").read())
    except (OSError, UnicodeDecodeError) as e:
        raise InputError(f"cannot read {path}: {getattr(e, 'strerror', None) or e}") from None
    for fp in find(t, "footprint"):
        ref = None
        for p in find(fp, "property"):
            if len(p) > 2 and str(p[1]) == "Reference":
                ref = str(p[2])
        fpt = first(fp, "fp_text")
        if ref is None and fpt and len(fpt) > 2 and str(fpt[1]) == "reference":
            ref = str(fpt[2])
        if not ref or ref not in comps:
            continue
        layer = first(fp, "layer")
        attr = first(fp, "attr")
        attrs = {str(x) for x in attr[1:]} if attr else set()
        c = comps[ref]
        c["side"] = "B" if layer and str(layer[1]).startswith("B.") else "F"
        smd = tht = 0
        seen = set()
        for pad in find(fp, "pad"):
            num, kind = str(pad[1]), str(pad[2])
            if not num or (num, kind) in seen:
                continue
            seen.add((num, kind))
            if kind == "smd":
                smd += 1
            elif kind == "thru_hole":
                tht += 1
        c["smd_pads"], c["tht_pads"] = smd, tht
        if "dnp" in attrs or (first(fp, "dnp") is not None):
            c["dnp"] = True
        if "exclude_from_bom" in attrs:
            c["no_bom"] = True


def precise(c, comps_nets):
    tol = re.search(r"([\d.]+)\s*%", c["props"].get("Tolerance", ""))
    if tol and float(tol.group(1)) <= 0.5:
        return True
    return any(comps_nets.get(i["net"]) for i in c["pins"].values())


def analyse(comps, qty=5, merge_pct=5.0, max_age=30, today=None, fees=FEES):
    today = today or datetime.date.today()
    fb_nets = {}
    for c in comps.values():
        for i in c["pins"].values():
            if PRECISE_NET.search(i["func"] or ""):
                fb_nets[i["net"]] = True
    lines, hand, skipped = {}, [], []
    for ref, c in sorted(comps.items()):
        if c["dnp"] or c["no_bom"]:
            skipped.append(ref)
            continue
        if elsewhere(c):
            hand.append(ref)
            continue
        lcsc = (c["props"].get("LCSC") or c["props"].get("LCSC Part #") or "").strip()
        key = lcsc or f"{c['value']} | {package_of(c['footprint'])}"
        cat, date = category_of(c["props"].get("JLC_Category", ""))
        ln = lines.setdefault(key, {"key": key, "lcsc": lcsc, "value": c["value"], "package": package_of(c["footprint"]),
                                    "kind": (KIND.match(ref).group(1) if KIND.match(ref) else ""), "refs": [],
                                    "category": cat, "date": date, "std_only": False, "decouples": False,
                                    "precise": False, "xray": False, "tht": False, "pins": 0, "tht_pins": 0, "sides": set(), "ratings": {}})
        ln["ratings"] = {**ratings(c), **ln["ratings"]}
        ln["refs"].append(ref)
        if ln["category"] == "unknown" and cat != "unknown":
            ln["category"], ln["date"] = cat, date
        ln["std_only"] |= std_only(c["props"].get("JLC_Assembly", ""))
        ln["xray"] |= c["props"].get("JLC_Xray", "").lower() in ("yes", "true", "1")
        ln["decouples"] |= bool(c["props"].get("Decouples", "").strip())
        ln["precise"] |= ln["kind"] == "R" and precise(c, fb_nets)
        smd = c["smd_pads"] if c["smd_pads"] is not None else len(c["pins"])
        ln["pins"] += smd
        if c["tht_pads"]:
            ln["tht"] = True
            ln["tht_pins"] += c["tht_pads"]
        if c["side"]:
            ln["sides"].add(c["side"])
    L = sorted(lines.values(), key=lambda x: x["key"])
    mix = {k: {"lines": 0, "placements": 0} for k in ("Basic", "Preferred", "Extended", "unknown")}
    for ln in L:
        mix[ln["category"]]["lines"] += 1
        mix[ln["category"]]["placements"] += len(ln["refs"])
    sides = sorted({s for ln in L for s in ln["sides"]})
    smd_joints = sum(ln["pins"] for ln in L)
    tht_joints = sum(ln["tht_pins"] for ln in L)
    e, s = fees["economic"], fees["standard"]
    double = len(sides) > 1
    tht_fee = (fees["hand_soldering"] + fees["manual_joint"] * tht_joints * qty) if tht_joints else 0.0
    eco = e["setup"] + e["stencil"] + e["feeder_extended"] * mix["Extended"]["lines"] + e["joint"] * smd_joints * qty + tht_fee
    std = ((s["setup_double"] + s["stencil_double"]) if double else (s["setup_single"] + s["stencil_single"])) \
        + s["feeder_all"] * len(L) + s["joint"] * smd_joints * qty + tht_fee
    pieces = qty * sum(len(ln["refs"]) for ln in L if ln["xray"])
    xray = pieces * next((each for upto, each in fees.get("xray", []) if pieces <= upto), 0.0)
    eco, std = eco + xray, std + xray
    std_lines = [ln for ln in L if ln["std_only"]]
    applies = "Standard" if std_lines else "Economic"
    per_line = s["feeder_all"] if applies == "Standard" else e["feeder_extended"]
    findings, sugg = [], []

    def fee_of(ln):
        return s["feeder_all"] if applies == "Standard" else (e["feeder_extended"] if ln["category"] == "Extended" else 0.0)

    for ln in std_lines:
        findings.append({"rule": "STD-ONLY", "line": ln["key"], "refs": ln["refs"], "fee": round(std - eco, 2),
                         "message": f"{ln['value']} ({', '.join(ln['refs'])}) is standard-only: the order goes to Standard "
                                    f"PCBA, {std - eco:+.2f} $ per order against Economic"})
    for ln in L:
        if ln["category"] == "Extended" and ordinary(ln["kind"], ln["value"], ln["package"], ln["ratings"]):
            findings.append({"rule": "EXT-PASSIVE", "line": ln["key"], "refs": ln["refs"], "fee": e["feeder_extended"],
                             "message": f"Extended {ln['kind']} {ln['value']} {ln['package']} ({', '.join(ln['refs'])}): a Basic "
                                        f"part of this value usually exists; {e['feeder_extended']:.2f} $ per order"})
        if not ln["lcsc"] or ln["category"] == "unknown":
            what = "no LCSC number" if not ln["lcsc"] else "no JLC_Category"
            findings.append({"rule": "NO-LCSC", "line": ln["key"], "refs": ln["refs"], "fee": None,
                             "message": f"{', '.join(ln['refs'])} ({ln['value']}): {what}, cannot be costed"})
        elif not ln["date"] or (today - datetime.date.fromisoformat(ln["date"])).days > max_age:
            age = "no date" if not ln["date"] else f"{(today - datetime.date.fromisoformat(ln['date'])).days} days old"
            findings.append({"rule": "STALE", "line": ln["key"], "refs": ln["refs"], "fee": None,
                             "message": f"{ln['lcsc']} category {ln['category']} recorded {age}: re-check live before ordering"})
    refused = []

    def fits(kind, keep, drops):
        """The drops that keep may replace, and the text on what the comparison left out."""
        good, blank = [], []
        for x in drops:
            worse, un = compare(kind, keep, x)
            if worse:
                refused.append(f"{', '.join(x['refs'])} not merged into {keep['value']} {keep['package']} ({', '.join(keep['refs'])}): {'; '.join(worse)}")
            else:
                good.append(x)
                blank += [k for k in un if k not in blank]
        return good, f"; NOT compared: {', '.join(blank)}" if blank else "" if kind in RATINGS else "; NOT compared: ratings"

    by_val = {}
    for ln in L:
        v = value_of(ln["value"]) if ln["kind"] else None
        if v is not None:
            by_val.setdefault((ln["kind"], v), []).append(ln)
    for (kind, v), group in sorted(by_val.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        pk = sorted({g["package"] for g in group})
        if len(pk) > 1:
            keep = max(group, key=lambda g: (len(g["refs"]), g["category"] == "Basic"))
            drop, left_out = fits(kind, keep, [g for g in group if g["package"] != keep["package"]])
            if drop:
                sugg.append({"rule": "PACKAGE", "keep": keep["key"], "drop": [d["key"] for d in drop],
                             "fee": round(sum(fee_of(d) for d in drop), 2),
                             "message": f"{kind} {keep['value']} in {', '.join(pk)}: one package saves "
                                        f"{len(drop)} line(s) ({', '.join(r for d in drop for r in d['refs'])} -> {keep['package']}){left_out}"})
    res = [ln for ln in L if ln["kind"] == "R" and value_of(ln["value"]) and not ln["precise"]]
    used = set()
    for a in sorted(res, key=lambda x: (-len(x["refs"]), x["key"])):
        if a["key"] in used:
            continue
        va = value_of(a["value"])
        near = [b for b in res if b is not a and b["key"] not in used and b["package"] == a["package"]
                and value_of(b["value"]) != va and abs(value_of(b["value"]) - va) / va * 100 <= merge_pct]
        near, left_out = fits("R", a, near)
        if near:
            used.update(b["key"] for b in near)
            used.add(a["key"])
            sugg.append({"rule": "NEAR-VALUE", "keep": a["key"], "drop": [b["key"] for b in near],
                         "fee": round(sum(fee_of(b) for b in near), 2),
                         "message": f"R {a['package']}: {', '.join(b['value'] + ' (' + ', '.join(b['refs']) + ')' for b in near)} "
                                    f"within {merge_pct:g} % of {a['value']} ({len(a['refs'])}x): use {a['value']} if the "
                                    f"circuit allows{left_out}"})
    caps = [ln for ln in L if ln["kind"] == "C" and ln["decouples"] and value_of(ln["value"])]
    seen_pairs = set()
    for a in sorted(caps, key=lambda x: (-len(x["refs"]), x["key"])):
        for b in caps:
            if b is a or b["package"] != a["package"] or (b["key"], a["key"]) in seen_pairs:
                continue
            va, vb = value_of(a["value"]), value_of(b["value"])
            if va != vb and max(va, vb) / min(va, vb) <= 2.2 + 1e-9:
                seen_pairs.add((a["key"], b["key"]))
                big, small = (a, b) if va > vb else (b, a)
                good, left_out = fits("C", big, [small])
                if not good:
                    continue
                sugg.append({"rule": "DECOUPLING", "keep": big["key"], "drop": [small["key"]], "fee": round(fee_of(small), 2),
                             "message": f"decoupling {small['value']} ({', '.join(small['refs'])}) and {big['value']} "
                                        f"({', '.join(big['refs'])}) in {a['package']}: one value may serve both "
                                        f"(datasheets, DC bias){left_out}"})
    for ln in L:
        if ln["category"] == "Extended" and len(ln["refs"]) == 1 and not ln["kind"]:
            sugg.append({"rule": "SINGLE-EXT", "keep": "", "drop": [ln["key"]], "fee": e["feeder_extended"],
                         "message": f"{ln['refs'][0]}{' ' + ln['value'] if ln['value'] != ln['refs'][0] else ''} ({ln['lcsc'] or ln['package']}) is the only placement of an "
                                    f"Extended line: {e['feeder_extended']:.2f} $ for one part; check for a Basic or "
                                    f"Preferred part that does the same job"})
    notes, extern = [f"no suggestion: {x}" for x in refused], {}
    for ref in hand:
        each = re.search(r"\d+(?:\.\d+)?", comps[ref]["props"].get("Price") or "")
        extern[ref] = float(each[0]) if each else None
    tht = [ln for ln in L if ln["tht"]]
    if tht:
        notes.append(f"THT soldered by JLC: {', '.join(r for ln in tht for r in ln['refs'])} ({tht_joints} joints): "
                     f"{tht_fee:.2f} $ per order; an SMD part or Fit=hand may be cheaper")
    if double:
        notes.append("parts on both sides: Standard PCBA charges double-side setup and stencil; check Economic's "
                     "side rules on the quote")
    if xray:
        notes.append(f"X-ray inspection of {pieces} parts: {xray:.2f} $ per order, included")
    if not any(c["pins"] for c in comps.values()):
        blank = sorted({c["value"] for c in comps.values() if c["smd_pads"] is None})
        if blank:
            notes.append(f"joints not given for {len(blank)} lines of the list: their joint fee ({e['joint']} $ each) is missing")
    elif all(c["smd_pads"] is None for c in comps.values()):
        notes.append("no board given: joints counted from netlist pins, sides and THT unknown (--pcb adds them)")
    savings = round(sum(f["fee"] or 0 for f in findings if f["rule"] != "STD-ONLY")
                    + sum(x["fee"] for x in sugg) + (max(0.0, std - eco) if std_lines else 0.0), 2)
    return {"lines": [{k: (sorted(v) if isinstance(v, set) else v) for k, v in ln.items()} for ln in L],
            "mix": mix, "std_only": [ln["key"] for ln in std_lines], "hand": hand, "skipped": skipped, "sides": sides,
            "placements": sum(len(ln["refs"]) for ln in L), "smd_joints": smd_joints, "tht_joints": tht_joints,
            "qty": qty, "fees": {"economic": round(eco, 2), "standard": round(std, 2), "applies": applies,
                                 "per_line": per_line, "source": fees["source"]},
            "findings": findings, "suggestions": sugg, "notes": notes, "savings_upper": savings,
            "elsewhere": {"cost": round(qty * sum(filter(None, extern.values())), 2), "no_price": [r for r, x in extern.items() if x is None]}}


def live_records(comps):
    """({LCSC: JLC record or None}, None), or (None, reason) when nothing could be read."""
    try:
        import jlc_search
    except ImportError:
        return None, "jlc_search.py is not next to this script; recorded fields used"
    codes = sorted({(c["props"].get("LCSC") or "").strip() for c in comps.values() if not c["dnp"] and not c["no_bom"]} - {""})
    try:
        recs = jlc_search.lookup(codes)
    except Exception as e:                       # network, endpoint change
        return None, f"JLC API not reachable ({type(e).__name__}); recorded fields used"
    for r in filter(None, recs.values()):
        r["_cat"], r["_std"] = jlc_search.category(r), jlc_search.assembly(r) == "STD-ONLY"
        r["_price"] = lambda n, r=r: jlc_search.price(r, n)
        r["_temp"] = jlc_search.temperature(r["attr"])
    return recs, None


def fill_live(comps, recs, today, complete):
    """X-ray flag for every part; with complete (parts list) also category and assembly where the list has none."""
    for c in comps.values():
        r, p = recs.get((c["props"].get("LCSC") or "").strip()), c["props"]
        if r:
            p["JLC_Xray"] = "yes" if r.get("xrayFlag") else p.get("JLC_Xray", "")
            a, own = {k.lower(): v for k, v in (r.get("attr") or {}).items()}, ratings(c)
            for field, name in (("Voltage", "voltage rating"), ("Dielectric", "temperature coefficient"), ("Tolerance", "tolerance"), ("Power", "power(watts)")):
                if field.lower() not in own and a.get(name):
                    p[field] = a[name]
            c["footprint"] = c["footprint"] or (r.get("componentSpecificationEn") or "")
            if complete:
                p["JLC_Category"] = p.get("JLC_Category") or f"{r['_cat']} {today}"
                p["JLC_Assembly"] = p.get("JLC_Assembly") or ("Standard only" if r["_std"] else "Economic")


def live_check(res, recs):
    """Recorded against live category and assembly, stock findings and the price of the parts."""
    out, total, unpriced = [], 0.0, []
    for ln in res["lines"]:
        if not ln["lcsc"]:
            continue
        r = recs.get(ln["lcsc"])
        if not r:
            out.append(f"{ln['lcsc']} ({', '.join(ln['refs'])}): not found live")
            unpriced.append(ln["lcsc"])
            continue
        if r["_cat"] != ln["category"]:
            out.append(f"{ln['lcsc']} ({', '.join(ln['refs'])}): recorded {ln['category']}, live {r['_cat']}")
        if r["_std"] != ln["std_only"]:
            out.append(f"{ln['lcsc']}: recorded {'standard-only' if ln['std_only'] else 'economic'}, live "
                       f"{'standard-only' if r['_std'] else 'economic'}")
        need = max(res["qty"] * len(ln["refs"]) + (r.get("lossNumber") or 0), r.get("minPurchaseNum") or 1)
        if (r.get("stockCount") or 0) < need:
            res["findings"].append({"rule": "STOCK", "line": ln["key"], "refs": ln["refs"], "fee": None,
                                    "message": f"{ln['lcsc']} {ln['value']}: {r.get('stockCount') or 0} in stock, {need} needed"})
        each = r["_price"](need)
        if each is None:
            unpriced.append(ln["lcsc"])
        total += need * (each or 0)
    res["parts_cost"], res["unpriced"] = round(total, 2), unpriced
    return out or ["every category and assembly type agrees with JLC"]


def temperatures(comps, recs):
    """The board's range from its parts: {"min", "max", "parts": [{part, min, max, kind, note, source}], "open": [part]}."""
    rows, blank = {}, {}
    for ref, c in sorted(comps.items()):
        if c["dnp"] or c["no_bom"]:
            continue
        lcsc, own = (c["props"].get("LCSC") or "").strip(), (c["props"].get("Temp") or "").strip()
        key, part = lcsc or ref, f"{ref} {lcsc}".strip()
        m = re.match(r"(-?\d+)\s*\.\.\s*\+?(-?\d+)\s*(T[acj]\b)?\s*(.*)$", own)
        live = (recs or {}).get(lcsc) or {}
        if m and int(m[1]) < int(m[2]):
            row = {"min": int(m[1]), "max": int(m[2]), "kind": m[3] or "?", "note": m[4], "source": "recorded"}
        elif live.get("_temp") and not own:                 # "not stated" in the list stays open
            low, high, kind = live["_temp"]
            row = {"min": int(low), "max": int(high), "kind": kind, "note": "", "source": "JLC"}
        else:
            blank.setdefault(key, part)
            continue
        rows.setdefault((key, *row.values()), {"part": part, **row})
    known = list(rows.values())
    return {"min": max((r["min"] for r in known), default=None), "max": min((r["max"] for r in known), default=None),
            "parts": known, "open": list(blank.values())}


def report_temperature(t):
    def steps(key, down):
        out = []
        for v in sorted({r[key] for r in t["parts"]}, reverse=down)[:4]:
            at = [r["part"] + (f" ({why})" if (why := " ".join(filter(None, ("Tj" if r["kind"] == "Tj" else "", r["note"])))) else "")
                  for r in t["parts"] if r[key] == v]
            out.append(f"{v}: " + (", ".join(at) if len(at) <= 4 else f"{len(at)} lines"))
        return " | ".join(out)
    print("\nTemperature range of the board, the result of its parts:")
    if not t["parts"]:
        print("  no part with a value")
        return
    jlc, tj = sum(r["source"] == "JLC" for r in t["parts"]), [r["part"] for r in t["parts"] if r["kind"] == "Tj"]
    print(f"  {t['min']}..{t['max']} °C" + (f", NOT FINAL: {len(t['open'])} lines without a value" if t["open"] else "")
          + (f"; {jlc} lines from JLC's record, the data sheet decides" if jlc else ""))
    print(f"  upper limits, lowest first:  {steps('max', False)}")
    print(f"  lower limits, highest first: {steps('min', True)}")
    if tj:
        print(f"  junction ratings, no ambient limits; calculate at {t['max']} °C: {', '.join(tj)}")


def report(res):
    m = res["mix"]
    print(f"BOM: {len(res['lines'])} JLC lines, {res['placements']} placements; hand-fit {len(res['hand'])}, "
          f"not fitted {len(res['skipped'])}; sides {'/'.join(res['sides']) or '?'}")
    print(f"{'Category':<11}{'Lines':>6}{'Placed':>8}")
    for k in ("Basic", "Preferred", "Extended", "unknown"):
        print(f"{k:<11}{m[k]['lines']:>6}{m[k]['placements']:>8}")
    print(f"standard-only lines: {len(res['std_only'])}")
    f = res["fees"]
    print(f"\nAssembly fees for {res['qty']} boards ({res['smd_joints']} SMD joints/board"
          + (f", {res['tht_joints']} THT" if res["tht_joints"] else "") + f"): Economic {f['economic']:.2f} $, "
          f"Standard {f['standard']:.2f} $ -> {f['applies']} applies. PCB not included. Fees: {f['source']}.")
    if "parts_cost" in res:
        print(f"Parts for {res['qty']} boards with attrition: {res['parts_cost']:.2f} $; parts and fees together "
              f"{res['parts_cost'] + f[f['applies'].lower()]:.2f} $"
              + (f"; NO PRICE for {', '.join(res['unpriced'])}" if res["unpriced"] else ""))
    else:
        print("Part prices not included (--live adds them).")
    away = res["elsewhere"]
    print("Not in this total: bare PCB, freight, customs"
          + (f"; {len(res['hand'])} parts fitted by hand or bought elsewhere, {away['cost']:.2f} $ for {res['qty']} boards by the prices given" if res["hand"] else "")
          + (f", NO PRICE for {', '.join(away['no_price'])}" if away["no_price"] else ""))
    if res["findings"]:
        print("\nFindings:")
        for x in res["findings"]:
            print(f"  {x['rule']:<12}{x['message']}")
    if res["suggestions"]:
        print("\nSuggestions (fewer lines; the designer decides):")
        for x in res["suggestions"]:
            fee = f"  [{x['fee']:.2f} $/order]" if x["fee"] else ""
            print(f"  {x['rule']:<12}{x['message']}{fee}")
    if "temperature" in res:
        report_temperature(res["temperature"])
    for n in res["notes"]:
        print(f"note: {n}")
    for n in res.get("live", []):
        print(f"live: {n}")
    if res["savings_upper"]:
        print(f"\nUpper bound if every finding and suggestion were taken: {res['savings_upper']:.2f} $ per order in fees")


def markdown(res):
    m, f = res["mix"], res["fees"]
    rows = ["| JLC lines | Placements | Basic | Preferred | Extended | Standard-only | Hand-fit | Assembly |",
            "|---|---|---|---|---|---|---|---|",
            f"| {len(res['lines'])} | {res['placements']} | {m['Basic']['lines']} | {m['Preferred']['lines']} | "
            f"{m['Extended']['lines']} | {len(res['std_only'])} | {len(res['hand'])} | {f['applies']} PCBA, "
            f"{f[f['applies'].lower()]:.2f} $ fees for {res['qty']} boards ({f['source']}) |"]
    if "parts_cost" in res:
        rows += ["", f"Parts for {res['qty']} boards with attrition: {res['parts_cost']:.2f} $"
                 + (f" (no price: {', '.join(res['unpriced'])})" if res["unpriced"] else "")]
    ext = [ln for ln in res["lines"] if ln["category"] == "Extended"]
    if ext:
        rows += ["", "Extended lines (reason in docs/design-notes.md):", ""]
        rows += [f"- {ln['lcsc']} {ln['value']} {ln['package']}: {', '.join(ln['refs'])}" for ln in ext]
    return "\n".join(rows) + "\n"


# ---------------------------------------------------------------- self-test

def _comp(ref, value, fp, lcsc, cat, extra=""):
    lc = f' (property (name "LCSC") (value "{lcsc}"))' if lcsc else ""
    ct = f' (property (name "JLC_Category") (value "{cat}"))' if cat else ""
    return f'  (comp (ref "{ref}") (value "{value}") (footprint "{fp}"){lc}{ct}{extra})\n'


def fixture():
    R6, R4, C4, C6 = "Resistor_SMD:R_0603_1608Metric", "Resistor_SMD:R_0402_1005Metric", \
        "Capacitor_SMD:C_0402_1005Metric", "Capacitor_SMD:C_0603_1608Metric"
    d = "Basic 2026-12-01"
    comps = (_comp("U1", "MCU", "Package_QFP:LQFP-32", "C8734", "Extended 2026-12-01")
             + _comp("U2", "BUCK", "Package_TO_SOT_SMD:SOT-23-6", "C99999", "Extended 2026-12-01",
                     ' (property (name "JLC_Assembly") (value "Standard only"))')
             + _comp("R1", "10k", R6, "C25804", d) + _comp("R2", "10k", R6, "C25804", d) + _comp("R3", "10k", R4, "C25744", d)
             + _comp("R4", "10.2k", R6, "C25000", d) + _comp("R5", "100k", R6, "C25803", d)
             + _comp("R6", "31.6k", R6, "C23000", "Extended 2026-12-01")
             + _comp("R7", "30.9k", R6, "C23001", d)
             + _comp("C1", "100n", C4, "C1525", d, ' (property (name "Decouples") (value "U1:1"))')
             + _comp("C2", "220n", C4, "C1580", d, ' (property (name "Decouples") (value "U1:5"))')
             + _comp("C3", "10u", C6, "C19702", "Basic 2025-01-01", ' (property (name "Decouples") (value "bulk"))')
             + _comp("C4", "4.7n", C4, "", "")
             + _comp("J1", "CONN", "Connector:Header_1x04", "C12345", "Extended 2026-12-01",
                     ' (property (name "Fit") (value "hand"))')
             + _comp("R9", "1k", R6, "C21190", d, ' (property (name "dnp"))'))
    nets = ('  (net (code "1") (name "/FB") (node (ref "U2") (pin "3") (pinfunction "FB")) (node (ref "R6") (pin "1"))'
            ' (node (ref "R7") (pin "1")))\n'
            '  (net (code "2") (name "GND") (node (ref "R6") (pin "2")) (node (ref "U1") (pin "2")))\n')
    return f'(export (version "E")\n (components\n{comps} )\n (nets\n{nets} ))\n'


def self_test():
    import contextlib
    import io
    import shutil
    d = tempfile.mkdtemp()
    p = os.path.join(d, "net.kicad_net")
    open(p, "w").write(fixture())
    comps = load_netlist(p)
    assert value_of("4k7") == 4700 and value_of("2.2uF/16V") == 2.2e-6 and value_of("10R") == 10
    assert value_of("100n") == value_of("0.1uF") == 1e-7
    assert package_of("Resistor_SMD:R_0603_1608Metric") == "0603"
    res = analyse(comps, qty=5, today=datetime.date(2026, 12, 12))
    rules = {}
    for x in res["findings"] + res["suggestions"]:
        rules.setdefault(x["rule"], []).append(x)
    assert len(res["lines"]) == 12 and res["hand"] == ["J1"] and res["skipped"] == ["R9"], (len(res["lines"]), res["hand"])
    assert res["mix"]["Extended"]["lines"] == 3 and res["mix"]["unknown"]["lines"] == 1, res["mix"]
    assert res["fees"]["applies"] == "Standard" and res["std_only"] == ["C99999"]                   # planted
    assert [x["refs"] for x in rules["EXT-PASSIVE"]] == [["R6"]]                                     # planted
    assert [x["refs"] for x in rules["NO-LCSC"]] == [["C4"]]
    assert [x["refs"] for x in rules["STALE"]] == [["C3"]]
    assert any("R3" in x["message"] and "0402" in x["message"] for x in rules["PACKAGE"]), rules["PACKAGE"]
    near = rules["NEAR-VALUE"]
    assert len(near) == 1 and near[0]["keep"] == "C25804" and near[0]["drop"] == ["C25000"], near     # 10.2k -> 10k
    assert not any("31.6k" in x["message"] or "30.9k" in x["message"] for x in near)                # FB resistors kept
    assert [x["drop"] for x in rules["DECOUPLING"]] == [["C1525"]], rules["DECOUPLING"]             # 100n with 220n
    e = FEES["economic"]
    joints = res["smd_joints"]
    assert math.isclose(res["fees"]["economic"], round(e["setup"] + e["stencil"] + 3 * e["feeder_extended"] + e["joint"] * joints * 5, 2))
    eco_only = {k: dict(v, props={kk: vv for kk, vv in v["props"].items() if kk != "JLC_Assembly"}) for k, v in comps.items()}
    assert analyse(eco_only, today=datetime.date(2026, 12, 12))["fees"]["applies"] == "Economic"
    bp = os.path.join(d, "b.kicad_pcb")
    open(bp, "w").write('(kicad_pcb (version 20251001)\n'
                        ' (footprint "Connector:Header_1x02" (layer "B.Cu") (at 1 1) (property "Reference" "U1")\n'
                        '  (pad "1" thru_hole circle (at 0 0) (size 1.7 1.7) (drill 1) (layers "*.Cu"))\n'
                        '  (pad "2" thru_hole circle (at 2.54 0) (size 1.7 1.7) (drill 1) (layers "*.Cu")))\n'
                        ' (footprint "R" (layer "F.Cu") (at 5 5) (property "Reference" "R1")\n'
                        '  (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu")) (pad "2" smd rect (at 1 0) (size 1 1) (layers "F.Cu"))))\n')
    add_board(comps, bp)
    r2 = analyse(comps, today=datetime.date(2026, 12, 12))
    assert r2["sides"] == ["B", "F"] and r2["tht_joints"] == 2 and any("both sides" in n for n in r2["notes"]), r2["notes"]
    md = markdown(res)
    assert "| 12 | " in md and "C8734" in md
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        assert main([p, "--today", "2026-12-12"]) == 0
        assert main([p, "--today", "2026-12-12", "--strict"]) == 1
        assert main([p, "--today", "2026-12-12", "--max-extended", "1"]) == 1
        assert main([os.path.join(d, "nope.net")]) == 2
        j1, j2 = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(j1):
        main([p, "--today", "2026-12-12", "--json"])
    with contextlib.redirect_stdout(j2):
        main([p, "--today", "2026-12-12", "--json"])
    assert j1.getvalue() == j2.getvalue() and json.loads(j1.getvalue())["fees"]["applies"] == "Standard"
    # parts list, live data planted
    assert KIND.match("R1") and not KIND.match("LED1") and not KIND.match("Reset") and not KIND.match("RN1")
    lst = os.path.join(d, "parts.csv")
    open(lst, "w").write("Role;LCSC;Qty;Joints;THT_joints\nmemory;C1;1;153;\nPHY;C2;1;;\nR1 R2;C3;2;2;\nheader;C4;1;0;2\n")
    pc = load_list(lst)
    assert sorted(pc) == ["PHY", "R1", "R2", "header", "memory"] and pc["header"]["tht_pads"] == 2 and pc["PHY"]["smd_pads"] is None
    today = datetime.date(2026, 12, 24)

    def rec(cat, std, stock, each, **kw):
        return {"_cat": cat, "_std": std, "stockCount": stock, "_price": lambda n: each, **kw}
    recs = {"C1": rec("Extended", False, 3, 10.0, xrayFlag=True), "C2": rec("Extended", True, 999, 1.0),
            "C3": rec("Basic", False, 999, 0.01, lossNumber=20), "C4": None}
    fill_live(pc, recs, today, True)
    r3 = analyse(pc, qty=2, today=today)
    live = live_check(r3, recs)
    # ratings: a worse part is no suggestion, an unknown one is named; ordinary values only; parts from elsewhere
    assert ratings({"value": "1n/2kV X7R 10%", "props": {}}) == {"voltage": 2000, "dielectric": "X7R", "tolerance": 10} and ratings({"value": "1k 1/10W", "props": {}}) == {"power": 0.1}
    assert ratings({"value": "10k", "props": {"Voltage": "50V", "Tolerance": "±1%"}}) == {"voltage": 50, "tolerance": 1}
    open(lst, "w").write("ref,lcsc,qty,value,package,category,voltage,dielectric,tolerance,power,fit,source,price\n"
                         "C1 C2,A1,2,1n,0603,Basic 2026-12-24,50V,X7R,10%,,,,\nC3,A2,1,1n,1206,Basic 2026-12-24,2kV,X7R,10%,,,,\n"
                         "C4,A3,1,10u,0603,Basic 2026-12-24,25V,X5R,,,,,\nC5 C6,A4,2,10u,0805,Basic 2026-12-24,50V,X7R,10%,,,,\n"
                         "R1,A5,1,10m,2512,Extended 2026-12-24,,,1%,3W,,,\nR2,A6,1,47k,0603,Extended 2026-12-24,,,1%,,,,\n"
                         "sink,,1,,,,,,,,hand,web shop,300\nswitch,,1,,,,,,,,,owner,\n")
    r4 = analyse(load_list(lst), qty=2, today=datetime.date(2026, 12, 24))
    pk = [x["message"] for x in r4["suggestions"] if x["rule"] == "PACKAGE"]
    assert len(pk) == 1 and "C4 -> 0805" in pk[0] and "NOT compared: tolerance" in pk[0], pk
    assert any("C3 not merged" in n and "voltage 50 V instead of 2000 V" in n for n in r4["notes"]), r4["notes"]
    assert [x["refs"] for x in r4["findings"] if x["rule"] == "EXT-PASSIVE"] == [["R2"]], r4["findings"]
    assert r4["elsewhere"] == {"cost": 600.0, "no_price": ["switch"]} and r4["hand"] == ["sink", "switch"]
    assert r3["std_only"] == ["C2"] and r3["mix"]["Extended"]["lines"] == 2 and r3["mix"]["Basic"]["placements"] == 2, r3["mix"]
    assert r3["parts_cost"] == 22.24 and r3["unpriced"] == ["C4"] and any("C4" in x and "not found" in x for x in live), r3["parts_cost"]
    assert any("X-ray inspection of 2 parts: 3.28" in n for n in r3["notes"]) and any("not given for 1 lines" in n for n in r3["notes"]), r3["notes"]
    assert not any(x["rule"] == "STOCK" for x in r3["findings"])
    recs["C1"]["stockCount"] = 1                                                                     # planted
    live_check(r3, recs)
    assert [x["refs"] for x in r3["findings"] if x["rule"] == "STOCK"] == [["memory"]]
    for r, temp in (("C1", (0, 70, "?")), ("C2", (-40, 125, "Tj")), ("C3", (-55, 155, "?"))):
        recs[r]["_temp"] = temp
    t = temperatures(pc, recs)
    assert (t["min"], t["max"], t["open"]) == (0, 70, ["header C4"]) and len(t["parts"]) == 3, t         # R1 and R2 are one line
    pc["memory"]["props"]["Temp"], pc["header"]["props"]["Temp"] = "-25..85 Ta without heat sink", "-40..+105 Ta"
    t = temperatures(pc, recs)                                                                       # data sheet before JLC
    assert (t["min"], t["max"], t["open"]) == (-25, 85, []) and "recorded" in {r["source"] for r in t["parts"]}, t
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        report_temperature(t)
    assert "85: memory C1 (without heat sink)" in buf.getvalue() and "calculate at 85 °C: PHY C2" in buf.getvalue(), buf.getvalue()
    for text in ("not stated", "85..-40", "-40"):                                                    # planted: never guessed
        pc["memory"]["props"]["Temp"] = text
        assert temperatures(pc, recs)["open"] == ["memory C1"], text
    pc["memory"]["dnp"] = True
    assert temperatures(pc, recs)["max"] == 105
    open(lst, "w").write("ref,lcsc,qty,category,temp\nU1,C1,1,Basic 2026-12-24,-40..85 Ta p.5\nF1,C2,1,Basic 2026-12-24,not stated\n")
    with contextlib.redirect_stdout(buf):
        assert main([lst, "--today", "2026-12-24"]) == 0 and main([lst, "--today", "2026-12-24", "--strict"]) == 1
    assert "NO-TEMP" in buf.getvalue() and "F1 C2" in buf.getvalue() and "NOT FINAL: 1" in buf.getvalue(), buf.getvalue()
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        for bad in ("a,b\n1,2\n", "ref,lcsc,qty\nU1,C1,x\n", "ref,lcsc,qty\nU1,C1,1\nU1,C2,1\n", "ref,lcsc,qty\n"):
            open(lst, "w").write(bad)
            assert main([lst]) == 2, bad
    shutil.rmtree(d, ignore_errors=True)
    print("self-test OK: 12 JLC lines (hand-fit J1 and DNP R9 apart); standard-only buck switches the order to "
          "Standard PCBA; Extended 31.6k flagged, missing LCSC and a stale category caught; 10k in two packages, "
          "10.2k next to 10k and 100n next to 220n suggested, FB resistors left alone; Economic fee formula; board "
          "adds sides and THT joints; --strict and --max-extended exit 1, a missing file 2; JSON deterministic; parts list with live category, "
          "stock, X-ray fee and part prices, bad lists refused; 2 kV never merged into 50 V, a shunt is no ordinary value, parts from elsewhere named; temperature range with the limiting part, data sheet before JLC, "
          "open values never guessed")


def main(argv):
    if "--self-test" in argv:
        self_test()
        return 0
    if not argv or "-h" in argv or "--help" in argv:
        print(__doc__.strip())
        return 2
    opts = {"--pcb": None, "--qty": "5", "--merge-pct": "5", "--max-extended": None, "--max-age": "30",
            "--fees": None, "--markdown": None, "--today": None}
    pos, i = [], 0
    while i < len(argv):
        a = argv[i]
        if a in opts:
            if i + 1 >= len(argv):
                print(f"bom_cost: {a} needs a value", file=sys.stderr)
                return 2
            opts[a] = argv[i + 1]
            i += 2
        elif a in ("--json", "--strict", "--live"):
            i += 1
        elif a.startswith("-"):
            print(f"bom_cost: unknown option {a}", file=sys.stderr)
            return 2
        else:
            pos.append(a)
            i += 1
    if len(pos) != 1:
        print("bom_cost: give one netlist or parts list", file=sys.stderr)
        return 2
    try:
        fees = FEES
        if opts["--fees"]:
            fees = json.load(open(opts["--fees"], encoding="utf-8"))
            for k in ("source", "economic", "standard", "manual_joint", "hand_soldering"):
                if k not in fees:
                    raise InputError(f"{opts['--fees']}: '{k}' missing (same structure as FEES in this script)")
        today = datetime.date.fromisoformat(opts["--today"]) if opts["--today"] else None
        try:
            with open(pos[0], encoding="utf-8-sig") as f:
                plain = not f.read(200).lstrip().startswith("(")
        except (OSError, UnicodeDecodeError) as e:
            raise InputError(f"cannot read {pos[0]}: {getattr(e, 'strerror', None) or e}") from None
        comps = load_list(pos[0]) if plain else load_netlist(pos[0])
        recs, offline = live_records(comps) if "--live" in argv else (None, None)
        if recs:
            fill_live(comps, recs, today or datetime.date.today(), plain)
        if opts["--pcb"]:
            add_board(comps, opts["--pcb"])
        res = analyse(comps, int(opts["--qty"]), float(opts["--merge-pct"]), int(opts["--max-age"]), today, fees)
    except (InputError, ValueError, OSError) as e:
        print(f"bom_cost: {e}", file=sys.stderr)
        return 2
    if "--live" in argv:
        res["live"] = live_check(res, recs) if recs is not None else [offline]
    if recs is not None or any((c["props"].get("Temp") or "").strip() for c in comps.values()):
        t = res["temperature"] = temperatures(comps, recs)
        if t["open"]:
            res["findings"].append({"rule": "NO-TEMP", "line": "", "refs": t["open"], "fee": None,
                                    "message": f"{len(t['open'])} lines without a temperature range (data sheet, or another part): {', '.join(t['open'])}"})
    if opts["--markdown"]:
        open(opts["--markdown"], "w", encoding="utf-8").write(markdown(res))
    if "--json" in argv:
        print(json.dumps(res, indent=1, sort_keys=True))
    else:
        report(res)
    over = opts["--max-extended"] is not None and res["mix"]["Extended"]["lines"] > int(opts["--max-extended"])
    if over:
        print(f"FAIL: {res['mix']['Extended']['lines']} Extended lines, limit {opts['--max-extended']}")
    return 1 if over or offline or ("--strict" in argv and res["findings"]) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
