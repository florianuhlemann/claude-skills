#!/usr/bin/env python3
# Copy of pcb-design/scripts/jlc_search.py (pcb-design 1.0.0); keep identical.
"""Search JLC's parts library live, and filter by what only the detail record knows (height, temperature, ...).

  python3 -I scripts/jlc_search.py "<keyword or Cxxxxx>" ["<keyword>" ...] [-n 10 | --all]
        [--basic] [--economic] [--min-stock N] [--category REGEX] [--qty N] [--json]
        [--detail] [--where "Height<=12.5"] [--where "Operating Temperature=-40..85"] [--unknown] [--datasheet DIR]
  python3 -I scripts/jlc_search.py --dump-basic docs/evidence/jlc-basic-preferred.tsv
  python3 -I scripts/jlc_search.py --self-test

-n is the number of hits read per keyword; --all reads every page. A C-number returns exactly that part, or none.
--qty N (default 1): the printed price is the one per piece when N pieces are bought, shown as "$4.2363 @1"; --json
carries it as unitPrice with priceQty.
--category filters on JLC's category name. A keyword misses parts ("tactile switch" finds no Basic one, the
category is "Tactile Switches"): --dump-basic writes every Basic and Preferred part for a local lookup by category.
--detail reads each part's detail record, 6 at a time (about 10 parts/s). The search list leaves out the height of
most parts, the detail record has it; with --detail every attribute is printed. --where (implies --detail, repeatable, all must hold) compares an attribute:
  Name<=x, Name>=x   every number in the value ("0.4mm~1mm" must hold at both ends)
  Name=a..b          the value's range covers a..b (temperature)
  Name~regex         text
Names are JLC's English attribute names, any case (Height, Width, Length, Number of Ports, ...); the numbers are
compared in the unit JLC shows. A part WITHOUT a value for the field is neither accepted nor rejected: it is
counted, and --unknown lists it. "No such part exists" is only as good as that count and the "read N of M" line.
--datasheet saves the PDF through the signed URL; anything that is not %PDF is refused and the exit code is 1.
Exit 0, 1 when the API, a detail record or a data sheet failed, 2 on usage or a field no candidate has.
Undocumented endpoints: they may change or rate-limit; then search jlcpcb.com/parts by hand and record the date.
"""
import argparse
import collections
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

URL = "https://jlcpcb.com/api/overseas-pcb-order/v1/shoppingCart/smtGood/selectSmtComponentList"
DETAIL = "https://cart.jlcpcb.com/shoppingCart/smtGood/getComponentDetail?componentCode="
JOBS, PAGE = 6, 100                       # parallel requests; JLC returns nothing for a page size above 100
# componentProductType, compared with the "Assembly type" on the part pages on 2026-12-24:
# 0 = Economic and Standard (C41411351, C499918), 2 = Standard only (C45223). 1 was seen as economic earlier.
ASSEMBLY = {0: "eco+std", 1: "eco", 2: "STD-ONLY"}


def fetch(url, body=None, timeout=40):
    """Bytes of a URL, three attempts. The self-test replaces this function."""
    head = {"User-Agent": "Mozilla/5.0", **({"Content-Type": "application/json"} if body else {})}
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=body, headers=head), timeout=timeout) as r:
                return r.read()
        except Exception:                 # network or HTTP error: retry, then let the caller report it
            if attempt == 2:
                raise
            time.sleep(1 + attempt)


def category(p):
    if p.get("componentLibraryType") == "base":
        return "Basic"
    return "Preferred" if p.get("preferredComponentFlag") else "Extended"


def assembly(p):
    t = p.get("componentProductType")
    return ASSEMBLY.get(t, f"type={t}?")


def price(p, qty):
    for t in p.get("componentPrices") or p.get("prices") or []:
        if t["startNumber"] <= qty and (t["endNumber"] == -1 or qty <= t["endNumber"]):
            return t["productPrice"]
    return None


