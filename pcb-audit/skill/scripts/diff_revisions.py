#!/usr/bin/env python3
"""Revision diff: what changed between two revisions of a KiCad project, and which gates re-run.

  python3 scripts/diff_revisions.py BASE HEAD [--repo .] [--board hardware/<board>.kicad_pcb]
        [--production production/rev<X>] [--pairs claims.txt] [--findings-dir build/findings]
        [--threshold 1.0] [--pos-tol 0.01] [--rot-tol 0.01]
        [--json OUT] [--markdown OUT] [--text] [--expect-no-changes-in electrical,mechanical,production]
  python3 scripts/diff_revisions.py --self-test

BASE and HEAD are git refs (tags, commits), WORKTREE (the working tree as it is) or folders. Files
of a git ref are read with `git show <ref>:<path>` into a temporary folder: the working tree is
not touched and no worktree is left behind. Tier A only: everything is read from the board file
(the artefact that gets built) and the production CSVs; nothing needs KiCad.
Sections (only those with changes are printed):
  components   by ref: value, footprint id, Decouples, LCSC, MPN, DNP, BOM/CPL exclusion
  wiring       by (ref, pin): net, after renames are taken out. Nets are matched between the
               revisions by their common pins, so a rename (same pins, other name) is cosmetic and
               an automatic name (Net-(...), unconnected-(...)) never counts; a pin whose net is no
               longer the match of its old net is a real change ("pin moved")
  footprints   by ref: x, y (--pos-tol mm), rotation (--rot-tol deg), side, library id
  copper       by (net, layer): routed length (--threshold % and at least 0.05 mm), vias per net by
               size/drill, zone fill area (--threshold % and at least 0.5 mm2)
  board        outline bbox, copper layers, stackup, finish, the .kicad_dru (sha256)
  production   bom.csv / bom_handfit.csv by (LCSC, value, footprint): quantity and designators;
               cpl.csv by designator: x, y, rotation, layer (newest production/rev*/ of each revision)
  claims       with --pairs (net_path.py format): routed length of each pair in both revisions
  findings     schema findings/1 files in --findings-dir: new, gone, severity or waiver changed
Re-audit scope: component value/MPN/LCSC 2 3 4 7 · part added or removed 2 3 4 6 7 · footprint id
5 6 7 · pin moved 4 6 · placement 6 7 · copper 6 · outline, layers, stackup, rules 6 7 · BOM/CPL 7 ·
rename none. Classes for --expect-no-changes-in: electrical (components, wiring), mechanical
(footprints, copper, board), production (BOM, CPL), cosmetic (renames).
If more than 30 % of the base refs vanish and reappear under other refs with the same value and
footprint, re-annotation is suspected: the components, wiring and footprint sections are not
evaluated (said loudly), and --expect-no-changes-in exits 2.
Output has no absolute paths and no timestamps: the same inputs give the same bytes.
Exit 0 diff computed (changes or not) and expectations met, 1 --expect-no-changes-in violated,
2 input error (ref not readable, board missing in both revisions, re-annotation with an expectation).
The section/identity/threshold structure and the 20/5 output caps follow kicad-happy's
diff_engine.py (MIT), which diffs analysis JSONs; reading the KiCad files of two git
revisions, the rename handling by pin sets, the gate mapping and the expectation check are this skill's.
"""
import csv
import glob
import hashlib
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pcb_board import load as load_pcb, outline_bbox, poly_area  # noqa: E402

VERSION = "1.0"
AUTO = re.compile(r"^(Net-\(|unconnected-\(|__unnamed_\d+)", re.I)
GATES = {"value": (2, 3, 4, 7), "part": (2, 3, 4, 6, 7), "footprint_id": (5, 6, 7), "pin": (4, 6),
         "placement": (6, 7), "copper": (6,), "board": (6, 7), "production": (7,), "rename": ()}
CLASS_OF = {"components": "electrical", "wiring": "electrical", "footprints": "mechanical", "copper": "mechanical",
            "board": "mechanical", "production": "production", "renames": "cosmetic"}
CLASSES = ("electrical", "mechanical", "production", "cosmetic")
PROPS = (("Decouples", re.compile(r"^decouples$", re.I)), ("LCSC", re.compile(r"^lcsc( part( #)?)?$", re.I)),
         ("MPN", re.compile(r"^mpn$", re.I)))
CAP_TOTAL, CAP_SECTION = 20, 5


class InputError(ValueError):
    pass


def short(net):
    return (net or "").split("/")[-1]


# ---------------------------------------------------------------- revision access

def git(repo, *args, binary=False):
    r = subprocess.run(["git", "-C", repo] + list(args), capture_output=True, timeout=60)
    if r.returncode != 0:
        raise InputError(f"git {' '.join(args)}: {r.stderr.decode(errors='replace').strip() or 'failed'}")
    return r.stdout if binary else r.stdout.decode("utf-8", "replace")


WANT = re.compile(r"(^|/)(hardware/[^/]+\.(kicad_pcb|kicad_dru|kicad_pro)|production/rev[^/]+/[^/]+\.csv)$")


