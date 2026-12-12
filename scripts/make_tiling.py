#!/usr/bin/env python3
"""Merge the Euclid DR1 MER tile-metadata tables into DR1_tiling.fits and build the sky-map data of the viewer.

    python scripts/make_tiling.py DR1_tile_metadata/    # reads d3-celestial/data and dso/ by default (--constellations, --dso-extra)

Input : DR1_<PARENT>_MER_public.fits (one per parent: EWS, EDF-N, EDF-S, EDF-F, COSMOS, AEGIS, CDFS, F-014, ...)
        dso/   (--dso-extra; from scripts/fetch_dso.py, fetch_clusters.py, make_ebv.py; skipped if missing or --no-dso-extra) also writes src/euzoom/static/skyextra.json: OpenNGC, PGC galaxies, ACO clusters, search aliases
Output: data/DR1_tiling.fits                 TILE_INDEX, RA, DEC [deg], PARENT   (all rows, one per tile and parent)
        src/euzoom/static/skymap.json        tiles (finite positions only) + constellation lines/names for the sky-map dialog

RA/DEC are RA_AVERAGE / DEC_AVERAGE of the table: the mean position of the detected objects, which is *not* the nominal
tile centre (see the readme of the metadata). The constellation lines/names and the Milky Way outlines (mw.json) come from d3-celestial (BSD-3, Olaf Frohn).
"""
import argparse
import glob
import json
import os
import re
import sys

import numpy as np
from astropy.io import fits
from astropy.table import Table, vstack


def merge(indir):
    parts = []
    for f in sorted(glob.glob(os.path.join(indir, "DR1_*_MER_public.fits"))):
        parent = re.match(r"DR1_(.+)_MER_public\.fits", os.path.basename(f)).group(1)
        t = Table.read(f, hdu=1)
        out = Table()
        out["TILE_INDEX"] = np.asarray(t["TILE_INDEX"], dtype=np.int64)
        out["RA"] = np.ma.filled(np.ma.asarray(t["RA_AVERAGE"], dtype=float), np.nan)
        out["DEC"] = np.ma.filled(np.ma.asarray(t["DEC_AVERAGE"], dtype=float), np.nan)
        out["PARENT"] = np.array([parent] * len(t), dtype="U8")
        parts.append(out)
    if not parts:
        raise SystemExit(f"no DR1_*_MER_public.fits files in {indir!r} (run from the folder that holds it, or give the full path)")
    allt = vstack(parts, metadata_conflicts="silent")
    allt.sort(["PARENT", "TILE_INDEX"])
    allt["RA"].unit = allt["DEC"].unit = "deg"
    return allt


def vis_footprints(path):
    """ESA TAP dr1.mosaic_product (filter VIS) CSV -> {tile_index: (ra, dec, [(ra, dec) x4])}; release duplicates collapse."""
    import csv
    out = {}
    for r in csv.DictReader(open(path)):
        v = [float(x) for x in r["stc_s"].split()[2:10]]
        out[int(r["tile_index"])] = (float(r["ra"]), float(r["dec"]), [(v[2 * i], v[2 * i + 1]) for i in range(4)])
    return out


def apply_footprints(t, fp):
    """Replace mean-object RA/DEC by the nominal centres, add the corner columns, append VIS tiles missing from the tables."""
    from astropy.table import vstack as vs
    known = set(int(i) for i in t["TILE_INDEX"])
    extra = Table()
    miss = sorted(i for i in fp if i not in known)
    extra["TILE_INDEX"] = np.array(miss, dtype=np.int64)
    extra["RA"] = [fp[i][0] for i in miss]; extra["DEC"] = [fp[i][1] for i in miss]
    extra["PARENT"] = np.array(["OTHER"] * len(miss), dtype="U8")
    t = vs([t, extra], metadata_conflicts="silent")
    for k in range(4):
        t[f"RA{k + 1}"] = np.array([fp[int(i)][2][k][0] if int(i) in fp else np.nan for i in t["TILE_INDEX"]])
        t[f"DEC{k + 1}"] = np.array([fp[int(i)][2][k][1] if int(i) in fp else np.nan for i in t["TILE_INDEX"]])
    for c, j in (("RA", 0), ("DEC", 1)):
        t[c] = np.array([fp[int(i)][j] if int(i) in fp else v for i, v in zip(t["TILE_INDEX"], t[c])])
    for c in ("RA", "DEC", "RA1", "RA2", "RA3", "RA4", "DEC1", "DEC2", "DEC3", "DEC4"):
        t[c].unit = "deg"
    t.sort(["PARENT", "TILE_INDEX"])
    return t


def write_fits(t, path, nominal=False):
    hdu = fits.table_to_hdu(t)
    hdu.name = "TILING"
    hdu.header["COMMENT"] = "Euclid DR1 MER tiles, merged from the DR1_<PARENT>_MER_public.fits tables."
    if nominal:
        hdu.header["COMMENT"] = "RA/DEC = nominal tile centre; RAn/DECn = the four footprint corners (ESA TAP dr1.mosaic_product, VIS)."
        hdu.header["COMMENT"] = "PARENT=OTHER: VIS tiles in the archive that are in none of the DR1_<PARENT>_MER_public.fits tables."
    else:
        hdu.header["COMMENT"] = "RA/DEC = RA_AVERAGE/DEC_AVERAGE (mean position of detected objects), not the nominal tile centre."
    hdu.header["COMMENT"] = "A tile that belongs to two parents (e.g. EDF-F and CDFS) appears once per parent."
    fits.HDUList([fits.PrimaryHDU(), hdu]).writeto(path, overwrite=True)