def pages(keyword, n, **filters):
    """Up to n hits (None = all) and the total JLC reports."""
    rows, total, page = {}, 0, 1
    size = PAGE if n is None else min(PAGE, n)
    while n is None or len(rows) < n:
        q = {"keyword": keyword, "currentPage": page, "pageSize": size, **filters}
        data = json.loads(fetch(URL, json.dumps(q).encode())).get("data")
        if data is None:
            raise ValueError("JLC answered without data")
        info = data.get("componentPageInfo") or {}
        got = info.get("list") or []
        total = max(total, info.get("total") or 0)
        rows.update((p["componentCode"], p) for p in got)
        if len(got) < size:
            break
        page += 1
    return list(rows.values())[:n], total


def exact(code):
    """The list record with exactly this C-number, or None; JLC's keyword search also matches parts of it (C258 finds UCC2580)."""
    for n in (5, PAGE):
        p = next((p for p in pages(code, n)[0] if p["componentCode"] == code), None)
        if p:
            return p
    return None


def categories(keyword):
    """Category names under which JLC lists the single words of a keyword that found nothing."""
    names = collections.Counter()
    words = keyword.split()
    for word in [w for w in words if len(w) > 2][:4] or words:
        names.update({p.get("componentTypeEn") or "?" for p in pages(word, PAGE)[0]})
    return [k for k, _ in names.most_common(8)]


def detail(code):
    """Detail record; its attributes as {name: value} under 'attr'."""
    d = json.loads(fetch(DETAIL + urllib.parse.quote(code))).get("data")
    if not d:
        raise ValueError("no detail record")
    d["attr"] = {a["attribute_name_en"]: a["attribute_value_name"] for a in d.get("attributes") or []
                 if a.get("attribute_name_en") and (a.get("attribute_value_name") or "-").strip() not in ("-", "")}
    return d


def details(codes):
    """{code: record or None} with JOBS requests at a time."""
    def one(c):
        try:
            return detail(c)
        except Exception:                 # reported as "could not be read"
            return None
    with ThreadPoolExecutor(JOBS) as ex:
        return dict(zip(codes, ex.map(one, codes)))


def lookup(codes):
    """{code: list record with xrayFlag and attr, or None when JLC does not know the number}; raises when the API fails."""
    def one(c):
        p = exact(c)
        d = detail(c) if p else {}
        return {**p, "xrayFlag": d.get("xrayFlag"), "attr": d["attr"]} if p else None
    with ThreadPoolExecutor(JOBS) as ex:
        return dict(zip(codes, ex.map(one, codes)))


def condition(text):
    """'Height<=12.5' -> (name, operator, operand)."""
    m = re.match(r"^\s*([^<>=~]+?)\s*(<=|>=|=|~)\s*(.+?)\s*$", text)
    if not m:
        raise ValueError(f"--where '{text}': use Name<=x, Name>=x, Name=a..b or Name~regex")
    name, op, val = m.groups()
    if op == "~":
        return name, op, re.compile(val, re.I)
    if op == "=":
        r = re.match(r"^(-?[\d.]+)\.\.\+?(-?[\d.]+)$", val)
        if not r:
            raise ValueError(f"--where '{text}': '=' needs a range a..b")
        return name, op, (float(r.group(1)), float(r.group(2)))
    return name, op, float(val)


def value_for(attr, name):
    return next((v for k, v in attr.items() if k.lower() == name.lower()), None)


def numbers(text):
    return [float(x) for x in re.findall(r"(?<![\d.])[-+]?\d+(?:\.\d+)?", text.replace("−", "-"))]


def temperature(attr):
    """(min, max, kind) of the operating range in a detail record, or None. kind: "Tj" = junction, "X5R" = from the
    dielectric's EIA code, "?" = JLC does not say whether ambient, case or junction."""
    for name, value in attr.items():
        n = numbers(value.split("@")[0])
        if re.fullmatch(r"operating (junction )?temperature( range)?", name.strip(), re.I) and len(n) == 2 and n[0] < n[1]:
            return n[0], n[1], "Tj" if re.search(r"junction|\(T?J\)", name + value, re.I) else "?"
    code = re.fullmatch(r"([XYZ])([5-8])[PRSTUV]", (value_for(attr, "Temperature Coefficient") or "").strip().upper())
    if code:
        return {"X": -55.0, "Y": -30.0, "Z": 10.0}[code[1]], {"5": 85.0, "6": 105.0, "7": 125.0, "8": 150.0}[code[2]], code[0]
    return None


