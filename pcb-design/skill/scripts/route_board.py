#!/usr/bin/env python3
"""Route a placed board with sxroute and judge the result. Thin wrapper: sxroute is a separate tool and is not shipped.

  python3 route_board.py <board.kicad_pcb> [--out DIR] [--force] [--router-json FILE] [--allowlist FILE] [--blocks FILE]
                         [--variants [--gens N] [--pop N] [--workers N]] [--refine] [-- <options of sxroute's board_route.py>]
  python3 route_board.py --check-only <board.kicad_pcb> [--out DIR]     same checks on a finished board, no routing
  python3 route_board.py --find                                         where is sxroute, does it run
  python3 route_board.py --self-test

Where sxroute is looked for (a checkout with a built binary, or an unpacked package), first hit wins:
  1. --sxroute DIR, else $SXROUTE_DIR (set but wrong is an error, not a reason to look further)
  2. `sxroute` on PATH, if the KiCad adapter (kicad/board_route.py) lies in a folder above it
Nowhere else: nothing outside the project and PATH is opened or started unless you name it. Not found: ask the user where it is. Do not download or build anything without asking.

Input: the placed board with its .kicad_pro, .kicad_dru, pours and rule areas; critical copper already routed and LOCKED.
Everything not locked is removed and routed again (`-- --keep all` keeps it). router.json is read from beside the board,
else sxroute's own defaults. All tools work on copies in <project>/build/route (--check-only: build/check):
  hardware/<board>.kicad_pcb    the result, with rules, schematic and lib link beside it, so parity and footprints check
  hardware/<board>.rules.md     every rule the router used or ignored      logs/     output of every step
Steps: route (or extract, variant runner, apply) -> refine -> DRC with refilled zones and parity -> drc_gate.py ->
block_check.py when blocks.json exists. Then compared with the input: locked copper and part positions.

Exit 0 only when all of it is clean; 1 something is open or fails; 2 usage, or a precondition is missing (nothing routed).
Clean is not finished: see NOT_CHECKED below, printed with every result.
"""
import argparse
import collections
import glob
import hashlib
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
from sexpr import find, first, parse  # noqa: E402

SKEW = 0.15                     # mm, only for a pair without a limit of its own; said so in the output
MARKER = ".route-board"         # only a folder with this file is ever cleared
NOT_CHECKED = """NOT checked here (scripts of the pcb-audit skill, run them before recommending the board):
  - decoupling caps reached through a via or the plane, or too far away   check_decoupling.py <netlist> <board>
  - power paths through single small vias, detours, reference nets        net_path.py <board> <REF.PAD> <REF.PAD> [--no-via]
  - pad exits, corners, doubled tracks                                    check_entry_angles.py, check_track_geometry.py
  - coupling and impedance of pairs; skew over a whole link with series parts (each net is measured on its own)
  - loops, return paths, slots in the ground pour, copper resistance: the router knows geometry, not the circuit"""


class Stop(Exception):
    """a precondition is missing: exit 2"""


# ---------------------------------------------------------------- where is what

def kicad_env():
    """(kicad-cli, KiCad's Python) as kicad_env.sh finds them; None where missing"""
    r = subprocess.run(["bash", "-c", 'source "$1" >/dev/null 2>&1; printf "%s\\n%s\\n" "${KICAD_CLI:-}" "${KICAD_PYTHON:-}"',
                        "_", os.path.join(HERE, "kicad_env.sh")], capture_output=True, text=True)
    a = (r.stdout.split("\n") + ["", ""])[:2]
    return a[0] or None, a[1] or None


def has_adapter(d):
    return os.path.isfile(os.path.join(d, "kicad", "board_route.py"))


def find_sxroute(explicit=None):
    """-> (folder, binary or None, how it was found); Stop when there is none"""
    given, how = (explicit, "--sxroute") if explicit else (os.environ.get("SXROUTE_DIR"), "$SXROUTE_DIR")
    onpath = shutil.which("sxroute")
    if given:
        if not has_adapter(given):
            raise Stop(f"{how} = {given}: no kicad/board_route.py there")
        return os.path.abspath(given), binary_of(given), how
    if onpath:
        d = os.path.dirname(os.path.realpath(onpath))
        while d != os.path.dirname(d):
            if has_adapter(d):
                return d, os.path.realpath(onpath), "PATH"
            d = os.path.dirname(d)
    raise Stop("sxroute not found" + (f" ({onpath} is on PATH, but without its KiCad adapter)" if onpath else "")
               + ": ask the user where it is and set SXROUTE_DIR. Fallback: Freerouting (references/kicad-generation.md)")


