#!/usr/bin/env python3
"""Planck dust E(B-V) map (HEALPix FITS) -> dso/ebv.json, a small galactic raster for the sky-map globe.

    python scripts/make_ebv.py HFI_CompMap_ThermalDustModel_2048_R1.20.fits dso/ebv.json
    python scripts/make_tiling.py --tiling data/DR1_tiling.fits   # (reads d3-celestial/data and dso/ by default) merges ebv.json into skyextra.json

Input : a HEALPix map in galactic coordinates with an E(B-V) column, e.g. the Planck 2013 dust model
        (Planck Collaboration XI 2014), file HFI_CompMap_ThermalDustModel_2048_R1.20.fits from the Planck Legacy Archive / IRSA
        (about 1 GB; column EBV).  --column names another column; the script lists the columns if it cannot find one.
Output: {"w", "h", "lo", "hi", "png"}: an 8-bit PNG of w x h pixels, galactic longitude 0..360 to the right, latitude +90 at the top;
        pixel value v = 255 * (log10(E(B-V)) - lo) / (hi - lo), so the viewer needs no other file.  Default 0.5 deg pixels (about 150-250 kB).
Needs : numpy, astropy, astropy-healpix (pip install astropy-healpix), Pillow.
Method: the map is averaged to the smallest nside whose pixels are at most half the output pixel size (--res 0.5: nside 256, 0.23 deg;
        --res 0.25: nside 512; nested pixels share a parent), then looked up at the centre of each output pixel,
        so the 1.7 arcmin Planck pixels are averaged and not aliased."""
import argparse
import base64
import io
import json
import sys

import numpy as np

LO, HI = -2.5, 1.5                                          # log10 E(B-V) range of the 8-bit code: 0.003 .. 32 mag


def find_column(names, want):
    low = {n.lower(): n for n in names}
    if want:
        if want.lower() in low:
            return low[want.lower()]
        raise SystemExit(f"no column {want!r}; the file has: {', '.join(names)}")
    for k in ("ebv", "e(b-v)", "ebv_mean", "ebv_sfd"):
        if k in low:
            return low[k]
    c = [n for n in names if "ebv" in n.lower() and "err" not in n.lower()]
    if c:
        return c[0]
    raise SystemExit("no E(B-V) column found; the file has: " + ", ".join(names) + "  (use --column)")


def read_map(path, column):
    """-> (values in NESTED order, nside); columns of the first table extension that has the E(B-V) column"""
    from astropy.io import fits
    with fits.open(path, memmap=True) as h:
        for hdu in h[1:]:
            names = hdu.columns.names if hasattr(hdu, "columns") and hdu.columns else []
            if not names:
                continue
            col = find_column(names, column)
            order = str(hdu.header.get("ORDERING", "RING")).strip().upper()
            coord = str(hdu.header.get("COORDSYS", "G")).strip().upper()
            if coord.startswith(("C", "Q")) or coord.startswith("EQ"):
                raise SystemExit(f"the map is in {coord} coordinates; a galactic map is needed")
            a = np.asarray(hdu.data[col], dtype=np.float64).ravel()
            nside = int(hdu.header.get("NSIDE", round(np.sqrt(a.size / 12))))
            print(f"{path}: column {col}, nside {nside}, {order}, {a.size} pixels", file=sys.stderr)
            if order.startswith("RING"):
                from astropy_healpix.core import nested_to_ring
                a = a[nested_to_ring(np.arange(a.size), nside)]                   # a_nested[i] = a_ring[ring index of nested pixel i]
            return a, nside
    raise SystemExit("no table with columns in " + path)


def averaging_nside(res, nside_map):
    """smallest power of two whose HEALPix pixels (about 58.6 deg / nside across) are at most res / 2, not above the map's own nside"""
    n = 1
    while 58.6 / n > res / 2 and n < nside_map:
        n *= 2
    return n


def degrade(a, nside, to):
    """mean over the children of each nested parent pixel; bad values (NaN, UNSEEN, <= -1e30) are ignored"""
    a = np.where(np.isfinite(a) & (a > -1e30), a, np.nan)
    f = (nside // to) ** 2
    with np.errstate(all="ignore"):
        return np.nanmean(a.reshape(-1, f), axis=1)


def raster(m, nside, res):
    from astropy_healpix import HEALPix
    import astropy.units as u
    from astropy.coordinates import Galactic
    w, h = int(round(360 / res)), int(round(180 / res))
    l = (np.arange(w) + 0.5) * res
    b = 90 - (np.arange(h) + 0.5) * res
    L, B = np.meshgrid(l, b)
    hp = HEALPix(nside=nside, order="nested", frame=Galactic())
    idx = hp.lonlat_to_healpix(L.ravel() * u.deg, B.ravel() * u.deg)
    v = m[idx].reshape(h, w)
    return v


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("fits", help="HEALPix FITS map with an E(B-V) column (galactic)")
    ap.add_argument("out", nargs="?", default="dso/ebv.json")
    ap.add_argument("--column", help="E(B-V) column name (default: EBV)")
    ap.add_argument("--res", type=float, default=0.5, help="output pixel size in degrees (default 0.5; 0.25 = four times the size); the averaging nside follows from it: pixels at most half this size")
    a = ap.parse_args()
    from PIL import Image
    m, nside = read_map(a.fits, a.column)
    to = averaging_nside(a.res, nside)
    if to < nside:
        m = degrade(m, nside, to)
    v = raster(m, to, a.res)
    ok = np.isfinite(v) & (v > 0)
    code = np.zeros(v.shape, dtype=np.uint8)
    code[ok] = np.clip(np.round(255 * (np.log10(v[ok]) - LO) / (HI - LO)), 0, 255).astype(np.uint8)
    img = Image.fromarray(code, "L")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    out = {"w": img.width, "h": img.height, "lo": LO, "hi": HI,
           "png": base64.b64encode(buf.getvalue()).decode(),
           "credit": "Planck dust E(B-V): Planck Collaboration XI (2014), A&A 571, A11; Planck Legacy Archive (ESA) / IRSA."}
    with open(a.out, "w") as f:
        json.dump(out, f, separators=(",", ":"))
    good = v[ok]
    print(f"-> {a.out}: {img.width} x {img.height}, {len(buf.getvalue()) / 1e3:.0f} kB PNG; E(B-V) {good.min():.4f} .. {good.max():.2f}, "
          f"median {np.median(good):.3f}; {int((~ok).sum())} empty pixels", file=sys.stderr)


if __name__ == "__main__":
    main()