def holds(value, op, want):
    """True / False, or None when the value has no number to compare."""
    if op == "~":
        return bool(want.search(value))
    n = numbers(value)
    if not n:
        return None
    if op == "=":
        return min(n) <= want[0] and max(n) >= want[1]
    return max(n) <= want if op == "<=" else min(n) >= want


def split(rows, conds):
    """Rows that hold, and rows with no value for a field (unless another field already rejects them)."""
    ok, unknown = [], []
    for p in rows:
        res = [holds(v, op, want) if (v := value_for(p["attr"], name)) is not None else None for name, op, want in conds]
        if False in res:
            continue
        (unknown if None in res else ok).append(p)
    return ok, unknown


def datasheet(p, folder):
    """Save the PDF, return its path; ValueError when there is none or the answer is not a PDF."""
    try:
        urls = [detail(p["componentCode"]).get("dataManualFileAccessIdUrl")]
    except Exception:                     # the list record has a signed URL too
        urls = []
    urls += [p.get("dataManualFileAccessIdUrl"), p.get("dataManualUrl")]
    why = "no data sheet URL in JLC's record, fetch it from the maker"
    for url in filter(None, urls):
        try:
            data = fetch(url, timeout=90)
        except Exception as e:            # try the next URL
            why = type(e).__name__
            continue
        if data[:1024].lstrip().startswith(b"%PDF"):
            brand = re.sub(r"[^A-Za-z0-9]+", "", p.get("componentBrandEn") or "")[:20]
            mpn = re.sub(r"[^A-Za-z0-9._-]+", "_", p.get("componentModelEn") or p["componentCode"])
            os.makedirs(folder, exist_ok=True)
            dst = os.path.join(folder, f"{brand}_{mpn}.pdf")
            with open(dst, "wb") as f:
                f.write(data)
            return dst
        why = f"the answer is not a PDF (starts with {data[:15]!r})"
    raise ValueError(why)


def dump_basic(path, qty):
    rows = {}
    for flt in ({"componentLibraryType": "base"}, {"preferredComponentFlag": True}):
        got, total = pages("", None, **flt)
        if len(got) < total:
            raise ValueError(f"only {len(got)} of {total} parts read for {flt}")
        rows.update((p["componentCode"], p) for p in got)
    cols = ("componentTypeEn", "componentCode", "componentBrandEn", "componentModelEn", "componentSpecificationEn", "describe")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\t".join(("category", "LCSC", "brand", "MPN", "package", "description", "library", "assembly", "stock", f"price@{qty}")) + "\n")
        for p in sorted(rows.values(), key=lambda p: (p.get("componentTypeEn") or "", p["componentCode"])):
            f.write("\t".join(re.sub(r"\s+", " ", str(x if x is not None else "")) for x in
                              [p.get(c) for c in cols] + [category(p), assembly(p), p.get("stockCount"), price(p, qty)]) + "\n")
    return len(rows)


def line(p, conds, everything, qty):
    each = price(p, qty)
    extra = "  ".join(f"{name}: {value_for(p['attr'], name) or 'NO VALUE'}" for name, _, _ in conds)
    if everything:
        extra = "; ".join(f"{k}: {v}" for k, v in sorted(p["attr"].items()))
    return (f'{p["componentCode"]:>10}  {category(p):9}  {assembly(p):8}  stock {p.get("stockCount") or 0:>8}  '
            f'{"no price" if each is None else f"${each:.4f}"} @{qty}  {(p.get("componentBrandEn") or "")[:16]:16}  {p.get("componentModelEn") or "":28}  '
            f'{(p.get("componentSpecificationEn") or "")[:18]:18}  {extra or (p.get("describe") or "")[:80]}')


