#!/usr/bin/env python3
"""Download the galaxy-cluster catalogues for the sky map (SZ and X-ray surveys, brightest cluster galaxies) from VizieR (CDS).

    python scripts/fetch_clusters.py dso/                    # all catalogues -> dso/clusters.csv
    python scripts/fetch_clusters.py dso/ --only PSZ2 ACT    # some of them
    python scripts/fetch_clusters.py dso/ --csv ACT=act.csv PSZ2=psz2.csv    # tables you downloaded yourself (VizieR web form, TOPCAT) if the service is unreachable
    python scripts/fetch_clusters.py dso/ --via tap          # VizieR's TAP service instead of the web interface (default: web)
    python scripts/fetch_clusters.py dso/ --list             # which tables and columns VizieR has for each catalogue (and what this script would use)
    python scripts/fetch_clusters.py dso/ --print-queries    # the ADQL, e.g. to paste into TOPCAT
Then    python scripts/make_tiling.py ... --dso-extra dso/   (merges clusters.csv into skyextra.json: layer "SZ / X-ray clusters", "Brightest cluster galaxies")

Catalogues (VizieR identifiers):
    SPT-SZ    J/ApJS/216/27   Bleem+ 2015, SPT-SZ 2500 deg2             SPTpol  J/AJ/159/110   Huang+ 2020, SPTpol 100d
    SPT-ECS   J/ApJS/247/25   Bleem+ 2020, SPTpol Extended Cluster Survey
    PSZ2      J/A+A/594/A27   Planck 2015 SZ catalogue                  ACT     J/ApJS/253/3   Hilton+ 2021, ACT DR5
    MCXC      J/A+A/534/A109  Piffaretti+ 2011 (also marks the MACS clusters that it contains)
    MACS      (from MCXC)     no complete MACS catalogue exists; the MACS clusters that MCXC contains (Ebeling+ 2007, 2010 and others) are used
    eRASS1    J/A+A/685/A106  Bulbul+ 2024, eROSITA clusters and groups (western Galactic hemisphere)
    BCG       J/ApJ/797/82    Lauer+ 2014, brightest cluster galaxies (433 in Abell clusters, z <= 0.08)

Output : dso/clusters.csv   cat, name, ra, dec, z, m500      (ra, dec in degrees; m500 in 1e14 solar masses; empty = unknown)

The tables and columns of the catalogues were not available to the author when this was written: the script asks VizieR's TAP service for the
columns of each catalogue, picks the table that has most of (name, RA, Dec, z, M500) and matches the column names case-insensitively against
the usual spellings. A catalogue that cannot be read is reported and skipped; the rest is kept. With --list you see exactly what it found, and
SPECS below is where to correct a table or column name. Masses are M500 as published (calibrations differ between surveys; where a cluster is in
several, the first of SPT, ACT, Planck, MCXC, eRASS1 is used). Values above 1e6 are taken to be in solar masses and divided by 1e14."""
import argparse
import csv
import io
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

TAP = ["https://tapvizier.cds.unistra.fr/TAPVizieR/tap/sync"]            # --tap URL replaces it (a mirror, or a proxy)