def constellations(d):
    lines = json.load(open(os.path.join(d, "constellations.lines.json")))["features"]
    names = json.load(open(os.path.join(d, "constellations.json")))["features"]
    ln = []
    for f in lines:
        for seg in f["geometry"]["coordinates"]:
            ln.append([[round(p[0] % 360, 3), round(p[1], 3)] for p in seg])
    nm = [[f["properties"]["desig"], f["properties"]["en"], round(f["geometry"]["coordinates"][0] % 360, 2),
           round(f["geometry"]["coordinates"][1], 2)] for f in names]
    return ln, nm


def stars(d, maxmag=8.3):
    """d3-celestial stars.8.json (Hipparcos-based, V <= ~8) -> packed arrays, sorted by magnitude (so 'the N brightest' is a prefix).

    Layout of the base64 blob: RA uint16 (360/65535 deg) | Dec uint16 ((dec+90)*65535/180) | HIP uint32 | mag uint8 ((mag+2)*25, i.e. 0.04 mag steps), N values each."""
    import base64
    import numpy as np
    f = json.load(open(os.path.join(d, "stars.8.json")))["features"]
    a = np.array([(x["geometry"]["coordinates"][0] % 360, x["geometry"]["coordinates"][1], float(x["properties"]["mag"]), int(x["id"])) for x in f
                  if x["properties"]["mag"] not in ("", None)])
    a = a[(a[:, 2] <= maxmag)]
    a = a[np.argsort(a[:, 2], kind="stable")]
    ra = np.round(a[:, 0] / 360 * 65535).astype("<u2")
    de = np.round((a[:, 1] + 90) / 180 * 65535).astype("<u2")
    mg = np.clip(np.round((a[:, 2] + 2) * 25), 0, 255).astype("u1")
    hip = a[:, 3].astype("<u4")                                                       # the star ids are Hipparcos numbers
    return {"n": int(len(a)), "b64": base64.b64encode(ra.tobytes() + de.tobytes() + hip.tobytes() + mg.tobytes()).decode()}


DSO_GROUPS = {"gal": ("g", "s", "s0", "sd", "e", "i"), "gc": ("gc",), "pn": ("pn",), "cl": ("gg",)}   # gg = galaxy clusters (ACO/Abell)


def dsos(d):
    """d3-celestial dsos.14.json -> {group: [[name, ra, dec, mag|None], ...]} for galaxies, globular clusters, planetary nebulae, galaxy clusters."""
    f = json.load(open(os.path.join(d, "dsos.14.json")))["features"]
    out = {k: [] for k in DSO_GROUPS}
    for x in f:
        t = x["properties"]["type"]
        for k, ts in DSO_GROUPS.items():
            if t in ts:
                try:
                    m = float(x["properties"]["mag"])
                except (TypeError, ValueError):
                    m = None
                out[k].append([x["properties"]["desig"], round(x["geometry"]["coordinates"][0] % 360, 3), round(x["geometry"]["coordinates"][1], 3),
                               round(m, 1) if m is not None and m < 99 else None])
    for k in out:
        out[k].sort(key=lambda r: (r[3] is None, r[3] or 0))                          # brightest first
    return out


def _sex(txt, hours):
    """'12:34:56.7' / '+12:34:56' -> degrees (hours=True: the field is hours)."""
    sgn = -1 if txt.strip().startswith("-") else 1
    v = [abs(float(x)) for x in txt.strip().lstrip("+-").split(":")]
    v += [0.0] * (3 - len(v))
    deg = sgn * (v[0] + v[1] / 60 + v[2] / 3600)
    return deg * 15 if hours else deg


def _norm_name(n):
    """OpenNGC 'NGC0224' / 'IC0001A' / 'ESO 123-45' -> 'NGC 224' / 'IC 1A' / unchanged."""
    m = re.match(r"^(NGC|IC)\s*0*(\d+)\s*([A-Z]*)$", n.strip())
    return f"{m.group(1)} {m.group(2)}{m.group(3)}" if m else n.strip()


DUP_ARCSEC = 45
CLUSTER_ARCSEC = 180                                                     # galaxy-cluster positions differ by arcminutes between catalogues
OPENNGC_GROUP = {"G": "gal", "GPair": "gal", "GTrpl": "gal", "GCl": "gc", "PN": "pn",
                 "HII": "nb", "RfN": "nb", "EmN": "nb", "Cl+N": "nb", "SNR": "nb", "Neb": "nb"}      # nb = galactic nebulae
# Stellarium catalogue types: planetary nebulae, galactic nebulae (emission, reflection, bright, supernova remnants), and anything with an ACO number = galaxy cluster.
# Left out: PN? (candidates), dark nebulae (DN, 1,900), open clusters, star-forming regions.
STEL_GROUP = {"PN": "pn", "PNB": "pn", "HII": "nb", "EN": "nb", "RN": "nb", "RNe": "nb", "BN": "nb", "C+N": "nb", "NB": "nb", "SNR": "nb"}


