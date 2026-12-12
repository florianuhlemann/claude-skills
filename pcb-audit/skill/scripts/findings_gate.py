#!/usr/bin/env python3
"""Findings gate: script findings (schema findings/1) against the project's waivers.

  python3 scripts/findings_gate.py build/findings/*.json [--waivers hardware/waivers.txt ...]
        [--fail-on blocker|major|minor] [--strict] [--revision REV] [--json OUT]
  python3 scripts/findings_gate.py --self-test

A finding at or above --fail-on (default major: blockers and majors count) that is not waived
fails the gate. Rules (waiver format in findings.py):
  - a blocker is never waivable; a waiver on one fails the gate and the finding stays open
  - a waiver that matches no current finding is stale and fails the gate (remove it, or find out
    why the finding went away)
  - a waiver whose rev= is not the current revision (--revision, else git describe) is listed as
    carried forward; --strict turns that into a failure. Without a known revision nothing is
    reported as carried.
  - waived findings stay in the table and the JSON, marked waived with the justification
Several findings files and several waiver files are combined; a fingerprint in two findings files
or waived twice is an input error. Table: fingerprint, severity, summary, status (open / waived /
stale waiver / blocker waiver), 8 rows per status, then "(+N more)". --json writes all of it.
Exit 0 pass, 1 open findings at --fail-on, blocker waiver, stale waiver (or carried with --strict),
2 input error (unreadable or invalid findings, waiver without justification, duplicates).
"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from findings import (SEV_RANK, FindingsError, apply_waivers, atomic_write, git_revision,  # noqa: E402
                      load_findings, load_waivers)

SHOW = 8


def take(argv, flag):
    out, i = [], 0
    while i < len(argv):
        if argv[i] == flag:
            i += 1
            while i < len(argv) and not argv[i].startswith("--"):
                out.append(argv[i])
                i += 1
            continue
        i += 1
    return out


def evaluate(finding_paths, waiver_paths=(), fail_on="major", strict=False, revision=None):
    allf, origin = [], {}
    for p in finding_paths:
        doc = load_findings(p)
        for f in doc["findings"]:
            if f["fingerprint"] in origin:
                raise FindingsError(f"fingerprint {f['fingerprint']} in {origin[f['fingerprint']]} and {p}")
            origin[f["fingerprint"]] = os.path.basename(p)
            allf.append(f)
    waivers = []
    for w in waiver_paths:
        waivers += load_waivers(w)
    marked, stale, notes = apply_waivers(allf, waivers, revision)
    limit = SEV_RANK[fail_on]
    blocker_w = {n["fingerprint"] for n in notes if n["kind"] == "blocker-waiver"}
    carried = [n for n in notes if n["kind"] == "carried"]
    rows = []
    for f in sorted(marked, key=lambda x: (SEV_RANK[x["severity"]], x["rule_id"], x["fingerprint"])):
        status = "waived" if f.get("waived") else ("blocker waiver" if f["fingerprint"] in blocker_w else "open")
        rows.append({"fingerprint": f["fingerprint"], "severity": f["severity"], "summary": f["summary"],
                     "status": status, "file": origin[f["fingerprint"]]})
    for w in stale:
        rows.append({"fingerprint": w["fingerprint"], "severity": "-", "summary": w["anchor"] or w["justification"],
                     "status": "stale waiver", "file": w["where"]})
    open_fail = [r for r in rows if r["status"] in ("open", "blocker waiver") and SEV_RANK[r["severity"]] <= limit]
    fail = bool(open_fail or stale or blocker_w or (strict and carried))
    counts = {s: sum(1 for f in marked if f["severity"] == s) for s in SEV_RANK}
    return {"pass": not fail, "fail_on": fail_on, "strict": strict, "revision": revision or "",
            "counts": counts, "open": sum(1 for r in rows if r["status"] in ("open", "blocker waiver")),
            "waived": sum(1 for r in rows if r["status"] == "waived"), "stale": len(stale),
            "blocker_waivers": len(blocker_w), "carried": carried, "open_failing": len(open_fail),
            "rows": rows, "findings": marked}


def render(res):
    out = []
    w = max([len(r["fingerprint"]) for r in res["rows"]] + [11])
    out.append(f"{'Fingerprint':<{w}}  {'Severity':<8}  {'Status':<14}  Summary")
    for status in ("blocker waiver", "open", "stale waiver", "waived"):
        sel = [r for r in res["rows"] if r["status"] == status]
        for r in sel[:SHOW]:
            out.append(f"{r['fingerprint']:<{w}}  {r['severity']:<8}  {r['status']:<14}  {r['summary']}")
        if len(sel) > SHOW:
            out.append(f"{'':<{w}}  {'':<8}  {status:<14}  (+{len(sel) - SHOW} more)")
    for n in res["carried"]:
        out.append(f"note: waiver {n['fingerprint']} ({n['where']}) carried forward from rev {n['rev']}, current "
                   f"{res['revision']}: re-confirm it for this revision" + (" [fails with --strict]" if res["strict"] else ""))
    c = res["counts"]
    out.append(f"\n{c['blocker']} blocker, {c['major']} major, {c['minor']} minor, {c['note']} note; "
               f"{res['open']} open, {res['waived']} waived, {res['stale']} stale waiver(s), "
               f"{res['blocker_waivers']} blocker waiver(s); fail-on {res['fail_on']}")
    out.append("findings_gate: " + ("PASS" if res["pass"] else "FAIL"))
    return "\n".join(out)


# ---------------------------------------------------------------- self-test

def self_test():
    import contextlib
    import io
    import shutil
    from findings import make_finding, write_findings
    d = tempfile.mkdtemp()
    ev = [{"kind": "script_output", "ref": "test"}]

    def mk(rule, sev, pin):
        return make_finding(rule_id=rule, source="t.py", gate=4, severity=sev, confidence="deterministic",
                            summary=f"{rule} at {pin}", evidence=ev, pins=[pin])

    maj, blk, note = mk("D3", "major", "U1:12"), mk("D2", "blocker", "U1:4"), mk("D9", "note", "U1:9")
    fa, fb, fc = (os.path.join(d, n) for n in ("a.json", "b.json", "c.json"))
    write_findings(fa, [maj], "t.py", revision="")
    write_findings(fb, [blk], "t.py", revision="")
    write_findings(fc, [note], "u.py", revision="")
    wp = os.path.join(d, "w.txt")

    def waive(text):
        open(wp, "w").write(text)
        return [wp]

    def rc(paths, wps=(), **kw):
        try:
            return 0 if evaluate(paths, wps, **kw)["pass"] else 1
        except FindingsError:
            return 2

    assert rc([fa]) == 1                                                           # planted: open major
    good = f"{maj['fingerprint']} | U1:12 | rev=v0.3 # datasheet p.12 allows one cap for two pins\n"
    res = evaluate([fa], waive(good), revision="v0.3")
    assert res["pass"] and res["rows"][0]["status"] == "waived" and res["findings"][0]["waived"]
    assert rc([fa], waive(f"{maj['fingerprint']} | U1:12\n")) == 2                  # planted: no justification
    assert rc([fc], waive(good)) == 1                                              # planted: stale waiver
    assert rc([fb], waive(f"{blk['fingerprint']} | C7 # accepted\n")) == 1          # planted: blocker waiver
    assert rc([fa], waive(good + good)) == 2                                       # duplicate waiver
    res = evaluate([fa], waive(good), revision="v0.4")
    assert res["pass"] and res["carried"], res                                     # carried: warning only
    assert rc([fa], waive(good), strict=True, revision="v0.4") == 1                # carried + strict
    assert rc([fc], fail_on="minor") == 0                                          # a note never fails
    w2 = os.path.join(d, "w2.txt")
    open(w2, "w").write(f"{blk['fingerprint']} | x # y\n")
    res = evaluate([fa, fc], waive(good), revision="v0.3")
    assert res["pass"] and res["waived"] == 1 and res["open"] == 1                  # two files, additive waivers
    assert rc([fa, fa]) == 2                                                       # same fingerprint twice
    open(os.path.join(d, "bad.json"), "w").write("{")
    assert rc([os.path.join(d, "bad.json")]) == 2
    many = [mk("D3", "major", f"U1:{i}") for i in range(12)]
    fm = os.path.join(d, "m.json")
    write_findings(fm, many, "t.py", revision="")
    txt = render(evaluate([fm]))
    assert "(+4 more)" in txt and sum(1 for ln in txt.splitlines() if ln.startswith("D3:")) == 8, txt
    j1, j2 = os.path.join(d, "j1.json"), os.path.join(d, "j2.json")
    with contextlib.redirect_stdout(io.StringIO()):
        assert main([fa, fc, "--waivers", wp, "--revision", "v0.3", "--json", j1]) == 0
        assert main([fa, fc, "--waivers", wp, "--revision", "v0.3", "--json", j2]) == 0
    assert open(j1, "rb").read() == open(j2, "rb").read()                           # deterministic output
    shutil.rmtree(d, ignore_errors=True)
    print("self-test OK: open major fails; a justified waiver passes and marks the finding; missing justification and "
          "duplicates exit 2; stale and blocker waivers fail; a carried rev warns and fails with --strict; notes never "
          "fail; files and waivers combine; long lists are cut at 8; JSON output byte-identical")


def main(argv):
    if "--self-test" in argv:
        self_test()
        return 0
    if not argv or "-h" in argv or "--help" in argv:
        print(__doc__.strip())
        return 2
    valued = {"--waivers", "--fail-on", "--revision", "--json"}
    paths, i = [], 0
    while i < len(argv):
        a = argv[i]
        if a == "--waivers":
            i += 1
            while i < len(argv) and not argv[i].startswith("--"):
                i += 1
            continue
        if a in valued:
            i += 2
            continue
        if a.startswith("--"):
            if a != "--strict":
                print(f"findings_gate: unknown option {a}", file=sys.stderr)
                return 2
        else:
            paths.append(a)
        i += 1
    fail_on = argv[argv.index("--fail-on") + 1] if "--fail-on" in argv else "major"
    if fail_on not in ("blocker", "major", "minor"):
        print("findings_gate: --fail-on blocker|major|minor", file=sys.stderr)
        return 2
    if not paths:
        print("findings_gate: no findings files given", file=sys.stderr)
        return 2
    revision = argv[argv.index("--revision") + 1] if "--revision" in argv else (git_revision() or None)
    try:
        res = evaluate(paths, take(argv, "--waivers"), fail_on, "--strict" in argv, revision)
    except FindingsError as e:
        print(f"findings_gate: {e}", file=sys.stderr)
        return 2
    print(render(res))
    if "--json" in argv:
        atomic_write(argv[argv.index("--json") + 1], json.dumps(res, sort_keys=True, indent=2, ensure_ascii=False) + "\n")
    return 0 if res["pass"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