# per catalogue: VizieR identifier, a regex of the preferred table (else the table with most matching columns), and overrides of the column guesses
SPECS = {
    "SPT-SZ": dict(cat="J/ApJS/216/27", prefer=r"table4$"),
    "SPTpol": dict(cat="J/AJ/159/110", prefer=r"table"),
    "SPT-ECS": dict(cat="J/ApJS/247/25", prefer=r"/cand$"),
    "PSZ2": dict(cat="J/A+A/594/A27", prefer=r"/psz2$"),
    "ACT": dict(cat="J/ApJS/253/3", prefer=r"/clusters$"),
    "MCXC": dict(cat="J/A+A/534/A109", prefer=r"/mcxc$"),
    "MACS": dict(cat=None, derived="MCXC"),                      # not published as a catalogue (Piffaretti+ 2011, sect. 2.1.5): the MACS clusters are taken from MCXC
    "eRASS1": dict(cat="J/A+A/685/A106", prefer=r"."),
    "BCG": dict(cat="J/ApJ/797/82", prefer=r"table1$"),
}
GUESS = {                                                    # lower-case column names, best first
    "name": ["name", "spt-cl", "sptcl", "act-cl", "cluster", "id", "source", "target", "simbad", "mcxc", "_name"],
    "ra": ["raj2000", "_raj2000", "ra_icrs", "raicrs", "radeg", "ra_deg", "ra", "_ra"],
    "dec": ["dej2000", "_dej2000", "de_icrs", "deicrs", "dedeg", "dec_deg", "dec", "de", "_de"],
    "z": ["z", "zbest", "z_best", "redshift", "zcl", "zspec", "z_cl", "zlambda", "z_lambda"],
    "m500": ["m500", "m500c", "m500ccal", "m500cal", "mszc", "msz", "m500sz", "m_500", "mass", "m500_ob"],
}
ALT = ["aname", "altname", "alt_name", "othername", "simbad", "alias", "names", "othernames"]     # other names of a cluster (MCXC marks the MACS clusters there)


TIMEOUT = 60                                                 # seconds per request (--timeout)
VERBOSE = True


def say(msg):
    if VERBOSE:
        print(msg, file=sys.stderr, flush=True)