def _png(ra, dec):
    """'PN G 077.1+30.8': the Strasbourg-ESO designation is the galactic position truncated to 0.1 degree."""
    import math
    a, d = math.radians(ra), math.radians(dec)
    x, y, z = math.cos(d) * math.cos(a), math.cos(d) * math.sin(a), math.sin(d)
    l = math.degrees(math.atan2(0.4941094279 * x - 0.4448296300 * y + 0.7469822445 * z, -0.0548755604 * x - 0.8734370902 * y - 0.4838350155 * z)) % 360
    b = math.degrees(math.asin(max(-1, min(1, -0.8676661490 * x - 0.1980763734 * y + 0.4559837762 * z))))
    l = math.floor(l * 10 + 1e-6) / 10
    b = math.trunc(b * 10 + (1e-6 if b >= 0 else -1e-6)) / 10
    return f"PN G {l:05.1f}{b:+05.1f}"


def stellarium(path):
    """Stellarium catalog.txt -> (objects, aliases): objects = [(group, name, ra, dec, mag|None, [other names])]. Planetary nebulae (all get a
    'PN G' name), galactic nebulae that have a designation, and every object with an ACO number (galaxy clusters, magnitude not used)."""
    objs = []
    for ln in open(path, encoding="utf-8", errors="replace"):
        if ln.startswith("#") or not ln.strip():
            continue
        f = ln.rstrip("\n").split("\t")
        if len(f) < 45:
            continue
        try:
            ra, dec = float(f[1]) % 360, float(f[2])
        except ValueError:
            continue
        typ = f[5].strip()
        num = lambda i: f[i].strip() if f[i].strip() not in ("", "0") else ""
        ra, dec = round(ra, 5), round(dec, 5)
        if num(36):                                                                    # ACO / Abell (S = southern supplement)
            a = num(36)
            objs.append(("cl", f"ACO S {a[1:]}" if a[0] == "S" else f"ACO {a}", ra, dec, None, []))
            continue
        g = STEL_GROUP.get(typ)
        if g is None:
            continue
        mag = None
        for i in ((4, 3) if g != "gal" else (3, 4)):
            try:
                m = float(f[i])
            except ValueError:
                continue
            if 0 < m < 50:                                                             # 99 = unknown; a few entries carry 0
                mag = round(m, 1)
                break
        names = []
        if num(18):
            names.append(f"M {num(18)}")
        if num(16):
            names.append(f"NGC {num(16)}")
        if num(17):
            names.append(f"IC {num(17)}")
        png = f"PN G {num(34)}" if num(34) else (_png(ra, dec) if g == "pn" else "")
        if g == "pn":
            names += [png] + ([f"PK {num(33)}"] if num(33) else [])
        else:
            names += [f"Sh 2-{num(21)}"] * bool(num(21)) + [f"RCW {num(23)}"] * bool(num(23)) + [f"vdB {num(22)}"] * bool(num(22)) + [f"LBN {num(25)}"] * bool(num(25)) \
                + [f"Ced {num(30)}"] * bool(num(30)) + [f"SNR G{num(35)}"] * bool(num(35)) + [f"vdBH {num(39)}"] * bool(num(39)) + [f"DWB {num(40)}"] * bool(num(40))
            if not names:
                continue                                                               # a nebula without a designation cannot be searched or cited
        objs.append((g, names[0], ra, dec, mag, names[1:]))
    return objs


def _z(x):
    """Redshift from a catalogue field: 0, empty and the 99 / 9.99 sentinels are unknown."""
    try:
        z = float(x)
    except ValueError:
        return None
    return round(z, 5) if 0 < z < 5 else None


def stellarium_extra(path):
    """Stellarium catalog.txt -> (hcg, arp, clz): Hickson compact groups [name, ra, dec, mag|None, z|None] (one per group: the members' mean position),
    Arp galaxies [name, ra, dec, mag|None, z|None] (one per Arp number; the Atlas has up to five members), and the redshifts of the ACO clusters {name: z}."""
    hcg, arp, clz = {}, {}, {}
    for ln in open(path, encoding="utf-8", errors="replace"):
        if ln.startswith("#") or not ln.strip():
            continue
        f = ln.rstrip("\n").split("\t")
        if len(f) < 45:
            continue
        try:
            ra, dec = float(f[1]) % 360, float(f[2])
        except ValueError:
            continue
        z = _z(f[10])
        mag = next((round(float(f[i]), 1) for i in (3, 4) if re.fullmatch(r"\d+(\.\d+)?", f[i]) and 0 < float(f[i]) < 50), None)
        h, a, c = f[37].strip(), f[31].strip(), f[36].strip()
        if c not in ("", "0") and z:
            clz[f"ACO S {c[1:]}" if c[0] == "S" else f"ACO {c}"] = z
        for tab, key, name in ((hcg, re.match(r"[1-9]\d*", h), "HCG "), (arp, a if a not in ("", "0") and a.isdigit() else None, "Arp ")):
            k = key.group(0) if hasattr(key, "group") else key
            if k:
                tab.setdefault(name + k, []).append((ra, dec, mag, z))

    def one(tab):
        out = []
        for n, m in tab.items():
            ra0 = m[0][0]
            ra = (ra0 + float(np.mean([((x[0] - ra0 + 180) % 360) - 180 for x in m]))) % 360          # mean of the members, across RA = 0
            mags = [x[2] for x in m if x[2] is not None]
            zs = [x[3] for x in m if x[3]]
            out.append([n, round(ra, 5), round(float(np.mean([x[1] for x in m])), 5), min(mags) if mags else None, zs[0] if zs else None])
        return sorted(out, key=lambda r: (r[3] is None, r[3] or 0))
    return one(hcg), one(arp), clz