def main(argv):
    if "--self-test" in argv:
        return self_test()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("keyword", nargs="*")
    ap.add_argument("-n", type=int, default=10, help="hits read per keyword (default 10)")
    ap.add_argument("--all", action="store_true", help="read every page")
    ap.add_argument("--basic", action="store_true", help="only Basic/Preferred")
    ap.add_argument("--economic", action="store_true", help="drop Standard-only parts")
    ap.add_argument("--min-stock", type=int, default=0, metavar="N")
    ap.add_argument("--category", metavar="REGEX")
    ap.add_argument("--qty", type=int, default=1, metavar="N", help="pieces the printed price is for (default 1)")
    ap.add_argument("--detail", action="store_true", help="read the detail records")
    ap.add_argument("--where", action="append", default=[], metavar="COND")
    ap.add_argument("--unknown", action="store_true", help="also list the parts without a value for a --where field")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--datasheet", metavar="DIR")
    ap.add_argument("--dump-basic", metavar="FILE")
    a = ap.parse_args(argv)
    try:
        conds = [condition(w) for w in a.where]
        cat = re.compile(a.category or "", re.I)
    except (ValueError, re.error) as e:
        ap.error(str(e))
    if bool(a.keyword) == bool(a.dump_basic) or a.n < 1 or a.qty < 1:
        ap.error("give keywords (-n and --qty at least 1), or --dump-basic FILE")
    note = (lambda *x: print(*x, file=sys.stderr)) if a.json else print
    try:
        if a.dump_basic:
            print(f"{dump_basic(a.dump_basic, a.qty)} Basic and Preferred parts -> {a.dump_basic}")
            return 0
        rows = {}
        for kw in a.keyword:
            if re.fullmatch(r"C\d+", kw.strip(), re.I):
                p = exact(kw.strip().upper())
                note(f"{kw}: exactly this number, " + ("1 part" if p else "JLC does not know it"))
                rows.update({p["componentCode"]: p} if p else {})
                continue
            got, total = pages(kw, None if a.all else a.n, **({"stockFlag": True} if a.min_stock > 0 else {}))
            note(f"{kw}: read {len(got)} of {total} parts JLC lists" + (" in stock" if a.min_stock > 0 else ""))
            if not total:
                names = categories(kw)
                note("  0 is no proof: JLC matches words of its own text. Search by category: one general word with --all --category REGEX"
                     + (f" (words of yours occur in: {'; '.join(names)})" if names else "") + ", or --dump-basic for the category names")
            rows.update((p["componentCode"], p) for p in got)
    except Exception as e:                # network, HTTP or a changed endpoint
        print(f"JLC API failed ({e}). Search jlcpcb.com/parts by hand and record category, assembly type, stock and "
              f"the date in the symbol fields.", file=sys.stderr)
        return 1
    rows = [p for p in rows.values() if (p.get("stockCount") or 0) >= a.min_stock and cat.search(p.get("componentTypeEn") or "")
            and not (a.basic and category(p) == "Extended") and not (a.economic and assembly(p) == "STD-ONLY")]
    failed, unknown = 0, []
    if a.detail or conds:
        print(f"reading {len(rows)} detail records, about {len(rows) / 10:.0f} s", file=sys.stderr)
        recs = details([p["componentCode"] for p in rows])
        failed = sum(r is None for r in recs.values())
        rows = [{**p, "attr": recs[p["componentCode"]]["attr"], "xrayFlag": recs[p["componentCode"]].get("xrayFlag")}
                for p in rows if recs[p["componentCode"]]]
        note(f"{len(rows)} detail records read, {failed} could not be read")
        seen = {k.lower() for p in rows for k in p["attr"]}
        for name, _, _ in conds:
            if rows and name.lower() not in seen:
                print(f"no candidate has a field '{name}'. Fields: {', '.join(sorted(seen)) or 'none'}", file=sys.stderr)
                return 2
            with_value = [v for p in rows if (v := value_for(p["attr"], name)) is not None]
            units = sorted({u for v in with_value for u in re.findall(r"(?<=\d)\s*(inch|in|mil|[mµun]?m)\b", v)})
            note(f"{name}: {len(with_value)} with a value, {len(rows) - len(with_value)} with NO value (not judged)"
                 + (f"; MIXED UNITS {', '.join(units)}, check by eye" if len(units) > 1 else ""))
        if conds:
            total = len(rows)
            rows, unknown = split(rows, conds)
            note(f"{len(rows)} of {total} meet {' and '.join(a.where)}; {len(unknown)} stay open for want of a value"
                 + ("" if a.unknown or not unknown else " (--unknown lists them)"))
            rows.sort(key=lambda p: (numbers(value_for(p["attr"], conds[0][0])) or [0], p["componentCode"]))
    if a.json:
        rows = [{**p, "unitPrice": price(p, a.qty), "priceQty": a.qty} for p in rows]
        json.dump({"parts": rows, "no_value": [p["componentCode"] for p in unknown], "not_read": failed}
                  if conds else rows, sys.stdout, indent=1, ensure_ascii=False)
    else:
        for p in rows + (unknown if a.unknown else []):
            print(line(p, conds, a.detail, a.qty))
        if not rows:
            print("no part left")
    for p in rows if a.datasheet else []:
        try:
            note(f"{p['componentCode']}: data sheet -> {datasheet(p, a.datasheet)}")
        except ValueError as e:
            failed += 1
            print(f"{p['componentCode']}: NO DATA SHEET: {e}", file=sys.stderr)
    return 1 if failed else 0


