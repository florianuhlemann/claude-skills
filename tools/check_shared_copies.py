#!/usr/bin/env python3
"""Shared-script drift check: a copy in one skill must equal its source in the other.

  python3 tools/check_shared_copies.py [--repo ROOT]
  python3 tools/check_shared_copies.py --self-test

The skills install separately, so a script both need ships in both. The copy carries one header
line, in line 2 after a shebang or in line 1 without one:
  # Copy of <source skill>/scripts/<file> (<source skill> <version>); keep identical.
Checks, over every */skill/scripts/ folder of the repo:
  - each declared copy has exactly one header, in the right line
  - the source named in the header exists, has the copy's file name and carries no header itself
  - copy minus its header equals the source byte for byte (a short unified diff on drift)
  - a file name present in two skills that is not a declared copy must be listed in
    INTENTIONALLY_DIFFERENT, else it is an undeclared duplicate (a copy whose header was forgotten)
The version in the header is not enforced: it is the source version when the copy was made and
stays old while the script does not change. A newer source version is printed as info only.
Exit 0 no drift, 1 drift or undeclared duplicate or bad header, 2 usage or no skills found.
"""
import difflib
import os
import re
import sys
import tempfile

INTENTIONALLY_DIFFERENT = {"README.md", "preflight.sh"}
HEADER = re.compile(rb"^# Copy of ([a-z0-9-]+)/scripts/(\S+) \(([a-z0-9-]+) (\d+\.\d+\.\d+)\); keep identical\.\r?\n?$")
LOOSE = re.compile(rb"^# Copy of ")
SKIP_DIRS = {"__pycache__"}


def skills_of(root):
    out = {}
    for d in sorted(os.listdir(root)):
        sd = os.path.join(root, d, "skill", "scripts")
        if os.path.isfile(os.path.join(root, d, "skill", "SKILL.md")) and os.path.isdir(sd):
            out[d] = sd
    return out


def files_of(sd):
    return sorted(f for f in os.listdir(sd) if os.path.isfile(os.path.join(sd, f)) and f not in SKIP_DIRS
                  and not f.startswith("."))


def skill_version(root, skill):
    try:
        text = open(os.path.join(root, skill, "skill", "SKILL.md"), encoding="utf-8").read()
    except OSError:
        return None
    m = re.search(r'^\s+version:\s*"?(\d+\.\d+\.\d+)"?', text, re.M)
    return m.group(1) if m else None


def vtuple(v):
    return tuple(int(x) for x in v.split("."))


def header_lines(data):
    """[(line index, line bytes)] of every '# Copy of' line in the file."""
    return [(i, ln) for i, ln in enumerate(data.splitlines(keepends=True)) if LOOSE.match(ln)]


def check(root, out=sys.stdout):
    skills = skills_of(root)
    if len(skills) < 1:
        print(f"check_shared_copies: no */skill/scripts under {root}", file=sys.stderr)
        return 2
    problems, infos, declared = [], [], set()
    for skill, sd in skills.items():
        for fn in files_of(sd):
            path = os.path.join(sd, fn)
            data = open(path, "rb").read()
            hl = header_lines(data)
            if not hl:
                continue
            rel = f"{skill}/skill/scripts/{fn}"
            declared.add((skill, fn))
            if len(hl) > 1:
                problems.append(f"BAD    {rel}: {len(hl)} '# Copy of' header lines, expected one")
                continue
            idx, line = hl[0]
            lines = data.splitlines(keepends=True)
            body = b"".join(lines[:idx] + lines[idx + 1:])
            want = 1 if body.startswith(b"#!") else 0       # the shebang stays in line 1, the header follows it
            m = HEADER.match(line)
            if not m:
                problems.append(f"BAD    {rel}: header line does not match the format: {line.decode(errors='replace').rstrip()}")
                continue
            if idx != want:
                problems.append(f"BAD    {rel}: header in line {idx + 1}, expected line {want + 1}")
                continue
            src_skill, src_file, ver_skill, ver = (g.decode() for g in m.groups())
            if src_skill != ver_skill or src_skill == skill:
                problems.append(f"BAD    {rel}: header names {src_skill} / {ver_skill}; must name one other skill")
                continue
            if src_file != fn:
                problems.append(f"BAD    {rel}: header names {src_file}, file is {fn}")
                continue
            src_path = os.path.join(root, src_skill, "skill", "scripts", src_file)
            if not os.path.isfile(src_path):
                problems.append(f"BAD    {rel}: source {src_skill}/skill/scripts/{src_file} does not exist")
                continue
            src = open(src_path, "rb").read()
            if header_lines(src):
                problems.append(f"BAD    {src_skill}/skill/scripts/{src_file}: the source carries a copy header too")
                continue
            if body != src:
                diff = list(difflib.unified_diff(
                    src.decode("utf-8", "replace").splitlines(), body.decode("utf-8", "replace").splitlines(),
                    f"{src_skill}/skill/scripts/{src_file} (source)", f"{rel} (copy, header removed)", lineterm="", n=1))
                if not diff:
                    diff = ["  (differs in line endings or a trailing newline only)"]
                more = len(diff) - 20
                problems.append(f"DRIFT  {rel}\n  header names source {src_skill}/scripts/{src_file}\n"
                                + "\n".join("  " + d for d in diff[:20])
                                + (f"\n  ... ({more} more diff lines)" if more > 0 else ""))
                continue
            sv = skill_version(root, src_skill)
            if sv and vtuple(sv) > vtuple(ver):
                infos.append(f"info   {rel}: header says {src_skill} {ver}, skill is at {sv} (script unchanged since)")
    names = {}
    for skill, sd in skills.items():
        for fn in files_of(sd):
            names.setdefault(fn, []).append(skill)
    undeclared = []
    for fn, owners in sorted(names.items()):
        if len(owners) < 2 or fn in INTENTIONALLY_DIFFERENT:
            continue
        copies = [s for s in owners if (s, fn) in declared]
        if len(owners) - len(copies) != 1:
            undeclared.append(f"UNDECL {fn} in {', '.join(owners)}: mark the copy with its header line, or rename "
                              f"one (or add it to INTENTIONALLY_DIFFERENT)")
    for line in infos:
        print(line, file=out)
    for line in problems + undeclared:
        print(line, file=out)
    n_drift = sum(1 for p in problems if p.startswith("DRIFT"))
    n_bad = len(problems) - n_drift
    ok = not problems and not undeclared
    print(("OK" if ok else "FAIL") + f": {len(declared)} declared copies, {n_drift} drifted, {n_bad} bad header, "
          f"{len(undeclared)} undeclared duplicates", file=out)
    return 0 if ok else 1