def openngc(path):
    """OpenNGC CSV -> (objects, aliases): objects = [(group, name, ra, dec, mag|None)], aliases = [(name, ra, dec)] (Messier numbers,
    common names, and the NGC/IC numbers of duplicate entries). Galaxies use B (else V), clusters and nebulae V (else B)."""
    import csv
    objs, alias = [], []
    for r in csv.DictReader(open(path, encoding="utf-8-sig"), delimiter=";"):
        if not r["RA"] or not r["Dec"]:
            continue
        ra, dec = round(_sex(r["RA"], True) % 360, 5), round(_sex(r["Dec"], False), 5)
        name = _norm_name(r["Name"])
        if r["Type"] == "Dup":                      # another number of an object that has its own row
            alias.append((name, ra, dec, None))
            continue
        g = OPENNGC_GROUP.get(r["Type"])
        names = [name] + ([f"M {int(r['M'])}"] if r["M"] else []) + [c.strip() for c in r["Common names"].split(",") if c.strip()]
        for n in names[1:]:
            alias.append((n, ra, dec, g))
        if g is None:
            continue
        mags = [r["B-Mag"], r["V-Mag"]] if g == "gal" else [r["V-Mag"], r["B-Mag"]]
        mag = next((round(float(x), 1) for x in mags if x), None)
        objs.append((g, f"M {int(r['M'])}" if r["M"] else name, ra, dec, mag))
        if r["M"]:
            alias.append((name, ra, dec, g))
    return objs, alias


CATS = ["ACO", "SPT-SZ", "SPT-ECS", "PSZ2", "ACT", "MCXC", "MACS", "eRASS1"]   # bit i of a cluster's catalogue mask = CATS[i]
SZ_PRIORITY = ["SPT-SZ", "SPT-ECS", "ACT", "PSZ2", "MCXC", "eRASS1", "MACS"]  # name, position, redshift and mass come from the first catalogue in this order that has them
SZ_ARCSEC = 120                                                                  # the same cluster in two catalogues: within 2 arcmin


def sz_clusters(path):
    """clusters.csv (cat, name, ra, dec, z, m500 [1e14 Msun]; scripts/fetch_clusters.py) -> (sz, attr, aliases):
    sz = [[name, ra, dec, None]] one row per cluster after merging the catalogues,
    attr = {group: {name: [z|None, M500|None, catalogue mask]}}, aliases = [(name, ra, dec, group)] (the other catalogues' names)."""
    import csv
    import astropy.units as u
    from astropy.coordinates import SkyCoord, search_around_sky

    rows = []
    for r in csv.DictReader(open(path)):
        if r.get("cat") == "BCG":                                     # brightest cluster galaxies were dropped; an old clusters.csv may still have them
            continue
        try:
            ra, dec = float(r["ra"]) % 360, float(r["dec"])
        except (ValueError, KeyError):
            continue
        f = lambda k: (float(r[k]) if r.get(k) not in (None, "") else None)
        try:
            z, m = f("z"), f("m500")
        except ValueError:
            continue
        z = round(z, 5) if z is not None and 0 < z < 5 else None
        m = round(m, 3) if m is not None and m > 0 else None
        rows.append((r["cat"], re.sub(r"\s+", " ", r["name"]).strip(), ra, dec, z, m))
    sz, attr_sz, alias = [], {}, []
    if rows:
        rank = lambda r: SZ_PRIORITY.index(r[0]) if r[0] in SZ_PRIORITY else len(SZ_PRIORITY)
        rows.sort(key=rank)
        c = SkyCoord([r[2] for r in rows] * u.deg, [r[3] for r in rows] * u.deg)
        i, j, _, _ = search_around_sky(c, c, SZ_ARCSEC * u.arcsec)
        parent = list(range(len(rows)))                                                       # union-find over the pairs within 2 arcmin

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x
        for a, b in zip(i, j):
            ra_, rb_ = find(int(a)), find(int(b))
            if ra_ != rb_:
                parent[max(ra_, rb_)] = min(ra_, rb_)
        comp = {}
        for k in range(len(rows)):
            comp.setdefault(find(k), []).append(k)
        for k in sorted(comp):
            m = [rows[x] for x in comp[k]]                                                    # priority order
            first = m[0]
            z = next((x[4] for x in m if x[4]), None)
            mass = next((x[5] for x in m if x[5]), None)
            mask = sum(1 << CATS.index(x[0]) for x in m if x[0] in CATS)
            name = first[1]
            if name in attr_sz:                                                               # two clusters with one name (should not happen): keep the first
                continue
            sz.append([name, round(first[2], 5), round(first[3], 5), None])
            attr_sz[name] = [z, mass, mask]
            alias += [(x[1], first[2], first[3], "sz") for x in m[1:] if x[1] != name]
    attr = {"sz": attr_sz} if attr_sz else {}
    return sz, attr, alias


