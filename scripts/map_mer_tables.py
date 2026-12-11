#!/usr/bin/env python3
"""Build the tile -> MER catalogue table map from the ESA archive: SELECT DISTINCT tile_index FROM <each dr1.mer_catalogue_* table>.

    python scripts/map_mer_tables.py            # -> src/euzoom/static/mer_tables.json (shipped with the package)

`euzoom-site` reads that file to set the Euclid table(s) of a tile without asking the archive. The tables are large, so each query is
tried synchronously first and, if that fails or times out, as an asynchronous (UWS) job that is polled until it finishes.
Needs network access to https://eas.esac.esa.int.
"""
import argparse
import csv
import io
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from euzoom.site import MER_TABLES, TAP, _tap  # noqa: E402

ASYNC = TAP.replace("/sync", "/async")


def distinct_tiles_sync(table, tap=_tap, timeout=300):
    rows = tap("SELECT DISTINCT tile_index FROM %s" % table, timeout=timeout)
    return sorted({int(float(r["tile_index"])) for r in rows if r.get("tile_index") not in (None, "")})


def distinct_tiles_async(table, poll=5, limit=3600):
    """UWS job: POST with PHASE=RUN, poll the phase, read the CSV result."""
    data = urllib.parse.urlencode({"REQUEST": "doQuery", "LANG": "ADQL", "FORMAT": "csv", "PHASE": "RUN",
                                   "QUERY": "SELECT DISTINCT tile_index FROM %s" % table}).encode()
    with urllib.request.urlopen(urllib.request.Request(ASYNC, data=data), timeout=60) as r:
        job = re.sub(r"/+$", "", r.geturl())                                  # the 303 redirect points at the job
    t0 = time.time()
    while True:
        with urllib.request.urlopen(job + "/phase", timeout=60) as r:
            ph = r.read().decode().strip()
        if ph == "COMPLETED":
            break
        if ph in ("ERROR", "ABORTED"):
            raise RuntimeError("%s: async job %s" % (table, ph))
        if time.time() - t0 > limit:
            raise TimeoutError("%s: async job still %s after %d s (%s)" % (table, ph, limit, job))
        time.sleep(poll)
    with urllib.request.urlopen(job + "/results/result", timeout=600) as r:
        rows = list(csv.DictReader(io.StringIO(r.read().decode("utf-8", "replace"))))
    return sorted({int(float(x["tile_index"])) for x in rows if x.get("tile_index") not in (None, "")})


def build(tables=MER_TABLES, sync=distinct_tiles_sync, asyn=distinct_tiles_async, log=print):
    """-> {"tables": [short names], "masks": {"<bitmask>": [tile ids]}} ; bit i = tables[i]."""
    short = [t.replace("dr1.mer_catalogue_", "") for t in tables]
    per = {}
    for t, s in zip(tables, short):
        try:
            log(f"{s}: DISTINCT tile_index (sync) ...")
            per[s] = sync(t)
        except Exception as e:
            log(f"  sync failed ({e}); trying an asynchronous job")
            per[s] = asyn(t)
        log(f"  {len(per[s])} tiles")
    tiles = {}
    for i, s in enumerate(short):
        for tid in per[s]:
            tiles[tid] = tiles.get(tid, 0) | (1 << i)
    masks = {}
    for tid, m in sorted(tiles.items()):
        masks.setdefault(str(m), []).append(tid)
    return {"tables": short, "masks": masks}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "euzoom", "static", "mer_tables.json"))
    a = ap.parse_args(argv)
    res = build()
    with open(a.out, "w") as f:
        json.dump(res, f, separators=(",", ":"))
    n = sum(len(v) for v in res["masks"].values())
    print(f"\n{n} tiles; combinations (tables -> tiles):")
    for m, ids in sorted(res["masks"].items(), key=lambda kv: -len(kv[1])):
        print(f"  {'+'.join(t for i, t in enumerate(res['tables']) if int(m) >> i & 1):45} {len(ids)}")
    print(f"wrote {os.path.abspath(a.out)}")


if __name__ == "__main__":
    main()
