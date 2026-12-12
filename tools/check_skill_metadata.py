#!/usr/bin/env python3
"""Frontmatter limits of every SKILL.md: description length, name format.

  python3 tools/check_skill_metadata.py [paths ...] [--warn-margin N] [--quiet]
  python3 tools/check_skill_metadata.py --self-test

paths: SKILL.md files or folders containing one (default: every */skill/SKILL.md under the repo
root). The description is measured after YAML unwrapping (block scalar indicator, surrounding
quotes) and whitespace folding, in characters. Limits follow the Agent Skills frontmatter rules:
description non-empty, at most 1024 characters, no angle brackets (XML tags are rejected); name
at most 64 characters of [a-z0-9-]. That name equals the folder is checked by check_skill.sh.

Status per skill: OK, CLOSE (margin below --warn-margin, default 50 or $SKILL_WARN_MARGIN; does
not change the exit code), OVER (description too long), ERROR (no frontmatter, missing or
malformed field). Rows are sorted by margin, riskiest first.
Exit 0 all OK/CLOSE, 1 any OVER or ERROR, 2 usage (path does not exist, no SKILL.md found).
Pattern taken from kicad-happy's .github/scripts/check_skill_metadata.py (MIT);
written anew for this repo layout.
"""
import os
import re
import sys
import tempfile

DESCRIPTION_CAP = 1024
NAME_CAP = 64
NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
FRONT_RE = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(\r?\n|\Z)", re.S)
TOP_KEY_RE = re.compile(r"^([A-Za-z_][\w-]*):(.*)$")


def frontmatter(text):
    """{top-level key: raw value text (continuation lines joined with newlines)} or None."""
    m = FRONT_RE.match(text)
    if not m:
        return None
    out, key = {}, None
    for line in m.group(1).splitlines():
        km = TOP_KEY_RE.match(line)
        if km and not line[:1].isspace():
            key = km.group(1)
            out[key] = km.group(2).strip()
        elif key is not None:
            out[key] += "\n" + line
    return out


def unwrap(raw):
    """Plain, block (> | with chomping) and quoted scalars -> folded text."""
    s = raw.strip()
    if re.match(r"^[>|][+-]?\d*\s*(\n|$)", s):
        s = s.split("\n", 1)[1] if "\n" in s else ""
    elif len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
        body = s[1:-1]
        if s[0] == "'":
            s = body.replace("''", "'")
        else:
            s = re.sub(r'\\(["\\/nt])', lambda m: {"n": " ", "t": " "}.get(m.group(1), m.group(1)), body)
    return " ".join(s.split())


def check_file(path, warn_margin):
    skill = os.path.basename(os.path.dirname(os.path.dirname(os.path.abspath(path)))) or path
    try:
        text = open(path, encoding="utf-8").read()
    except (OSError, UnicodeDecodeError) as e:
        return {"skill": skill, "length": None, "margin": None, "status": "ERROR", "why": str(e)}
    fm = frontmatter(text)
    if fm is None:
        return {"skill": skill, "length": None, "margin": None, "status": "ERROR", "why": "no frontmatter"}
    why = []
    name = unwrap(fm.get("name", ""))
    if not name:
        why.append("no name")
    elif len(name) > NAME_CAP or not NAME_RE.match(name):
        why.append(f"name '{name}' not [a-z0-9-] up to {NAME_CAP} chars")
    if "description" not in fm:
        return {"skill": skill, "length": None, "margin": None, "status": "ERROR", "why": "; ".join(why + ["no description"])}
    desc = unwrap(fm["description"])
    n = len(desc)
    if not n:
        why.append("empty description")
    if "<" in desc or ">" in desc:
        why.append("angle bracket in description")
    margin = DESCRIPTION_CAP - n
    status = "ERROR" if why else ("OVER" if margin < 0 else ("CLOSE" if margin < warn_margin else "OK"))
    return {"skill": skill, "length": n, "margin": margin, "status": status, "why": "; ".join(why)}


def collect(paths, root):
    if not paths:
        found = sorted(os.path.join(root, d, "skill", "SKILL.md") for d in os.listdir(root)
                       if os.path.isfile(os.path.join(root, d, "skill", "SKILL.md")))
        if not found:
            raise FileNotFoundError(f"no */skill/SKILL.md under {root}")
        return found
    out = []
    for p in paths:
        if os.path.isfile(p):
            out.append(p)
        elif os.path.isdir(p):
            cand = [os.path.join(p, "SKILL.md"), os.path.join(p, "skill", "SKILL.md")]
            hit = next((c for c in cand if os.path.isfile(c)), None)
            if not hit:
                raise FileNotFoundError(f"no SKILL.md in {p}")
            out.append(hit)
        else:
            raise FileNotFoundError(f"{p} does not exist")
    return out