def dso_extra(d, base, pgc_maglim=15.0):
    """Extra deep-sky objects for the lazily loaded skyextra.json: OpenNGC (NGC/IC/Messier, nebulae), the Stellarium catalogue (planetary nebulae,
    galactic nebulae, Abell/ACO clusters), PGC galaxies and ACO clusters from SIMBAD (fetch_dso.py). An object within 45 arcsec (galaxy clusters:
    3 arcmin) of one that is already in `base` (d3-celestial) or earlier in the list is dropped; its names stay searchable as aliases.
    Returns {"dso": {group: [[name, ra, dec, mag]]}, "pgc": {"n", "b"}, "names": [[name, ra, dec, group]]}."""
    import base64
    import csv
    import astropy.units as u
    from astropy.coordinates import Angle, SkyCoord

    base_obj = [(g, o) for g, l in base.items() for o in l]
    known = [(g, o[0], o[1], o[2]) for g, o in base_obj]
    ra_k, de_k = [k[2] for k in known], [k[3] for k in known]
    new = {k: [] for k in list(base) + ["nb", "hcg", "arp", "sz"]}
    attr, clz = {}, {}                                      # attr: per-group {name: [z, M500, catalogue mask]}; clz: redshifts of ACO clusters
    alias = []                                              # (name, ra, dec, group | None)
    pgc = []                                                # (mag, pgc number, ra, dec)

    cand = []                                               # (group | 'pgc', payload, ra, dec, other names); list order = priority
    f = os.path.join(d, "openngc.csv")
    if os.path.exists(f):
        objs, al = openngc(f)
        alias += [(n, ra, dec, g) for n, ra, dec, g in al]
        cand += [(g, [n, ra, dec, m], ra, dec, []) for g, n, ra, dec, m in objs]
    f = os.path.join(d, "stellarium.txt")
    if os.path.exists(f):
        cand += [(g, [n, ra, dec, m], ra, dec, oth) for g, n, ra, dec, m, oth in stellarium(f)]
    f = os.path.join(d, "aco.csv")
    if os.path.exists(f):
        for r in csv.DictReader(open(f)):
            try:
                ra, dec = float(r["ra"]), float(r["dec"])
            except ValueError:
                continue
            nm = re.sub(r"\s+", " ", r["aco"]).strip()
            if _z(r.get("z", "")):
                clz[nm] = _z(r["z"])                                                  # SIMBAD's redshift of the cluster (Stellarium has none for ACO clusters)
            cand.append(("cl", [nm, round(ra % 360, 5), round(dec, 5), None], ra, dec, []))
    f = os.path.join(d, "pgc.csv")
    if os.path.exists(f):
        for r in csv.DictReader(open(f)):
            try:
                ra, dec, n = float(r["ra"]), float(r["dec"]), int(re.sub(r"\D", "", r["pgc"]))
            except ValueError:
                continue
            m = next((float(r[k]) for k in ("bmag", "vmag") if r.get(k)), None)
            if m is not None and m <= pgc_maglim:
                cand.append(("pgc", (m, n, ra % 360, dec), ra, dec, []))
    hcg, arp = [], []
    f = os.path.join(d, "stellarium.txt")
    if os.path.exists(f):
        hcg, arp, clz0 = stellarium_extra(f)
        clz.update(clz0)
        new["hcg"], new["arp"] = [o[:4] for o in hcg], [o[:4] for o in arp]
        attr["hcg"] = {o[0]: [o[4], None, 0] for o in hcg if o[4]}
        attr["arp"] = {o[0]: [o[4], None, 0] for o in arp if o[4]}
    f = os.path.join(d, "clusters.csv")
    if os.path.exists(f):
        new["sz"], a2, al2 = sz_clusters(f)
        attr.update(a2)
        alias += al2
    if not cand and not any(new[k] for k in ("hcg", "arp", "sz")):
        return None
    dummy = not cand                                                                  # only Hickson/Arp/SZ data: one inert candidate keeps the matching code simple
    cand = cand or [("pgc", (0.0, 0, 0.0, 0.0), 0.0, 0.0, [])]
    rad = np.array([CLUSTER_ARCSEC if x[0] == "cl" else DUP_ARCSEC for x in cand])
    # one match against what is known (d3-celestial), then within the candidates themselves (list order wins)
    ref = SkyCoord(np.array(ra_k) * u.deg, np.array(de_k) * u.deg) if len(ra_k) else None
    c = SkyCoord(np.array([x[2] for x in cand]) * u.deg, np.array([x[3] for x in cand]) * u.deg)
    if len(ra_k):
        idx, sep, _ = c.match_to_catalog_sky(ref)
    else:                                                                            # nothing known yet
        idx, sep = np.zeros(len(cand), dtype=int), Angle(np.full(len(cand), 1e9) * u.arcsec)
    gone = np.asarray(sep.arcsec < rad)
    # d3 objects of the same name (typed differently, e.g. 'M 31' vs a position offset) also count as duplicates
    names_known = {k[1] for k in known}
    for i, x in enumerate(cand):
        if x[0] != "pgc" and x[1][0] in names_known:
            gone[i] = True
            if sep[i].arcsec >= rad[i]:                                           # same name, far away: keep the d3 position
                idx[i] = next(k for k, kn in enumerate(known) if kn[1] == x[1][0])
    upgraded = set()                                                              # d3-celestial positions have 3 decimals (4 arcsec): take the catalogue's own position (5 decimals) for the same object
    for i in np.flatnonzero(gone):
        k = int(idx[i])
        if cand[i][0] == "pgc" or k in upgraded or sep[i].arcsec >= rad[i]:
            continue
        g0, o = base_obj[k]
        if o[0] == cand[i][1][0] or (sep[i].arcsec < 3 and cand[i][0] == g0):
            o[1], o[2] = round(cand[i][2] % 360, 5), round(cand[i][3], 5)
            known[k] = (g0, o[0], o[1], o[2]); upgraded.add(k)
    print(f"{len(upgraded)} d3-celestial positions replaced by the catalogue's own (5 decimals)")
    for i in np.flatnonzero(gone):
        if cand[i][0] != "pgc":
            for n in [cand[i][1][0]] + cand[i][4]:                                # keep every designation searchable at the known position
                alias.append((n, known[idx[i]][2], known[idx[i]][3], known[idx[i]][0]))
    keep = [i for i in range(len(cand)) if not gone[i]]
    c2 = c[keep]
    if len(keep) >= 2:
        i2, s2, _ = c2.match_to_catalog_sky(c2, nthneighbor=2)                    # nearest other candidate
    else:
        i2, s2 = np.zeros(len(keep), dtype=int), Angle(np.full(len(keep), 1e9) * u.arcsec)
    drop = set()
    for k, i in enumerate(keep):
        j = int(i2[k])
        if s2[k].arcsec < rad[i] and keep[j] != i and (cand[i][0] == "pgc" or (cand[keep[j]][0] != "pgc" and keep[j] < i)):
            drop.add(i)                                                          # PGC loses against anything; otherwise the first wins
    for i in keep:
        if i in drop:
            continue
        g, p, ra, dec, oth = cand[i]
        if g == "pgc":
            pgc.append(p)
        else:
            new[g].append(p)
            alias += [(n, ra, dec, g) for n in oth]
    if dummy:
        pgc = []
    pgc.sort(key=lambda r: r[0])
    arr = np.zeros(len(pgc), dtype=[("ra", "<u2"), ("de", "<u2"), ("id", "<u4"), ("mag", "u1")])
    for k, (m, n, ra, dec) in enumerate(pgc):
        arr[k] = (round(ra / 360 * 65535) & 0xFFFF, round((dec + 90) / 180 * 65535), n, 255 if m is None else min(254, max(0, round(m * 10))))
    for k in new:
        new[k].sort(key=lambda r: (r[3] is None, r[3] or 0))
    seen = set()
    names = []
    for n, ra, dec, g in alias:                                                   # aliases: [name, ra, dec] + the object's group where known (the viewer offers a NED link for galaxies and clusters)
        if n not in seen:
            seen.add(n)
            names.append([n, round(ra, 5), round(dec, 5)] + ([g] if g else []))
    if clz:
        have = {o[0] for o in base.get("cl", [])} | {o[0] for o in new["cl"]}
        attr["cl"] = {n: [z, None, 1] for n, z in clz.items() if n in have}                  # bit 0 = ACO
    attr = {k: v for k, v in attr.items() if v}
    out = {"dso": {k: v for k, v in new.items() if v}, "names": names, "cats": CATS, **({"attr": attr} if attr else {}),
           "credit": "NGC/IC/Messier and nebulae: OpenNGC (CC-BY-SA-4.0, Mattia Verga); planetary nebulae, galactic nebulae and Abell/ACO clusters: Stellarium deep-sky catalogue "
                     "(compiled from SIMBAD, NED and VizieR); PGC galaxies: SIMBAD (CDS)."}
    if len(pgc):
        out["pgc"] = {"n": len(pgc), "b": base64.b64encode(arr.tobytes()).decode()}
    return out


