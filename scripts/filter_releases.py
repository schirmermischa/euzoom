#!/usr/bin/env python3
"""Which EWS tiles of field_all_sky_overview.fits lie inside the DR2 / DR3 HEALPix coverage maps?  -> data/releases.csv (small).

    python scripts/filter_releases.py                       # field_all_sky_overview.fits DR2_healpix.fits DR3_healpix.fits in the current directory
    python scripts/filter_releases.py overview.fits DR2=dr2.fits DR3=dr3.fits -o data/releases.csv
    python scripts/filter_releases.py --inspect FILE...     # only print columns, header keywords and the guessed layout

Output: one row per tile of the overview file (its identifier and ra / dec columns plus every simple column of the table) and one 0/1 column per
release (DR2, DR3, ...): 1 where the tile centre falls on a map pixel that is covered (value finite, not the HEALPix UNSEEN and > --min, default 0).

Maps handled (the 1 GB DR3 map is memory-mapped, only the pixels of the tile centres are read):
  * full-sky maps, RING or NESTED, one value per pixel or 1024 pixels per table row (the usual healpy layout), galactic (COORDSYS G) or celestial;
  * multi-order coverage maps (MOC, ORDERING NUNIQ, one UNIQ column): a tile is covered when its centre lies in a listed cell;
  * partial maps with a pixel-number column (PIXEL, HPIX, ... or the first integer column when there are fewer rows than pixels), where being listed is
    being covered (a value column is used too, if there is one).
Needs numpy, astropy, astropy-healpix."""
import argparse
import csv
import gzip
import os
import sys

import numpy as np

UNSEEN = -1.6375e30
INDEX_NAMES = ("PIXEL", "PIX", "HPIX", "HPIXEL", "HEALPIX", "HEALPIX_PIXEL", "PIXEL_INDEX", "INDEX", "IPIX", "NPIX")
RA_NAMES = ("ra", "ra_deg", "ra_center", "ra_centre", "racen", "raj2000", "ra_average", "ra_mean", "ra_tile", "ra_field")
DEC_NAMES = ("dec", "dec_deg", "dec_center", "dec_centre", "deccen", "dej2000", "decj2000", "dec_average", "dec_mean", "dec_tile", "dec_field")
ID_NAMES = ("tileid", "tile_id", "tile_index", "tileindex", "tile", "field_id", "fieldid", "field", "id", "name", "obsid", "index")


def tables(path):
    """[(hdu index, hdu)] of the table extensions of a FITS file (opened memory-mapped; the caller closes it)"""
    from astropy.io import fits
    h = fits.open(path, memmap=True)
    out = [(i, x) for i, x in enumerate(h) if i > 0 and getattr(x, "columns", None) is not None and x.columns.names]
    if not out:
        raise SystemExit(f"{path}: no table extension")
    return h, out


def pick(names, wanted, what):
    low = {n.lower(): n for n in names}
    for w in wanted:
        if w in low:
            return low[w]
    raise SystemExit(f"no {what} column found; the table has: {', '.join(names)}")


def read_overview(path):
    h, tabs = tables(path)
    hdu = tabs[0][1]
    names = hdu.columns.names
    ra, dec = pick(names, RA_NAMES, "RA"), pick(names, DEC_NAMES, "Dec")
    data = hdu.data
    cols = {}
    for n in names:
        a = np.asarray(data[n])
        if a.ndim == 1:                                                  # simple columns only; arrays (footprints, ...) are not copied
            cols[n] = a
    r, d = np.asarray(data[ra], dtype=float), np.asarray(data[dec], dtype=float)
    idc = next((n for w in ID_NAMES for n in names if n.lower() == w and n in cols), None)
    print(f"{path}: {len(r)} tiles, columns {ra}, {dec}" + (f", identifier {idc}" if idc else ", no identifier column (the row number is used)"), file=sys.stderr)
    h.close()
    return cols, r % 360, d, ra, dec, idc