def self_test():
    import io
    import shutil

    def repo(files):
        d = tempfile.mkdtemp()
        for s in ("alpha", "beta"):
            os.makedirs(os.path.join(d, s, "skill", "scripts"))
            open(os.path.join(d, s, "skill", "SKILL.md"), "w").write(f"---\nname: {s}\nmetadata:\n  version: \"0.3.0\"\n---\n")
        for rel, data in files.items():
            open(os.path.join(d, rel.replace("/", os.sep).replace("scripts", "skill/scripts", 1)), "wb").write(data)
        return d

    def rc(files):
        d = repo(files)
        buf = io.StringIO()
        r = check(d, buf)
        shutil.rmtree(d, ignore_errors=True)
        return r, buf.getvalue()

    py = b"#!/usr/bin/env python3\nprint('x')\n"
    hdr_py = b"# Copy of alpha/scripts/t.py (alpha 0.1.0); keep identical.\n"
    mod = b"def f():\n    return 1\n"
    hdr_mod = b"# Copy of beta/scripts/m.py (beta 0.3.0); keep identical.\n"
    good = {"alpha/scripts/t.py": py, "beta/scripts/t.py": py.replace(b"\n", b"\n" + hdr_py, 1),
            "beta/scripts/m.py": mod, "alpha/scripts/m.py": hdr_mod + mod,
            "alpha/scripts/README.md": b"a", "beta/scripts/README.md": b"b"}
    r, txt = rc(good)
    assert r == 0 and "2 declared copies" in txt and "info" in txt, txt           # header 0.1.0 < 0.3.0: info only
    bad = dict(good, **{"beta/scripts/t.py": good["beta/scripts/t.py"].replace(b"'x'", b"'y'")})
    r, txt = rc(bad)
    assert r == 1 and "DRIFT" in txt and "-print('x')" in txt, txt                 # planted drift
    r, txt = rc(dict(good, **{"alpha/scripts/u.py": mod, "beta/scripts/u.py": mod}))
    assert r == 1 and "UNDECL u.py" in txt, txt                                     # planted: header forgotten
    r, txt = rc(dict(good, **{"alpha/scripts/m.py": b"# Copy of beta/scripts/zz.py (beta 0.3.0); keep identical.\n" + mod}))
    assert r == 1 and "header names zz.py" in txt, txt
    r, txt = rc(dict(good, **{"alpha/scripts/m.py": hdr_mod + hdr_mod + mod}))
    assert r == 1 and "2 '# Copy of' header lines" in txt, txt
    r, txt = rc(dict(good, **{"alpha/scripts/m.py": b"# Copy of gamma/scripts/m.py (gamma 0.3.0); keep identical.\n" + mod}))
    assert r == 1 and "does not exist" in txt, txt
    r, txt = rc(dict(good, **{"beta/scripts/t.py": hdr_py + py}))                    # header above the shebang
    assert r == 1 and "expected line 2" in txt, txt
    empty = tempfile.mkdtemp()
    err, sys.stderr = sys.stderr, io.StringIO()
    try:
        assert check(empty, io.StringIO()) == 2
    finally:
        sys.stderr = err
    shutil.rmtree(empty, ignore_errors=True)
    print("self-test OK: identical copies pass (header in line 1 and line 2, old header version only informs); "
          "a changed character, a forgotten header, a wrong or missing source, two headers and a misplaced header "
          "fail; an empty repo exits 2")


def main(argv):
    if "--self-test" in argv:
        self_test()
        return 0
    if "-h" in argv or "--help" in argv:
        print(__doc__.strip())
        return 2
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if "--repo" in argv:
        i = argv.index("--repo")
        if i + 1 >= len(argv):
            print("check_shared_copies: --repo needs a folder", file=sys.stderr)
            return 2
        root = argv[i + 1]
    if not os.path.isdir(root):
        print(f"check_shared_copies: {root} is not a folder", file=sys.stderr)
        return 2
    return check(root)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