def releases_layer(path):
    """data/releases.csv (scripts/filter_releases.py: tileId, RA, Dec, 0/1 columns DR2, DR3, ...) -> the "releases" entry of skyextra.json, or None.
    Per release the tiles that are new compared with the previous one, packed as 8 bytes each (uint32 tile id, uint16 RA * 100, uint16 (Dec + 90) * 100,
    little endian, base64); the viewer adds them up (DR3 = DR2 + its "new" tiles)."""
    import base64
    import csv
    if not path or not os.path.exists(path):
        return None
    import gzip
    rows = list(csv.DictReader((gzip.open(path, "rt") if path.endswith(".gz") else open(path))))
    if not rows:
        return None
    low = {c.lower(): c for c in rows[0]}                                   # column names in any letter case
    rel = sorted([c for c in rows[0] if re.fullmatch(r"DR\d+", c, re.I)], key=lambda c: int(c[2:]))
    idc = next((low[c] for c in ("tileid", "tile_id", "row") if c in low), None)
    rac, decc = low.get("ra"), low.get("dec")
    if not rel or not idc or not rac or not decc:
        raise SystemExit(f"{path}: expected the columns tileId, RA, Dec and DR2 / DR3 ... as written by scripts/filter_releases.py; it has {list(rows[0])}")
    ids = np.array([int(r[idc]) for r in rows], dtype=np.uint32)
    ra = np.array([float(r[rac]) % 360 for r in rows])
    dec = np.array([float(r[decc]) for r in rows])
    out, prev = {"order": []}, np.zeros(len(rows), dtype=bool)
    for c in rel:
        flag = np.array([r[c] == "1" for r in rows])
        if (prev & ~flag).any():
            print(f"  {c} does not contain {int((prev & ~flag).sum())} tiles of the previous release: they stay in it", file=sys.stderr)
        new = flag & ~prev
        arr = np.zeros(int(new.sum()), dtype=[("id", "<u4"), ("ra", "<u2"), ("dec", "<u2")])
        arr["id"], arr["ra"] = ids[new], np.round(ra[new] * 100) % 36000
        arr["dec"] = np.round((dec[new] + 90) * 100)
        out[c] = {"n": len(arr), "b": base64.b64encode(arr.tobytes()).decode()}
        out["order"].append(c)
        prev |= flag
    return out


