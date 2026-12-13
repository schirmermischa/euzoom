import json
import math
import os

import numpy as np
from PIL import Image

import euzoom
from euzoom.tiler import parse_description, halve, tiles_from_meta


def test_layout(tiles):
    d, marks, info = tiles
    assert (info["width"], info["height"], info["tileSize"]) == (3000, 2200, 512)
    assert [(l["width"], l["height"]) for l in info["levels"]][:2] == [(3000, 2200), (1500, 1100)]
    last = info["levels"][-1]
    assert info["maxLevel"] == len(info["levels"]) - 1 and max(last["width"], last["height"]) <= 512
    for l in info["levels"]:
        nx, ny = math.ceil(l["width"] / 512), math.ceil(l["height"] / 512)
        assert len(os.listdir(d / str(l["z"]))) == nx * ny
    assert json.load(open(d / "info.json")) == info


def test_edge_tile_size(tiles):
    d, _, _ = tiles
    assert Image.open(d / "0" / "5_4.jpg").size == (3000 - 5 * 512, 2200 - 4 * 512)


def test_wcs_embedded(tiles):
    _, _, info = tiles
    assert info["wcs"]["CTYPE1"] == "RA---TAN" and info["wcs"]["CD1_1"] < 0
    assert "EQUINOX" not in info["wcs"]          # JSON null is dropped


def test_viewer_files(tiles):
    d, _, _ = tiles
    assert 'data-info="field"' in (d / "index.html").read_text()
    assert (d / "euzoom.js").read_bytes() == euzoom.viewer_js_path().read_bytes()
    js = (d / "info.js").read_text()
    assert js.startswith("window.EUZOOM_INFO") and '["field"]' in js


def test_halve_odd_edges():
    a = np.arange(5 * 3 * 1, dtype=np.uint8).reshape(5, 3, 1)
    h = halve(a)
    assert h.shape == (3, 2, 1)
    assert h[0, 0, 0] == (a[0, 0, 0].astype(int) + a[0, 1, 0] + a[1, 0, 0] + a[1, 1, 0] + 2) // 4


def test_parse_description_json_and_cards():
    assert parse_description('{"CRPIX1": 1.5}') == {"CRPIX1": 1.5}
    cards = ("CTYPE1  = 'RA---TAN'           / projection".ljust(80) + "CRPIX1  =                 10.5 / ref".ljust(80))
    assert parse_description(cards) == {"CTYPE1": "RA---TAN", "CRPIX1": 10.5}


def test_tiles_from_meta():
    assert tiles_from_meta({"TILES": [102140333, 102140334, 102140333]}) == [102140333, 102140334]                   # JSON list, duplicates dropped
    assert tiles_from_meta({"TILES": "102140333, 102140334 102140335"}) == [102140333, 102140334, 102140335]
    assert tiles_from_meta({"TILE1": "102140333 102140334", "TILE2": "102140335", "CRPIX1": 123456789.0}) == [102140333, 102140334, 102140335]
    assert tiles_from_meta(parse_description("TILES   = 102140333".ljust(80))) == [102140333]                         # FITS card with a number
    assert tiles_from_meta({"MERGED_FROM": ["TILE101838031.tif", "TILE101838032.tif", "other.tif"],                       # merge_tiles.py
                            "COMMAND": "merge_tiles.py --images 102140333"}) == [101838031, 101838032]               # COMMAND is not read
    assert tiles_from_meta({"CRPIX1": 102140333.0, "TILESIZE": "x"}) == []                                            # only keys that start with TILE count


def test_mosaic_tile_list_in_info(tmp_path):
    import tifffile
    from helpers import make_tiff
    from euzoom.tiler import tile
    meta, _ = make_tiff(str(tmp_path / "m.tif"), W=600, H=500)
    img = tifffile.imread(str(tmp_path / "m.tif"))
    meta["TILES"] = [102140333, 102140334, 102139832]
    tifffile.imwrite(str(tmp_path / "m2.tif"), img, description=json.dumps(meta), compression=None)
    assert tile(str(tmp_path / "m2.tif"), str(tmp_path / "o"), progress=False)["tiles"] == [102140333, 102140334, 102139832]
    assert json.load(open(tmp_path / "o" / "info.json"))["tiles"] == [102140333, 102140334, 102139832]
    assert "tiles" not in tile(str(tmp_path / "m.tif"), str(tmp_path / "o1"), progress=False)                          # no list: nothing added


def test_versions_in_sync():
    root = os.path.join(os.path.dirname(__file__), "..")
    v = euzoom.__version__
    assert f"version: '{v}'" in open(euzoom.viewer_js_path()).read()
    assert f"Version:     {v}" in open(os.path.join(root, "wordpress/euzoom/euzoom.php")).read()


def test_force_refuses_foreign_folder(tmp_path):
    import pytest
    from helpers import make_tiff
    from euzoom.tiler import tile
    make_tiff(str(tmp_path / "t.tif"))
    other = tmp_path / "precious"
    other.mkdir()
    (other / "notes.txt").write_text("keep")
    with pytest.raises(SystemExit, match="refusing to delete"):
        tile(str(tmp_path / "t.tif"), str(other), force=True, progress=False)
    assert (other / "notes.txt").read_text() == "keep"
    out = tmp_path / "ours"                                                  # an earlier output (has info.json) may be replaced
    tile(str(tmp_path / "t.tif"), str(out), progress=False)
    tile(str(tmp_path / "t.tif"), str(out), force=True, progress=False)
    assert (out / "info.json").exists()