def run(paths, warn_margin=50, quiet=False, root=None, out=sys.stdout):
    root = root or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    try:
        files = collect(paths, root)
    except FileNotFoundError as e:
        print(f"check_skill_metadata: {e}", file=sys.stderr)
        return 2
    rows = [check_file(f, warn_margin) for f in files]
    rows.sort(key=lambda r: (r["margin"] if r["margin"] is not None else -10**9, r["skill"]))
    print(f"{'Skill':<16}{'Length':>7}{'Margin':>8}  Status", file=out)
    print(f"{'-' * 14:<16}{'-' * 6:>7}{'-' * 7:>8}  {'-' * 6}", file=out)
    for r in rows:
        if quiet and r["status"] == "OK":
            continue
        ln = "-" if r["length"] is None else str(r["length"])
        mg = "-" if r["margin"] is None else f"{r['margin']:+d}"
        print(f"{r['skill']:<16}{ln:>7}{mg:>8}  {r['status']}" + (f"  ({r['why']})" if r["why"] else ""), file=out)
    return 1 if any(r["status"] in ("OVER", "ERROR") for r in rows) else 0


def self_test():
    import io
    d = tempfile.mkdtemp()

    def skill(name, body):
        p = os.path.join(d, name, "skill")
        os.makedirs(p, exist_ok=True)
        open(os.path.join(p, "SKILL.md"), "w", encoding="utf-8").write(body)
        return os.path.join(p, "SKILL.md")

    def rc(paths, **kw):
        err, sys.stderr = sys.stderr, io.StringIO()
        try:
            return run(paths, out=io.StringIO(), root=kw.pop("root", d), **kw)
        finally:
            sys.stderr = err

    ok1024 = skill("a", "---\nname: a\ndescription: " + "x" * 1024 + "\nmetadata:\n  version: \"1.0.0\"\n---\nbody\n")
    over = skill("b", "---\nname: b\ndescription: " + "x" * 1025 + "\n---\n")
    folded = skill("c", "---\nname: c\ndescription: one two\n   three\n\tfour\nmetadata:\n  version: \"0.1.0\"\n---\n")
    block = skill("e", "---\nname: e\ndescription: >-\n  alpha beta\n  gamma\n---\n")
    quoted = skill("f", "---\nname: f\ndescription: \"say \\\"hi\\\" now\"\n---\n")
    nodesc = skill("g", "---\nname: g\nmetadata:\n  version: \"1\"\n---\n")
    nofront = skill("h", "# no frontmatter\n")
    badname = skill("i", "---\nname: Bad_Name\ndescription: fine\n---\n")
    angle = skill("j", "---\nname: j\ndescription: use <this> tag\n---\n")
    assert rc([ok1024]) == 0
    assert check_file(ok1024, 50)["length"] == 1024
    assert rc([over]) == 1 and check_file(over, 50)["status"] == "OVER"            # planted failure
    assert check_file(folded, 50)["length"] == len("one two three four")
    assert check_file(block, 50)["length"] == len("alpha beta gamma")
    assert check_file(quoted, 50)["length"] == len('say "hi" now')
    assert rc([nodesc]) == 1 and check_file(nodesc, 50)["status"] == "ERROR"
    assert rc([nofront]) == 1 and check_file(nofront, 50)["status"] == "ERROR"
    assert check_file(badname, 50)["status"] == "ERROR" and check_file(angle, 50)["status"] == "ERROR"
    assert check_file(ok1024, 50)["status"] == "CLOSE" and check_file(folded, 50)["status"] == "OK"
    assert rc([os.path.join(d, "missing")]) == 2
    assert rc([os.path.join(d, "a")]) == 0                       # folder form
    assert rc([], root=tempfile.mkdtemp()) == 2                  # repo without skills
    import shutil
    shutil.rmtree(d, ignore_errors=True)
    print("self-test OK: 1024 passes, 1025 is OVER; folded, block and quoted descriptions counted unwrapped; "
          "missing description, no frontmatter, bad name and angle brackets are ERROR; missing path exits 2")


def main(argv):
    if "--self-test" in argv:
        self_test()
        return 0
    if "-h" in argv or "--help" in argv:
        print(__doc__.strip())
        return 2
    warn = int(os.environ.get("SKILL_WARN_MARGIN", "50"))
    paths, i = [], 0
    while i < len(argv):
        a = argv[i]
        if a == "--warn-margin":
            if i + 1 >= len(argv):
                print("check_skill_metadata: --warn-margin needs a number", file=sys.stderr)
                return 2
            warn = int(argv[i + 1])
            i += 2
            continue
        if a == "--quiet":
            i += 1
            continue
        if a.startswith("-"):
            print(f"check_skill_metadata: unknown option {a}", file=sys.stderr)
            return 2
        paths.append(a)
        i += 1
    return run(paths, warn, "--quiet" in argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
