"""Turn a (gigapixel) TIFF with an embedded WCS into a static tile pyramid.

Input : TIFF as written by `eummy` (uncompressed uint16/uint8 RGB or grey, WCS as a JSON object in the
        ImageDescription tag; a FITS-card style description is also accepted).
Output: <out>/info.json            image size, tile layout, WCS
        <out>/info.js              the same, as a script (lets a page opened from file:// skip fetch())
        <out>/<z>/<x>_<y>.jpg|webp z=0 is full resolution, z=maxLevel fits in one tile
        <out>/index.html, euzoom.js, skymap.json   a ready-to-open viewer page (unless viewer=False)

Memory is bounded by one band of tile rows (tile_size x width). Uncompressed TIFFs are memory-mapped;
compressed/tiled ones go through tifffile's zarr store. Intermediate pyramid levels live in temporary
uint8 memmaps, so JPEG loss is not compounded from level to level.
"""
import html
import json
import math
import os
import re
import shutil
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import tifffile
from PIL import Image

from . import viewer_js_path

WCS_KEYS = ["CTYPE1", "CTYPE2", "CRVAL1", "CRVAL2", "CRPIX1", "CRPIX2", "CD1_1", "CD1_2", "CD2_1",
            "CD2_2", "CDELT1", "CDELT2", "PC1_1", "PC1_2", "PC2_1", "PC2_2", "CROTA2", "CUNIT1",
            "CUNIT2", "RADESYS", "EQUINOX", "RA", "DEC", "LONPOLE", "LATPOLE"]


def parse_description(desc):
    """ImageDescription -> dict. JSON first (eummy), then FITS-style 'KEY = value' lines/cards."""
    desc = desc.strip()
    try:
        d = json.loads(desc)
        if isinstance(d, dict):
            return d
    except ValueError:
        pass
    out = {}
    text = desc.replace("\x00", "")
    cards = [text[i:i + 80] for i in range(0, len(text), 80)] if "\n" not in text else text.splitlines()
    for c in cards:
        m = re.match(r"\s*([A-Z0-9_\-]{1,8})\s*=\s*([^/]*)", c)
        if not m:
            continue
        k, v = m.group(1), m.group(2).strip()
        if v.startswith("'"):
            out[k] = v.strip("' ").strip()
        else:
            try:
                out[k] = float(v)
            except ValueError:
                pass
    return out


def tiles_from_meta(meta):
    """Tile numbers of a mosaic from the ImageDescription: every 9-digit number in the values of MERGED_FROM (written by merge_tiles.py: the
    input file names, e.g. TILE101838031.tif) and of keys that start with TILE (TILES as a JSON list or as a string, TILES / TILE1 / TILE2 ...
    as FITS-style cards; TILE_INDEX is also accepted). Order kept, duplicates dropped."""
    out, seen = [], set()
    for k, v in meta.items():
        if not (str(k).upper().startswith("TILE") or str(k).upper() == "MERGED_FROM"):
            continue
        for n in re.findall(r"(?<!\d)\d{9}(?!\d)", " ".join(str(x) for x in v) if isinstance(v, (list, tuple)) else str(v)):
            if n not in seen:
                seen.add(n); out.append(int(n))
    return out


def open_pixels(path):
    """Return (array-like of shape (H, W, C), description string or None)."""
    tif = tifffile.TiffFile(path)
    page = tif.pages[0]
    desc = page.tags["ImageDescription"].value if "ImageDescription" in page.tags else None
    try:
        arr = tifffile.memmap(path)  # raises for compressed / non-contiguous data
    except Exception:
        try:
            import zarr
            arr = zarr.open(tif.series[0].aszarr(), mode="r")
            print("note: reading compressed/tiled TIFF through zarr", file=sys.stderr)
        except Exception:
            print("warning: cannot memory-map this TIFF; loading it fully into RAM "
                  "(pip install 'euzoom[compressed]' for chunked access)", file=sys.stderr)
            arr = tif.asarray()
    if arr.ndim == 2:
        arr = arr[:, :, None]
    elif arr.ndim == 3 and arr.shape[0] in (3, 4) and arr.shape[2] > 4:  # planar CHW
        arr = np.moveaxis(arr, 0, -1)
    return arr, desc