def binary_of(d):
    for c in [os.path.join(d, "router", "target", "release", "sxroute" + e) for e in ("", ".exe")] \
            + sorted(glob.glob(os.path.join(d, "bin", "sxroute*"))):
        if os.path.isfile(c):
            return os.path.abspath(c)
    return None


def probe(d, binary, kpython):
    """-> (version, [notes]); Stop when the binary does not run or the adapter cannot be imported"""
    if not binary:
        raise Stop(f"sxroute at {d} has no built binary: ask the user to build it (cd router && cargo build --release)")
    try:
        r = subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Stop(f"{binary} does not run: {e}")
    if r.returncode:
        raise Stop(f"{binary} --version ends with {r.returncode}: {r.stderr.strip()[-200:]}")
    if not kpython:
        raise Stop("no Python with pcbnew found (KICAD_PYTHON, see kicad_env.sh): the adapter needs KiCad's own")
    # -B: nothing is written into the tool's folder
    t = subprocess.run([kpython, "-B", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import board_route",
                        os.path.join(d, "kicad")], capture_output=True, text=True)
    if t.returncode:
        raise Stop(f"the adapter cannot be imported with {kpython}: {t.stderr.strip()[-300:]}")
    notes = []
    src = glob.glob(os.path.join(d, "router", "src", "*.rs"))
    if os.sep + "target" + os.sep in binary and src and max(map(os.path.getmtime, src)) > os.path.getmtime(binary):
        notes.append("the binary is older than its sources, new router.json keys may have no effect: ask the user to rebuild it")
    return r.stdout.strip(), notes


# ---------------------------------------------------------------- the board, before and after

def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def read_board(path):
    """-> parts {uuid: (ref, x, y, angle, layer)}, tracks [(key, locked)], nets with pads, nets with a pour"""
    with open(path, encoding="utf-8") as fh:
        b = parse(fh.read())
    num = lambda e: tuple(round(float(v), 3) for v in e[1:3])
    val = lambda e, k: str((first(e, k) or [k, ""])[1])
    parts, tracks, padded = {}, [], set()
    for f in find(b, "footprint"):
        at = [float(v) for v in first(f, "at")[1:4]] + [0.0]
        ref = next((str(p[2]) for p in find(f, "property") if p[1] == "Reference"), "?")
        parts[val(f, "uuid")] = (ref, round(at[0], 3), round(at[1], 3), round(at[2] % 360, 2), val(f, "layer"))
        padded |= {val(p, "net") for p in find(f, "pad") if first(p, "net")}
    for kind in ("segment", "arc", "via"):
        for t in find(b, kind):
            pts = tuple(sorted(num(first(t, k)) for k in ("start", "mid", "end", "at") if first(t, k)))
            size = tuple(round(float(val(t, k)), 3) for k in ("width", "size", "drill") if first(t, k))
            layers = tuple(str(x) for x in (first(t, "layer") or first(t, "layers"))[1:])
            tracks.append(((kind, val(t, "net"), layers, size, pts), val(t, "locked") == "yes"))
    poured = {val(z, "net") for z in find(b, "zone") if not first(z, "keepout")}
    return parts, tracks, padded, poured


def compare(before, after):
    """-> problems: locked copper that is gone, parts that moved, came or went"""
    bad = []
    have = collections.Counter(k for k, _ in after[1])
    gone = collections.Counter(k for k, lock in before[1] if lock) - have
    if gone:
        bad.append(f"{sum(gone.values())} locked track(s)/via(s) missing or changed, e.g. {next(iter(gone))}")
    diff = [v[0] for u, v in before[0].items() if after[0].get(u) != v] + [v[0] for u, v in after[0].items() if u not in before[0]]
    if diff:
        bad.append(f"{len(diff)} part(s) moved, added or removed: {', '.join(sorted(diff)[:10])}")
    return bad


