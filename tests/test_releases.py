"""scripts/filter_releases.py: tiles of the all-sky overview inside DR2 / DR3 HEALPix coverage maps"""
import csv
import os
import sys

import numpy as np
import pytest

pytest.importorskip("astropy_healpix")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import filter_releases as fr    # noqa: E402

RA = np.array([10.0, 50.0, 100.0, 150.0, 200.0, 250.0, 300.0, 350.0, 20.0, 190.0])
DEC = np.array([-30.0, 0.0, 30.0, 60.0, -60.0, 10.0, -10.0, 45.0, 85.0, -85.0])


def overview(path):
    from astropy.io import fits
    cols = [fits.Column(name="TILEID", format="K", array=np.arange(100, 110)), fits.Column(name="RA", format="D", array=RA),
            fits.Column(name="DEC", format="D", array=DEC), fits.Column(name="CORNERS", format="8D", array=np.zeros((10, 8)))]
    fits.HDUList([fits.PrimaryHDU(), fits.BinTableHDU.from_columns(cols)]).writeto(path, overwrite=True)


def region(lon, lat, frame):
    """boolean test of the synthetic coverage: the half sky with ra < 180 deg (celestial) or l < 180 deg (galactic)"""
    return lon < 180


def full_map(path, nside, order, frame, width=1024):
    import astropy.units as u
    from astropy.coordinates import SkyCoord
    from astropy_healpix import HEALPix
    from astropy.io import fits
    hp = HEALPix(nside=nside, order=order.lower())
    lon, lat = hp.healpix_to_lonlat(np.arange(hp.npix))
    v = np.where(region(lon.deg, lat.deg, frame), 1.0, 0.0).astype("f4")
    v[:5] = fr.UNSEEN
    if width > 1 and hp.npix % width == 0:
        col = fits.Column(name="COVERAGE", format=f"{width}E", array=v.reshape(-1, width))
    else:
        col = fits.Column(name="COVERAGE", format="E", array=v)
    h = fits.BinTableHDU.from_columns([col])
    h.header["NSIDE"], h.header["ORDERING"], h.header["COORDSYS"] = nside, order, "G" if frame == "galactic" else "C"
    fits.HDUList([fits.PrimaryHDU(), h]).writeto(path, overwrite=True)


def expected(frame):
    import astropy.units as u
    from astropy.coordinates import SkyCoord
    c = SkyCoord(RA * u.deg, DEC * u.deg)
    return region((c.galactic.l if frame == "galactic" else c.ra).deg, None, frame)


@pytest.mark.parametrize("order,frame", [("NESTED", "galactic"), ("RING", "icrs"), ("RING", "galactic"), ("NESTED", "icrs")])
def test_full_sky_maps_in_both_layouts(tmp_path, order, frame):
    overview(tmp_path / "o.fits")
    full_map(tmp_path / "m.fits", 32, order, frame)
    ra, dec = RA, DEC
    got = fr.covered(str(tmp_path / "m.fits"), ra, dec)
    exp = expected(frame)
    assert (got == exp).sum() >= 9                                                    # a tile centre on a pixel edge may go either way at nside 32
    full_map(tmp_path / "n.fits", 32, order, frame, width=1)                          # one value per row
    assert (fr.covered(str(tmp_path / "n.fits"), ra, dec) == got).all()


def test_partial_map_with_explicit_pixels(tmp_path):
    from astropy.io import fits
    from astropy_healpix import HEALPix
    import astropy.units as u
    hp = HEALPix(nside=16, order="nested")
    lon, lat = hp.healpix_to_lonlat(np.arange(hp.npix))
    pix = np.arange(hp.npix)[lon.deg < 180]
    h = fits.BinTableHDU.from_columns([fits.Column(name="PIXEL", format="K", array=pix)])
    h.header["NSIDE"], h.header["ORDERING"], h.header["COORDSYS"], h.header["OBJECT"], h.header["INDXSCHM"] = 16, "NESTED", "C", "PARTIAL", "EXPLICIT"
    fits.HDUList([fits.PrimaryHDU(), h]).writeto(tmp_path / "p.fits")
    assert (fr.covered(str(tmp_path / "p.fits"), RA, DEC) == (RA < 180)).sum() >= 9


def test_partial_map_without_indxschm_header_and_with_another_column_name(tmp_path):
    from astropy.io import fits
    from astropy_healpix import HEALPix
    hp = HEALPix(nside=16, order="ring")
    lon, lat = hp.healpix_to_lonlat(np.arange(hp.npix))
    pix = np.arange(hp.npix)[lon.deg < 180]
    for name in ("HPIX", "WHATEVER"):                                                  # a known name, and the first integer column
        h = fits.BinTableHDU.from_columns([fits.Column(name=name, format="J", array=pix), fits.Column(name="N", format="E", array=np.ones(len(pix)))])
        h.header["NSIDE"], h.header["ORDERING"] = 16, "RING"
        fits.HDUList([fits.PrimaryHDU(), h]).writeto(tmp_path / f"{name}.fits")
        assert (fr.covered(str(tmp_path / f"{name}.fits"), RA, DEC) == (RA < 180)).sum() >= 9