def describe(path):
    """layout guess of a HEALPix file: dict(kind full|partial, hdu, column, nside, order, frame, shape)"""
    h, tabs = tables(path)
    for i, hdu in tabs:
        hd, names = hdu.header, hdu.columns.names
        nside = hd.get("NSIDE")
        order = str(hd.get("ORDERING", "RING")).strip().upper()
        coord = str(hd.get("COORDSYS", "C")).strip().upper()
        up = {n.upper(): n for n in names}
        if order == "NUNIQ" or "UNIQ" in up:                                                       # multi-order coverage map: cell numbers 4 * 4^order + nested pixel
            info = dict(path=path, hdu=i, kind="moc", column=up.get("UNIQ", names[0]), nside=None, order="NUNIQ", frame="galactic" if coord.startswith("G") else "icrs",
                        columns=names, rows=len(hdu.data), coordsys=coord, index=None, width=None)
            h.close()
            return info
        idx = next((up[k] for k in INDEX_NAMES if k in up), None)                                   # explicit list of pixel numbers
        if idx is None and hd.get("NSIDE") and len(hdu.data) < 12 * int(hd["NSIDE"]) ** 2 // max(1, np.asarray(hdu.data[names[0]][:1]).size):
            ints = [n for n in names if hdu.columns[n].format.lstrip("0123456789")[:1] in "JKI"]     # fewer rows than pixels: the first integer column is the pixel list
            idx = ints[0] if ints else None
        partial = idx is not None
        vals = [n for n in names if n != idx]
        info = dict(index=idx, path=path, hdu=i, nside=int(nside) if nside else None, order=order, frame="galactic" if coord.startswith("G") else "icrs",
                    columns=names, kind="partial" if partial else "full", rows=len(hdu.data) if hdu.data is not None else 0, coordsys=coord,
                    column=vals[0] if vals else None, width=None)
        if vals and not partial:
            d0 = hdu.data[vals[0]]
            info["width"] = d0.shape[1] if d0.ndim == 2 else 1
            if info["nside"] is None:
                info["nside"] = int(round(np.sqrt(info["rows"] * info["width"] / 12)))
        h.close()
        return info
    raise SystemExit(f"{path}: nothing to read")


