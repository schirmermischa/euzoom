#!/usr/bin/env python3
"""Download the deep-sky catalogues for the sky map of the viewer (run once, needs internet; the result is a few MB of CSV).

    python scripts/fetch_dso.py dso/                      # OpenNGC + Stellarium catalogue (GitHub), then SIMBAD: PGC galaxies (B or V < 15) + Abell/ACO clusters
    python scripts/fetch_dso.py dso/ --pgc-maglim 14.5    # fewer PGC galaxies (a smaller skyextra.json)
    python scripts/fetch_dso.py dso/ --only aco           # just one part (openngc | stellarium | pgc | aco); existing files are kept otherwise
    python scripts/fetch_dso.py dso/ --print-queries      # show the ADQL, do not run it (e.g. to paste into TOPCAT / the SIMBAD web form)

Output : dso/openngc.csv   NGC.csv + addendum.csv of OpenNGC (github.com/mattiaverga/OpenNGC, CC-BY-SA-4.0): NGC/IC/Messier, ~14000 objects
         dso/stellarium.txt  Stellarium's deep-sky catalogue (github.com/Stellarium/stellarium, nebulae/default/catalog.txt; compiled from SIMBAD, NED and
                           VizieR): ~2,450 planetary nebulae, ~5,250 Abell/ACO clusters, ~2,000 HII regions, reflection nebulae, supernova remnants
         dso/pgc.csv       main_id, ra, dec, bmag, vmag, pgc     SIMBAD objects with a LEDA (= PGC number, HyperLEDA) identifier brighter than the limit
         dso/aco.csv       main_id, ra, dec, aco, z              SIMBAD galaxy clusters with an ACO identifier (Abell + southern ACO)
Then    python scripts/make_tiling.py ... --dso-extra dso/      (writes skyextra.json next to skymap.json)

SIMBAD's TAP service is queried in slices of right ascension (a single query for the whole sky is refused or times out).
If a slice fails it is retried a few times, then reported at the end, and the rest is kept: run the script again with
--only pgc to redo it. Nothing is downloaded that is already on disk unless --force is given."""
import argparse
import csv
import io
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

OPENNGC = "https://raw.githubusercontent.com/mattiaverga/OpenNGC/master/database_files/"
STELLARIUM = "https://raw.githubusercontent.com/Stellarium/stellarium/master/nebulae/default/catalog.txt"
FILES = {"openngc": "openngc.csv", "stellarium": "stellarium.txt", "pgc": "pgc.csv", "aco": "aco.csv"}
SIMBAD = ["https://simbad.cds.unistra.fr/simbad/sim-tap/sync", "https://simbad.harvard.edu/simbad/sim-tap/sync"]

# SIMBAD now lists the PGC numbers of galaxies as 'LEDA    2557' (padded); a 'PGC %' pattern matches nothing
PGC_ADQL = ("SELECT b.main_id, b.ra, b.dec, f.B AS bmag, f.V AS vmag, i.id AS pgc "
            "FROM ident AS i JOIN basic AS b ON b.oid = i.oidref JOIN allfluxes AS f ON f.oidref = b.oid "
            "WHERE i.id LIKE 'LEDA %' AND (f.B < {lim} OR f.V < {lim}) AND b.ra >= {a} AND b.ra < {b}")
ACO_ADQL = ("SELECT b.main_id, b.ra, b.dec, i.id AS aco, b.rvz_redshift AS z "
            "FROM ident AS i JOIN basic AS b ON b.oid = i.oidref "
            "WHERE i.id LIKE 'ACO %' AND b.ra >= {a} AND b.ra < {b}")


