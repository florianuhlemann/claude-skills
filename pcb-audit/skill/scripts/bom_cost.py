#!/usr/bin/env python3
# Copy of pcb-design/scripts/bom_cost.py (pcb-design 0.9.0); keep identical.
"""BOM cost gate for JLCPCB assembly: category mix, assembly fees, and where lines can be saved.

  python3 scripts/bom_cost.py build/net.kicad_net [--pcb hardware/<board>.kicad_pcb] [--qty 5]
        [--merge-pct 5] [--max-extended N] [--max-age 30] [--fees fees.json] [--live]
        [--markdown OUT] [--json] [--strict] [--today YYYY-MM-DD]
  python3 scripts/bom_cost.py --self-test

Input: the netlist export (kicad-cli sch export netlist), or pcb-audit's pcb_nets.py --write-net
output; it carries the symbol fields LCSC, JLC_Category (with its date), JLC_Assembly, Fit,
Tolerance, Decouples and the pins. --pcb adds what only the board knows: side, SMD/THT pads, DNP.
A BOM line is one LCSC number (else value + footprint) placed by JLC: Fit=hand, DNP and
exclude_from_bom parts are counted apart.
Report:
  mix          lines and placements per category (Basic / Preferred / Extended / unknown),
               standard-only lines, hand-fit lines, parts on each side, THT parts JLC solders
  fees         assembly fees per order for --qty boards, Economic and Standard PCBA, from FEES below
               (or --fees): setup, stencil, feeder loading per line, joints. Part prices and the
               bare PCB are not included. Which one applies: Standard if any line is standard-only.
Findings (with the fee each one costs per order):
  STD-ONLY     a standard-only part forces the whole order to Standard PCBA
  EXT-PASSIVE  an Extended resistor, capacitor, inductor or ferrite: a Basic one almost always exists
  NO-LCSC      a JLC-placed part without LCSC number, or without JLC_Category: cannot be costed
  STALE        JLC_Category recorded more than --max-age days ago (or without a date): re-check live
Suggestions (lines that could go; the designer decides):
  PACKAGE      the same value in two packages
  NEAR-VALUE   resistors of one package within --merge-pct % of each other (not for parts with a
               Tolerance <= 0.5 % or a pin on a FB/ADJ/SENSE net: those set a voltage or a current)
  DECOUPLING   decoupling caps (Decouples set) of two values in one package within a factor 2.2
  SINGLE-EXT   an Extended line used once: its feeder fee is paid for one placement
--live looks each LCSC number up with jlc_search.py (pcb-design) and reports where the recorded
category or assembly type differs; without network or that script it says so and goes on.
--markdown writes the counts table for production/README.md.
Exit 0 (the report is read at gates 2, 4 and 7), 1 with --strict on any finding or with
--max-extended exceeded, 2 on usage or unreadable input.
FEES are JLCPCB's published assembly prices as of the date in FEES["source"]; they change, so
the report prints that date and the quote on jlcpcb.com is the authority.
"""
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
}
PASSIVE = re.compile(r"^(R|C|L|FB)\d+$")
KIND = re.compile(r"^(R|C|L|FB)")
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
        if (c["props"].get("Fit", "") or "").strip().lower() == "hand":
            hand.append(ref)
            continue
        lcsc = (c["props"].get("LCSC") or c["props"].get("LCSC Part #") or "").strip()
        key = lcsc or f"{c['value']} | {package_of(c['footprint'])}"
        cat, date = category_of(c["props"].get("JLC_Category", ""))
        ln = lines.setdefault(key, {"key": key, "lcsc": lcsc, "value": c["value"], "package": package_of(c["footprint"]),
                                    "kind": (KIND.match(ref).group(1) if KIND.match(ref) else ""), "refs": [],
                                    "category": cat, "date": date, "std_only": False, "decouples": False,
                                    "precise": False, "tht": False, "pins": 0, "tht_pins": 0, "sides": set()})
        ln["refs"].append(ref)
        if ln["category"] == "unknown" and cat != "unknown":
            ln["category"], ln["date"] = cat, date
        ln["std_only"] |= std_only(c["props"].get("JLC_Assembly", ""))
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
        if ln["kind"] and ln["category"] == "Extended":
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
    by_val = {}
    for ln in L:
        v = value_of(ln["value"]) if ln["kind"] else None
        if v is not None:
            by_val.setdefault((ln["kind"], v), []).append(ln)
    for (kind, v), group in sorted(by_val.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        pk = sorted({g["package"] for g in group})
        if len(pk) > 1:
            keep = max(group, key=lambda g: (len(g["refs"]), g["category"] == "Basic"))
            drop = [g for g in group if g["package"] != keep["package"]]
            sugg.append({"rule": "PACKAGE", "keep": keep["key"], "drop": [d["key"] for d in drop],
                         "fee": round(sum(fee_of(d) for d in drop), 2),
                         "message": f"{kind} {keep['value']} in {', '.join(pk)}: one package saves "
                                    f"{len(drop)} line(s) ({', '.join(r for d in drop for r in d['refs'])} -> {keep['package']})"})
    res = [ln for ln in L if ln["kind"] == "R" and value_of(ln["value"]) and not ln["precise"]]
    used = set()
    for a in sorted(res, key=lambda x: (-len(x["refs"]), x["key"])):
        if a["key"] in used:
            continue
        va = value_of(a["value"])
        near = [b for b in res if b is not a and b["key"] not in used and b["package"] == a["package"]
                and value_of(b["value"]) != va and abs(value_of(b["value"]) - va) / va * 100 <= merge_pct]
        if near:
            used.update(b["key"] for b in near)
            used.add(a["key"])
            sugg.append({"rule": "NEAR-VALUE", "keep": a["key"], "drop": [b["key"] for b in near],
                         "fee": round(sum(fee_of(b) for b in near), 2),
                         "message": f"R {a['package']}: {', '.join(b['value'] + ' (' + ', '.join(b['refs']) + ')' for b in near)} "
                                    f"within {merge_pct:g} % of {a['value']} ({len(a['refs'])}x): use {a['value']} if the "
                                    f"circuit allows"})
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
                sugg.append({"rule": "DECOUPLING", "keep": big["key"], "drop": [small["key"]], "fee": round(fee_of(small), 2),
                             "message": f"decoupling {small['value']} ({', '.join(small['refs'])}) and {big['value']} "
                                        f"({', '.join(big['refs'])}) in {a['package']}: one value may serve both "
                                        f"(datasheets, DC bias)"})
    for ln in L:
        if ln["category"] == "Extended" and len(ln["refs"]) == 1 and not ln["kind"]:
            sugg.append({"rule": "SINGLE-EXT", "keep": "", "drop": [ln["key"]], "fee": e["feeder_extended"],
                         "message": f"{ln['refs'][0]} {ln['value']} ({ln['lcsc'] or ln['package']}) is the only placement of an "
                                    f"Extended line: {e['feeder_extended']:.2f} $ for one part; check for a Basic or "
                                    f"Preferred part that does the same job"})
    notes = []
    tht = [ln for ln in L if ln["tht"]]
    if tht:
        notes.append(f"THT soldered by JLC: {', '.join(r for ln in tht for r in ln['refs'])} ({tht_joints} joints): "
                     f"{tht_fee:.2f} $ per order; an SMD part or Fit=hand may be cheaper")
    if double:
        notes.append("parts on both sides: Standard PCBA charges double-side setup and stencil; check Economic's "
                     "side rules on the quote")
    if all(c["smd_pads"] is None for c in comps.values()):
        notes.append("no board given: joints counted from netlist pins, sides and THT unknown (--pcb adds them)")
    savings = round(sum(f["fee"] or 0 for f in findings if f["rule"] != "STD-ONLY")
                    + sum(x["fee"] for x in sugg) + (max(0.0, std - eco) if std_lines else 0.0), 2)
    return {"lines": [{k: (sorted(v) if isinstance(v, set) else v) for k, v in ln.items()} for ln in L],
            "mix": mix, "std_only": [ln["key"] for ln in std_lines], "hand": hand, "skipped": skipped, "sides": sides,
            "placements": sum(len(ln["refs"]) for ln in L), "smd_joints": smd_joints, "tht_joints": tht_joints,
            "qty": qty, "fees": {"economic": round(eco, 2), "standard": round(std, 2), "applies": applies,
                                 "per_line": per_line, "source": fees["source"]},
            "findings": findings, "suggestions": sugg, "notes": notes, "savings_upper": savings}


def live_check(res, comps):
    """Compare recorded category/assembly with jlc_search.py live data (pcb-design only)."""
    try:
        import jlc_search
    except ImportError:
        return ["--live: jlc_search.py is not next to this script (it ships with pcb-design); recorded fields used"]
    out = []
    for ln in res["lines"]:
        if not ln["lcsc"]:
            continue
        try:
            hits = [p for p in jlc_search.search(ln["lcsc"], 3) if p.get("componentCode") == ln["lcsc"]]
        except Exception as e:                   # network, endpoint change
            return out + [f"--live: JLC API not reachable ({type(e).__name__}); recorded fields used"]
        if not hits:
            out.append(f"{ln['lcsc']}: not found live")
            continue
        cat, asm = jlc_search.category(hits[0]), jlc_search.assembly(hits[0])
        if cat != ln["category"]:
            out.append(f"{ln['lcsc']} ({', '.join(ln['refs'])}): recorded {ln['category']}, live {cat}")
        if ("STD" in asm) != ln["std_only"]:
            out.append(f"{ln['lcsc']}: recorded {'standard-only' if ln['std_only'] else 'economic'}, live {asm}")
    return out or ["--live: every recorded category and assembly type matches"]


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
          f"Standard {f['standard']:.2f} $ -> {f['applies']} applies. Parts and PCB not included. Fees: {f['source']}.")
    if res["findings"]:
        print("\nFindings:")
        for x in res["findings"]:
            print(f"  {x['rule']:<12}{x['message']}")
    if res["suggestions"]:
        print("\nSuggestions (fewer lines; the designer decides):")
        for x in res["suggestions"]:
            fee = f"  [{x['fee']:.2f} $/order]" if x["fee"] else ""
            print(f"  {x['rule']:<12}{x['message']}{fee}")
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
    shutil.rmtree(d, ignore_errors=True)
    print("self-test OK: 12 JLC lines (hand-fit J1 and DNP R9 apart); standard-only buck switches the order to "
          "Standard PCBA; Extended 31.6k flagged, missing LCSC and a stale category caught; 10k in two packages, "
          "10.2k next to 10k and 100n next to 220n suggested, FB resistors left alone; Economic fee formula; board "
          "adds sides and THT joints; --strict and --max-extended exit 1, a missing file 2; JSON deterministic")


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
        print("bom_cost: give one netlist", file=sys.stderr)
        return 2
    try:
        fees = FEES
        if opts["--fees"]:
            fees = json.load(open(opts["--fees"], encoding="utf-8"))
            for k in ("source", "economic", "standard", "manual_joint", "hand_soldering"):
                if k not in fees:
                    raise InputError(f"{opts['--fees']}: '{k}' missing (same structure as FEES in this script)")
        today = datetime.date.fromisoformat(opts["--today"]) if opts["--today"] else None
        comps = load_netlist(pos[0])
        if opts["--pcb"]:
            add_board(comps, opts["--pcb"])
        res = analyse(comps, int(opts["--qty"]), float(opts["--merge-pct"]), int(opts["--max-age"]), today, fees)
    except (InputError, ValueError, OSError) as e:
        print(f"bom_cost: {e}", file=sys.stderr)
        return 2
    if "--live" in argv:
        res["live"] = live_check(res, comps)
    if opts["--markdown"]:
        open(opts["--markdown"], "w", encoding="utf-8").write(markdown(res))
    if "--json" in argv:
        print(json.dumps(res, indent=1, sort_keys=True))
    else:
        report(res)
    over = opts["--max-extended"] is not None and res["mix"]["Extended"]["lines"] > int(opts["--max-extended"])
    if over:
        print(f"FAIL: {res['mix']['Extended']['lines']} Extended lines, limit {opts['--max-extended']}")
    return 1 if over or ("--strict" in argv and res["findings"]) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
