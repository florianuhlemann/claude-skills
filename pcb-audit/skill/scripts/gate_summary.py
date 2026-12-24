#!/usr/bin/env python3
"""Gate summary: run the audit's check scripts on a project and give one table and one verdict.

  python3 scripts/gate_summary.py [--project .] [--gate N] [--strict] [--json OUT] [--markdown]
        [--board hardware/<board>.kicad_pcb] [--netlist build/net.kicad_net] [--fab production/rev<X>]
        [--drc build/drc.json] [--pairs docs/review/pairs.txt] [--findings-dir build/findings]
        [--parts docs/parts.csv] [--qty 2] [--constraints docs/constraints.csv] [--timeout 120]
  python3 scripts/gate_summary.py --self-test

Inputs are found in the pcb-design layout unless given: the one hardware/*.kicad_pcb, the netlist
export (build/net.kicad_net, else the newest build/*.kicad_net), the newest production/rev*/ folder,
build/drc.json, hardware/drc-allowlist.txt, hardware/waivers.txt, docs/netlist-expect.json,
docs/rails-expect.json, docs/key-values.md. Without a netlist export the board's pad nets are
written to a temporary netlist (pcb_nets.py --write-net) and used, and parity is skipped: schematic
= board is then not provable, which the table says. Nothing is written into the project except
build/findings/*.json from the scripts that support the shared findings format.

Registry (category, check, gates it applies to; * = required at that gate):
  docs        documents              1* 2* 3*  check_gate_docs.py: files and sections; provisional rows -> warn; gate 3:
                                               part entries, results, absolute-maximum table
  docs        gate_checks            1* 2*     every G<gate>-nn of references/audit-procedure.md answered with
                                               evidence in the newest docs/audits/gate<N>-<date>.md
  docs        constraints            2*-8*     check_constraints.py: coverage first, then the rows of
                                               docs/constraints.csv; without one: warn, once (one finding), and the rest
                                               counts; the auditor's own register with --constraints
  board       board_stats            4 6* 7*   flags -> warn
  netlist     parity                 4* 6* 7*  pcb_nets.py --netlist (skipped without an export; at gate 4 not
                                               required while there is no board)
  netlist     audit_netlist          4* 6 7    no docs/netlist-expect.json -> warn
  netlist     audit_netlist_corrupt  4* 6 7    --corrupt negative control (needs expectations)
  netlist     rails                  2 3* 4 6 7 check_rails.py --discover (with docs/rails-expect.json); before a
                                               netlist exists --values; gate 3 without the file: warn
  docs        connectors             2 4       check_connector.py on docs/interfaces.md -> warn
  decoupling  check_decoupling       4* 6* 7*  minor findings or no Decouples field -> warn
  drc         drc_gate               6* 7*     required at Tier B only (kicad-cli found); Tier A skips
  geometry    entry_angles           6 7       a list -> warn, reviewed item by item
  geometry    track_geometry         6 7       a list -> warn
  lengths     net_path_pairs         6 7       with --pairs
  fab-files   check_fab_files        7*        newest production/rev*/ (gerbers.zip or the folder)
  docs        lint_stale_values      7*        needs docs/key-values.md
  cost        parts_live             2*        bom_cost.py docs/parts.csv --live --qty N: a part JLC does not have,
                                               or not enough of -> fail; other findings -> warn; JLC not
                                               reachable -> skip, so the gate is INCOMPLETE, never green
  cost        bom_cost               4 7       bom_cost.py --strict: a cost finding -> warn
  findings    findings_gate          2 3 4 6 7 the findings files written above (+ waivers)
Without --gate every check except documents, gate_checks and parts_live (run --gate 1 and --gate 2) runs where its inputs exist and counts as required if it is required
at any gate. Each check runs as a subprocess (python3 -I) and its exit code is translated: 0 pass,
1 fail (or warn for the list lints), 2 or a crash "could not run" (fail, exit code in the
details), timeout fail. A required check that is skipped makes the result INCOMPLETE, unless the thing it
needs is only made at a later gate: of each gate only what exists then is asked for.
Overall: FAIL if any fail; else INCOMPLETE if a required check was skipped; else WARN if any warn;
else PASS if any pass; else INCOMPLETE. Gates 1 and 2 are therefore INCOMPLETE until the report answers
the manual checks: documents alone are no evidence. Checks that start at a later gate are named under
"Not applicable yet". --strict turns warn into fail. Details of warn/fail
checks are cut at 8 lines ("(+N more)").
Exit 0 PASS or WARN, 1 FAIL or INCOMPLETE, 2 usage or configuration error (duplicate check id).
Structure and overall status follow kicad-happy's fab_release_gate.py (MIT); the
required/INCOMPLETE rule, the exit codes and the subprocess runners are this skill's.
"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import check_constraints  # noqa: E402
import check_gate_docs  # noqa: E402
VERSION = "1.0"
SHOW = 8
HEAD = {"PASS": "PASS — gate checks clean", "WARN": "WARN — review the warnings item by item",
        "FAIL": "FAIL — issues must be resolved", "INCOMPLETE": "INCOMPLETE — required inputs or checks missing"}


class ConfigError(ValueError):
    pass


class Spec:
    def __init__(self, category, check_id, gates, required_at, run, tier_b_only=False):
        self.category, self.check_id, self.gates, self.required_at, self.run = category, check_id, gates, required_at, run
        self.tier_b_only = tier_b_only          # required only when kicad-cli is available

    def applies(self, gate):
        return gate in self.gates if gate else max(self.gates) > 2     # gates 1 and 2 are asked for by number

    def required(self, gate, tier="A"):
        if self.tier_b_only and tier != "B":
            return False
        return bool(self.required_at) if gate is None else gate in self.required_at


def result(status, message, **details):
    return {"status": status, "message": message, "details": details}


def lines(text):
    return [ln.rstrip() for ln in (text or "").splitlines() if ln.strip()]


def subproc(ctx, script, args, warn_on_1=False, summary=None, parse_json=False):
    """Run python3 -I <script> <args> in the project; translate the exit code."""
    cmd = [sys.executable, "-I", os.path.join(ctx["scripts"], script)] + [str(a) for a in args]
    shown = " ".join([script] + [ctx["rel"](a) for a in args])
    try:
        p = subprocess.run(cmd, cwd=ctx["project"], capture_output=True, text=True, timeout=ctx["timeout"])
    except subprocess.TimeoutExpired:
        return result("fail", f"timed out after {ctx['timeout']:g} s", command=shown)
    except OSError as e:
        return result("fail", f"could not start: {e}", command=shown)
    out = lines(p.stdout)
    data = None
    if parse_json and p.returncode in (0, 1):
        try:
            data = json.loads(p.stdout)
        except ValueError:
            data = None
    msg = summary(out, data, p.returncode) if summary else (out[-1] if out else "")
    det = {"command": shown, "exit_code": p.returncode}
    if p.returncode == 0:
        return result("pass", msg, **det)
    if p.returncode == 1:
        det["output"] = out
        return result("warn" if warn_on_1 else "fail", msg, **det)
    det["output"] = (out + lines(p.stderr))[-20:]
    return result("fail", f"could not run (exit {p.returncode})" + (f": {lines(p.stderr)[-1]}" if lines(p.stderr) else ""), **det)


def skip(msg):
    return result("skip", msg)


# ---------------------------------------------------------------- input discovery

def discover_inputs(project, given):
    def p(*parts):
        return os.path.join(project, *parts)

    def newest(pattern):
        hits = sorted(glob.glob(p(pattern)), key=lambda x: (os.path.getmtime(x), x))
        return hits[-1] if hits else None

    ctx = dict(given)
    if not ctx.get("board"):
        boards = sorted(glob.glob(p("hardware", "*.kicad_pcb")))
        if len(boards) > 1:
            raise ConfigError(f"several boards in hardware/: {', '.join(os.path.basename(b) for b in boards)}; use --board")
        ctx["board"] = boards[0] if boards else None
    if not ctx.get("netlist"):
        ctx["netlist"] = p("build", "net.kicad_net") if os.path.isfile(p("build", "net.kicad_net")) else newest("build/*.kicad_net")
    if not ctx.get("fab"):
        revs = [d for d in glob.glob(p("production", "rev*")) if os.path.isdir(d)]

        def vkey(d):
            return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", os.path.basename(d))]
        ctx["fab"] = sorted(revs, key=vkey)[-1] if revs else None
    ctx.setdefault("drc", None)
    if not ctx["drc"] and os.path.isfile(p("build", "drc.json")):
        ctx["drc"] = p("build", "drc.json")
    for key, rel in (("allowlist", ("hardware", "drc-allowlist.txt")), ("waivers", ("hardware", "waivers.txt")),
                     ("netlist_expect", ("docs", "netlist-expect.json")), ("rails_expect", ("docs", "rails-expect.json")),
                     ("key_values", ("docs", "key-values.md")), ("interfaces", ("docs", "interfaces.md"))):
        ctx[key] = p(*rel) if os.path.isfile(p(*rel)) else None
    if not ctx.get("parts"):
        ctx["parts"] = p("docs", "parts.csv") if os.path.isfile(p("docs", "parts.csv")) else None
    ctx["constraints"] = ctx.get("constraints") or p("docs", "constraints.csv")
    ctx["findings_dir"] = ctx.get("findings_dir") or p("build", "findings")
    ctx["tier"] = "B" if (shutil.which("kicad-cli") or os.environ.get("KICAD_CLI")) else "A"
    return ctx


# ---------------------------------------------------------------- the registry

def fab_source(fab):
    if not fab:
        return None
    z = sorted(glob.glob(os.path.join(fab, "*gerber*.zip")))
    return z[0] if z else fab


def build_registry():
    reg = []

    def add(category, check_id, gates, required_at, fn, tier_b_only=False):
        reg.append(Spec(category, check_id, set(gates), set(required_at), fn, tier_b_only))

    def from_docs(function):
        def run(ctx):
            status, message, output = function(ctx["project"], ctx["gate"])
            return result(status, message, output=output, command="check_gate_docs.py")
        return run
    add("docs", "documents", (1, 2, 3), (1, 2, 3), from_docs(check_gate_docs.documents))
    add("docs", "gate_checks", (1, 2), (1, 2), from_docs(check_gate_docs.answers))

    def constraints(ctx):
        pro = os.path.splitext(ctx["board"])[0] + ".kicad_pro" if ctx["board"] else None
        status, message, output = check_constraints.check(ctx["project"], ctx["gate"] or 7, ctx["constraints"], ctx["parts"], ctx["net"], pro)
        if status == "skip":
            status, message = "warn", message.replace(ctx["project"] + os.sep, "") + "; one finding, everything else below counts"
        return result(status, message, output=output, command=f"check_constraints.py --gate {ctx['gate'] or 7}")
    add("docs", "constraints", range(2, 9), range(2, 9), constraints)

    def board_stats(ctx):
        if not ctx["board"]:
            return skip("no board (hardware/*.kicad_pcb)")

        def summ(out, data, rc):
            fl = (data or {}).get("flags") or []
            return f"{len(fl)} flag(s)" + (": " + "; ".join(map(str, fl[:3])) if fl else "")
        held = {}

        def keep(out, data, rc):
            held["flags"] = (data or {}).get("flags") or []
            return summ(out, data, rc)
        r = subproc(ctx, "board_stats.py", [ctx["board"], "--json"], summary=keep, parse_json=True)
        if r["status"] == "pass" and held.get("flags"):
            r["status"] = "warn"
            r["details"]["output"] = [str(x) for x in held["flags"]]
        return r
    add("board", "board_stats", (4, 6, 7), (6, 7), board_stats)

    def parity(ctx):
        if not ctx["board"]:
            return result("skip", "no board" + (": it is made after gate 4, compared from gate 6" if ctx["gate"] == 4 else ""),
                          not_yet=ctx["gate"] == 4)
        if ctx["netlist_from_board"]:
            return skip("no netlist export: board netlist used, schematic = board not provable (say so in the report)")
        return subproc(ctx, "pcb_nets.py", [ctx["board"], "--netlist", ctx["net"]],
                       summary=lambda out, d, rc: "0 differences" if rc == 0 else (out[-1] if out else "differences"))
    add("netlist", "parity", (4, 6, 7), (4, 6, 7), parity)

    def audit_netlist(ctx):
        if not ctx["net"]:
            return skip("no netlist and no board")
        args = [ctx["net"]] + (["--expect", ctx["netlist_expect"]] if ctx["netlist_expect"] else ["--expect", os.devnull + ".none"])
        r = subproc(ctx, "audit_netlist.py", args)
        if r["status"] == "pass" and not ctx["netlist_expect"]:
            r["status"], r["message"] = "warn", "no docs/netlist-expect.json: pins not audited (" + r["message"] + ")"
        return r
    add("netlist", "audit_netlist", (4, 6, 7), (4,), audit_netlist)

    def corrupt(ctx):
        if not ctx["net"]:
            return skip("no netlist and no board")
        if not ctx["netlist_expect"]:
            return skip("no docs/netlist-expect.json: nothing to corrupt")
        return subproc(ctx, "audit_netlist.py", [ctx["net"], "--expect", ctx["netlist_expect"], "--corrupt"])
    add("netlist", "audit_netlist_corrupt", (4, 6, 7), (4,), corrupt)

    def rails(ctx):
        if not ctx["rails_expect"]:
            return result("warn" if ctx["gate"] == 3 else "skip", "no docs/rails-expect.json"
                          + ("; right only if no divider sets a voltage or a threshold" if ctx["gate"] == 3 else ""))
        source = [ctx["net"], "--discover"]
        if not ctx["net"]:
            with open(ctx["rails_expect"], encoding="utf-8") as fh:
                if '"rt"' not in fh.read():
                    return result("fail" if ctx["gate"] == 3 else "skip", "no netlist, and docs/rails-expect.json has no planned rt and rb")
            source = ["--values"]
        out = os.path.join(ctx["findings_dir"], "rails.json")
        ctx["written"].append(out)
        return subproc(ctx, "check_rails.py", source + ["--expect", ctx["rails_expect"], "--findings", out]
                       + (["--waivers", ctx["waivers"]] if ctx["waivers"] else []),
                       summary=lambda o, d, rc: next((x for x in reversed(o) if "checks;" in x), o[-1] if o else ""))
    add("netlist", "rails", (2, 3, 4, 6, 7), (3,), rails)

    def connectors(ctx):
        if not ctx["interfaces"]:
            return skip("no docs/interfaces.md")
        r = subproc(ctx, "check_connector.py", [ctx["interfaces"]], warn_on_1=True,
                    summary=lambda o, d, rc: "; ".join(x.strip() for x in o if ": FAIL" in x or ": ok" in x))
        return skip("docs/interfaces.md has no pin table") if r["details"].get("exit_code") == 2 else r
    add("docs", "connectors", (2, 4), (), connectors)

    def decoupling(ctx):
        if not ctx["net"]:
            return skip("no netlist and no board")
        out = os.path.join(ctx["findings_dir"], "decoupling.json")
        ctx["written"].append(out)
        board = [ctx["board"]] if ctx["board"] and ctx["gate"] != 4 else []

        seen, held = {}, {}

        def summ(o, data, rc):
            held["data"] = data
            s = (data or {}).get("summary", {})
            seen.update(s)
            if not s:
                return o[-1] if o else ""
            return (f"{s.get('caps', 0)} caps, {s.get('assigned', 0)} assigned; blocker {s.get('blocker', 0)}, "
                    f"major {s.get('major', 0)}, minor {s.get('minor', 0)}" + ("" if s.get("board") else "; netlist only")
                    + "".join("; " + (x if len(x) < 90 else x[:87] + "...") for x in s.get("notes", [])[1:]))
        reg = ["--constraints", ctx["constraints"]] if os.path.isfile(ctx["constraints"]) else []
        r = subproc(ctx, "check_decoupling.py", [ctx["net"]] + board + ["--json", "--findings", out] + reg
                    + (["--waivers", ctx["waivers"]] if ctx["waivers"] else []), summary=summ, parse_json=True)
        if held.get("data") and "output" in r["details"]:
            r["details"]["output"] = [f"{f['check']} {f['severity']:<8}{f['cap']} -> {f['target']}: {f['message']}"
                                      for f in held["data"].get("findings", [])]
        if r["status"] == "pass" and (seen.get("minor") or seen.get("no_field_anywhere")):
            r["status"] = "warn"
            if seen.get("no_field_anywhere"):
                r["message"] += "; no cap carries Decouples (reduced coverage)"
        return r
    add("decoupling", "check_decoupling", (4, 6, 7), (4, 6, 7), decoupling)

    def drc(ctx):
        if not ctx["drc"]:
            return skip("no build/drc.json (kicad-cli pcb drc --format json); Tier A: shipped DRC report taken as given")
        allow = ctx["allowlist"]
        if not allow:
            allow = os.path.join(ctx["tmp"], "empty-allowlist.txt")
            open(allow, "w").close()
        r = subproc(ctx, "drc_gate.py", [ctx["drc"], allow], summary=lambda o, d, rc: o[0] if o else "")
        if not ctx["allowlist"]:
            r["message"] += " (no hardware/drc-allowlist.txt: every warning fails)"
        return r
    add("drc", "drc_gate", (6, 7), (6, 7), drc, tier_b_only=True)

    def lint(script, check_id):
        def fn(ctx):
            if not ctx["board"]:
                return skip("no board")
            return subproc(ctx, script, [ctx["board"], "--strict"], warn_on_1=True)
        add("geometry", check_id, (6, 7), (), fn)
    lint("check_entry_angles.py", "entry_angles")
    lint("check_track_geometry.py", "track_geometry")

    def pairs(ctx):
        if not ctx["board"] or not ctx.get("pairs"):
            return skip("no --pairs file of claimed lengths")
        return subproc(ctx, "net_path.py", [ctx["board"], "--pairs", ctx["pairs"]])
    add("lengths", "net_path_pairs", (6, 7), (), pairs)

    def fab(ctx):
        src = fab_source(ctx["fab"])
        if not src:
            return skip("no production/rev*/ folder")
        return subproc(ctx, "check_fab_files.py", [src] + (["--board", ctx["board"]] if ctx["board"] else []))
    add("fab-files", "check_fab_files", (7,), (7,), fab)

    def stale(ctx):
        if not ctx["key_values"]:
            return skip("no docs/key-values.md")
        return subproc(ctx, "lint_stale_values.py", [ctx["project"]])
    add("docs", "lint_stale_values", (7,), (7,), stale)

    def parts_live(ctx):
        if not ctx["parts"]:
            return skip("no docs/parts.csv (columns ref or role, lcsc, qty; or --parts)")
        held = {}

        def summ(out, data, rc):
            held.update(data or {})
            t = held.get("temperature") or {}
            span = f", {t.get('min')}..{t.get('max')} °C from JLC and the temp column" if t else ""
            return f"{len(held.get('lines', []))} lines, parts ${held.get('parts_cost', 0)}{span}, {len(held.get('findings', []))} finding(s)"
        r = subproc(ctx, "bom_cost.py", [ctx["parts"], "--live", "--qty", ctx["qty"], "--json"], summary=summ, parse_json=True)
        if r["details"].get("exit_code") == 1:
            return skip("JLC not read, nothing checked live: " + "; ".join(held.get("live", ["no output"])))
        if r["status"] != "pass":
            return r
        if "parts_cost" not in held or not held.get("lines"):
            return result("fail", "bom_cost.py gave no live result", command=r["details"]["command"])
        differs = [x for x in held.get("live", []) if "agrees with JLC" not in x]
        r["details"]["output"] = [f"{f['rule']} {f['message']}" for f in held["findings"]] + differs
        gone = any(f["rule"] in ("STOCK", "NO-LCSC") for f in held["findings"]) or any("not found" in x for x in differs)
        r["status"] = "fail" if gone else "warn" if r["details"]["output"] else "pass"
        return r
    add("cost", "parts_live", (2,), (2,), parts_live)

    def cost(ctx):
        if not ctx["net"]:
            return skip("no netlist and no board")
        board = ["--pcb", ctx["board"]] if ctx["board"] and ctx["gate"] != 4 else []
        return subproc(ctx, "bom_cost.py", [ctx["net"]] + board + ["--strict", "--qty", ctx["qty"]], warn_on_1=True,
                       summary=lambda o, d, rc: next((x for x in o if x.startswith("BOM:")), o[0] if o else ""))
    add("cost", "bom_cost", (4, 7), (), cost)

    def fgate(ctx):
        files = sorted(set(f for f in ctx["written"] if os.path.isfile(f)))
        if not files:
            return skip("no findings files were written")
        return subproc(ctx, "findings_gate.py", files + (["--waivers", ctx["waivers"]] if ctx["waivers"] else []),
                       summary=lambda o, d, rc: next((x for x in o if "open," in x), o[-1] if o else ""))
    add("findings", "findings_gate", (2, 3, 4, 6, 7), (), fgate)
    return reg


# ---------------------------------------------------------------- evaluation and output

def overall(checks):
    st = [c["status"] for c in checks]
    if "fail" in st:
        return "FAIL"
    if any(c["status"] == "skip" and c["required"] for c in checks):
        return "INCOMPLETE"
    if "warn" in st:
        return "WARN"
    if "pass" in st:
        return "PASS"
    return "INCOMPLETE"


def evaluate(registry, ctx, strict=False):
    ids = [s.check_id for s in registry]
    dup = sorted({i for i in ids if ids.count(i) > 1})
    if dup:
        raise ConfigError(f"duplicate check id(s): {', '.join(dup)}")
    t0 = time.monotonic()
    checks = []
    for s in registry:
        if not s.applies(ctx.get("gate")):
            continue
        t = time.monotonic()
        try:
            r = s.run(ctx)
        except Exception as e:                    # a broken runner must not read as "nothing found"
            r = result("fail", f"runner crashed: {type(e).__name__}: {e}")
        if strict and r["status"] == "warn":
            r["status"] = "fail"
            r["message"] += " (--strict)"
        required = s.required(ctx.get("gate"), ctx.get("tier", "A")) and not r.get("details", {}).get("not_yet")
        checks.append({"category": s.category, "check_id": s.check_id, "required": required,
                       "status": r["status"], "message": r["message"], "details": r.get("details", {}),
                       "duration_s": round(time.monotonic() - t, 3)})
    summary = {"total_checks": len(checks)}
    for k in ("pass", "warn", "fail", "skip"):
        summary[k] = sum(1 for c in checks if c["status"] == k)
    gate = ctx.get("gate")
    later = [f"{s.check_id} (gate {min(s.gates)})" for s in registry if gate and min(s.gates) > gate]
    return {"gate_version": VERSION, "gate": gate, "tier": ctx.get("tier", "A"), "not_applicable_yet": later,
            "overall_status": overall(checks), "summary": summary, "checks": checks,
            "elapsed_s": round(time.monotonic() - t0, 3)}


def cut(items, n=SHOW):
    items = list(items)
    return items[:n] + ([f"(+{len(items) - n} more)"] if len(items) > n else [])


def render(res):
    s = res["summary"]
    out = ["=" * 60, f"GATE SUMMARY{' — gate ' + str(res['gate']) if res['gate'] else ''} — {HEAD[res['overall_status']]}",
           "=" * 60, f"  {s['pass']} pass  {s['warn']} warn  {s['fail']} fail  {s['skip']} skip   (Tier {res['tier']})", ""]
    rows = [("Category", "Check", "Req", "Status", "Result")]
    for c in res["checks"]:
        rows.append((c["category"], c["check_id"], "yes" if c["required"] else "", c["status"].upper(),
                     c["message"].replace("|", "/")))
    w = [max(len(r[i]) for r in rows) for i in range(4)]
    for k, r in enumerate(rows):
        out.append("| " + " | ".join(r[i].ljust(w[i]) for i in range(4)) + f" | {r[4]} |")
        if k == 0:
            out.append("|" + "|".join("-" * (w[i] + 2) for i in range(4)) + "|---|")
    det = [c for c in res["checks"] if c["status"] in ("warn", "fail") and c["details"].get("output")]
    for c in det:
        out.append(f"\n[{c['status'].upper()}] {c['check_id']}: {c['details'].get('command', '')}")
        out += ["    " + x for x in cut(c["details"]["output"])]
    inc = [c for c in res["checks"] if c["status"] == "skip" and c["required"]]
    for c in inc:
        out.append(f"\n[INCOMPLETE] {c['check_id']} is required here: {c['message']}")
        out += ["    " + x for x in c["details"].get("output", [])]
    if res.get("not_applicable_yet"):
        out.append("\nNot applicable yet: " + ", ".join(res["not_applicable_yet"]))
    return "\n".join(out)


def atomic_write(path, text):
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp-")
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    os.replace(tmp, path)


def make_ctx(project, given, gate, timeout):
    ctx = discover_inputs(project, given)
    ctx.update(project=project, gate=gate, timeout=timeout, scripts=HERE, written=[], tmp=tempfile.mkdtemp())
    ctx["rel"] = lambda a: os.path.relpath(a, project) if isinstance(a, str) and os.path.isabs(a) and a.startswith(project) else str(a)
    ctx["net"], ctx["netlist_from_board"] = ctx["netlist"], False
    if not ctx["net"] and ctx["board"]:
        out = os.path.join(ctx["tmp"], "board.kicad_net")
        p = subprocess.run([sys.executable, "-I", os.path.join(HERE, "pcb_nets.py"), ctx["board"], "--write-net", out],
                           cwd=project, capture_output=True, text=True, timeout=timeout)
        if p.returncode == 0 and os.path.isfile(out):
            ctx["net"], ctx["netlist_from_board"] = out, True
    return ctx


# ---------------------------------------------------------------- self-test

def self_test():
    import contextlib
    import io

    def fake(*statuses, required=True, gates=(4,)):
        return [Spec("t", f"c{i}", set(gates), set(gates) if required else set(),
                     (lambda st: lambda ctx: result(st, st, items=list(range(12))))(st)) for i, st in enumerate(statuses)]

    ctx = {"gate": 4}
    assert evaluate(fake("pass", "pass"), ctx)["overall_status"] == "PASS"
    assert evaluate(fake("pass", "warn"), ctx)["overall_status"] == "WARN"
    assert evaluate(fake("pass", "warn"), ctx, strict=True)["overall_status"] == "FAIL"
    assert evaluate(fake("pass", "fail"), ctx)["overall_status"] == "FAIL"                       # planted
    assert evaluate(fake("pass", "skip"), ctx)["overall_status"] == "INCOMPLETE"                 # planted: required skip
    opt = fake("pass") + [Spec("t", "opt", {4}, set(), lambda c: result("skip", "n/a"))]
    assert evaluate(opt, ctx)["overall_status"] == "PASS"                                       # optional skip
    assert evaluate([Spec("t", "x", {6}, {6}, lambda c: result("fail", "x"))], ctx)["checks"] == []   # other gate
    assert evaluate(fake("skip", required=False), ctx)["overall_status"] == "INCOMPLETE"         # nothing passed
    try:
        evaluate(fake("pass") + fake("pass"), ctx)
        raise AssertionError("duplicate id accepted")
    except ConfigError:
        pass
    boom = [Spec("t", "boom", {4}, {4}, lambda c: 1 / 0)]
    assert evaluate(boom, ctx)["checks"][0]["status"] == "fail"
    # subprocess runner: exit 2 and a timeout are failures, never "nothing found"
    d = tempfile.mkdtemp()
    for name, body in (("ok.py", "print('fine')"), ("two.py", "import sys; print('usage', file=sys.stderr); sys.exit(2)"),
                       ("hang.py", "import time; time.sleep(5)"), ("one.py", "print('\\n'.join(map(str, range(12)))); raise SystemExit(1)")):
        open(os.path.join(d, name), "w").write(body + "\n")
    sctx = {"scripts": d, "project": d, "timeout": 1.0, "rel": str}
    assert subproc(sctx, "ok.py", [])["status"] == "pass"
    r2 = subproc(sctx, "two.py", [])
    assert r2["status"] == "fail" and r2["details"]["exit_code"] == 2, r2
    assert subproc(sctx, "hang.py", [])["status"] == "fail"
    assert subproc(sctx, "one.py", [], warn_on_1=True)["status"] == "warn"
    res = {"gate_version": VERSION, "gate": 4, "tier": "A", "overall_status": "FAIL",
           "summary": {"total_checks": 1, "pass": 0, "warn": 0, "fail": 1, "skip": 0},
           "checks": [dict(category="t", check_id="one", required=True, status="fail", message="m",
                           details=subproc(sctx, "one.py", [])["details"], duration_s=0)]}
    txt = render(res)
    assert "(+4 more)" in txt and txt.count("\n    ") == 9, txt
    # a project from the decoupling fixtures: gate 6 runs, the netlist export is used, findings are written
    proj = os.path.join(d, "proj")
    for sub in ("hardware", "build", "docs"):
        os.makedirs(os.path.join(proj, sub))
    fx = os.path.join(d, "fx")
    subprocess.run([sys.executable, "-I", os.path.join(HERE, "check_decoupling.py"), "--write-fixtures", fx],
                   capture_output=True, check=True)
    shutil.copy(os.path.join(fx, "clean.kicad_pcb"), os.path.join(proj, "hardware", "board.kicad_pcb"))
    shutil.copy(os.path.join(fx, "clean.kicad_net"), os.path.join(proj, "build", "net.kicad_net"))
    with contextlib.redirect_stdout(io.StringIO()) as buf:
        rc = main(["--project", proj, "--gate", "6"])
    txt = buf.getvalue()
    byid = {ln.split("|")[2].strip(): ln.split("|")[4].strip() for ln in txt.splitlines() if ln.startswith("| ") and "Category" not in ln}
    assert byid.get("parity") == "PASS" and byid.get("check_decoupling") == "PASS", txt
    assert byid.get("drc_gate") == "SKIP" and byid.get("findings_gate") == "PASS", txt
    assert byid.get("constraints") == "WARN" and txt.count("method.md") == 1 and "one finding" in txt, txt    # an older project: once
    own = os.path.join(d, "own")                                                  # the auditor's register instead
    os.makedirs(own)
    keys = [(o, k) for kind, o in (("net", "*"), ("part", "*"), ("board", "board")) for k in check_constraints.QUESTIONS[kind]]
    with open(os.path.join(own, "c.csv"), "w", encoding="utf-8") as fh:
        fh.write("\n".join([",".join(check_constraints.COLUMNS)] + [
            f"K-{n:02d},{o},{k},demand,1,mm,data sheet p.1,board_stats.py,8,open," for n, (o, k) in enumerate(keys, 1)]) + "\n")
    with contextlib.redirect_stdout(io.StringIO()) as buf:
        rc = main(["--project", proj, "--gate", "6", "--constraints", os.path.join(own, "c.csv")])
    txt = buf.getvalue()
    byid = {ln.split("|")[2].strip(): ln.split("|")[4].strip() for ln in txt.splitlines() if ln.startswith("| ") and "Category" not in ln}
    assert byid.get("constraints") == "WARN", txt
    assert os.path.isfile(os.path.join(proj, "build", "findings", "decoupling.json"))
    head = txt.split("\n")[1]
    if shutil.which("kicad-cli") or os.environ.get("KICAD_CLI"):
        assert "INCOMPLETE" in head and rc == 1, txt                         # Tier B: DRC JSON required at gate 6
    else:
        assert ("PASS" in head or "WARN" in head) and rc == 0, txt          # Tier A: DRC taken as given
    with contextlib.redirect_stdout(io.StringIO()) as buf:
        main(["--project", proj])
    assert "| parity " in buf.getvalue() and "gate_checks" not in buf.getvalue(), buf.getvalue()   # stand-alone
    os.remove(os.path.join(proj, "build", "net.kicad_net"))                       # Tier A without an export
    with contextlib.redirect_stdout(io.StringIO()) as buf:
        main(["--project", proj, "--gate", "4"])
    txt = buf.getvalue()
    assert "board netlist used" in txt and "INCOMPLETE" in txt.split("\n")[1], txt  # a board, no export: parity open
    shutil.copy(os.path.join(fx, "clean.kicad_net"), os.path.join(proj, "build", "net.kicad_net"))
    os.remove(os.path.join(proj, "hardware", "board.kicad_pcb"))
    with contextlib.redirect_stdout(io.StringIO()) as buf:
        main(["--project", proj, "--gate", "4"])                                  # no board yet: not asked for
    assert "made after gate 4" in buf.getvalue() and "[INCOMPLETE] parity" not in buf.getvalue(), buf.getvalue()
    with contextlib.redirect_stdout(io.StringIO()) as buf:
        assert main(["--project", proj, "--gate", "6"]) == 1 and "[INCOMPLETE] parity" in buf.getvalue()    # planted
    # gates 1 and 2: documents alone are INCOMPLETE; the report's answers decide; planned dividers are checked
    early = os.path.join(d, "early")
    os.makedirs(os.path.join(early, "docs", "audits"))

    def put(name, text):
        with open(os.path.join(early, "docs", name), "w", encoding="utf-8") as fh:
            fh.write(text)

    def go(gate):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = main(["--project", early, "--gate", str(gate)])
        return code, out.getvalue()
    for g in (1, 2):
        code, txt = go(g)
        assert code == 1 and "INCOMPLETE" in txt.split("\n")[1] and f"G{g}-01" in txt, txt        # planted: empty project
    put("requirements.md", check_gate_docs.REQ)
    code, txt = go(1)
    assert code == 1 and "INCOMPLETE" in txt.split("\n")[1] and "| PASS" in txt, txt            # planted: documents only
    put("audits/gate1-2026-01-02.md", check_gate_docs.skeleton(1).replace("| | |", "| ok | requirements.md |"))
    code, txt = go(1)
    assert code == 0 and "PASS" in txt.split("\n")[1] and "board_stats (gate 4)" in txt, txt
    put("interfaces.md", "## J1\n| Pin | Signal |\n|---|---|\n| 1 | 12V |\n| 2 | GND |\n| 3 | TX |\n")
    put("rails-expect.json", json.dumps({"checks": [{
        "id": "3V3", "rt": "68k", "rb": "15k", "vref_v": {"min": 0.581, "typ": 0.596, "max": 0.611}, "vref_source": "p.5",
        "expect_v": {"min": 3.2, "max": 3.45}, "expect_source": "p.7"}]}))
    txt = go(2)[1]
    status = {ln.split("|")[2].strip(): ln.split("|")[4].strip() for ln in txt.splitlines() if ln.startswith("| ")}
    assert status["rails"] == "FAIL" and status["connectors"] == "WARN" and "at 1 %: none" in txt, txt   # planted: both
    # gate 3 asks for what exists then, and can end green
    txt = go(3)[1]
    status = {ln.split("|")[2].strip(): ln.split("|")[4].strip() for ln in txt.splitlines() if ln.startswith("| ")}
    assert status["rails"] == "FAIL" and status["documents"] == "SKIP", txt                               # planted: both
    put("calculations.md", "### C-01 loss\n2 W\n## Absolute-maximum table\n| Pin | Limit | Normal |\n|---|---|---|\n| U1 VIN | 30 V | 13 |\n")
    put("parts.csv", "ref,lcsc,qty,mpn\nU1,C1234,1,ABC123\n")
    os.makedirs(os.path.join(early, "docs", "parts"))
    put("parts/ABC123.md", "# ABC123\nabsolute maximum 30 V (p.4)\n")
    put("rails-expect.json", json.dumps({"checks": [{
        "id": "3V3", "rt": "82k 0.1%", "rb": "18k 0.1%", "vref_v": {"min": 0.581, "typ": 0.596, "max": 0.611}, "vref_source": "p.5",
        "expect_v": {"min": 3.1, "max": 3.5}, "expect_source": "p.7"}]}))
    code, txt = go(3)
    assert code == 0 and "WARN" in txt.split("\n")[1] and "INCOMPLETE" not in txt, txt                   # only the register is missing
    # parts_live with a stand-in for bom_cost.py: what it reports, and JLC out of reach
    fakes = os.path.join(d, "fakes")
    os.makedirs(fakes)
    spec = next(s for s in build_registry() if s.check_id == "parts_live")
    fctx = {"scripts": fakes, "project": d, "timeout": 20.0, "rel": str, "parts": "parts.csv", "qty": "2"}

    def live(code, **report):
        with open(os.path.join(fakes, "bom_cost.py"), "w", encoding="utf-8") as fh:
            fh.write(f"print({json.dumps(json.dumps(report))}); raise SystemExit({code})\n")
        return spec.run(fctx)
    fine = {"lines": [1], "parts_cost": 3.5, "findings": [], "live": ["every category and assembly type agrees with JLC"]}
    assert live(0, **fine)["status"] == "pass"
    offline = live(1, lines=[1], findings=[], live=["JLC API not reachable (URLError)"])          # planted: offline
    assert offline["status"] == "skip" and "not reachable" in offline["message"] and spec.required(2), offline
    assert live(0, **dict(fine, findings=[{"rule": "STOCK", "message": "C1: 0 in stock"}]))["status"] == "fail"    # planted
    assert live(0, **dict(fine, live=["C1 (R1): not found live"]))["status"] == "fail"                         # planted
    assert live(0, **dict(fine, findings=[{"rule": "STD-ONLY", "message": "C2"}]))["status"] == "warn"
    assert live(0, lines=[1], findings=[], live=[])["status"] == "fail"                    # no live result is no pass
    assert spec.run(dict(fctx, parts=None))["status"] == "skip"
    shutil.rmtree(d, ignore_errors=True)
    print("self-test OK: PASS/WARN/FAIL/INCOMPLETE from fake checks, --strict, optional skips, other gates, duplicate "
          "ids and crashing runners; exit 2 and timeouts fail, list lints warn, details cut at 8; a fixture project "
          "runs at gate 6 (parity, decoupling, findings gate) and, without an export, uses the board netlist and is "
          "INCOMPLETE at gate 4; gates 1 and 2 are INCOMPLETE on an empty project and with documents only, "
          "PASS once the report answers every check; a planned divider outside its window fails without a netlist; the live parts check is INCOMPLETE offline and fails on "
          "missing stock")


def main(argv):
    if "--self-test" in argv:
        self_test()
        return 0
    if "-h" in argv or "--help" in argv:
        print(__doc__.strip())
        return 2
    opts = {"--project": ".", "--gate": None, "--json": None, "--board": None, "--netlist": None, "--fab": None,
            "--drc": None, "--pairs": None, "--findings-dir": None, "--parts": None, "--constraints": None, "--qty": "2", "--timeout": "120"}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in opts:
            if i + 1 >= len(argv):
                print(f"gate_summary: {a} needs a value", file=sys.stderr)
                return 2
            opts[a] = argv[i + 1]
            i += 2
        elif a in ("--strict", "--markdown"):
            i += 1
        else:
            print(f"gate_summary: unknown argument {a}", file=sys.stderr)
            return 2
    project = os.path.abspath(opts["--project"])
    if not os.path.isdir(project):
        print(f"gate_summary: {project} is not a folder", file=sys.stderr)
        return 2
    try:
        gate = int(opts["--gate"]) if opts["--gate"] else None
        if gate is not None and not 1 <= gate <= 8:
            raise ValueError
    except ValueError:
        print("gate_summary: --gate 1-8", file=sys.stderr)
        return 2
    given = {k: (os.path.abspath(os.path.join(project, opts["--" + k.replace("_", "-")])) if opts["--" + k.replace("_", "-")] else None)
             for k in ("board", "netlist", "fab", "drc", "pairs", "findings_dir", "parts", "constraints")}
    given["qty"] = opts["--qty"]
    ctx = None
    try:
        ctx = make_ctx(project, given, gate, float(opts["--timeout"]))
        res = evaluate(build_registry(), ctx, "--strict" in argv)
    except (ConfigError, ValueError) as e:
        print(f"gate_summary: {e}", file=sys.stderr)
        return 2
    finally:
        if ctx:
            shutil.rmtree(ctx["tmp"], ignore_errors=True)
    print(render(res))
    if opts["--json"]:
        atomic_write(opts["--json"], json.dumps(res, indent=2, sort_keys=True) + "\n")
    return 0 if res["overall_status"] in ("PASS", "WARN") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