def covered(path, ra, dec, column=None, vmin=0.0):
    """bool array: tile centres on covered pixels of the HEALPix file"""
    import astropy.units as u
    from astropy.coordinates import SkyCoord
    from astropy_healpix import HEALPix
    info = describe(path)
    if column:
        if column not in info["columns"]:
            raise SystemExit(f"{path}: no column {column}; it has {', '.join(info['columns'])}")
        info["column"] = column
    if not info["nside"] and info["kind"] != "moc":
        raise SystemExit(f"{path}: no NSIDE in the header")
    c = SkyCoord(ra * u.deg, dec * u.deg, frame="icrs")
    lon, lat = (c.galactic.l, c.galactic.b) if info["frame"] == "galactic" else (c.ra, c.dec)
    h, tabs = tables(path)
    hdu = dict(tabs)[info["hdu"]]
    if info["kind"] == "moc":
        uniq = np.asarray(hdu.data[info["column"]], dtype=np.int64).ravel()
        lev = (np.floor(np.log2(np.maximum(uniq, 4) / 4)) // 2).astype(int)                    # uniq = 4 * 4^order + ipix, 4^order <= uniq / 4 < 4 * 4^order
        ok = np.zeros(len(lon), dtype=bool)
        for o in np.unique(lev):
            cells = np.sort(uniq[lev == o] - 4 * 4 ** int(o))
            pi = HEALPix(nside=2 ** int(o), order="nested").lonlat_to_healpix(lon, lat)
            k = np.searchsorted(cells, pi)
            k[k >= len(cells)] = 0
            ok |= cells[k] == pi
        h.close()
        print(f"{path}: MOC with {len(uniq)} cells of orders {int(lev.min())}..{int(lev.max())} -> {int(ok.sum())} of {len(ok)} tile centres covered", file=sys.stderr)
        return ok
    hp = HEALPix(nside=info["nside"], order="nested" if info["order"].startswith("NEST") else "ring")
    pix = hp.lonlat_to_healpix(lon, lat)
    if info["kind"] == "partial":
        listed = np.asarray(hdu.data[info["index"]], dtype=np.int64).ravel()
        order = np.argsort(listed)
        k = np.searchsorted(listed[order], pix)
        k[k >= len(listed)] = 0
        hit = listed[order][k] == pix
        if info["column"]:
            v = np.asarray(hdu.data[info["column"]], dtype=float).ravel()[order][k]
            hit &= np.isfinite(v) & (v > UNSEEN / 2) & (v > vmin)
        ok = hit
    else:
        col = hdu.data[info["column"]]
        w = info["width"]
        if pix.max() >= len(col) * w:
            raise SystemExit(f"{path}: {len(col) * w} values for NSIDE {info['nside']} ({12 * info['nside'] ** 2} pixels) and no pixel-index column; columns {info['columns']}: run with --inspect and tell me what it is")
        srt = np.argsort(pix)                                                           # sorted reads: the 1 GB map is memory-mapped
        v = np.empty(len(pix))
        v[srt] = np.asarray(col[pix[srt] // w, pix[srt] % w] if w > 1 else col[pix[srt]], dtype=float)
        ok = np.isfinite(v) & (v > UNSEEN / 2) & (v > vmin)
        u = np.unique(v[np.isfinite(v)])
        print(f"{path}: values at the tile centres: " + (f"{len(u)} distinct, {u[:6].tolist()}" if len(u) <= 6 else f"min {u[0]:.4g}, median {np.median(v[np.isfinite(v)]):.4g}, max {u[-1]:.4g}")
              + f"; {int((v <= vmin).sum())} at or below {vmin}", file=sys.stderr)
    h.close()
    print(f"{path}: nside {info['nside']}, {info['order']}, {info['coordsys']}, {info['kind']}, column {info['column']} -> {int(ok.sum())} of {len(ok)} tile centres covered", file=sys.stderr)
    return ok


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="*", help="overview.fits [NAME=map.fits ...] (default: field_all_sky_overview.fits DR2=DR2_healpix.fits DR3=DR3_healpix.fits)")
    ap.add_argument("-o", "--out", default="data/releases.csv")
    ap.add_argument("--min", type=float, default=0.0, help="a pixel counts as covered when its value is above this (default 0)")
    ap.add_argument("--column", help="value column of the HEALPix files (default: the first)")
    ap.add_argument("--full", action="store_true", help="write every tile and every simple column of the overview (tens of MB); default: only the tiles covered by a release, with id, RA, Dec and the flags")
    ap.add_argument("--inspect", action="store_true", help="only describe the given FITS files")
    a = ap.parse_args()
    if a.inspect:
        for f in a.files:
            h, tabs = tables(f)
            print(f"== {f}")
            for i, x in tabs:
                print(f"  extension {i}: {len(x.data)} rows, columns {x.columns.names}")
                print("  " + "\n  ".join(f"{k} = {x.header[k]!r}" for k in ("NSIDE", "ORDERING", "COORDSYS", "OBJECT", "INDXSCHM", "NPIX", "FIRSTPIX", "LASTPIX", "EXTNAME") if k in x.header))
            h.close()
            try:
                print("  guess:", {k: v for k, v in describe(f).items() if k not in ("columns",)})
            except SystemExit as e:
                print("  guess:", e)
        return
    files = a.files or ["field_all_sky_overview.fits", "DR2=DR2_healpix.fits", "DR3=DR3_healpix.fits"]
    overview, maps = files[0], []
    for f in files[1:]:
        name, _, p = f.partition("=")
        if not p:
            name, p = os.path.basename(f).split("_")[0].split(".")[0], f
        maps.append((name, p))
    cols, ra, dec, rac, decc, idc = read_overview(overview)
    flags = {name: covered(p, ra, dec, a.column, a.min).astype(int) for name, p in maps}
    names = list(flags)
    for i, n in enumerate(names):
        for m in names[i + 1:]:                                              # how the releases relate: DR3 should contain DR2
            print(f"  {n} and {m}: both {int((flags[n] & flags[m]).sum())}, only {n} {int((flags[n] & ~flags[m]).sum())}, only {m} {int((flags[m] & ~flags[n]).sum())}", file=sys.stderr)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    keep = [n for n in cols if n not in flags]
    if not a.full:                                                           # all make_tiling.py needs: id, position, flags -- of the covered tiles
        keep = [n for n in (idc, rac, decc) if n]
    anyrel = np.any([flags[n] for n in names], axis=0) if names else np.ones(len(ra), bool)
    rows = range(len(ra)) if a.full else np.flatnonzero(anyrel)
    opener = gzip.open if a.out.endswith(".gz") else open
    with opener(a.out, "wt", newline="") as f:
        w = csv.writer(f)
        w.writerow(keep + (["row"] if not idc else []) + names)
        for i in rows:
            w.writerow([cols[n][i] if cols[n].dtype.kind not in "fS" else (f"{cols[n][i]:.6f}" if cols[n].dtype.kind == "f" else cols[n][i]) for n in keep]
                       + ([i] if not idc else []) + [int(flags[n][i]) for n in names])
    print(f"-> {a.out}: {len(rows)} of {len(ra)} tiles, " + ", ".join(f"{n} {int(flags[n].sum())}" for n in names), file=sys.stderr)


if __name__ == "__main__":
    main()
