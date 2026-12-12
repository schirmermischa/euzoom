"""scripts/make_ebv.py: Planck E(B-V) HEALPix map -> the galactic raster of the sky-map globe"""
import base64
import io
import json
import os
import sys

import numpy as np
import pytest

pytest.importorskip("astropy_healpix")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import make_ebv as me          # noqa: E402
import make_tiling as mt       # noqa: E402


def truth(l, b):
    return 0.02 + 8 * np.exp(-(b / 6) ** 2) * np.exp(-((((l + 180) % 360) - 180) / 40) ** 2)


def write_map(path, order, nside=32, extra_col=True):
    import astropy.units as u
    from astropy.coordinates import Galactic
    from astropy.io import fits
    from astropy_healpix import HEALPix
    hp = HEALPix(nside=nside, order=order.lower(), frame=Galactic())
    lon, lat = hp.healpix_to_lonlat(np.arange(hp.npix))
    v = truth(lon.deg, lat.deg).astype("f4")
    cols = ([fits.Column(name="TAU353", format="E", array=v * 2)] if extra_col else []) + [fits.Column(name="EBV", format="E", array=v)]
    h = fits.BinTableHDU.from_columns(cols)
    h.header["ORDERING"], h.header["NSIDE"], h.header["COORDSYS"] = order, nside, "G"
    fits.HDUList([fits.PrimaryHDU(), h]).writeto(path, overwrite=True)


def decode(j):
    from PIL import Image
    a = np.array(Image.open(io.BytesIO(base64.b64decode(j["png"]))))
    return 10 ** (j["lo"] + a / 255 * (j["hi"] - j["lo"]))


@pytest.mark.parametrize("order", ["RING", "NESTED"])
def test_make_ebv_raster_matches_the_map_in_both_orderings(tmp_path, order, monkeypatch):
    write_map(tmp_path / "m.fits", order)
    monkeypatch.setattr(sys, "argv", ["make_ebv.py", str(tmp_path / "m.fits"), str(tmp_path / "ebv.json"), "--res", "8"])
    me.main()
    j = json.load(open(tmp_path / "ebv.json"))
    assert (j["w"], j["h"]) == (45, 22) and j["lo"] < j["hi"]                          # 8 deg pixels -> nside 16 (3.7 deg), the map has 32
    e = decode(j)
    for k, i in ((0, 11), (22, 11), (22, 10), (34, 2), (7, 12)):                        # pixel (longitude index, latitude index from the top)
        l, b = (k + 0.5) * 8, 90 - (i + 0.5) * 8
        got, exp = e[i, k], truth(l, b)
        assert abs(got - exp) < 0.5 * exp + 0.01, (order, l, b, got, exp)              # the 3.7 deg averaging smooths the steep core


def test_averaging_nside_is_at_least_twice_as_fine_as_the_output_pixels():
    assert [me.averaging_nside(r, 2048) for r in (0.5, 0.25, 1, 8)] == [256, 512, 128, 16]
    assert 58.6 / me.averaging_nside(0.5, 2048) <= 0.25 and me.averaging_nside(0.01, 64) == 64      # never above the map's own nside


def test_make_ebv_names_the_columns_when_there_is_none(tmp_path, monkeypatch):
    from astropy.io import fits
    h = fits.BinTableHDU.from_columns([fits.Column(name="TAU353", format="E", array=np.ones(12 * 4 * 4, "f4"))])
    h.header["ORDERING"], h.header["NSIDE"] = "RING", 4
    fits.HDUList([fits.PrimaryHDU(), h]).writeto(tmp_path / "m.fits")
    monkeypatch.setattr(sys, "argv", ["make_ebv.py", str(tmp_path / "m.fits"), str(tmp_path / "o.json")])
    with pytest.raises(SystemExit) as e:
        me.main()
    assert "TAU353" in str(e.value)


def test_ebv_layer_is_merged_into_skyextra_even_without_catalogues(tmp_path):
    assert mt.ebv_layer(str(tmp_path)) is None
    (tmp_path / "ebv.json").write_text('{"w":2,"h":1,"lo":-2.5,"hi":1.5,"png":"x"}')
    assert mt.ebv_layer(str(tmp_path))["w"] == 2
    (tmp_path / "ebv.json").write_text('{"w":2}')
    with pytest.raises(SystemExit):
        mt.ebv_layer(str(tmp_path))
