#!/usr/bin/env python3
"""Shared findings format of the check scripts: schema findings/1, stable fingerprints, waivers.

  from findings import make_finding, write_findings, load_findings, load_waivers, apply_waivers
  f = make_finding(rule_id="D3", source="check_decoupling.py", gate=4, severity="major",
                   confidence="deterministic", summary="Supply pin U1:12 has no capacitor assigned",
                   components=["U1"], nets=["+3V3"], pins=["U1:12"],
                   evidence=[{"kind": "script_output", "ref": "check_decoupling.py build/net.kicad_net"}])
  write_findings("build/findings/decoupling.json", [f], source="check_decoupling.py",
                 inputs=["build/net.kicad_net", "hardware/board.kicad_pcb"])

  python3 scripts/findings.py validate build/findings/*.json      exit 1 on an invalid file
  python3 scripts/findings.py --self-test

Finding fields: fingerprint, rule_id (^[A-Z][A-Z0-9]*(-[A-Z0-9]+)*$), source, gate 1-8, severity
blocker|major|minor|note, confidence deterministic|heuristic|datasheet-backed, summary (one sentence,
not part of the identity), evidence (one or more {kind, ref, value?}; kind file_line|datasheet_page|
measurement|script_output|live_page), optional components, nets, pins (REF:PIN, pin NUMBER), key
(discriminator), when, claim_ref; waived and waiver are set by apply_waivers. The finding ID
A<gate>-<nn>, the designer's status and an earlier ID live in the report, not here.

Fingerprint = "<rule_id>:<first 12 hex of sha256>" over the JSON (sorted keys, no spaces) of
{rule, components, nets, pins, key}: nets reduced to the text after the last '/', automatic names
(Net-(...), unconnected-(...), __unnamed_N) dropped, whitespace folded, case kept, lists sorted,
key "" when absent. Prose, order, sheet path and automatic net numbers do not change it; another
pin or part does. Two findings with one fingerprint are an error: set key, never a silent #N.

File: {"schema": "findings/1", "source", "revision" (git describe --always --dirty, or ""),
"inputs": [{"path" (relative), "sha256"}], "findings": [...]} sorted by (rule_id, fingerprint),
json sort_keys, indent 2, no timestamps, no absolute paths, written atomically: same inputs, same bytes.

Waiver file (hardware/waivers.txt; written by the designer, never by the auditor), one per line:
  <fingerprint> | <anchor for the reader> [| rev=<revision>] # <justification>
'#' lines and blank lines ignored. The justification is mandatory; matching is on the full
fingerprint only; a fingerprint listed twice is an input error. A blocker is never waivable; a
waiver that matches no finding is stale; rev= other than the current revision is reported as
carried forward. Waived findings stay in the output, marked waived with the justification.
The constructor-with-enums and "mark, never drop" ideas follow kicad-happy's finding_schema.py and
project_config.py (MIT); the fingerprint, waiver format and rules are this skill's.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile

SCHEMA = "findings/1"
SEVERITIES = ("blocker", "major", "minor", "note")
SEV_RANK = {s: i for i, s in enumerate(SEVERITIES)}
CONFIDENCES = ("deterministic", "heuristic", "datasheet-backed")
EVIDENCE_KINDS = ("file_line", "datasheet_page", "measurement", "script_output", "live_page")
WHEN = ("before ordering", "this spin if cheap", "next revision", "docs")
RULE_RE = re.compile(r"^[A-Z][A-Z0-9]*(-[A-Z0-9]+)*$")
PIN_RE = re.compile(r"^[A-Za-z_#][\w#]*:[\w.+-]+$")
AUTO_NET = re.compile(r"^(Net-\(|unconnected-\(|__unnamed_\d+)", re.I)
FP_RE = re.compile(r"^[A-Z][A-Z0-9]*(-[A-Z0-9]+)*:[0-9a-f]{12}$")
FIELDS = {"fingerprint", "rule_id", "source", "gate", "severity", "confidence", "summary", "evidence",
          "components", "nets", "pins", "key", "when", "claim_ref", "waived", "waiver"}


class FindingsError(ValueError):
    """Input error: invalid file, collision, malformed waiver (exit 2 in the scripts)."""


def fold(s):
    return " ".join(str(s).split())


def net_anchor(net):
    n = fold(str(net).split("/")[-1])
    return None if not n or AUTO_NET.match(n) else n


def fingerprint(rule_id, components=(), nets=(), pins=(), key=""):
    payload = {"rule": rule_id,
               "components": sorted(fold(c) for c in components),
               "nets": sorted(n for n in (net_anchor(x) for x in nets) if n),
               "pins": sorted(fold(p) for p in pins),
               "key": fold(key or "")}
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return f"{rule_id}:{hashlib.sha256(blob).hexdigest()[:12]}"


def _check_evidence(evidence):
    if not evidence:
        raise ValueError("evidence is empty: no evidence, no finding")
    out = []
    for e in evidence:
        if not isinstance(e, dict) or e.get("kind") not in EVIDENCE_KINDS or not str(e.get("ref", "")).strip():
            raise ValueError(f"evidence {e!r}: needs kind in {EVIDENCE_KINDS} and a ref")
        item = {"kind": e["kind"], "ref": fold(e["ref"])}
        if e.get("value") not in (None, ""):
            item["value"] = fold(e["value"])
        out.append(item)
    return out


def make_finding(rule_id, source, gate, severity, confidence, summary, evidence,
                 components=(), nets=(), pins=(), key="", when=None, claim_ref=None):
    if not isinstance(rule_id, str) or not RULE_RE.match(rule_id):
        raise ValueError(f"rule_id {rule_id!r} does not match {RULE_RE.pattern}")
    if severity not in SEVERITIES:
        raise ValueError(f"severity {severity!r} not in {SEVERITIES}")
    if confidence not in CONFIDENCES:
        raise ValueError(f"confidence {confidence!r} not in {CONFIDENCES}")
    if not isinstance(gate, int) or isinstance(gate, bool) or not 1 <= gate <= 8:
        raise ValueError(f"gate {gate!r} not 1-8")
    if not fold(source) or not fold(summary):
        raise ValueError("source and summary are required")
    if when is not None and when not in WHEN:
        raise ValueError(f"when {when!r} not in {WHEN}")
    pins = [fold(p) for p in pins]
    for p in pins:
        if not PIN_RE.match(p):
            raise ValueError(f"pin {p!r} is not REF:PIN (pin number)")
    f = {"fingerprint": fingerprint(rule_id, components, nets, pins, key), "rule_id": rule_id,
         "source": fold(source), "gate": gate, "severity": severity, "confidence": confidence,
         "summary": fold(summary), "evidence": _check_evidence(evidence),
         "components": sorted(fold(c) for c in components), "nets": sorted(fold(n) for n in nets),
         "pins": sorted(pins)}
    if key:
        f["key"] = fold(key)
    if when:
        f["when"] = when
    if claim_ref:
        f["claim_ref"] = fold(claim_ref)
    for k in ("components", "nets", "pins"):
        if not f[k]:
            del f[k]
    return f


def git_revision(cwd=None):
    try:
        r = subprocess.run(["git", "describe", "--always", "--dirty"], cwd=cwd or os.getcwd(),
                           capture_output=True, text=True, timeout=10)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def rel(path, base=None):
    """Relative path with '/' separators; a path outside base keeps only its file name."""
    base = os.path.abspath(base or os.getcwd())
    ap = os.path.abspath(path)
    r = os.path.relpath(ap, base) if ap.startswith(base + os.sep) or ap == base else os.path.basename(ap)
    return r.replace(os.sep, "/")


def dumps_findings(findings, source, inputs=(), revision=None, base=None):
    seen = {}
    for f in findings:
        if f["fingerprint"] in seen:
            raise FindingsError(f"two findings share fingerprint {f['fingerprint']} ({seen[f['fingerprint']]} / "
                                f"{f['summary']}): set the discriminator key")
        seen[f["fingerprint"]] = f["summary"]
    doc = {"schema": SCHEMA, "source": source,
           "revision": git_revision(base) if revision is None else revision,
           "inputs": [{"path": rel(p, base), "sha256": sha256_file(p)} for p in inputs],
           "findings": sorted(findings, key=lambda f: (f["rule_id"], f["fingerprint"]))}
    return json.dumps(doc, sort_keys=True, indent=2, ensure_ascii=False) + "\n"


def atomic_write(path, text):
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def write_findings(path, findings, source, inputs=(), revision=None, base=None):
    atomic_write(path, dumps_findings(findings, source, inputs, revision, base))


def validate_finding(f, where):
    if not isinstance(f, dict):
        raise FindingsError(f"{where}: finding is not an object")
    extra = set(f) - FIELDS
    if extra:
        raise FindingsError(f"{where}: unknown field(s) {sorted(extra)}")
    try:
        g = make_finding(f.get("rule_id"), f.get("source", ""), f.get("gate"), f.get("severity"),
                         f.get("confidence"), f.get("summary", ""), f.get("evidence") or [],
                         f.get("components", ()), f.get("nets", ()), f.get("pins", ()), f.get("key", ""),
                         f.get("when"), f.get("claim_ref"))
    except ValueError as e:
        raise FindingsError(f"{where}: {e}") from None
    if f.get("fingerprint") != g["fingerprint"]:
        raise FindingsError(f"{where}: fingerprint {f.get('fingerprint')} does not match its anchors "
                            f"(expected {g['fingerprint']})")


def load_findings(path):
    try:
        doc = json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise FindingsError(f"cannot read {path}: {getattr(e, 'strerror', None) or e}") from None
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA or not isinstance(doc.get("findings"), list):
        raise FindingsError(f"{path}: not a {SCHEMA} file")
    seen = set()
    for i, f in enumerate(doc["findings"]):
        validate_finding(f, f"{path} finding {i + 1}")
        if f["fingerprint"] in seen:
            raise FindingsError(f"{path}: fingerprint {f['fingerprint']} twice")
        seen.add(f["fingerprint"])
    return doc


def load_waivers(path):
    out, seen = [], {}
    try:
        lines = open(path, encoding="utf-8").read().splitlines()
    except (OSError, UnicodeDecodeError) as e:
        raise FindingsError(f"cannot read waivers {path}: {getattr(e, 'strerror', None) or e}") from None
    for n, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        head, sep, why = line.partition(" # ")
        if not sep or not why.strip():
            raise FindingsError(f"{path}:{n}: waiver without justification (' # <why>'): {line}")
        parts = [p.strip() for p in head.split("|")]
        fp = parts[0]
        if not FP_RE.match(fp):
            raise FindingsError(f"{path}:{n}: '{fp}' is not a full fingerprint <rule>:<12 hex>")
        rev = ""
        anchor = parts[1] if len(parts) > 1 else ""
        for p in parts[2:]:
            if p.startswith("rev="):
                rev = p[4:].strip()
            elif p:
                raise FindingsError(f"{path}:{n}: unknown field '{p}' (only rev=<revision>)")
        if fp in seen:
            raise FindingsError(f"{path}:{n}: fingerprint {fp} already waived in line {seen[fp]}")
        seen[fp] = n
        out.append({"fingerprint": fp, "anchor": anchor, "rev": rev, "justification": fold(why),
                    "where": f"{os.path.basename(path)}:{n}"})
    return out


def apply_waivers(findings, waivers, revision=None):
    """(findings marked waived/not, stale waivers, notes). Blocker waivers are reported in notes
    with kind 'blocker-waiver' and leave the finding open; rev mismatches are kind 'carried'."""
    by_fp = {}
    for w in waivers:
        if w["fingerprint"] in by_fp:
            raise FindingsError(f"fingerprint {w['fingerprint']} waived twice ({by_fp[w['fingerprint']]['where']}, "
                                f"{w['where']})")
        by_fp[w["fingerprint"]] = w
    marked, used, notes = [], set(), []
    for f in findings:
        g = dict(f)
        g.pop("waived", None)
        g.pop("waiver", None)
        w = by_fp.get(f["fingerprint"])
        if w:
            used.add(w["fingerprint"])
            if f["severity"] == "blocker":
                notes.append({"kind": "blocker-waiver", "fingerprint": f["fingerprint"], "where": w["where"]})
            else:
                g["waived"] = True
                g["waiver"] = {"justification": w["justification"], "rev": w["rev"]}
                if revision is not None and w["rev"] != revision:
                    notes.append({"kind": "carried", "fingerprint": f["fingerprint"], "where": w["where"],
                                  "rev": w["rev"] or "(none)"})
        marked.append(g)
    stale = [w for w in waivers if w["fingerprint"] not in used]
    return marked, stale, notes


# ---------------------------------------------------------------- self-test

def self_test():
    import shutil
    vec = {"components": ["U1"], "nets": ["+3V3"], "pins": ["U1:12"]}
    assert fingerprint("D3", **vec) == "D3:bc93509348be", fingerprint("D3", **vec)
    assert fingerprint("D3", ["U1"], ["/pwr/+3V3"], ["U1:12"]) == "D3:bc93509348be"
    assert fingerprint("D3", ["U1"], ["Net-(U1-Pad3)", "+3V3"], ["U1:12"]) == "D3:bc93509348be"
    assert fingerprint("D3", ["U1"], ["+3V3"], ["U1:13"]) == "D3:248eea16f696"
    assert fingerprint("D3", ["U1"], ["+3V3", "GND"], ["U1:13", "U1:12"]) == fingerprint("D3", ["U1"], ["GND", "+3V3"], ["U1:12", "U1:13"])
    ev = [{"kind": "script_output", "ref": "check_decoupling.py build/net.kicad_net", "value": "D3 U1:12"}]
    base = dict(rule_id="D3", source="check_decoupling.py", gate=4, severity="major", confidence="deterministic",
                summary="Supply pin U1:12 has no capacitor assigned", evidence=ev, **vec)
    f = make_finding(**base)
    assert f["fingerprint"] == "D3:bc93509348be"
    for bad, why in ((dict(base, severity="error"), "severity"), (dict(base, evidence=[]), "evidence"),
                     (dict(base, rule_id="d3"), "rule_id"), (dict(base, pins=["U1.12"]), "pin"),
                     (dict(base, gate=9), "gate"), (dict(base, confidence="sure"), "confidence")):
        try:
            make_finding(**bad)
        except ValueError:
            continue
        raise AssertionError(f"planted failure not caught: {why}")
    d = tempfile.mkdtemp()
    inp = os.path.join(d, "net.kicad_net")
    open(inp, "w").write("(export)\n")
    p1, p2 = os.path.join(d, "a.json"), os.path.join(d, "b.json")
    g = make_finding(**dict(base, summary="other wording", evidence=[{"kind": "file_line", "ref": "x:1"}]))
    try:
        dumps_findings([f, g], "check_decoupling.py", [inp], "", d)
        raise AssertionError("collision not caught")
    except FindingsError:
        pass
    k1 = make_finding(**dict(base, key="a"))
    k2 = make_finding(**dict(base, key="b"))
    assert k1["fingerprint"] != k2["fingerprint"]
    h = make_finding(**dict(base, rule_id="D2", severity="blocker", pins=["U1:4"], components=["C7", "U1"]))
    write_findings(p1, [h, f, k1, k2], "check_decoupling.py", [inp], "v0.3", d)
    write_findings(p2, [k2, k1, f, h], "check_decoupling.py", [inp], "v0.3", d)
    assert open(p1, "rb").read() == open(p2, "rb").read(), "same inputs, different bytes"
    doc = load_findings(p1)
    assert [x["rule_id"] for x in doc["findings"]] == ["D2", "D3", "D3", "D3"]
    assert doc["inputs"] == [{"path": "net.kicad_net", "sha256": sha256_file(inp)}] and d not in open(p1).read()
    assert {x["fingerprint"]: x for x in doc["findings"]}[f["fingerprint"]] == f
    broken = json.loads(open(p1).read())
    broken["findings"][0]["fingerprint"] = "D2:000000000000"
    open(p2, "w").write(json.dumps(broken))
    try:
        load_findings(p2)
        raise AssertionError("tampered fingerprint not caught")
    except FindingsError:
        pass
    wp = os.path.join(d, "waivers.txt")
    open(wp, "w").write(f"# comment\n\n{f['fingerprint']} | U1:12 shares C7 | rev=v0.3 # datasheet p.12 allows sharing\n"
                        f"{h['fingerprint']} | C7 on U1:4 # not a real waiver\n")
    ws = load_waivers(wp)
    marked, stale, notes = apply_waivers(doc["findings"], ws, revision="v0.4")
    mk = {x["fingerprint"]: x for x in marked}
    assert mk[f["fingerprint"]]["waived"] and not mk[h["fingerprint"]].get("waived") and not stale
    assert {n["kind"] for n in notes} == {"blocker-waiver", "carried"}, notes
    for text in (f"{f['fingerprint']} | U1:12\n", f"{f['fingerprint']} # a\n{f['fingerprint']} # b\n", "D3:xyz # bad fp\n"):
        open(wp, "w").write(text)
        try:
            load_waivers(wp)
            raise AssertionError(f"bad waiver file accepted: {text!r}")
        except FindingsError:
            pass
    shutil.rmtree(d, ignore_errors=True)
    print("self-test OK: fingerprint test vectors exact (sheet path and automatic nets ignored, other pin differs, "
          "order-free); bad severity, empty evidence, lower-case rule, bad pin, gate and confidence raise; collisions "
          "raise, key separates; two writes byte-identical, relative inputs; tampered fingerprint, missing "
          "justification, duplicate and malformed waivers rejected; blocker waiver and carried rev reported")


def main(argv):
    if "--self-test" in argv:
        self_test()
        return 0
    if argv[:1] == ["validate"] and len(argv) > 1:
        rc = 0
        for p in argv[1:]:
            try:
                doc = load_findings(p)
                print(f"ok    {p}: {len(doc['findings'])} findings from {doc['source']} ({doc['revision'] or 'no revision'})")
            except FindingsError as e:
                print(f"FAIL  {e}")
                rc = 1
        return rc
    print(__doc__.strip())
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