def project_of(board):
    d = os.path.dirname(os.path.abspath(board))
    return os.path.dirname(d) if os.path.basename(d) == "hardware" else d


def prepare(board, out, force):
    """working copy in <out>/hardware with everything DRC needs beside the board; <out>/placed is the router's input"""
    src, name = os.path.dirname(os.path.abspath(board)), os.path.splitext(os.path.basename(board))[0]
    for p in (board, os.path.join(src, name + ".kicad_pro")):
        if not os.path.isfile(p):
            raise Stop(f"{p} not found" + (": without it there are no net classes" if p != board else ""))
    real = os.path.realpath(out)
    if (os.path.realpath(src) + os.sep).startswith(real + os.sep):
        raise Stop(f"--out {out} contains the input board")
    if os.path.isdir(out) and os.listdir(out):
        if not os.path.exists(os.path.join(out, MARKER)):
            raise Stop(f"{out} exists and was not made by this script: choose another --out")
        if not force:
            raise Stop(f"{out} holds an earlier result: --force replaces it, or choose another --out")
        shutil.rmtree(out)
    hw = os.path.join(out, "hardware")
    for d in (hw, os.path.join(out, "placed"), os.path.join(out, "logs")):
        os.makedirs(d)
    open(os.path.join(out, MARKER), "w").close()
    for ext in (".kicad_pcb", ".kicad_pro", ".kicad_dru"):
        if os.path.isfile(os.path.join(src, name + ext)):
            for d in (hw, os.path.join(out, "placed")):
                shutil.copyfile(os.path.join(src, name + ext), os.path.join(d, name + ext))
    for f in glob.glob(os.path.join(src, "**", "*.kicad_sch"), recursive=True) + glob.glob(os.path.join(src, "*-lib-table")) \
            + [os.path.join(src, x) for x in ("drc-allowlist.txt", "blocks.json", "router.json")]:
        if os.path.isfile(f) and not os.path.realpath(f).startswith(real + os.sep):
            to = os.path.join(hw, os.path.relpath(f, src))
            os.makedirs(os.path.dirname(to), exist_ok=True)
            shutil.copyfile(f, to)
    for frm, to in ((os.path.join(src, "..", "lib"), os.path.join(out, "lib")), (os.path.join(src, "lib"), os.path.join(hw, "lib"))):
        if os.path.isdir(frm):
            try:
                os.symlink(os.path.realpath(frm), to)
            except OSError:
                shutil.copytree(frm, to)
    return os.path.join(hw, name)


# ---------------------------------------------------------------- steps

