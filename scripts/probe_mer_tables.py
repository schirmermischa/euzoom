#!/usr/bin/env python3
"""Which MER catalogue table holds the sources of each DR1 survey category?

Picks three tiles per PARENT from data/DR1_tiling.fits (first, middle, last by TILE_INDEX), asks the ESA archive which of the five
dr1.mer_catalogue_* tables has sources inside a 3' cone at the nominal tile centre, and reports per PARENT whether the three tiles agree.
Needs network access to https://eas.esac.esa.int (about 200 small queries, a minute or two).

    python scripts/probe_mer_tables.py                  # -> table on screen + data/mer_tables_by_parent.json
    python scripts/probe_mer_tables.py --per-parent 5 --radius 0.1
"""
import argparse
import concurrent.futures
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from euzoom.site import MER_TABLES, _tap  # noqa: E402


def pick(tiles, n):
    """n tiles spread over the (sorted) list: first, middle, last, ..."""
    if len(tiles) <= n:
        return list(tiles)
    idx = sorted({round(i * (len(tiles) - 1) / (n - 1)) for i in range(n)}) if n > 1 else [0]
    return [tiles[i] for i in idx]


def columns(table, tap, tries=3):
    for k in range(tries):
        try:
            have = {r["column_name"].lower(): r["column_name"] for r in tap(
                "SELECT TOP 2000 column_name FROM TAP_SCHEMA.columns WHERE table_name = '%s'" % table)}
            R = next((have[c] for c in ("right_ascension", "ra") if c in have), None)
            D = next((have[c] for c in ("declination", "dec") if c in have), None)
            return R, D
        except Exception:
            if k == tries - 1:
                raise
            time.sleep(2)


def count(table, cols, ra, dec, radius, tap, tries=3):
    """Number of sources within radius deg; None when the query failed."""
    R, D = cols
    q = "SELECT COUNT(*) AS n FROM %s WHERE 1=CONTAINS(POINT('ICRS', %s, %s), CIRCLE('ICRS', %.6f, %.6f, %.4f))" % (table, R, D, ra, dec, radius)
    for k in range(tries):
        try:
            return int(float(tap(q)[0]["n"]))
        except Exception:
            if k == tries - 1:
                return None
            time.sleep(2)


def run(rows, per_parent=3, radius=0.05, tap=_tap, jobs=4, out=print):
    """rows: [(parent, tile_index, ra, dec)] -> {parent: {"tiles": {id: {table: n|None}}, "tables": [...], "consistent": bool}}"""
    cols = {t: columns(t, tap) for t in MER_TABLES}
    bad = [t for t, c in cols.items() if not all(c)]
    if bad:
        out("tables without recognisable RA/Dec columns (skipped): " + ", ".join(bad))
    use = [t for t in MER_TABLES if t not in bad]
    byp = {}
    for p, i, ra, dec in rows:
        byp.setdefault(p, []).append((i, ra, dec))
    jobs_list = []
    for p in sorted(byp):
        for i, ra, dec in pick(sorted(byp[p]), per_parent):
            jobs_list.append((p, i, ra, dec))
    res = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as ex:
        futs = {(p, i, t): ex.submit(count, t, cols[t], ra, dec, radius, tap) for p, i, ra, dec in jobs_list for t in use}
        for (p, i, t), f in futs.items():
            res.setdefault(p, {}).setdefault(i, {})[t] = f.result()
    summary = {}
    for p in sorted(res):
        sets = {i: frozenset(t for t, n in d.items() if n) for i, d in res[p].items()}
        failed = any(n is None for d in res[p].values() for n in d.values())
        same = len(set(sets.values())) == 1 and not failed
        first = next(iter(sets.values()))
        summary[p] = {"tiles": {str(i): d for i, d in res[p].items()}, "tables": sorted(first) if same else None,
                      "consistent": same, "failed_queries": failed}
    return summary


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tiling", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "DR1_tiling.fits"))
    ap.add_argument("--per-parent", type=int, default=3)
    ap.add_argument("--radius", type=float, default=0.05, help="cone radius in deg (default 0.05 = 3')")
    ap.add_argument("--json", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "mer_tables_by_parent.json"))
    a = ap.parse_args(argv)
    from astropy.table import Table
    t = Table.read(a.tiling)
    rows = [(str(r["PARENT"]).strip(), int(r["TILE_INDEX"]), float(r["RA"]), float(r["DEC"])) for r in t
            if str(r["PARENT"]).strip() != "OTHER" and r["RA"] == r["RA"] and r["DEC"] == r["DEC"]]
    summary = run(rows, a.per_parent, a.radius)
    short = lambda x: x.replace("dr1.mer_catalogue_", "")
    print(f"\n{'parent':9} {'tile':10} " + " ".join(f"{short(x):>12}" for x in MER_TABLES))
    for p, s in summary.items():
        for i, d in s["tiles"].items():
            print(f"{p:9} {i:10} " + " ".join(f"{('ERR' if d.get(x) is None and x in d else d.get(x, '-')):>12}" for x in MER_TABLES))
    print("\nper parent:")
    for p, s in summary.items():
        verdict = ", ".join(short(x) for x in s["tables"]) if s["consistent"] else ("QUERY FAILED, rerun" if s["failed_queries"] else "TILES DISAGREE (see above)")
        print(f"  {p:9} {'OK ' if s['consistent'] else '?? '} {verdict}")
    with open(a.json, "w") as f:
        json.dump(summary, f, indent=1)
    print(f"\nwrote {os.path.abspath(a.json)}")


if __name__ == "__main__":
    main()
