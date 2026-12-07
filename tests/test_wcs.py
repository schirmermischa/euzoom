"""The JS WCS must agree with astropy (needs node + astropy)."""
import json
import shutil
import subprocess

import numpy as np
import pytest
from astropy.wcs import WCS

import euzoom

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
s = 0.1 / 3600
CASES = {
    "TAN_CD":    (dict(CTYPE1="RA---TAN", CTYPE2="DEC--TAN", CRVAL1=100.34, CRVAL2=-47.57, CRPIX1=3000.5, CRPIX2=2250.5, CD1_1=-s * .9659, CD1_2=s * .2588, CD2_1=s * .2588, CD2_2=s * .9659), 6000),
    "TAN_pole":  (dict(CTYPE1="RA---TAN", CTYPE2="DEC--TAN", CRVAL1=10.0, CRVAL2=89.9, CRPIX1=500, CRPIX2=500, CD1_1=-s * 50, CD1_2=0, CD2_1=0, CD2_2=s * 50), 1000),
    "TAN_cdelt": (dict(CTYPE1="RA---TAN", CTYPE2="DEC--TAN", CRVAL1=359.9, CRVAL2=2.0, CRPIX1=100, CRPIX2=120, CDELT1=-s * 20, CDELT2=s * 20, CROTA2=30.0), 1000),
    "TAN_PC":    (dict(CTYPE1="RA---TAN", CTYPE2="DEC--TAN", CRVAL1=20, CRVAL2=-10, CRPIX1=50, CRPIX2=50, CDELT1=-s * 30, CDELT2=s * 30, PC1_1=.8, PC1_2=-.6, PC2_1=.6, PC2_2=.8), 1000),
    "SIN":       (dict(CTYPE1="RA---SIN", CTYPE2="DEC--SIN", CRVAL1=150.0, CRVAL2=30.0, CRPIX1=100, CRPIX2=100, CD1_1=-s * 500, CD1_2=0, CD2_1=0, CD2_2=s * 500), 200),
    "ARC":       (dict(CTYPE1="RA---ARC", CTYPE2="DEC--ARC", CRVAL1=150.0, CRVAL2=-60.0, CRPIX1=100, CRPIX2=100, CD1_1=-s * 500, CD1_2=0, CD2_1=0, CD2_2=s * 500), 200),
}


@pytest.mark.parametrize("name", CASES)
def test_against_astropy(name):
    k, span = CASES[name]
    pts = np.random.default_rng(0).uniform(1, span, (200, 2))
    ref = WCS(k).wcs_pix2world(pts, 1)
    js = f"""globalThis.document={{readyState:'loading',addEventListener(){{}}}};
require({json.dumps(str(euzoom.viewer_js_path()))});
const w=globalThis.EuZoom.WCS({json.dumps(k)}); const pts={json.dumps(pts.tolist())};
console.log(JSON.stringify(pts.map(p=>{{const r=w.pix2world(p[0],p[1]),b=w.world2pix(r[0],r[1]);return [r[0],r[1],b[0],b[1]]}})));"""
    res = np.array(json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout))
    dra = ((res[:, 0] - ref[:, 0] + 180) % 360 - 180) * np.cos(np.radians(ref[:, 1])) * 3600
    sep = np.hypot(dra, (res[:, 1] - ref[:, 1]) * 3600).max()
    assert sep < 1e-4, f"{sep} arcsec"
    assert np.abs(res[:, 2:] - pts).max() < 1e-4