class Revision:
    """Files of one revision in a folder; label and commit for the output."""

    def __init__(self, spec, repo, extra=()):
        self.spec, self.tmp = spec, None
        if spec == "WORKTREE" or (os.path.isdir(spec) and spec != "."):
            self.root = os.path.abspath(repo if spec == "WORKTREE" else spec)
            self.label = "WORKTREE" if spec == "WORKTREE" else os.path.basename(os.path.normpath(spec))
            try:
                self.commit = git(self.root, "describe", "--always", "--dirty").strip()
            except (InputError, OSError):
                self.commit = ""
            return
        try:
            commit = git(repo, "rev-parse", "--verify", "--quiet", spec + "^{commit}").strip()
        except InputError:
            raise InputError(f"'{spec}' is neither a git revision of {repo}, WORKTREE, nor a folder") from None
        self.label, self.commit = spec, git(repo, "rev-parse", "--short", commit).strip()
        self.tmp = self.root = tempfile.mkdtemp(prefix="diffrev-")
        names = git(repo, "ls-tree", "-r", "--name-only", commit).splitlines()
        extra = [e.replace(os.sep, "/") for e in extra if e]
        for n in names:
            if WANT.search(n) or any(n == e or n.startswith(e.rstrip("/") + "/") for e in extra):
                dst = os.path.join(self.root, n)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                open(dst, "wb").write(git(repo, "show", f"{commit}:{n}", binary=True))

    def path(self, rel):
        return os.path.join(self.root, rel)

    def close(self):
        if self.tmp:
            shutil.rmtree(self.tmp, ignore_errors=True)


def find_board(rev, board):
    if board:
        p = rev.path(board)
        return p if os.path.isfile(p) else None
    hits = sorted(glob.glob(rev.path(os.path.join("hardware", "*.kicad_pcb"))))
    return hits[0] if len(hits) == 1 else None