def test_multi_order_coverage_map(tmp_path):
    from astropy.io import fits
    from astropy_healpix import HEALPix
    import astropy.units as u
    cells = []
    for o in (2, 5):                                                                   # cells of two orders: coarse ones for ra in [0, 120), fine ones for [120, 180)
        hp = HEALPix(nside=2 ** o, order="nested")
        lon, lat = hp.healpix_to_lonlat(np.arange(hp.npix))
        sel = (lon.deg < 120) if o == 2 else ((lon.deg >= 120) & (lon.deg < 180))
        if o == 2:
            sel &= (lon.deg < 112)                                                     # whole cells only: ra < 112 here, so 100 is in and 150 comes from order 5
        cells += list(4 * 4 ** o + np.arange(hp.npix)[sel])
    h = fits.BinTableHDU.from_columns([fits.Column(name="UNIQ", format="K", array=np.array(cells))])
    h.header["ORDERING"], h.header["COORDSYS"] = "NUNIQ", "C"
    fits.HDUList([fits.PrimaryHDU(), h]).writeto(tmp_path / "moc.fits")
    got = fr.covered(str(tmp_path / "moc.fits"), RA, DEC)
    assert got[[0, 1, 2, 8]].all() and not got[[4, 5, 6, 7, 9]].any()                  # ra 10, 50, 100, 20 inside; 200, 250, 300, 350, 190 outside
    assert got[3] == (150 < 180)                                                       # ra 150, dec 60: inside a fine (order 5) cell


def test_short_map_with_no_pixel_column_is_reported(tmp_path):
    from astropy.io import fits
    h = fits.BinTableHDU.from_columns([fits.Column(name="V", format="E", array=np.ones(100, "f4"))])
    h.header["NSIDE"], h.header["ORDERING"] = 16, "RING"
    fits.HDUList([fits.PrimaryHDU(), h]).writeto(tmp_path / "s.fits")
    with pytest.raises(SystemExit) as e:
        fr.covered(str(tmp_path / "s.fits"), RA, DEC)
    assert "--inspect" in str(e.value)


def test_command_line_writes_the_flags_and_the_relation_between_releases(tmp_path, monkeypatch, capsys):
    overview(tmp_path / "field_all_sky_overview.fits")
    full_map(tmp_path / "DR2_healpix.fits", 32, "NESTED", "icrs")
    full_map(tmp_path / "DR3_healpix.fits", 32, "RING", "icrs")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["filter_releases.py"])
    fr.main()
    rows = list(csv.DictReader(open(tmp_path / "data" / "releases.csv")))
    assert 4 <= len(rows) < 10 and rows[0]["TILEID"] == "100" and set(rows[0]) == {"TILEID", "RA", "DEC", "DR2", "DR3"}     # slim: only covered tiles, no other columns
    assert all(r["DR2"] == "1" and r["DR3"] == "1" for r in rows)
    assert "DR2 and DR3: both" in capsys.readouterr().err
    monkeypatch.setattr(sys, "argv", ["filter_releases.py", "--full", "-o", str(tmp_path / "full.csv.gz")])        # --full: every tile, gzip by extension
    fr.main()
    import gzip
    full = list(csv.DictReader(gzip.open(tmp_path / "full.csv.gz", "rt")))
    assert len(full) == 10 and [r["DR2"] for r in full] == [r["DR3"] for r in full] and sum(int(r["DR2"]) for r in full) == len(rows)
    import importlib.util
    spec = importlib.util.spec_from_file_location("mt", os.path.join(os.path.dirname(fr.__file__), "make_tiling.py")); mt = importlib.util.module_from_spec(spec); spec.loader.exec_module(mt)
    assert mt.releases_layer(str(tmp_path / "full.csv.gz"))["DR2"]["n"] == len(rows) == mt.releases_layer(str(tmp_path / "data" / "releases.csv"))["DR2"]["n"]


def test_inspect_and_missing_columns(tmp_path, monkeypatch, capsys):
    from astropy.io import fits
    full_map(tmp_path / "m.fits", 8, "RING", "galactic")
    monkeypatch.setattr(sys, "argv", ["filter_releases.py", "--inspect", str(tmp_path / "m.fits")])
    fr.main()
    assert "NSIDE = 8" in capsys.readouterr().out
    h = fits.BinTableHDU.from_columns([fits.Column(name="X", format="D", array=np.zeros(3))])
    fits.HDUList([fits.PrimaryHDU(), h]).writeto(tmp_path / "bad.fits")
    with pytest.raises(SystemExit) as e:
        fr.read_overview(str(tmp_path / "bad.fits"))
    assert "no RA column" in str(e.value)