def get(url, data=None, tries=2, timeout=None):
    err = None
    timeout = timeout or TIMEOUT
    for k in range(tries):
        say(f"  {url if data is None else url.split('/')[2]}: request{' (retry)' if k else ''}, waiting up to {timeout} s ...")
        try:
            req = urllib.request.Request(url, data=data, headers={"User-Agent": "Mozilla/5.0 (compatible; euzoom-fetch-clusters)", "Accept": "*/*"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            body = (e.read() or b"").decode("utf-8", "replace")
            m = re.search(r"<title>(.*?)</title>", body, re.S)
            err = f"HTTP {e.code}: " + (m.group(1).strip() if m else body[:300])
            if e.code == 400:
                break
        except Exception as e:
            err = str(e)
        say(f"  failed: {err[:200]}")
        time.sleep(2 * (k + 1))
    raise RuntimeError(err)


def tap(adql):
    body = urllib.parse.urlencode({"REQUEST": "doQuery", "LANG": "ADQL", "FORMAT": "csv", "MAXREC": "300000", "QUERY": adql}).encode()
    last = None
    for url in TAP:
        try:
            return get(url, body)
        except RuntimeError as e:
            last = e
            if str(e).startswith("HTTP 400"):
                break
    raise last


def csv_rows(text):
    return list(csv.DictReader(io.StringIO(text)))


def tables_of(cat, run=tap):
    """{table name: [column names]} of one VizieR catalogue."""
    out = {}
    for r in csv_rows(run(f"SELECT table_name, column_name FROM TAP_SCHEMA.columns WHERE table_name LIKE '{cat}/%'")):
        out.setdefault(r["table_name"], []).append(r["column_name"])
    return out


def find(cols, kind):
    low = {c.lower(): c for c in cols}
    for g in GUESS[kind]:
        if g in low:
            return low[g]
    return None


def pick_table(tabs, prefer):
    """The preferred table if it has a position; else the one with the most of name / RA / Dec / z / M500."""
    def score(t):
        n = sum(find(tabs[t], k) is not None for k in GUESS)
        return n + (0.5 if re.search(prefer, t) else 0) - (10 if not (find(tabs[t], "ra") and find(tabs[t], "dec")) else 0)
    best = sorted(tabs, key=lambda t: -score(t))
    return best[0] if best and score(best[0]) > 0 else None


def sexa(v, ra):
    """degrees from a number or 'hh mm ss.s' / 'dd:mm:ss' text"""
    v = str(v).strip()
    if not v:
        return None
    try:
        return float(v)
    except ValueError:
        p = [x for x in re.split(r"[\s:hdms'\"]+", v.replace("+", " +").replace("-", " -").strip()) if x]
        try:
            sign = -1 if p[0].startswith("-") else 1
            x = abs(float(p[0])) + (float(p[1]) / 60 if len(p) > 1 else 0) + (float(p[2]) / 3600 if len(p) > 2 else 0)
        except (ValueError, IndexError):
            return None
        return sign * x * (15 if ra else 1)


def num(v):
    try:
        return float(str(v).strip())
    except ValueError:
        return None


MIRRORS = ["https://vizier.cds.unistra.fr", "https://vizier.iucaa.in", "http://vizieridia.saao.ac.za", "https://vizier.cfa.harvard.edu", "https://vizier.nao.ac.jp"]   # VizieR sites, tried in turn (--mirror adds one first)


UNITS = {}                                                                                            # (table, column) -> unit text of the VOTable FIELD


def mass_factor(unit):
    """factor that turns a mass in this unit into 1e14 solar masses; None if the unit says nothing about it"""
    u = (unit or "").replace(" ", "")
    if not re.search(r"solMass|Msun|M_?sun|Mo\b", u, re.I):
        return None
    m = re.search(r"(?:10\+|10\^|1e\+?)(-?\d+)", u, re.I)
    return 10.0 ** (int(m.group(1)) - 14) if m else 1e-14


def web_tables(cat, run=None):
    """{table name: (columns, rows as dicts)} of one VizieR catalogue, from a single VOTable request."""
    import xml.etree.ElementTree as ET
    query = "/viz-bin/votable?-source=" + urllib.parse.quote(cat, safe="/") + "&-out.max=unlimited&-out.all=1"        # slashes stay as they are, '+' becomes %2B
    text, last = None, None
    for base in MIRRORS:                                                                                  # a mirror that is down, or answers with a notice page, is skipped
        try:
            text = run(base + query) if run else get(base + query, tries=1)
            if "<VOTABLE" not in text[:5000].upper():
                raise RuntimeError("not a VOTable (maintenance page?)")
            say(f"  using {base}")
            break
        except RuntimeError as e:
            last, text = e, None
            say(f"  {base}: {str(e)[:150]}")
    if text is None:
        raise RuntimeError(f"no VizieR site answered: {last}")
    root = ET.fromstring(text.encode("utf-8") if isinstance(text, str) else text)
    out = {}
    for t in root.iter():
        if not t.tag.endswith("TABLE"):
            continue
        cols = [f.get("name") or f.get("ID") for f in t if f.tag.endswith("FIELD")]
        for f in t:
            if f.tag.endswith("FIELD") and f.get("unit"):
                UNITS[(t.get("name") or t.get("ID") or cat, f.get("name") or f.get("ID"))] = f.get("unit")
        rows = []
        for tr in t.iter():
            if tr.tag.endswith("TR"):
                rows.append({c: (td.text or "").strip() for c, td in zip(cols, [x for x in tr if x.tag.endswith("TD")])})
        out[t.get("name") or t.get("ID") or cat] = (cols, rows)
    return out


def fetch_one_web(key, run=None):
    sp = SPECS[key]
    tabs = web_tables(sp["cat"], run)
    if not tabs:
        raise RuntimeError(f"no tables found for {sp['cat']} (wrong identifier?)")
    t = pick_table({n: c for n, (c, _) in tabs.items()}, sp["prefer"])
    if t is None:
        raise RuntimeError(f"no table with positions in {sp['cat']}: " + "; ".join(f"{n}: {', '.join(c[:14])}" for n, (c, _) in sorted(tabs.items())))
    rows, note = convert(key, tabs[t][0], tabs[t][1], UNITS.get((t, find(tabs[t][0], "m500"))))
    return rows, f"{t}: {note}"


def fetch_one(key, run=tap):
    """-> (rows [(cat, name, ra, dec, z, m500)], note)"""
    sp = SPECS[key]
    tabs = tables_of(sp["cat"], run)
    if not tabs:
        raise RuntimeError(f"no tables found for {sp['cat']} (wrong identifier?)")
    t = pick_table(tabs, sp["prefer"])
    if t is None:
        raise RuntimeError(f"no table with positions in {sp['cat']}: {sorted(tabs)}")
    rows, note = convert(key, tabs[t], csv_rows(run(f'SELECT * FROM "{t}"')))
    return rows, f"{t}: {note}"


def read_csv_file(path):
    """a table exported from VizieR / TOPCAT (comma, semicolon or tab separated; '#' and '---' lines are skipped) -> (columns, rows)"""
    lines = [l for l in open(path, encoding="utf-8-sig", errors="replace").read().splitlines() if l.strip() and not l.lstrip().startswith(("#", "---", "//"))]
    delim = max(",;\t|", key=lambda d: lines[0].count(d))
    rd = list(csv.DictReader(lines, delimiter=delim))
    return list(rd[0].keys()) if rd else [], rd


def convert(key, cols, data, unit=None):
    """table rows -> ([(cat, name, ra, dec, z, m500)], note): columns found by name, sexagesimal positions, masses in solar masses -> 1e14"""
    cn, cr, cd, cz, cm = (find(cols, k) for k in ("name", "ra", "dec", "z", "m500"))
    if not (cr and cd):
        raise RuntimeError(f"no RA / Dec columns in {list(cols)[:20]}")
    alt = next((c for c in cols if c.lower() in ALT and c != cn), None)
    out = []
    for r in data:
        ra, dec = sexa(r.get(cr, ""), True), sexa(r.get(cd, ""), False)
        if ra is None or dec is None:
            continue
        name = (r.get(cn) or "").strip() if cn else ""
        if not name:
            name = f"{key} J{ra:08.4f}{dec:+08.4f}"
        out.append([key, name, ra % 360, dec, num(r.get(cz, "")) if cz else None, num(r.get(cm, "")) if cm else None, (r.get(alt) or "") if alt else "", " ".join(str(v) for v in r.values())])
    ms = [x[5] for x in out if x[5]]
    fac = mass_factor(unit)                                    # the unit of the column when the table says it, else a guess from the size
    if fac is None and ms and sorted(ms)[len(ms) // 2] > 1e6:  # published in solar masses
        fac = 1e-14
    if fac is not None and fac != 1:
        for x in out:
            x[5] = x[5] * fac if x[5] else None
    mnote = ""
    if ms:
        md = sorted(x[5] for x in out if x[5])[len([1 for x in out if x[5]]) // 2]
        mnote = f" [unit {unit or '?'}, x{fac or 1:g}; median M500 {md:.2f}e14 Msun]"
    rows = [x[:6] for x in out]
    if key == "MCXC":                                          # the MACS clusters that MCXC contains: a second row for the MACS catalogue, same position
        for x in out:
            m = re.search(r"MACS\s*-?\s*J?\s*([0-9]{4}\.?[0-9]?[+-][0-9]{4})", " ".join([x[1], x[6], x[7]]), re.I)
            if m:
                rows.append(["MACS", f"MACS J{m.group(1)}", x[2], x[3], x[4], x[5]])
    return rows, f"name={cn} ra={cr} dec={cd} z={cz} M500={cm}" + (f" alt={alt}" if alt else "") + mnote


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("outdir")
    ap.add_argument("--only", nargs="+", choices=list(SPECS), help="just these catalogues")
    ap.add_argument("--via", choices=["web", "tap"], default="web", help="VizieR's web interface (default) or its TAP service (tapvizier.cds.unistra.fr; blocked on some networks)")
    ap.add_argument("--mirror", help="a VizieR site to try first, e.g. https://vizier.iucaa.in (the web interface at /viz-bin/votable)")
    ap.add_argument("--tap", help="TAP sync URL to use instead of tapvizier.cds.unistra.fr")
    ap.add_argument("--csv", nargs="+", metavar="KEY=FILE", help="use a table you downloaded yourself (VizieR web form 'CSV', TOPCAT) for a catalogue instead of asking the service, e.g. --csv ACT=clusters.csv PSZ2=psz2.csv; keys: "
                    + ", ".join(SPECS))
    ap.add_argument("--cat", nargs="+", metavar="KEY=ID", help="use another VizieR catalogue identifier for a key, e.g. --cat SPTpol=J/AJ/159/110")
    ap.add_argument("--timeout", type=int, default=60, help="seconds to wait for each request (default 60; the big catalogues may need more)")
    ap.add_argument("--list", action="store_true", help="show the tables and columns found for each catalogue and exit")
    ap.add_argument("--print-queries", action="store_true", help="print the ADQL and exit")
    a = ap.parse_args(argv)
    for x in a.cat or []:
        k, _, c = x.partition("=")
        if k not in SPECS or not c or SPECS[k].get("derived"):
            ap.error(f"--cat {x}: expected KEY=VIZIER_ID with KEY one of {', '.join(k for k in SPECS if not SPECS[k].get('derived'))}")
        SPECS[k]["cat"] = c
    keys = a.only or list(SPECS)
    global TIMEOUT
    TIMEOUT = a.timeout
    if a.tap:
        TAP[:] = [a.tap]
    if a.mirror:
        MIRRORS.insert(0, a.mirror.rstrip("/"))
    files = {}
    for x in a.csv or []:
        k, _, f = x.partition("=")
        if k not in SPECS or not os.path.isfile(f):
            ap.error(f"--csv {x}: expected KEY=FILE with KEY one of {', '.join(SPECS)} and an existing file")
        files[k] = f
    if files and not a.only:
        keys = list(files)
    if a.print_queries:
        for k in [k for k in keys if not SPECS[k].get("derived")]:
            print(f"-- {k}\nSELECT table_name, column_name FROM TAP_SCHEMA.columns WHERE table_name LIKE '{SPECS[k]['cat']}/%'\nSELECT * FROM \"<table>\"\n")
        return 0
    if a.list:
        for k in [k for k in keys if not SPECS[k].get("derived")]:
            say(f"{k} ({SPECS[k]['cat']}) ...")
            try:
                tabs = ({n: c for n, (c, _) in web_tables(SPECS[k]["cat"]).items()} if a.via == "web" else tables_of(SPECS[k]["cat"]))
                t = pick_table(tabs, SPECS[k]["prefer"]) if tabs else None
                print(f"{k} ({SPECS[k]['cat']}): " + (f"would use {t}" if t else "nothing usable"))
                for tn, cols in sorted(tabs.items()):
                    print(f"    {tn}: {', '.join(cols)}")
            except Exception as e:
                print(f"{k}: FAILED ({e})")
        return 0
    os.makedirs(a.outdir, exist_ok=True)
    path = os.path.join(a.outdir, "clusters.csv")
    got = {}                                                   # source -> rows (a source can contribute rows of another catalogue: MCXC lists MACS clusters)
    if os.path.exists(path):                                   # keep what an earlier run (or --only) fetched
        for r in csv.reader(open(path)):
            if r and r[0] != "cat":
                got.setdefault(r[0], []).append(r)
    failed = []
    for k in keys:
        if SPECS[k].get("derived") and k not in files:
            print(f"{k}: taken from {SPECS[k]['derived']} (no separate catalogue)")
            continue
        say(f"{k} ({SPECS[k]['cat']}) ...")
        try:
            if k in files:
                cols, data = read_csv_file(files[k])
                rows, note = convert(k, cols, data)
            else:
                rows, note = fetch_one_web(k) if a.via == "web" else fetch_one(k)
        except Exception as e:
            failed.append(k)
            print(f"{k}: FAILED ({e})", file=sys.stderr)
            continue
        for c in {r[0] for r in rows} | {k}:                   # replace what an earlier run had for these catalogues
            got.pop(c, None)
        for r in rows:
            got.setdefault(r[0], []).append([("" if v is None else str(v)) for v in (r[0], r[1], round(r[2], 5), round(r[3], 5), r[4], r[5])])
        print(f"{k}: {len(rows)} rows ({note})")
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["cat", "name", "ra", "dec", "z", "m500"])
        for k in SPECS:
            w.writerows(got.get(k, []))
    print(f"-> {path}: " + ", ".join(f"{k} {len(v)}" for k, v in got.items()) + (f"; FAILED: {', '.join(failed)} (see --list)" if failed else ""))
    return 1 if failed and len(failed) == len(keys) else 0


if __name__ == "__main__":
    sys.exit(main())