def find_production(rev, prod):
    if prod:
        p = rev.path(prod)
        return p if os.path.isdir(p) else None
    revs = [d for d in glob.glob(rev.path(os.path.join("production", "rev*"))) if os.path.isdir(d)]
    key = (lambda d: [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", os.path.basename(d))])
    return sorted(revs, key=key)[-1] if revs else None


# ---------------------------------------------------------------- snapshot of one revision

def snapshot(rev, board=None, prod=None, pairs=None, findings_dir=None):
    s = {"board": None, "components": {}, "pins": {}, "fp": {}, "copper": {}, "vias": {}, "zones": {},
         "boardinfo": {}, "bom": {}, "cpl": {}, "claims": {}, "findings": {}, "production": None}
    bp = find_board(rev, board)
    if bp:
        b = load_pcb(bp)
        s["board"] = os.path.relpath(bp, rev.root).replace(os.sep, "/")
        for f in b.footprints:
            if not f.ref or "board_only" in f.attrs:
                continue
            props = {}
            for name, rx in PROPS:
                props[name] = next((str(v) for k, v in f.props.items() if rx.match(k)), "")
            s["components"][f.ref] = {"value": f.value, "footprint": f.lib, **props, "dnp": "dnp" in f.attrs,
                                      "exclude_bom": "exclude_from_bom" in f.attrs,
                                      "exclude_pos": "exclude_from_pos_files" in f.attrs}
            s["fp"][f.ref] = {"x": f.x, "y": f.y, "rot": f.rot % 360, "side": "B" if str(f.layer).startswith("B.") else "F",
                              "lib": f.lib}
            seen = set()
            for p in f.pads:
                if p.num == "" or not p.copper or p.num in seen:
                    continue
                seen.add(p.num)
                n = p.net or ""
                s["pins"][(f.ref, p.num)] = n if n and not n.startswith("unconnected-") else ""
        for sg in b.segs:
            k = (sg.net or "", sg.layer)
            s["copper"][k] = s["copper"].get(k, 0.0) + sg.length
        for v in b.vias:
            k = (v.net or "", f"{2 * v.r:.3f}/{(v.drill or 0):.3f}")
            s["vias"][k] = s["vias"].get(k, 0) + 1
        for z in b.zones:
            if getattr(z, "keepout", False):
                continue
            for layer, polys in (z.fills or {}).items():
                k = (z.net or "", layer)
                s["zones"][k] = s["zones"].get(k, 0.0) + sum(abs(poly_area(pts)) for pts, _isl in polys)
        bb = outline_bbox(b)
        s["boardinfo"] = {"outline": None if not bb else "x".join(f"{v:.3f}" for v in (bb[2] - bb[0], bb[3] - bb[1])),
                          "copper_layers": ",".join(b.copper), "finish": str(b.finish or ""),
                          "stackup": hashlib.sha256(json.dumps(b.stackup, sort_keys=True, default=str).encode()).hexdigest()[:12]
                          if b.stackup else ""}
        dru = sorted(glob.glob(os.path.join(os.path.dirname(bp), "*.kicad_dru")))
        s["boardinfo"]["rules"] = hashlib.sha256(open(dru[0], "rb").read()).hexdigest()[:12] if dru else ""
        if pairs:
            s["claims"] = measure_pairs(b, rev.path(pairs) if not os.path.isabs(pairs) else pairs)
    pd = find_production(rev, prod)
    if pd:
        s["production"] = os.path.basename(pd)
        for name in ("bom.csv", "bom_handfit.csv"):
            for row in read_csv(os.path.join(pd, name)):
                key = (row.get("LCSC Part #") or row.get("LCSC") or row.get("JLCPCB Part #") or "",
                       row.get("Value") or row.get("Comment") or "", row.get("Footprint") or "")
                refs = sorted(r for r in re.split(r"[,\s]+", row.get("Designator") or "") if r)
                s["bom"][(name,) + key] = {"qty": str(row.get("Quantity") or len(refs)), "designators": " ".join(refs)}
        for row in read_csv(os.path.join(pd, "cpl.csv")):
            d = row.get("Designator", "")
            if d:
                s["cpl"][d] = {k: (row.get(c) or "").strip() for k, c in
                               (("x", "Mid X"), ("y", "Mid Y"), ("rot", "Rotation"), ("layer", "Layer"))}
    if findings_dir and os.path.isdir(rev.path(findings_dir)):
        for fp in sorted(glob.glob(os.path.join(rev.path(findings_dir), "*.json"))):
            try:
                doc = json.load(open(fp, encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if doc.get("schema") != "findings/1":
                continue
            for f in doc.get("findings", []):
                s["findings"][f["fingerprint"]] = {"severity": f["severity"], "summary": f["summary"],
                                                   "waived": bool(f.get("waived"))}
    return s


def read_csv(path):
    if not os.path.isfile(path):
        return []
    try:
        return list(csv.DictReader(io.StringIO(open(path, encoding="utf-8-sig").read())))
    except (OSError, csv.Error, UnicodeDecodeError):
        return []


def measure_pairs(b, path):
    from net_path import measure
    out = {}
    if not os.path.isfile(path):
        return out
    for line in open(path, encoding="utf-8"):
        line = line.split("#")[0].strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        claim = None
        if len(parts) > 2:
            try:
                claim = float(parts[2])
            except ValueError:
                claim = None
        try:
            r = measure(b, parts[0], parts[1])
            val = r.get("routed_mm") if r.get("status") == "routed" else None
        except (SystemExit, Exception):           # a pad that is not on this revision's board
            val = None
        out[f"{parts[0]} {parts[1]}"] = {"claim": claim, "mm": val}
    return out


# ---------------------------------------------------------------- comparison

def net_match(pb, ph):
    """Base net name -> head net name, matched by shared pins (most overlap, then same name)."""
    common = set(pb) & set(ph)
    bn, hn = {}, {}
    for k in common:
        if pb[k]:
            bn.setdefault(pb[k], set()).add(k)
        if ph[k]:
            hn.setdefault(ph[k], set()).add(k)
    match = {}
    for n, members in sorted(bn.items()):
        cand = {}
        for k in members:
            if ph[k]:
                cand[ph[k]] = cand.get(ph[k], 0) + 1
        if cand:
            best = max(sorted(cand), key=lambda h: (cand[h], h == n))
            match[n] = best
    return match, bn, hn


def reannotation(cb, ch):
    gone = set(cb) - set(ch)
    new = set(ch) - set(cb)
    if not cb or len(gone) / len(cb) <= 0.30:
        return False
    sig = (lambda c, refs: sorted((c[r]["value"], c[r]["footprint"]) for r in refs))
    a, b = sig(cb, gone), sig(ch, new)
    shared = sum(min(a.count(x), b.count(x)) for x in set(a))
    return shared / len(gone) > 0.5


def changed_num(a, b, pct, floor):
    if a is None or b is None:
        return a != b
    return abs(b - a) > max(floor, abs(a) * pct / 100.0)


def diff(base, head, threshold=1.0, pos_tol=0.01, rot_tol=0.01):
    sec, reasons, warnings, metric = {}, {}, [], []

    def why(kind, text):
        for g in GATES[kind]:
            reasons.setdefault(str(g), []).append(text)

    def bucket(name):
        return sec.setdefault(name, {"added": [], "removed": [], "modified": [], "unchanged_count": 0})

    if bool(base["board"]) != bool(head["board"]):
        warnings.append(f"board file {'added' if head['board'] else 'removed'}: "
                        f"{head['board'] or base['board']} exists in only one revision")
        why("board", "board file added or removed")
    re_ann = reannotation(base["components"], head["components"])
    if re_ann:
        warnings.append("re-annotation suspected: more than 30 % of the references were renamed with the same "
                        "value and footprint; comparison by reference is unreliable, components, wiring and "
                        "footprints are not evaluated")
    else:
        cb, chd = base["components"], head["components"]
        c = bucket("components")
        for r in sorted(set(chd) - set(cb)):
            c["added"].append({"identity": r, "value": chd[r]["value"], "footprint": chd[r]["footprint"]})
            why("part", f"{r} added ({chd[r]['value']})")
        for r in sorted(set(cb) - set(chd)):
            c["removed"].append({"identity": r, "value": cb[r]["value"], "footprint": cb[r]["footprint"]})
            why("part", f"{r} removed ({cb[r]['value']})")
        for r in sorted(set(cb) & set(chd)):
            ch = [{"field": k, "base": cb[r][k], "head": chd[r][k]} for k in
                  ("value", "footprint", "Decouples", "LCSC", "MPN", "dnp", "exclude_bom", "exclude_pos") if cb[r][k] != chd[r][k]]
            if ch:
                c["modified"].append({"identity": r, "changes": ch})
                for x in ch:
                    if x["field"] == "footprint":
                        why("footprint_id", f"{r} footprint {x['base']} -> {x['head']}")
                    elif x["field"] in ("value", "LCSC", "MPN", "dnp"):
                        why("value", f"{r} {x['field']} {x['base']} -> {x['head']}")
                    elif x["field"] == "Decouples":
                        why("pin", f"{r} Decouples {x['base']} -> {x['head']}")
                    else:
                        why("production", f"{r} {x['field']} {x['base']} -> {x['head']}")
            else:
                c["unchanged_count"] += 1
        # wiring
        pb, ph = base["pins"], head["pins"]
        match, bn, hn = net_match(pb, ph)
        w = bucket("wiring")
        for k in sorted(set(pb) & set(ph)):
            a, b = pb[k], ph[k]
            moved = (bool(a) != bool(b)) or (a and match.get(a) != b)
            if moved:
                w["modified"].append({"identity": f"{k[0]}.{k[1]}", "changes": [{"field": "net", "base": short(a) or "unconnected",
                                                                                  "head": short(b) or "unconnected"}]})
                why("pin", f"{k[0]}.{k[1]} moved {short(a) or 'unconnected'} -> {short(b) or 'unconnected'}")
            else:
                w["unchanged_count"] += 1
        for k in sorted(set(ph) - set(pb)):
            if k[0] in base["components"] and ph[k]:
                w["added"].append({"identity": f"{k[0]}.{k[1]}", "net": short(ph[k])})
                why("pin", f"{k[0]}.{k[1]} new pad on {short(ph[k])}")
        for k in sorted(set(pb) - set(ph)):
            if k[0] in head["components"] and pb[k]:
                w["removed"].append({"identity": f"{k[0]}.{k[1]}", "net": short(pb[k])})
                why("pin", f"{k[0]}.{k[1]} pad gone from {short(pb[k])}")
        rn = bucket("renames")
        for a, b in sorted(match.items()):
            if a != b and not AUTO.match(short(a)) and not AUTO.match(short(b)) and bn.get(a) == hn.get(b):
                rn["modified"].append({"identity": short(a), "changes": [{"field": "name", "base": a, "head": b}]})
        # footprints
        fb, fh = base["fp"], head["fp"]
        f = bucket("footprints")
        for r in sorted(set(fb) & set(fh)):
            a, b = fb[r], fh[r]
            ch = []
            d = math.hypot(b["x"] - a["x"], b["y"] - a["y"])
            if d > pos_tol:
                ch.append({"field": "position", "base": f"{a['x']:.3f},{a['y']:.3f}", "head": f"{b['x']:.3f},{b['y']:.3f}",
                           "delta_mm": round(d, 3)})
            dr = abs((b["rot"] - a["rot"] + 180) % 360 - 180)
            if dr > rot_tol:
                ch.append({"field": "rotation", "base": round(a["rot"], 3), "head": round(b["rot"], 3)})
            if a["side"] != b["side"]:
                ch.append({"field": "side", "base": a["side"], "head": b["side"]})
            if ch:
                f["modified"].append({"identity": r, "changes": ch})
                why("placement", f"{r} " + ", ".join(x["field"] + (f" {x['delta_mm']} mm" if "delta_mm" in x else "") for x in ch))
            else:
                f["unchanged_count"] += 1
    # copper, nets mapped through the wiring match so renames do not show
    match = net_match(base["pins"], head["pins"])[0] if not re_ann else {}

    def mapped(d):
        out = {}
        for (n, layer), v in d.items():
            k = (match.get(n, n), layer)
            out[k] = out.get(k, 0) + v
        return out

    cu = bucket("copper")
    for name, b0, h0, floor in (("length_mm", mapped(base["copper"]), head["copper"], 0.05),
                                ("zone_mm2", mapped(base["zones"]), head["zones"], 0.5)):
        for k in sorted(set(b0) | set(h0)):
            a, b = b0.get(k), h0.get(k)
            label = f"{short(k[0]) or '(no net)'} {k[1]}"
            if (a or 0) == 0 and (b or 0) == 0:
                continue
            if changed_num(a or 0.0, b or 0.0, threshold, floor):
                cu["modified"].append({"identity": label, "changes": [{"field": name, "base": None if a is None else round(a, 3),
                                                                        "head": None if b is None else round(b, 3)}]})
                metric.append(f"copper.{label}.{name}")
                why("copper", f"{label} {name} {0 if a is None else round(a, 2)} -> {0 if b is None else round(b, 2)}")
            else:
                cu["unchanged_count"] += 1
    vb, vh = mapped(base["vias"]), head["vias"]
    for k in sorted(set(vb) | set(vh)):
        if vb.get(k, 0) != vh.get(k, 0):
            label = f"{short(k[0]) or '(no net)'} via {k[1]}"
            cu["modified"].append({"identity": label, "changes": [{"field": "count", "base": vb.get(k, 0), "head": vh.get(k, 0)}]})
            why("copper", f"{label} {vb.get(k, 0)} -> {vh.get(k, 0)}")
    bi, hi = base["boardinfo"], head["boardinfo"]
    bd = bucket("board")
    for k in sorted(set(bi) | set(hi)):
        if bi.get(k) != hi.get(k):
            bd["modified"].append({"identity": k, "changes": [{"field": k, "base": bi.get(k), "head": hi.get(k)}]})
            why("board", f"{k} {bi.get(k)} -> {hi.get(k)}")
    pr = bucket("production")
    for kind, b0, h0 in (("bom", base["bom"], head["bom"]), ("cpl", base["cpl"], head["cpl"])):
        for k in sorted(set(b0) | set(h0), key=str):
            ident = f"{kind} " + (" / ".join(x for x in k if x) if isinstance(k, tuple) else k)
            if k not in b0:
                pr["added"].append({"identity": ident})
            elif k not in h0:
                pr["removed"].append({"identity": ident})
            elif b0[k] != h0[k]:
                ch = [{"field": f, "base": b0[k][f], "head": h0[k].get(f)} for f in sorted(b0[k]) if b0[k][f] != h0[k].get(f)]
                if kind == "cpl":
                    ch = [x for x in ch if x["field"] == "layer" or changed_num(_f(x["base"]), _f(x["head"]), 0,
                                                                                 rot_tol if x["field"] == "rot" else pos_tol)]
                if ch:
                    pr["modified"].append({"identity": ident, "changes": ch})
                else:
                    pr["unchanged_count"] += 1
                    continue
            else:
                pr["unchanged_count"] += 1
                continue
            why("production", ident)
    cl = {}
    for k in sorted(set(base["claims"]) | set(head["claims"])):
        a, b = base["claims"].get(k, {}), head["claims"].get(k, {})
        cl[k] = {"claim": b.get("claim", a.get("claim")), "base_mm": a.get("mm"), "head_mm": b.get("mm")}
    fi = {}
    if base["findings"] or head["findings"]:
        fb_, fh_ = base["findings"], head["findings"]
        fi = {"new": sorted(set(fh_) - set(fb_)), "gone": sorted(set(fb_) - set(fh_)),
              "unchanged": sorted(k for k in set(fb_) & set(fh_) if fb_[k] == fh_[k]),
              "changed": [{"fingerprint": k, "base": fb_[k], "head": fh_[k]} for k in sorted(set(fb_) & set(fh_)) if fb_[k] != fh_[k]]}
    sections = {k: v for k, v in sec.items() if v["added"] or v["removed"] or v["modified"]}
    classes = sorted({CLASS_OF[k] for k in sections}, key=CLASSES.index)
    summary = {"added": sum(len(v["added"]) for v in sections.values()),
               "removed": sum(len(v["removed"]) for v in sections.values()),
               "modified": sum(len(v["modified"]) for k, v in sections.items() if k != "copper"),
               "metric_changes": sorted(metric)}
    return {"has_changes": bool(sections) or bool(warnings), "summary": summary, "classes": classes,
            "rerun_gates": {g: sorted(set(v)) for g, v in sorted(reasons.items(), key=lambda kv: int(kv[0]))},
            "sections": sections, "claims": cl, "findings": fi, "warnings": warnings, "reannotation": re_ann}


def _f(v):
    try:
        return float(str(v).replace("mm", "").strip())
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- output

def line_of(sec, item, kind):
    if kind == "modified":
        return f"{item['identity']}: " + ", ".join(f"{c['field']} {c['base']} -> {c['head']}" for c in item["changes"])
    extra = item.get("value") or item.get("net") or ""
    return f"{kind} {item['identity']}" + (f" ({extra})" if extra else "")


def lbl(r):
    return r["label"] + (f" ({r['commit']})" if r["commit"] else "")


def render_text(res):
    out = [f"Revision diff {lbl(res['base'])} -> {lbl(res['head'])}"]
    for w in res["warnings"]:
        out.append(f"WARNING: {w}")
    if not res["has_changes"]:
        out.append("no changes")
        return "\n".join(out)
    total = 0
    for name, s in res["sections"].items():
        items = [(k, it) for k in ("added", "removed", "modified") for it in s[k]]
        out.append(f"\n{name} ({CLASS_OF[name]}): {len(s['added'])} added, {len(s['removed'])} removed, "
                   f"{len(s['modified'])} modified, {s['unchanged_count']} unchanged")
        shown = 0
        for k, it in items:
            if shown >= CAP_SECTION or total >= CAP_TOTAL:
                break
            out.append("  " + line_of(name, it, k))
            shown += 1
            total += 1
        if len(items) > shown:
            out.append(f"  ... and {len(items) - shown} more changes")
    if res["claims"]:
        out.append("\nclaims (routed copper):")
        for k, v in res["claims"].items():
            out.append(f"  {k}: claimed {v['claim'] if v['claim'] is not None else '-'} mm · base "
                       f"{v['base_mm'] if v['base_mm'] is not None else 'not routed'} · head "
                       f"{v['head_mm'] if v['head_mm'] is not None else 'not routed'}")
    if res["findings"]:
        f = res["findings"]
        out.append(f"\nfindings: {len(f['new'])} new, {len(f['gone'])} gone, {len(f['changed'])} changed, "
                   f"{len(f['unchanged'])} unchanged (fingerprints in both revisions)")
    out.append("\nRe-run gates: " + (", ".join(res["rerun_gates"]) if res["rerun_gates"] else "none"))
    for g, rs in res["rerun_gates"].items():
        out.append(f"  gate {g}: {len(rs)} change(s), e.g. " + "; ".join(rs[:3]))
    out.append("Classes: " + (", ".join(res["classes"]) or "none"))
    return "\n".join(out)


def render_markdown(res):
    out = [f"## Changes since {res['base']['label']}", "",
           f"Base {lbl(res['base'])}, head {lbl(res['head'])}; "
           f"classes: {', '.join(res['classes']) or 'none'}; re-run gates: {', '.join(res['rerun_gates']) or 'none'}.", ""]
    for w in res["warnings"]:
        out.append(f"> **Warning:** {w}")
    if res["sections"]:
        out += ["| Section | Item | Change |", "|---|---|---|"]
        for name, s in res["sections"].items():
            for k in ("added", "removed", "modified"):
                for it in s[k]:
                    out.append(f"| {name} | {it['identity']} | " + line_of(name, it, k).split(": ", 1)[-1].replace("|", "/") + " |")
    if res["rerun_gates"]:
        out += ["", "| Gate | Why |", "|---|---|"]
        for g, rs in res["rerun_gates"].items():
            out.append(f"| {g} | " + "; ".join(rs[:5]).replace("|", "/") + (f"; +{len(rs) - 5} more" if len(rs) > 5 else "") + " |")
    if res["claims"]:
        out += ["", "| Pair | Claimed mm | Base mm | Head mm |", "|---|---|---|---|"]
        for k, v in res["claims"].items():
            out.append(f"| {k} | {v['claim']} | {v['base_mm']} | {v['head_mm']} |")
    return "\n".join(out) + "\n"


def run(base_spec, head_spec, repo=".", board=None, prod=None, pairs=None, findings_dir=None,
        threshold=1.0, pos_tol=0.01, rot_tol=0.01):
    extra = [x for x in (pairs, findings_dir, board, prod) if x]
    revs = []
    try:
        for spec in (base_spec, head_spec):
            revs.append(Revision(spec, repo, extra))
        snaps = [snapshot(r, board, prod, pairs, findings_dir) for r in revs]
        if not snaps[0]["board"] and not snaps[1]["board"]:
            raise InputError("no board file in either revision (give --board if hardware/ has several or none)")
        res = diff(snaps[0], snaps[1], threshold, pos_tol, rot_tol)
        res = {"diff_version": VERSION, "base": {"label": revs[0].label, "commit": revs[0].commit},
               "head": {"label": revs[1].label, "commit": revs[1].commit}, **res}
        return res
    finally:
        for r in revs:
            r.close()


# ---------------------------------------------------------------- self-test

def _fixture(variant):
    """A small board; variants change one thing each."""
    v = dict(r1="10k", net_mid="/MID", u1x=20.0, u1rot=0, r2pin2="GND", seglen=3.0, refs=("U1", "R1", "R2", "C1", "C2"),
             vdd="/VDD")
    v.update(variant)
    u, r1, r2, c1, c2 = v["refs"]
    rot = f" {v['u1rot']}" if v["u1rot"] else ""
    return f"""(kicad_pcb (version 20251001)
 (general (thickness 1.6))
 (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (44 "Edge.Cuts" user))
 (gr_rect (start 0 0) (end 40 30) (layer "Edge.Cuts") (width 0.1))
 (footprint "lib:SOIC-8" (layer "F.Cu") (at {v['u1x']} 10{rot})
  (property "Reference" "{u}") (property "Value" "OPAMP")
  (pad "1" smd rect (at -2 0) (size 0.6 0.6) (layers "F.Cu") (net "{v['vdd']}"))
  (pad "2" smd rect (at 0 0) (size 0.6 0.6) (layers "F.Cu") (net "{v['net_mid']}"))
  (pad "3" smd rect (at 2 0) (size 0.6 0.6) (layers "F.Cu") (net "GND")))
 (footprint "lib:R_0402" (layer "F.Cu") (at 10 20)
  (property "Reference" "{r1}") (property "Value" "{v['r1']}") (property "LCSC" "C25744")
  (pad "1" smd rect (at -0.5 0) (size 0.5 0.5) (layers "F.Cu") (net "{v['vdd']}"))
  (pad "2" smd rect (at 0.5 0) (size 0.5 0.5) (layers "F.Cu") (net "{v['net_mid']}")))
 (footprint "lib:R_0402" (layer "F.Cu") (at 14 20)
  (property "Reference" "{r2}") (property "Value" "10k")
  (pad "1" smd rect (at -0.5 0) (size 0.5 0.5) (layers "F.Cu") (net "{v['net_mid']}"))
  (pad "2" smd rect (at 0.5 0) (size 0.5 0.5) (layers "F.Cu") (net "{v['r2pin2']}")))
 (footprint "lib:C_0402" (layer "F.Cu") (at 30 20)
  (property "Reference" "{c1}") (property "Value" "100n")
  (pad "1" smd rect (at -0.5 0) (size 0.5 0.5) (layers "F.Cu") (net "{v['vdd']}"))
  (pad "2" smd rect (at 0.5 0) (size 0.5 0.5) (layers "F.Cu") (net "Net-(C1-Pad2)")))
 (footprint "lib:C_0402" (layer "F.Cu") (at 34 20)
  (property "Reference" "{c2}") (property "Value" "1u")
  (pad "1" smd rect (at -0.5 0) (size 0.5 0.5) (layers "F.Cu") (net "Net-(C1-Pad2)"))
  (pad "2" smd rect (at 0.5 0) (size 0.5 0.5) (layers "F.Cu") (net "GND")))
 (segment (start 5 5) (end {5 + v['seglen']} 5) (width 0.25) (layer "F.Cu") (net "{v['vdd']}"))
)
"""


def self_test():
    import contextlib
    d = tempfile.mkdtemp()

    def proj(name, **variant):
        p = os.path.join(d, name)
        os.makedirs(os.path.join(p, "hardware"), exist_ok=True)
        open(os.path.join(p, "hardware", "b.kicad_pcb"), "w").write(_fixture(variant))
        return p

    def dr(b, h, **kw):
        return run(b, h, repo=d, **kw)

    base = proj("base")
    r = dr(base, proj("same"))
    assert not r["has_changes"] and not r["rerun_gates"], r
    r = dr(base, proj("val", r1="12k"))
    assert r["sections"]["components"]["modified"][0]["identity"] == "R1" and set(r["rerun_gates"]) == {"2", "3", "4", "7"}, r
    r = dr(base, proj("moved", r2pin2="/VDD"))                                   # R2.2 from GND to VDD
    ids = [m["identity"] for m in r["sections"]["wiring"]["modified"]]
    assert ids == ["R2.2"] and set(r["rerun_gates"]) == {"4", "6"}, (ids, r["rerun_gates"])
    r = dr(base, proj("renamed", net_mid="/SENSE"))                              # same pins, other name
    assert set(r["sections"]) == {"renames"} and not r["rerun_gates"] and r["classes"] == ["cosmetic"], r
    auto = proj("auto")
    t = open(os.path.join(auto, "hardware", "b.kicad_pcb")).read().replace("Net-(C1-Pad2)", "Net-(C2-Pad1)")
    open(os.path.join(auto, "hardware", "b.kicad_pcb"), "w").write(t)
    assert not dr(base, auto)["has_changes"]                                     # automatic net renumbered
    assert not dr(base, proj("tiny", u1x=20.005))["has_changes"]                 # under the position tolerance
    r = dr(base, proj("place", u1x=20.8, u1rot=90))
    ch = {c["field"] for c in r["sections"]["footprints"]["modified"][0]["changes"]}
    assert ch == {"position", "rotation"} and set(r["rerun_gates"]) == {"6", "7"}, r
    assert not dr(base, proj("len", seglen=3.02))["has_changes"]                 # 0.02 mm of 3 mm: under the floor
    r = dr(base, proj("len2", seglen=4.0))
    assert set(r["sections"]) == {"copper"} and r["summary"]["metric_changes"], r
    r = dr(base, proj("reann", refs=("U9", "R7", "R8", "C5", "C6")))
    assert r["reannotation"] and any("re-annotation" in w for w in r["warnings"]), r   # planted: renumbered
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        assert main([base, proj("val2", r1="12k"), "--repo", d, "--expect-no-changes-in", "electrical"]) == 1   # planted
        assert main([base, proj("ren2", net_mid="/SENSE"), "--repo", d, "--expect-no-changes-in", "electrical,mechanical"]) == 0
        assert main([base, proj("reann2", refs=("U9", "R7", "R8", "C5", "C6")), "--repo", d,
                     "--expect-no-changes-in", "electrical"]) == 2
        j1, j2 = os.path.join(d, "j1.json"), os.path.join(d, "j2.json")
        main([base, proj("val3", r1="12k"), "--repo", d, "--json", j1])
        main([base, proj("val3", r1="12k"), "--repo", d, "--json", j2])
    assert open(j1, "rb").read() == open(j2, "rb").read() and d not in open(j1).read()   # same bytes, no paths
    nob = os.path.join(d, "noboard")
    os.makedirs(os.path.join(nob, "hardware"))
    r = dr(base, nob)
    assert any("exists in only one revision" in w for w in r["warnings"]), r
    try:
        dr(base, "no-such-ref-xyz")
        raise AssertionError("unreadable ref accepted")
    except InputError:
        pass
    # git refs: the working tree stays untouched, no worktree left behind
    if shutil.which("git"):
        g = os.path.join(d, "repo")
        os.makedirs(os.path.join(g, "hardware"))
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com", GIT_COMMITTER_NAME="t",
                   GIT_COMMITTER_EMAIL="t@example.com")

        def gi(*a):
            subprocess.run(["git", "-C", g] + list(a), capture_output=True, check=True, env=env)
        gi("init", "-q")
        bp = os.path.join(g, "hardware", "b.kicad_pcb")
        open(bp, "w").write(_fixture({}))
        gi("add", "-A")
        gi("commit", "-qm", "a")
        gi("tag", "v1")
        open(bp, "w").write(_fixture({"r1": "12k"}))
        gi("commit", "-qam", "b")
        gi("tag", "v2")
        open(bp, "w").write(_fixture({"r1": "15k"}))                             # uncommitted edit
        r = run("v1", "v2", repo=g)
        assert r["sections"]["components"]["modified"][0]["changes"][0]["head"] == "12k", r
        r = run("v2", "WORKTREE", repo=g)
        assert r["sections"]["components"]["modified"][0]["changes"][0]["head"] == "15k", r
        assert "15k" in open(bp).read()
        wt = subprocess.run(["git", "-C", g, "worktree", "list"], capture_output=True, text=True).stdout
        assert len(wt.strip().splitlines()) == 1, wt
    shutil.rmtree(d, ignore_errors=True)
    print("self-test OK: identical -> no changes; value -> gates 2,3,4,7; pin moved -> 4,6; pure rename cosmetic, no "
          "gates; automatic net renumbered and 0.005 mm shift ignored; 0.8 mm + 90 deg -> 6,7; 0.02 mm of copper under "
          "the floor, 1 mm reported; re-annotation warned; --expect-no-changes-in exits 1 on a value, 0 on a rename, 2 "
          "on re-annotation; JSON byte-identical without paths; missing board reported; bad ref exits 2; git refs read "
          "without touching the working tree or leaving a worktree")


def main(argv):
    if "--self-test" in argv:
        self_test()
        return 0
    if "-h" in argv or "--help" in argv or len([a for a in argv if not a.startswith("--")]) < 2:
        print(__doc__.strip())
        return 2
    opts = {"--repo": ".", "--board": None, "--production": None, "--pairs": None, "--findings-dir": "build/findings",
            "--threshold": "1.0", "--pos-tol": "0.01", "--rot-tol": "0.01", "--json": None, "--markdown": None,
            "--expect-no-changes-in": None, "--tier": "A"}
    pos, i = [], 0
    while i < len(argv):
        a = argv[i]
        if a in opts:
            if i + 1 >= len(argv):
                print(f"diff_revisions: {a} needs a value", file=sys.stderr)
                return 2
            opts[a] = argv[i + 1]
            i += 2
        elif a == "--text":
            i += 1
        elif a.startswith("--"):
            print(f"diff_revisions: unknown option {a}", file=sys.stderr)
            return 2
        else:
            pos.append(a)
            i += 1
    if opts["--tier"] != "A":
        print("diff_revisions: only Tier A (board and production files) is implemented", file=sys.stderr)
        return 2
    expect = [c.strip() for c in (opts["--expect-no-changes-in"] or "").split(",") if c.strip()]
    bad = [c for c in expect if c not in CLASSES]
    if bad:
        print(f"diff_revisions: unknown class(es) {', '.join(bad)}; use {', '.join(CLASSES)}", file=sys.stderr)
        return 2
    try:
        res = run(pos[0], pos[1], os.path.abspath(opts["--repo"]), opts["--board"], opts["--production"], opts["--pairs"],
                  opts["--findings-dir"], float(opts["--threshold"]), float(opts["--pos-tol"]), float(opts["--rot-tol"]))
    except (InputError, ValueError, OSError) as e:
        print(f"diff_revisions: {e}", file=sys.stderr)
        return 2
    text = render_text(res)
    if opts["--json"]:
        from findings import atomic_write
        atomic_write(opts["--json"], json.dumps(res, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
    if opts["--markdown"]:
        from findings import atomic_write
        atomic_write(opts["--markdown"], render_markdown(res))
    print(text)
    if expect:
        if res["reannotation"]:
            print("expectation not evaluable: re-annotation suspected", file=sys.stderr)
            return 2
        hit = [c for c in expect if c in res["classes"]]
        if hit:
            print(f"EXPECTATION VIOLATED: changes in {', '.join(hit)} between {res['base']['label']} and {res['head']['label']}")
            return 1
        print(f"expectation met: no changes in {', '.join(expect)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