def ebv_layer(d):
    """dso/ebv.json (scripts/make_ebv.py: the Planck E(B-V) raster) -> the "ebv" entry of skyextra.json, or None"""
    f = os.path.join(d, "ebv.json")
    if not os.path.exists(f):
        return None
    e = json.load(open(f))
    if not {"w", "h", "lo", "hi", "png"} <= set(e):
        raise SystemExit(f"{f}: not an E(B-V) raster written by scripts/make_ebv.py")
    return e


def milky_way(d, px=0.25, bmax=30.0):
    """d3-celestial mw.json (5 nested brightness outlines, GeoJSON on the sphere) -> a small galactic (l, b) brightness raster.

    The outer outline of the lowest level consists of two loops that run once around the whole sky (north and south edge of the
    band): they are not contractible, so a plain polygon fill of the projected rings flips inside and outside with the view.
    Rasterising once in galactic coordinates avoids that. Returns {"w","h","bmax","png"} (8-bit PNG, base64, 0..255 = 0..5 levels)."""
    import base64
    import io
    import astropy.units as u
    from astropy.coordinates import Angle, SkyCoord
    from PIL import Image, ImageChops, ImageDraw, ImageFilter
    path = os.path.join(d, "mw.json")
    if not os.path.exists(path):
        return None
    W, H = int(360 / px), int(2 * bmax / px)

    def xy(l, b):
        return list(zip((np.asarray(l) / 360 * W).tolist(), ((bmax - np.asarray(b)) / (2 * bmax) * H).tolist()))

    def galactic(ring):
        a = np.asarray(ring, dtype=float)
        c = SkyCoord(a[:, 0] * u.deg, a[:, 1] * u.deg, frame="icrs").galactic
        l = np.degrees(np.unwrap(np.radians(c.l.deg)))
        return l, c.b.deg

    total = np.zeros((H, W), dtype=float)
    for f in json.load(open(path))["features"]:
        acc = Image.new("1", (W, H), 0)
        loops = []
        for poly in f["geometry"]["coordinates"]:
            for ring in poly:
                l, b = galactic(ring)
                turns = (l[-1] - l[0]) / 360
                if abs(turns) > 0.5:                      # runs around the sky: north/south edge of the band
                    if turns < 0:
                        l, b = l[::-1], b[::-1]
                    loops.append((l, b))
                    continue
                for k in (-1, 0, 1):                      # ordinary ring: also draw it shifted over the l = 0/360 seam
                    m = Image.new("1", (W, H), 0)
                    ImageDraw.Draw(m).polygon(xy(l + 360 * k, b), fill=1)
                    acc = ImageChops.logical_xor(acc, m)
        if len(loops) == 2:
            loops.sort(key=lambda t: t[1].mean())         # south, north
            def tripled(l, b):
                return np.concatenate([l - 360, l, l + 360]), np.concatenate([b, b, b])
            (ls, bs), (ln, bn) = tripled(*loops[0]), tripled(*loops[1])
            m = Image.new("1", (W, H), 0)
            ImageDraw.Draw(m).polygon(xy(np.concatenate([ln, ls[::-1]]), np.concatenate([bn, bs[::-1]])), fill=1)
            acc = ImageChops.logical_xor(acc, m)
        total += np.asarray(acc, dtype=float)
    img = Image.fromarray(np.uint8(total / 5 * 255), "L").filter(ImageFilter.GaussianBlur(1.2))
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return {"w": W, "h": H, "bmax": bmax, "png": base64.b64encode(buf.getvalue()).decode()}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("indir", nargs="?", help="directory with the DR1_<PARENT>_MER_public.fits tile-metadata tables (ESA archive); not needed with --tiling")
    ap.add_argument("--tiling", help="an existing data/DR1_tiling.fits (centres and corner footprints already merged): use it instead of indir and --vis-tiles")
    ap.add_argument("--constellations", default="d3-celestial/data", help="d3-celestial data directory (default d3-celestial/data: a git clone of github.com/ofrohn/d3-celestial in the repository)")
    ap.add_argument("--vis-tiles", help="CSV from ESA TAP: SELECT tile_index,ra,dec,release_name,stc_s FROM dr1.mosaic_product WHERE filter_name='VIS'")
    ap.add_argument("--fits", default="data/DR1_tiling.fits")
    ap.add_argument("--json", default="src/euzoom/static/skymap.json")
    ap.add_argument("--dso-extra", default="dso", help="directory written by scripts/fetch_dso.py, fetch_clusters.py and make_ebv.py (default dso/, used when it exists): also writes skyextra.json next to --json")
    ap.add_argument("--releases", default="data/releases.csv", help="tiles of the later data releases, written by scripts/filter_releases.py (default data/releases.csv, used when it exists)")
    ap.add_argument("--no-dso-extra", action="store_true", help="do not write skyextra.json (skip dso/)")
    ap.add_argument("--pgc-maglim", type=float, default=15.0, help="magnitude limit of the PGC galaxies in skyextra.json")
    a = ap.parse_args()
    if not os.path.exists(os.path.join(a.constellations, "constellations.lines.json")):
        raise SystemExit(f"no d3-celestial data in {a.constellations}: git clone https://github.com/ofrohn/d3-celestial into the repository, or give --constellations")
    if a.tiling:
        t = Table.read(a.tiling)
        if "RA1" not in t.colnames:
            raise SystemExit(f"{a.tiling} has no footprint corners (RA1..DEC4); give indir and --vis-tiles instead")
        corners = True
    else:
        if not a.indir:
            raise SystemExit("give indir (the DR1_*_MER_public.fits tables) or --tiling data/DR1_tiling.fits")
        t = merge(a.indir)
        os.makedirs(os.path.dirname(a.fits) or ".", exist_ok=True)
        if a.vis_tiles:
            t = apply_footprints(t, vis_footprints(a.vis_tiles))
        write_fits(t, a.fits, nominal=bool(a.vis_tiles))
        corners = bool(a.vis_tiles)
    good = np.isfinite(t["RA"]) & np.isfinite(t["DEC"])
    tiles = {}
    for p in sorted(set(t["PARENT"])):
        m = good & (t["PARENT"] == p)
        if corners:   # corners as integer offsets (1e-3 deg) from the centre, RA offsets wrapped
            def off(row):
                if not np.isfinite(row["RA1"]):   # no archive footprint: the viewer falls back to a square
                    return None
                c = []
                for k in range(1, 5):
                    c += [int(round(((row[f"RA{k}"] - row["RA"] + 180) % 360 - 180) * 1000)), int(round((row[f"DEC{k}"] - row["DEC"]) * 1000))]
                return c
            tiles[p] = [[int(r["TILE_INDEX"]), round(float(r["RA"]), 4), round(float(r["DEC"]), 4)] + ([c] if (c := off(r)) else []) for r in t[m]]
        else:
            tiles[p] = [[int(i), round(float(r), 3), round(float(d), 3)] for i, r, d in zip(t["TILE_INDEX"][m], t["RA"][m], t["DEC"][m])]
    ln, nm = constellations(a.constellations)
    base = dsos(a.constellations)
    if a.dso_extra and not a.no_dso_extra and not os.path.isdir(a.dso_extra):
        print(f"no {a.dso_extra}/ directory: skyextra.json is not rebuilt (scripts/fetch_dso.py makes it)", file=sys.stderr)
    if a.dso_extra and not a.no_dso_extra and os.path.isdir(a.dso_extra):
        ex = dso_extra(a.dso_extra, base, a.pgc_maglim)
        eb, rl = ebv_layer(a.dso_extra), releases_layer(a.releases)
        if rl:                                                                         # EWS tiles of DR2 / DR3 (filter_releases.py)
            ex = ex or {"dso": {}, "names": [], "cats": CATS, "credit": ""}
            ex["releases"] = rl
        if eb:                                                                         # Planck E(B-V) raster (make_ebv.py); works without any catalogue data
            ex = ex or {"dso": {}, "names": [], "cats": CATS, "credit": ""}
            ex["ebv"] = eb
            ex["credit"] = (ex.get("credit", "") + " " + eb.get("credit", "")).strip()
        if ex:
            xp = os.path.join(os.path.dirname(a.json) or ".", "skyextra.json")
            with open(xp, "w") as f:
                json.dump(ex, f, separators=(",", ":"))
            print(f"{sum(map(len, ex['dso'].values()))} extra objects + {ex.get('pgc', {}).get('n', 0)} PGC galaxies + {len(ex['names'])} aliases{' + E(B-V) map' if 'ebv' in ex else ''}{' + releases ' + '/'.join(ex['releases']['order']) if 'releases' in ex else ''} -> {xp} ({os.path.getsize(xp) / 1e6:.2f} MB)")
    with open(a.json, "w") as f:
        json.dump({"tileSize": 0.5333, "tiles": tiles, "lines": ln, "names": nm, "mw": milky_way(a.constellations), "stars": stars(a.constellations), "dso": base,
                   "credit": "Constellations, stars, deep-sky objects: d3-celestial (BSD-3, Olaf Frohn). Tiles: Euclid DR1 (ESA archive tile table)."}, f, separators=(",", ":"))
    print(f"{len(t)} rows ({int((~good).sum())} without position) -> {a.fits if not a.tiling else '(unchanged ' + a.tiling + ')'}; {sum(map(len, tiles.values()))} tiles, {len(ln)} line segments -> {a.json}")


if __name__ == "__main__":
    main()