def to_u8(a):
    if a.dtype == np.uint8:
        return a
    if a.dtype == np.uint16:
        return ((a.astype(np.uint32) * 255 + 32767) // 65535).astype(np.uint8)
    return np.clip(a.astype(np.float32) * 255, 0, 255).astype(np.uint8)  # floats assumed in [0, 1]


def halve(a):
    """2x2 block mean of a uint8 (h, w, c) array; odd edges are replicated."""
    h, w = a.shape[:2]
    if h % 2:
        a = np.concatenate([a, a[-1:]], 0)
    if w % 2:
        a = np.concatenate([a, a[:, -1:]], 1)
    s = (a[0::2, 0::2].astype(np.uint16) + a[1::2, 0::2] + a[0::2, 1::2] + a[1::2, 1::2] + 2) >> 2
    return s.astype(np.uint8)


class _Writer:
    def __init__(self, out, fmt, quality, pool):
        self.out, self.fmt, self.q, self.pool, self.futs = out, fmt, quality, pool, []

    def _save(self, z, x, y, tile):
        d = os.path.join(self.out, str(z))
        os.makedirs(d, exist_ok=True)
        im = Image.fromarray(tile[:, :, 0] if tile.shape[2] == 1 else tile[:, :, :3])
        p = os.path.join(d, f"{x}_{y}.{self.fmt}")
        if self.fmt == "jpg":
            im.save(p, "JPEG", quality=self.q, optimize=True, subsampling=0)
        elif self.fmt == "webp":
            im.save(p, "WEBP", quality=self.q, method=4)
        else:
            im.save(p, "PNG", optimize=True)

    def band(self, z, ty, band, T):
        """Write all tiles of one tile-row; `band` is (<=T, w, c) uint8."""
        for tx in range(math.ceil(band.shape[1] / T)):
            tile = np.ascontiguousarray(band[:, tx * T:(tx + 1) * T])
            self.futs.append(self.pool.submit(self._save, z, tx, ty, tile))
        if len(self.futs) > 256:  # keep the queue (and memory) bounded
            self.drain()

    def drain(self):
        for f in self.futs:
            f.result()
        self.futs = []


def write_viewer(out, key, title):
    """Drop index.html + euzoom.js next to the tiles so the folder can be opened (or served) as is."""
    tpl = viewer_js_path().parent.joinpath("viewer.html").read_text(encoding="utf-8")
    page = tpl.replace("{{TITLE}}", html.escape(title)).replace("{{KEY}}", html.escape(key, quote=True))
    with open(os.path.join(out, "index.html"), "w", encoding="utf-8") as f:
        f.write(page)
    shutil.copyfile(str(viewer_js_path()), os.path.join(out, "euzoom.js"))
    sky = viewer_js_path().parent / "skymap.json"           # data of the sky-map dialog (constellations + DR1 tiling)
    if sky.exists():
        shutil.copyfile(str(sky), os.path.join(out, "skymap.json"))
    extra = sky.with_name("skyextra.json")                  # NGC/IC, PGC, ACO objects and names (loaded when needed; optional)
    if extra.exists():
        shutil.copyfile(str(extra), os.path.join(out, "skyextra.json"))


def tile(input, output, tile_size=512, fmt="jpg", quality=88, title=None, jobs=None, tmpdir=None,
         force=False, viewer=True, progress=True):
    """Build the pyramid in `output`; returns the info dict that was written to info.json."""
    arr, desc = open_pixels(input)
    H, W, C = arr.shape
    T = tile_size
    meta = parse_description(desc) if desc else {}
    wcs = {k: meta[k] for k in WCS_KEYS if k in meta and meta[k] is not None}
    has_wcs = all(k in wcs for k in ("CRPIX1", "CRPIX2", "CTYPE1", "CTYPE2")) and (
        ("CRVAL1" in wcs or "RA" in wcs) and ("CD1_1" in wcs or "CDELT1" in wcs))
    if not has_wcs:
        print("warning: no usable WCS found in ImageDescription; viewer will show pixels only", file=sys.stderr)
        wcs = None
    elif not any(p in str(wcs["CTYPE1"]) for p in ("TAN", "SIN", "ARC")):
        print(f"warning: projection {wcs['CTYPE1']} not supported by the viewer (TAN/SIN/ARC only)", file=sys.stderr)
    print(f"{input}: {W} x {H} px, {C} ch, {arr.dtype}, WCS: {'yes' if wcs else 'no'}")

    sizes = [(W, H)]                      # z=0 full res, halve until everything fits in one tile
    while max(sizes[-1]) > T:
        sizes.append((math.ceil(sizes[-1][0] / 2), math.ceil(sizes[-1][1] / 2)))
    nlev = len(sizes)
    if os.path.exists(output) and force:
        if os.listdir(output) and not os.path.exists(os.path.join(output, "info.json")):     # --force deletes the folder: only a tile pyramid of ours
            raise SystemExit(f"refusing to delete {output}: it is not empty and has no info.json, so it does not look like an earlier euzoom output. "
                             f"Remove it yourself or choose another output folder.")
        shutil.rmtree(output)
    os.makedirs(output, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="euzoom_", dir=tmpdir)
    pool = ThreadPoolExecutor(max_workers=jobs or os.cpu_count() or 2)
    wr = _Writer(output, fmt, quality, pool)
    mm = None
    log = (lambda m: print(m, end="", file=sys.stderr, flush=True)) if progress else (lambda m: None)
    try:
        mm = [None] + [np.memmap(os.path.join(scratch, f"l{z}.u8"), np.uint8, "w+", shape=(h, w, C))
                       for z, (w, h) in enumerate(sizes) if z > 0]
        ntr = math.ceil(H / T)
        for ty in range(ntr):
            band = to_u8(np.asarray(arr[ty * T:(ty + 1) * T]))
            wr.band(0, ty, band, T)
            if nlev > 1:
                half = halve(band)
                y0 = ty * T // 2
                mm[1][y0:y0 + half.shape[0]] = half[: sizes[1][1] - y0]
            log(f"\rlevel 0: tile row {ty + 1}/{ntr}")
        wr.drain()
        for z in range(1, nlev):
            w, h = sizes[z]
            for ty in range(math.ceil(h / T)):
                band = np.asarray(mm[z][ty * T:(ty + 1) * T])
                wr.band(z, ty, band, T)
                if z + 1 < nlev:
                    half = halve(band)
                    y0 = ty * T // 2
                    mm[z + 1][y0:y0 + half.shape[0]] = half[: sizes[z + 1][1] - y0]
            wr.drain()
            log(f"\rlevel {z}/{nlev - 1} done" + " " * 20)
        log("\n")
    finally:
        pool.shutdown()
        mm = None
        shutil.rmtree(scratch, ignore_errors=True)

    info = {"version": 1, "title": title or os.path.splitext(os.path.basename(input))[0],
            "width": W, "height": H, "tileSize": T, "format": fmt, "maxLevel": nlev - 1,
            "levels": [{"z": z, "width": w, "height": h} for z, (w, h) in enumerate(sizes)],
            "wcs": wcs}
    tiles = tiles_from_meta(meta)
    if tiles:                                                  # the DR1 tiles a mosaic (merge_tiles) is made of: the sky map outlines exactly these
        info["tiles"] = tiles
    with open(os.path.join(output, "info.json"), "w") as f:
        json.dump(info, f, indent=1)
    key = os.path.basename(os.path.abspath(output))
    with open(os.path.join(output, "info.js"), "w") as f:
        f.write("window.EUZOOM_INFO=window.EUZOOM_INFO||{};window.EUZOOM_INFO[%s]=%s;\n" % (json.dumps(key), json.dumps(info)))
    if viewer:
        write_viewer(output, key, info["title"])
    print(f"wrote {output}: {nlev} levels" + (f", open {os.path.join(output, 'index.html')}" if viewer else ""))
    return info