def get(url, data=None, tries=3, timeout=300):
    err = None
    for k in range(tries):
        try:
            req = urllib.request.Request(url, data=data, headers={"User-Agent": "euzoom-fetch-dso"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:                      # the service says why (bad column, ...): do not repeat blindly
            err = f"HTTP {e.code}: {(e.read() or b'')[:600].decode('utf-8', 'replace')}"
            if e.code == 400:
                break
        except Exception as e:
            err = str(e)
        time.sleep(3 * (k + 1))
    raise RuntimeError(err)


def tap(adql):
    body = urllib.parse.urlencode({"REQUEST": "doQuery", "LANG": "ADQL", "FORMAT": "csv", "QUERY": adql}).encode()
    last = None
    for url in SIMBAD:
        try:
            return get(url, body).decode("utf-8")
        except RuntimeError as e:
            last = e
            if str(e).startswith("HTTP 400"):
                break
    raise last


def sliced(template, path, step, **kw):
    """Run the query for RA slices [a, a+step) and concatenate the CSV bodies (one header)."""
    rows, header, failed = [], None, []
    a = 0.0
    while a < 360:
        b = min(360.0, a + step)
        q = template.format(a=a, b=b, **kw)
        try:
            r = list(csv.reader(io.StringIO(tap(q))))
            header = header or r[0]
            rows += r[1:]
            print(f"  RA {a:5.1f}-{b:5.1f}: {len(r) - 1} rows")
        except Exception as e:
            failed.append((a, b))
            print(f"  RA {a:5.1f}-{b:5.1f}: FAILED ({e})", file=sys.stderr)
        a = b
    if header is None:
        raise SystemExit("every slice failed; check the network or the query (--print-queries)")
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)
    print(f"-> {path}: {len(rows)} rows" + (f"; {len(failed)} slice(s) failed: {failed}: run again with --force --only {os.path.basename(path)[:-4]}" if failed else ""))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("outdir")
    ap.add_argument("--only", choices=list(FILES), help="fetch just this part")
    ap.add_argument("--pgc-maglim", type=float, default=15.0, help="B or V magnitude limit of the PGC galaxies (default 15)")
    ap.add_argument("--step", type=float, default=20.0, help="RA slice width in degrees for the SIMBAD queries (default 20)")
    ap.add_argument("--force", action="store_true", help="download again even if the file exists")
    ap.add_argument("--print-queries", action="store_true", help="print the ADQL and exit")
    a = ap.parse_args()
    if a.print_queries:
        print(PGC_ADQL.format(lim=a.pgc_maglim, a=0, b=360) + "\n")
        print(ACO_ADQL.format(a=0, b=360))
        return
    os.makedirs(a.outdir, exist_ok=True)
    want = lambda k: (a.only in (None, k)) and (a.force or not os.path.exists(os.path.join(a.outdir, FILES[k])))
    if want("openngc"):
        print("OpenNGC ...")
        parts = [get(OPENNGC + n).decode("utf-8-sig") for n in ("NGC.csv", "addendum.csv")]
        head, body = parts[0].split("\n", 1)
        h2, b2 = parts[1].split("\n", 1)
        if h2.strip() != head.strip():
            raise SystemExit("OpenNGC: NGC.csv and addendum.csv have different columns; the format changed")
        with open(os.path.join(a.outdir, "openngc.csv"), "w") as f:
            f.write(head + "\n" + body.rstrip("\n") + "\n" + b2)
        print(f"-> {a.outdir}/openngc.csv")
    if want("stellarium"):
        print("Stellarium DSO catalogue ...")
        raw = get(STELLARIUM, timeout=600)
        if b"# --- DATA ---" not in raw or b"ACO number" not in raw:
            raise SystemExit("Stellarium catalog.txt: unexpected format (columns changed?)")
        with open(os.path.join(a.outdir, "stellarium.txt"), "wb") as f:
            f.write(raw)
        print(f"-> {a.outdir}/stellarium.txt ({len(raw) // 1024} kB)")
    if want("pgc"):
        print(f"SIMBAD: PGC galaxies brighter than {a.pgc_maglim} ...")
        sliced(PGC_ADQL, os.path.join(a.outdir, "pgc.csv"), a.step, lim=a.pgc_maglim)
    if want("aco"):
        print("SIMBAD: ACO / Abell clusters ...")
        sliced(ACO_ADQL, os.path.join(a.outdir, "aco.csv"), 90.0)


if __name__ == "__main__":
    main()
