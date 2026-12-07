"""Synthetic eummy-style TIFF: uint16 RGB, WCS as JSON in ImageDescription, stars at known sky positions."""
import json
import numpy as np
import tifffile

SCALE = 0.1 / 3600  # deg per pixel (Euclid VIS-like)


def make_tiff(path, W=3000, H=2200, seed=1):
    meta = dict(CTYPE1="RA---TAN", CTYPE2="DEC--TAN", CRVAL1=100.345655, CRVAL2=-47.567834,
                CRPIX1=W / 2 + 0.5, CRPIX2=H / 2 + 0.5, CD1_1=-SCALE * 0.9659, CD1_2=SCALE * 0.2588,
                CD2_1=SCALE * 0.2588, CD2_2=SCALE * 0.9659, CUNIT1="deg", CUNIT2="deg", RADESYS="ICRS", EQUINOX=None)
    rng = np.random.default_rng(seed)
    img = (rng.random((H, W, 3)) * 3000).astype(np.uint16)
    yy, xx = np.mgrid[0:H, 0:W]
    img[..., 0] += (30000 * (1 - yy / H) * (1 - xx / W)).astype(np.uint16)  # bright at image top-left
    from astropy.wcs import WCS
    w = WCS({k: v for k, v in meta.items() if v is not None})
    marks = []
    for _ in range(12):
        x, y = int(rng.integers(50, W - 50)), int(rng.integers(50, H - 50))   # 0-based col, row from top
        img[y - 3:y + 4, x - 3:x + 4] = 65535
        ra, dec = w.wcs_pix2world([[x, H - 1 - y]], 0)[0]                       # FITS: y up, centres at integers
        marks.append(dict(x=x, y=y, ra=float(ra), dec=float(dec)))
    tifffile.imwrite(path, img, description=json.dumps(meta), compression=None)
    return meta, marks
