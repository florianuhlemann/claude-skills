#!/usr/bin/env python3
# Copy of pcb-audit/scripts/lint_stale_values.py (pcb-audit 1.0.0); keep identical.
"""Fail if any 'Previous values' entry from docs/key-values.md still occurs
in the project's documentation or schematic text.

Usage: lint_stale_values.py <project-dir> [--also <extra-regex>]... [--claims]
       lint_stale_values.py --self-test

--claims: instead of the stale check, list every documentation sentence
that states a protection, distance, direction or coverage ("covers",
"protects", ">= x mm", "within", "shortens", "independent of", "never",
"cannot") with file:line, for the claims pass before a tag — each one is
traced to a calculation (C-nn) or a measurement, or rewritten.

key-values.md table columns: Key | Current value | Previous values | Where used | Calc
Previous values are split on ';' or ','. Short/ambiguous tokens (< 3 chars)
are skipped. CHANGELOG.md, docs/retrospective.md, docs/history/, docs/audits/
(reports describe one revision and stay as written) and lines that quote history
("was", "until rev", "→", "(history)", "rev 0.x") are exempt. "(history)" in a
heading exempts that whole section, e.g. a calculation kept because its value
failed. Add --also to grep extra patterns (e.g. an old revision string).
"""
import re
import sys
from pathlib import Path

SCAN_GLOBS = ["docs/**/*.md", "production/**/*.md", "README.md",
              "hardware/**/*.kicad_sch", "hardware/**/*.kicad_pcb"]
# CHANGELOG.md and the retrospective keep superseded values on purpose.
SKIP_FILES = {"CHANGELOG.md", "docs/retrospective.md", "docs/key-values.md"}
SKIP_DIRS = ("docs/history/", "docs/audits/")   # logs and reports keep superseded values on purpose
# Lines that deliberately quote history are exempt.
HISTORY = re.compile(r"\b(was|were|until rev|previously|superseded|history)\b|→|\(history\)|\brev 0\.\d", re.I)
HEADING = re.compile(r"^(#{1,6})\s")


def current_lines(text):
    """(number, line) without lines that quote history and without sections headed "(history)"."""
    depth = 0                                 # heading level of the history section we are in, 0 = none
    for n, line in enumerate(text.splitlines(), 1):
        h = HEADING.match(line)
        if h and (not depth or len(h.group(1)) <= depth):
            depth = len(h.group(1)) if "(history)" in line.lower() else 0
        if not depth and not HISTORY.search(line):
            yield n, line


def previous_values(kv_path: Path):
    toks = []
    for line in kv_path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 3 or cells[0].lower() in ("key", "---") or set(cells[0]) <= {"-"}:
            continue
        for v in re.split(r"[;,]", cells[2]):
            v = v.strip()
            if len(v) >= 3 and v not in ("—", "-", "n/a"):
                toks.append((cells[0], v))
    return toks


CLAIMS = re.compile(r"\b(covers?|protects?|prevents?|guarantees?|ensures?|independent of|never|cannot|"
                    r"always|within|at least|shortens?|lengthens?|increases?|decreases?|no (?:risk|effect))\b"
                    r"|[≥≤<>]\s*\d|\d+(?:\.\d+)?\s*mm\b", re.I)


def claims(proj: Path):
    n = 0
    for g in ("docs/**/*.md", "production/**/*.md", "README.md"):
        for f in sorted(proj.glob(g)):
            rel = f.relative_to(proj).as_posix()
            if rel in SKIP_FILES or rel.startswith(SKIP_DIRS) or f.name == "retrospective.md":
                continue
            for i, line in enumerate(f.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                if line.startswith("|") or line.startswith("#") or len(line) < 25:
                    continue
                if CLAIMS.search(line) and not re.search(r"\bC-\d+\b|measured|see key-values", line):
                    print(f"{f.relative_to(proj)}:{i}: {line.strip()[:140]}")
                    n += 1
    print(f"\n{n} untraced claim(s): add a C-nn reference, 'measured …', or rewrite")
    return 0


def self_test():
    import contextlib
    import io
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        proj = Path(d)

        def put(rel, text):
            (proj / rel).parent.mkdir(parents=True, exist_ok=True)
            (proj / rel).write_text(text, encoding="utf-8")

        def go(*args):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                code = main([d, *args])
            return code, out.getvalue()
        assert go()[0] == 1                                                      # no key-values.md is no pass
        put("docs/key-values.md", "| Key | Current value | Previous values |\n|---|---|---|\n| R7 | 1.2 kOhm | 1.0 kOhm |\n")
        put("docs/audits/gate3-2026-01-02.md", "R7 is 1.0 kOhm, should be 1.2 kOhm\n")
        put("docs/history/log.md", "R7 = 1.0 kOhm\n")
        put("docs/calculations.md", "### C-01 first try (history)\nR7 = 1.0 kOhm fails\n#### corner\n1.0 kOhm\n"
            "### C-02 now\nR7 = 1.2 kOhm\n1.0 kOhm (history)\nraised 1.0 kOhm → 1.2 kOhm\n")
        assert go() == (0, "stale-value lint: clean\n"), go()
        put("docs/calculations.md", "### C-01 (history)\n1.0 kOhm\n### C-02 now\nR7 = 1.0 kOhm\n")     # planted
        code, out = go()
        assert code == 1 and "docs/calculations.md:4:" in out and out.count("stale '") == 1, out
        put("README.md", "revision B2 of the board\n")
        assert "README.md:1" in go("--also", "B2")[1]                               # planted
        put("docs/audits/gate4-2026-01-02.md", "The capacitor is always within 2 mm of its pin.\n")
        put("docs/design-notes.md", "The capacitor is always within 2 mm of its pin.\n")
        out = go("--claims")[1]
        assert "design-notes.md:1" in out and "audits" not in out, out
    print("self-test OK: a stale value is caught; audit reports, history folders, lines and sections are exempt; "
          "--also and --claims work; a missing key-values.md fails")


def main(argv):
    if "--self-test" in argv:
        self_test(); return 0
    if not argv:
        print(__doc__); return 2
    proj = Path(argv[0]); extra = []
    if "--claims" in argv:
        return claims(proj)
    i = 1
    while i < len(argv):
        if argv[i] == "--also" and i + 1 < len(argv):
            extra.append(("--also", argv[i + 1])); i += 2
        else:
            i += 1
    kv = proj / "docs" / "key-values.md"
    if not kv.exists():
        print("no docs/key-values.md — create it (see doc-templates.md)"); return 1
    pats = [(k, re.compile(re.escape(v))) for k, v in previous_values(kv)]
    pats += [(k, re.compile(v)) for k, v in extra]
    hits = 0
    for g in SCAN_GLOBS:
        for f in proj.glob(g):
            rel = f.relative_to(proj).as_posix()
            if f == kv or rel in SKIP_FILES or rel.startswith(SKIP_DIRS):
                continue
            try:
                text = f.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            for n, line in current_lines(text):
                for key, pat in pats:
                    if pat.search(line):
                        print(f"{f.relative_to(proj)}:{n}: stale '{pat.pattern}' ({key}): {line.strip()[:120]}")
                        hits += 1
    if hits:
        print(f"\n{hits} stale value occurrence(s) — fix or move the value out of 'Previous values'")
        return 1
    print("stale-value lint: clean")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