def self_test():
    import contextlib
    import io
    import tempfile
    global fetch
    jack = "Ethernet Connectors"
    db = {f"C{i}": dict(componentCode=f"C{i}", componentLibraryType=lib, preferredComponentFlag=pref, componentProductType=t,
                        stockCount=stock, componentTypeEn=typ, componentModelEn=f"M{i}", componentBrandEn="ACME",
                        componentPrices=[dict(startNumber=1, endNumber=9, productPrice=2.0), dict(startNumber=10, endNumber=-1, productPrice=1.0)])
          for i, lib, pref, t, stock, typ in ((1, "expand", False, 0, 50, jack), (2, "expand", False, 2, 50, jack), (3, "base", False, 0, 50, "Tactile Switches"),
                                              (4, "expand", True, 0, 50, jack), (5, "expand", False, 1, 0, jack), (6, "expand", False, 0, 50, jack), (7, "expand", False, 0, 50, jack))}
    at = {"C1": {"Height": "11.6mm", "Operating Temperature": "0℃~+70℃"}, "C2": {"Height": "11mm"}, "C4": {"Height": "13.4mm"}, "C5": {"Height": "5mm"},
          "C6": {"Width": "9mm", "Height": "-"}, "C7": {"height": "12.5mm", "Operating Temperature": "-40℃~+85℃"}}
    pdf = {"C1": b"%PDF-1.7 x", "C4": b"<html>login</html>"}
    bad = set()

    def stub(url, body=None, timeout=0):
        if body:
            q = json.loads(body)
            if q["pageSize"] > PAGE:
                return b'{"data": {"componentPageInfo": null}}'
            hit = [p for p in db.values() if (not q.get("stockFlag") or p["stockCount"]) and q.get("componentLibraryType", p["componentLibraryType"]) == p["componentLibraryType"]
                   and (not q.get("preferredComponentFlag") or p["preferredComponentFlag"]) and (q["keyword"] in ("", "jack") or q["keyword"] in p["componentCode"])]
            i = (q["currentPage"] - 1) * q["pageSize"]
            return json.dumps({"data": {"componentPageInfo": {"total": len(hit), "list": hit[i:i + q["pageSize"]]}}}).encode()
        code = url.rsplit("=", 1)[-1] if url.startswith(DETAIL) else None
        if code in bad:
            raise OSError("planted")
        if code:
            return json.dumps({"data": {"attributes": [{"attribute_name_en": k, "attribute_value_name": v} for k, v in at.get(code, {}).items()],
                                        "dataManualFileAccessIdUrl": f"pdf:{code}" if code in pdf else None}}).encode()
        return pdf[url[4:]]

    def run(*argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = main(list(argv))
            except SystemExit as e:
                rc = e.code
        return rc, out.getvalue() + err.getvalue()

    real, fetch = fetch, stub
    page = globals()["PAGE"]
    try:
        assert [assembly({"componentProductType": t}) for t in (0, 1, 2, 9)] == ["eco+std", "eco", "STD-ONLY", "type=9?"]
        assert holds("0.4mm~1mm", "<=", 0.5) is False and holds("abc", "<=", 1) is None and numbers("-40℃~+85℃") == [-40, 85]
        assert temperature({"Operating Temperature": "-40℃~+125℃@(TJ)"}) == (-40, 125, "Tj") and temperature(at["C1"]) == (0, 70, "?")
        assert temperature({"Operating Junction Temperature Range": "-55℃~+150℃"})[2] == "Tj" and temperature({"Temperature Coefficient": "X5R"}) == (-55, 85, "X5R")
        assert all(temperature(x) is None for x in ({}, {"Temperature Coefficient": "C0G"}, {"Operating Temperature": "+85℃"}, {"Color Temperature": "4000K~6000K"}))
        globals()["PAGE"] = 2                                     # paging: 7 parts in pages of 2
        assert len(pages("jack", None)[0]) == 7 and len(pages("jack", 3)[0]) == 3
        globals()["PAGE"] = page
        rc, t = run("jack", "-n", "3")
        assert rc == 0 and "read 3 of 7" in t                     # an incomplete search says so
        rc, t = run("jack", "C3", "--all", "--economic", "--min-stock", "1", "--category", "ethernet")
        assert rc == 0 and all(c in t for c in ("C1 ", "C4 ", "C6 ")) and not any(c in t for c in ("C2 ", "C3 ", "C5 ")), t
        assert "$2.0000 @1 " in run("C1")[1] and "$1.0000 @10 " in run("C1", "--qty", "10")[1] and run("C1", "--qty", "0")[0] == 2
        assert '"unitPrice": 2.0' in run("C1", "--json", "--qty", "9")[1] and '"priceQty": 9' in run("C1", "--json", "--qty", "9")[1]
        db["C12"] = {**db["C1"], "componentCode": "C12"}           # a number that contains another one
        rc, t = run("C1")
        assert rc == 0 and "exactly this number" in t and "C12 " not in t and "C1 " in t, t
        assert "does not know it" in run("C99")[1] and [*lookup(["C1"])] == ["C1"]
        with tempfile.TemporaryDirectory() as d:
            assert run("C1", "--datasheet", d)[0] == 0 and len(os.listdir(d)) == 1
        del db["C12"]
        rc, t = run("rf jack", "--all")
        assert "read 0 of 0" in t and "Search by category" in t and jack in t, t
        rc, t = run("jack", "--all", "--basic")
        assert "C3 " in t and "C4 " in t and "C1 " not in t
        rc, t = run("jack", "--all", "--where", "HEIGHT<=12.5", "--unknown")
        assert rc == 0 and "5 with a value, 2 with NO value" in t and "4 of 7 meet" in t, t
        assert "C4 " not in t and t.index("C5 ") < t.index("C1 ") < t.index("C7 ") < t.index("C6 "), t   # by height, unknown last
        rc, t = run("jack", "--all", "--where", "Operating Temperature=-40..85")
        assert "1 of 7 meet" in t and "C7 " in t
        got = lookup(["C1", "C99"])
        assert got["C1"]["stockCount"] == 50 and "xrayFlag" in got["C1"] and got["C1"]["attr"] == at["C1"] and got["C99"] is None
        assert run("jack", "--where", "Hieght<=12")[0] == 2       # a misspelt field must not pass as "none found"
        assert run("jack", "--where", "Height<12")[0] == 2 and run()[0] == 2
        bad.add("C1")
        rc, t = run("jack", "--all", "--detail")
        assert rc == 1 and "1 could not be read" in t
        bad.clear()
        with tempfile.TemporaryDirectory() as d:
            assert run("C1", "--datasheet", d)[0] == 0 and os.listdir(d) == ["ACME_M1.pdf"]
            for c in ("C4", "C2"):                                # an HTML page, no URL at all
                rc, t = run(c, "--datasheet", d)
                assert rc == 1 and "NO DATA SHEET" in t and len(os.listdir(d)) == 1, t
            f = os.path.join(d, "b.tsv")
            assert run("--dump-basic", f)[0] == 0 and [x.split("\t")[1] for x in open(f, encoding="utf-8")] == ["LCSC", "C4", "C3"]

        def broken(url, body=None, timeout=0):
            return b'{"code": 500, "data": null}'
        fetch = broken
        assert run("jack")[0] == 1                                # an error answer is not "no part"
    finally:
        fetch = real
        globals()["PAGE"] = page
    print("self-test OK: a C-number gives exactly that part, 0 of 0 names categories, assembly types, paging and 'read N of M', category/stock/economic/Basic filters, price for the stated quantity, attribute filter with "
          "parts without a value counted, operating range (junction and dielectric code named, else none), misspelt field refused, failed record and failed API exit 1, HTML instead of a PDF refused")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