class Steps:
    def __init__(self, logs):
        self.logs = logs

    def run(self, name, cmd):
        """output to a file, never through a pipe (KiCad's Python can die there unnoticed) -> (return code, log text)"""
        path = os.path.join(self.logs, name + ".log")
        t0 = time.time()
        with open(path, "w", encoding="utf-8") as fh:
            rc = subprocess.run(cmd, stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL).returncode
        with open(path, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        print(f"  {name:<12} {time.time() - t0:6.1f} s   exit {rc}   {path}", flush=True)
        return rc, text

    def must(self, name, cmd, product):
        if os.path.exists(product):
            os.remove(product)
        rc, text = self.run(name, cmd)
        if rc or not os.path.exists(product):
            tail = "\n".join("    " + ln for ln in text.strip().splitlines()[-12:])
            raise RuntimeError(f"{name} failed (exit {rc}, {'no ' if not os.path.exists(product) else ''}result file):\n{tail}")
        return text


def route(a, st, base, sx, binary, kpython, extra):
    """runs the adapter (and variant runner, refine step) -> (router input, router output, router.json, warnings of the logs)"""
    placed = os.path.join(a.out, "placed", os.path.basename(base) + ".kicad_pcb")
    rj = a.router_json or os.path.join(os.path.dirname(os.path.abspath(a.board)), "router.json")
    if not os.path.isfile(rj):
        if a.router_json:
            raise Stop(f"{rj} not found")
        rj = os.path.join(sx, "kicad", "router.default.json")
    rj = os.path.abspath(rj)
    print(f"  preferences from {rj}")
    tool = lambda f: os.path.join(sx, "kicad", f)
    adapter = [kpython, "-B", tool("board_route.py"), placed, base + ".kicad_pcb", "--bin", binary, "--router-json", rj] + extra
    plain = lambda f, *x: [sys.executable, "-B", tool(f), *x, "--bin", binary, "--router-json", rj]
    jin, best, log = base + ".in.json", base + ".out.json", ""
    if a.variants:
        log += st.must("extract", adapter + ["--extract-only"], jin)
        vdir = os.path.join(a.out, "variants")
        more = [x for k in ("gens", "pop", "workers") if getattr(a, k) for x in (f"--{k}", str(getattr(a, k)))]
        log += st.must("variants", plain("variants.py", jin, vdir) + more, os.path.join(vdir, "elite0.out.json"))
        best = os.path.join(vdir, "elite0.out.json")
    else:
        log += st.must("route", adapter, best)
    if a.refine:
        log += st.must("refine", plain("refine.py", jin, best, base + ".refined.json"), base + ".refined.json")
        best = base + ".refined.json"
    if a.variants or a.refine:
        log += st.must("apply", adapter + ["--apply", best], base + ".kicad_pcb")
    with open(jin) as f1, open(best) as f2:
        data, res = json.load(f1), json.load(f2)
    notes = sorted({ln.strip() for ln in log.splitlines() if re.match(r"\s*(warning|note|fanout):", ln)})
    return data, res, rj, notes


DIRECT = """import json, sys
sys.path.insert(0, sys.argv[1])
import project_rules as P, variants as V
V.DIRECT[:] = P.load_prefs(sys.argv[2])[0]["variants"].get("direct", [])
json.dump([len(V.DIRECT), V.direct_cost(json.load(open(sys.argv[3])), json.load(open(sys.argv[4])))[1]], open(sys.argv[5], "w"))"""


def judge_routing(data, res, rules_md):
    """-> (problems, notes) of the router's own result and its rule report"""
    bad, notes = [], []
    pad = lambda i: f"{data['pads'][i].get('ref', '?')}.{data['pads'][i].get('num', '')}"
    by = collections.defaultdict(list)
    for n, i in res.get("unrouted", []):
        by[n].append(pad(i))
    if by:
        bad.append(f"{sum(map(len, by.values()))} open pad(s): " + "; ".join(f"{n}: {', '.join(p)}" for n, p in sorted(by.items())))
    for n, pt in res.get("unrouted_copper", []):
        bad.append(f"open: locked copper of {n} at {pt[0]:.2f}, {pt[1]:.2f}")
    if res.get("conflicts"):
        bad.append(f"{res['conflicts']} conflict(s) left")
    limit = {data["nets"][p["p"]]["name"]: p["max_skew"] for p in data.get("pairs", []) if "max_skew" in p}
    seen = set()
    for p in res.get("pairs", []):
        seen.add(p["p"])
        lim = limit.get(p["p"], SKEW)
        lim_text = f"{lim}" + ("" if p["p"] in limit else ", this script's default: the pair has none")
        if p["skew"] is None or p["skew"] > lim + 1e-6:
            bad.append(f"pair {p['p']} / {p['n']}: skew {'unknown (open)' if p['skew'] is None else format(p['skew'], '.3f')} mm, limit {lim_text}")
        else:
            notes.append(f"pair {p['p']} / {p['n']}: {p['len_p']:.2f} / {p['len_n']:.2f} mm, skew {p['skew']:.3f} mm (limit {lim_text})")
    for q in res.get("lengths", []):
        if not q.get("ok"):
            bad.append(f"length rule of {q['net']} not met: {q['length']:.2f} mm")
    if res.get("fanout_failed"):
        notes.append("no fan-out via, place by hand: " + ", ".join(f"{n} {pad(i)}" for n, i in res["fanout_failed"]))
    if res.get("swaps"):
        bad.append(f"{len(res['swaps'])} pin(s) swapped: the schematic has to follow first (<board>.swaps.csv)")
    npairs = 0
    for row in rules_md.splitlines():
        c = [x.strip() for x in row.strip().strip("|").split(" | ", 2)]
        if len(c) < 3:
            continue
        if c[0] == "ignored":
            notes.append(f"rule IGNORED by the router, only DRC sees it: {c[1]} ({c[2]})")
        elif c[0] == "pair":
            npairs += 1
            if c[1].split(" / ")[0] not in seen:
                notes.append(f"pair {c[1]}: NOT measured (it has locked copper, or was switched off)")
        elif c[0] in ("route layers", "plane layers (not routed)"):
            notes.append(f"{c[0]}: {c[1]}")
    if not npairs:
        notes.append("no differential pair seen: pairs are found by names ending in P/N or +/-")
    return bad, notes


def judge_drc(report, pour_nets):
    """-> (counts line, problems by type, notes) of kicad-cli's JSON; what may pass is decided by drc_gate.py"""
    c = collections.Counter((v.get("severity"), v["type"]) for v in report.get("violations", []))
    opens = collections.Counter()
    for u in report.get("unconnected_items", []):
        m = re.search(r"\[([^\]]*)\]", " ".join(i.get("description", "") for i in u.get("items", [])))
        opens[m.group(1) if m else "?"] += 1
    n = lambda s: sum(v for (sev, _), v in c.items() if sev == s)
    line = (f"{n('error')} errors, {n('warning')} warnings, {sum(opens.values())} unconnected, "
            f"{len(report.get('schematic_parity', []))} parity")
    notes = [f"{sev}: {t} x {k}" for (sev, t), k in sorted(c.items(), key=str)]
    notes += [f"unconnected: {net} x {k}" + ("  (left to the pours: fan-out or stitching vias, then --check-only)" if net in pour_nets else "")
              for net, k in sorted(opens.items())]
    return line, notes


def check(a, st, base, cli, pour_nets):
    """DRC, gate and blocks on <base>.kicad_pcb -> (problems, notes)"""
    bad, notes = [], []
    pcb, rep = base + ".kicad_pcb", base + ".drc.json"
    parity = os.path.isfile(base + ".kicad_sch")
    if not parity:
        notes.append("no schematic beside the board: parity NOT checked")
    st.must("drc", [cli, "pcb", "drc", "--severity-all", "--refill-zones", "--save-board"] + ["--schematic-parity"] * parity
            + ["--format", "json", "--output", rep, pcb], rep)
    with open(rep, encoding="utf-8") as fh:
        line, more = judge_drc(json.load(fh), pour_nets)
    notes += more
    allow = a.allowlist or os.path.join(os.path.dirname(os.path.abspath(a.board)), "drc-allowlist.txt")
    if not os.path.isfile(allow):
        if a.allowlist:
            raise Stop(f"{allow} not found")
        allow = os.path.join(a.out, "no-allowlist.txt")
        open(allow, "w").close()
    rc, _ = st.run("drc_gate", [sys.executable, os.path.join(HERE, "drc_gate.py"), rep, allow])
    (bad if rc else notes).append(f"DRC gate {'FAILED' if rc else 'passed'}: {line}")
    plan = a.blocks or os.path.join(os.path.dirname(os.path.abspath(a.board)), "blocks.json")
    if os.path.isfile(plan):
        rc, text = st.run("block_check", [sys.executable, os.path.join(HERE, "block_check.py"), plan, pcb])
        total = next((ln for ln in text.splitlines() if re.match(r"\d+ PASS, ", ln)), "no summary line")
        what = {0: "all PASS", 1: "FAIL", 3: "something OPEN or NOT ROUTED"}.get(rc, f"exit {rc}")
        (bad if rc else notes).append(f"blocks: {what}, see logs/block_check.log ({total})")
    elif a.blocks:
        raise Stop(f"{plan} not found")
    else:
        notes.append("no blocks.json: block distances NOT checked")
    return bad, notes


def own_options(extra):
    """options for sxroute's adapter that would break what this script promises"""
    for i, x in enumerate(extra):
        k, eq, v = x.partition("=")
        if not k.startswith("--") or len(k) < 3:
            continue
        for o in ("--apply", "--extract-only", "--bin", "--router-json"):
            if o.startswith(k):
                raise Stop(f"{x}: not after --, this script sets it itself")
        if "--keep".startswith(k) and (v if eq else (extra + [""])[i + 1]) not in ("locked", "all"):
            raise Stop("--keep: only locked or all, locked copper is never given up here")


def main(argv, env=kicad_env):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("board", nargs="?")
    ap.add_argument("--out")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--sxroute")
    ap.add_argument("--router-json")
    ap.add_argument("--allowlist")
    ap.add_argument("--blocks")
    ap.add_argument("--variants", action="store_true")
    for k in ("--gens", "--pop", "--workers"):
        ap.add_argument(k, type=int)
    ap.add_argument("--refine", action="store_true")
    ap.add_argument("--check-only", action="store_true")
    ap.add_argument("--find", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    cut = argv.index("--") if "--" in argv else len(argv)
    a, extra = ap.parse_args(argv[:cut]), argv[cut + 1:]
    if a.self_test:
        return self_test()
    try:
        cli, kpython = env()
        if a.find:
            sx, binary, how = find_sxroute(a.sxroute)
            ver, notes = probe(sx, binary, kpython)
            print(f"ok ({ver}, {how}: {sx})" + "".join(f"; NOTE: {n}" for n in notes))
            return 0
        if not a.board:
            raise Stop("no board given (-h for the usage)")
        if not cli:
            raise Stop("kicad-cli not found (kicad_env.sh): the result could not be checked")
        own_options(extra)
        a.out = os.path.abspath(a.out or os.path.join(project_of(a.board), "build", "check" if a.check_only else "route"))
        notes, bad = [], []
        if not a.check_only:
            sx, binary, how = find_sxroute(a.sxroute)
            ver, notes = probe(sx, binary, kpython)
            print(f"{ver} ({how}: {sx})")
        base = prepare(a.board, a.out, a.force or a.check_only)
        before, digest = read_board(a.board), sha(a.board)
        st = Steps(os.path.join(a.out, "logs"))
        pour_nets = set(before[3])             # every net that has a zone; routed runs know it better
        locked = sum(lock for _, lock in before[1])
        print(f"{a.board}: {len(before[0])} parts, {locked} locked and {len(before[1]) - locked} other tracks/vias")
        if not a.check_only:
            t0 = time.time()
            data, res, rj, more = route(a, st, base, sx, binary, kpython, extra)
            notes += more
            pour_nets = {n["name"] for n in data["nets"] if not n["route"]}
            for n in sorted(pour_nets - before[3]):
                bad.append(f"{n} is left to the pours, but the board has no zone for it")
            print(f"  routed in {time.time() - t0:.0f} s: {len(res['segments'])} pieces, {len(res['vias'])} vias, {res['length']:.0f} mm")
            with open(base + ".rules.md", encoding="utf-8") as fh:
                b, n = judge_routing(data, res, fh.read())
            bad, notes = bad + b, notes + n
            dj = os.path.join(a.out, "direct.json")
            router_out = base + ".refined.json" if a.refine else os.path.join(a.out, "variants", "elite0.out.json") if a.variants else base + ".out.json"
            st.must("direct", [sys.executable, "-B", "-c", DIRECT, os.path.join(sx, "kicad"), rj, base + ".in.json", router_out, dj], dj)
            with open(dj) as fh:
                n, missed = json.load(fh)
            if missed:
                bad.append(f"{len(missed)} of {n} `direct` joints not met (via, or longer than allowed): {', '.join(missed)}")
            else:
                notes.append(f"`direct` joints of router.json: {n} met" if n else "router.json names no `direct` joints (cap to pin, power path without a via)")
        b, n = check(a, st, base, cli, pour_nets)
        bad, notes = bad + b, notes + n
        after = read_board(base + ".kicad_pcb")
        bad += compare(before, after)
        if not a.check_only and len(after[1]) < locked + len(res["segments"]) + len(res["vias"]):
            bad.append(f"the board holds {len(after[1])} tracks/vias, fewer than locked + routed: not everything was written")
        if sha(a.board) != digest:
            bad.append("the INPUT board changed during the run")
    except Stop as e:
        print(f"route_board: {e}", file=sys.stderr)
        return 2
    except RuntimeError as e:
        print(f"\nRESULT: FAILED\n  {e}")
        return 1
    print("\nNotes")
    print("\n".join("  - " + n for n in notes))
    print(f"\nRESULT: {'NOT CLEAN' if bad else 'CLEAN (a proposal, not a finished layout)'}   {base}.kicad_pcb")
    print("".join(f"  FAIL {b}\n" for b in bad) + "\n" + NOT_CHECKED)
    return 1 if bad else 0


# ---------------------------------------------------------------- self-test: a stub router and a stub kicad-cli, no KiCad

STUB_ADAPTER = r"""import json, os, sys
inp, out = sys.argv[1:3]
base, mode = os.path.splitext(out)[0], os.environ.get("STUB", "")
if mode == "crash":
    sys.exit("stub crash")
t = open(inp).read()
new = '(segment (start 1 1) (end 2 1) (width 0.2) (layer "F.Cu") (net "A") (uuid "n1"))'
if mode == "locked":
    t = t.replace("(width 0.5)", "(width 0.4)")
if mode == "moved":
    t = t.replace("(at 5 5)", "(at 5 6)")
json.dump({"nets": [{"name": "A", "route": True}, {"name": "GND", "route": False}, {"name": "D_P", "route": True}],
           "pads": [{"ref": "R1", "num": "1"}], "pairs": [{"p": 2, "max_skew": 0.15}]}, open(base + ".in.json", "w"))
json.dump({"segments": [1], "vias": [], "length": 1.0, "conflicts": 0, "unrouted": [["A", 0]] if mode == "open" else [],
           "pairs": [{"p": "D_P", "n": "D_N", "len_p": 9.0, "len_n": 9.1, "skew": 0.4 if mode == "skew" else 0.1}]}, open(base + ".out.json", "w"))
open(base + ".rules.md", "w").write("| rule | value | source |\n|---|---|---|\n| pair | D_P / D_N | x |\n| ignored | inner | A || B |\n")
open(out, "w").write(t if mode == "unwritten" else t.rstrip()[:-1] + new + ")")
"""
STUB_CLI = r"""#!/bin/sh
while [ $# -gt 1 ]; do [ "$1" = --output ] && out="$2"; shift; done
case "$STUB" in
  drc) echo '{"violations":[{"type":"clearance","severity":"error","items":[{"description":"T"}]}]}' ;;
  gnd) echo '{"violations":[],"unconnected_items":[{"items":[{"description":"Pad 2 [GND] of C1"}]}]}' ;;
  input) echo " " >> "$STUB_INPUT"; echo '{"violations":[]}' ;;
  *) echo '{"violations":[]}' ;;
esac > "$out"
"""
STUB_BOARD = """(kicad_pcb (footprint "R" (layer "F.Cu") (uuid "u1") (at 5 5) (property "Reference" "R1") (pad "1" smd rect (at 0 0) (net "A")))
 (segment (start 3 3) (end 4 3) (width 0.5) (locked yes) (layer "F.Cu") (net "A") (uuid "s1")) (zone (net "GND") (layer "F.Cu")))
"""


def self_test():
    import contextlib
    import io
    saved = dict(os.environ)
    fails = []

    def expect(what, want, got, text=None, out=""):
        if want != got or (text and text not in out):
            fails.append(f"{what}: exit {got}, expected {want}" + (f" and '{text}' in the output" if text else "") + "\n" + out[-900:])

    def call(*argv, **env):
        os.environ.update(env)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            rc = main(list(argv), env=lambda: (cli, sys.executable))
        return rc, buf.getvalue()

    def write(path, text, mode=0o644):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(text)
        os.chmod(path, mode)
        return path
    try:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = os.path.realpath(tmp)
            for k in ("SXROUTE_DIR", "STUB"):
                os.environ.pop(k, None)
            os.environ["PATH"] = "/usr/bin:/bin"
            cli = write(os.path.join(tmp, "cli"), STUB_CLI, 0o755)
            pcb = write(os.path.join(tmp, "proj", "hardware", "b.kicad_pcb"), STUB_BOARD)
            write(pcb[:-3] + "pro", "{}")
            digest = sha(pcb)
            sx = os.path.join(tmp, "sxroute")
            rc, out = call(pcb)
            expect("sxroute missing", 2, rc, "sxroute not found", out)
            rc, out = call(pcb, SXROUTE_DIR=os.path.join(tmp, "nowhere"))
            expect("wrong SXROUTE_DIR", 2, rc, "$SXROUTE_DIR", out)
            os.environ.pop("SXROUTE_DIR")
            write(os.path.join(sx, "kicad", "board_route.py"), 'if __name__ == "__main__":\n    ' + STUB_ADAPTER.replace("\n", "\n    ") + "\n")
            write(os.path.join(sx, "kicad", "project_rules.py"), "load_prefs = lambda p: ({'variants': {}}, [])\n")
            write(os.path.join(sx, "kicad", "variants.py"), "DIRECT = []\ndirect_cost = lambda b, o: (0, [])\n")
            write(os.path.join(sx, "kicad", "router.default.json"), "{}")
            rc, out = call("--find")
            expect("a folder beside the project is left alone", 2, rc, "sxroute not found", out)
            rc, out = call("--find", SXROUTE_DIR=sx)
            expect("no binary", 2, rc, "no built binary", out)
            write(os.path.join(sx, "bin", "sxroute-x"), "#!/bin/sh\necho sxroute 0.0\n", 0o755)
            rc, out = call("--find", SXROUTE_DIR=sx)
            expect("found by its variable", 0, rc, "$SXROUTE_DIR", out)
            os.environ.pop("SXROUTE_DIR")
            os.makedirs(os.path.join(tmp, "path"))
            os.symlink(os.path.join(sx, "bin", "sxroute-x"), os.path.join(tmp, "path", "sxroute"))
            os.environ["PATH"] = os.path.join(tmp, "path") + ":/usr/bin:/bin"
            rc, out = call("--find", os.path.join(tmp, "else", "where"))
            expect("found on PATH", 0, rc, "PATH: " + sx, out)
            write(os.path.join(tmp, "bare", "sxroute"), "#!/bin/sh\n", 0o755)
            os.environ["PATH"] = os.path.join(tmp, "bare") + ":/usr/bin:/bin"
            rc, out = call("--find", os.path.join(tmp, "else", "where"))
            expect("binary without adapter", 2, rc, "without its KiCad adapter", out)
            os.environ["PATH"], os.environ["SXROUTE_DIR"] = "/usr/bin:/bin", sx
            rc, out = call(pcb)
            expect("clean board", 0, rc, "IGNORED by the router, only DRC sees it: inner (A || B)", out)
            rc, out = call(pcb)
            expect("earlier result protected", 2, rc, "--force", out)
            for mode, text in (("open", "1 open pad(s): A: R1.1"), ("skew", "skew 0.400"), ("locked", "locked track(s)/via(s) missing"),
                               ("moved", "moved, added or removed: R1"), ("unwritten", "not everything was written"), ("crash", "stub crash"),
                               ("drc", "DRC gate FAILED: 1 errors"), ("gnd", "left to the pours")):
                rc, out = call(pcb, "--force", STUB=mode)
                expect(f"planted {mode}", 1, rc, text, out)
            expect("input unchanged", digest, sha(pcb))
            rc, out = call(pcb, "--force", STUB="input", STUB_INPUT=pcb)
            expect("planted input change", 1, rc, "INPUT board changed", out)
            rc, out = call("--check-only", pcb, STUB="drc")
            expect("check-only with a DRC error", 1, rc, "DRC gate FAILED", out)
            rc, out = call("--check-only", pcb, STUB="")
            expect("check-only clean", 0, rc, "CLEAN", out)
            for extra in (["--keep", "none"], ["--keep=classes:A"], ["--apply", "x"]):
                rc, out = call(pcb, "--force", "--", *extra)
                expect(f"refused {extra}", 2, rc)
            foreign = write(os.path.join(tmp, "foreign", "x.txt"), "keep")
            rc, out = call(pcb, "--force", "--out", os.path.dirname(foreign))
            expect("foreign folder", 2, rc, "not made by this script", out)
            rc, out = call(pcb, "--force", "--out", os.path.join(tmp, "proj"))
            expect("--out around the input", 2, rc, "contains the input board", out)
    finally:
        os.environ.clear()
        os.environ.update(saved)
    if fails:
        print("self-test FAILED\n" + "\n".join(fails))
        return 1
    print("self-test OK: missing tool, open pad, skew, lost locked copper, moved part, DRC error, open pour pad, changed input all caught")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
