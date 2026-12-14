"""euzoom-site: TIFF -> stand-alone page + WordPress plugin zip/page/instructions."""
import json
import os
import zipfile

import pytest

pytest.importorskip("astropy")
from helpers import make_tiff


def test_site_builds_both(tmp_path):
    from euzoom.site import main
    (tmp_path / "102140334").mkdir()
    tif = str(tmp_path / "102140334" / "TILE102140334.tif")
    make_tiff(tif)
    main([tif, "--no-probe"])                                         # default: <parent>/web shared by all tiles
    out = tmp_path / "web"
    assert os.path.islink(tmp_path / "102140334" / "web") and os.readlink(tmp_path / "102140334" / "web") == "../web"
    assert (tmp_path / "102140334" / "web" / "TILE102140334.html").exists()
    t = out / "TILE102140334"
    top = (out / "TILE102140334.html").read_text()
    assert 'data-src="TILE102140334/"' in top and 'src="TILE102140334/euzoom.js"' in top and 'src="TILE102140334/info.js"' in top
    page = (t / "index.html").read_text()
    assert "Euclid TILE 102140334" in page and "data-info=\"TILE102140334\"" in page
    assert all((t / f).exists() for f in ("euzoom.js", "skymap.json", "info.json", "info.js", "0"))
    assert json.load(open(t / "info.json"))["title"] == "Euclid TILE 102140334"
    wp = out
    names = zipfile.ZipFile(wp / "euzoom-wp.zip").namelist()
    assert {"euzoom/euzoom.php", "euzoom/assets/euzoom.js", "euzoom/assets/skymap.json", "euzoom/assets/block.js", "euzoom/tapguard.php", "euzoom/uninstall.php"} <= set(names)
    assert '[euzoom name="TILE102140334"' in (wp / "TILE102140334_wordpress.html").read_text()
    assert "wp-content/uploads/euzoom/TILE102140334/" in (wp / "TILE102140334_INSTALL.txt").read_text()
    z = zipfile.ZipFile(wp / "TILE102140334.zip")                  # tile folder for WordPress: <name>/ at the top, level folders + info.json
    zn = z.namelist()
    assert "TILE102140334/info.json" in zn and any(n.startswith("TILE102140334/0/") for n in zn) and all(n.startswith("TILE102140334/") for n in zn)
    assert not {"TILE102140334/index.html", "TILE102140334/info.js", "TILE102140334/euzoom.js", "TILE102140334/skymap.json", "TILE102140334/skyextra.json"} & set(zn)
    assert all(i.compress_type == zipfile.ZIP_STORED for i in z.infolist()) and z.testzip() is None
    assert not (wp / "TILE102140334.zip.part").exists() and "TILE102140334.zip" in (wp / "TILE102140334_INSTALL.txt").read_text()
    assert sorted(os.listdir(tmp_path / "102140334")) == ["TILE102140334.tif", "web"]   # only the tif and the link
    with pytest.raises(SystemExit):                                   # refuses to overwrite without --force
        main([tif, "--no-probe"])
    out = tmp_path / "other"
    main([tif, "-o", str(out), "--no-wordpress", "--no-probe", "--name", "x y"])
    assert (out / "x_y.html").exists() and not (out / "euzoom-wp.zip").exists() and not (out / "x_y.zip").exists()
    out2 = tmp_path / "third"
    main([tif, "-o", str(out2), "--no-tiles-zip", "--no-probe"])
    assert (out2 / "euzoom-wp.zip").exists() and not (out2 / "TILE102140334.zip").exists()
    assert (out / "x_y" / "index.html").exists()


def test_detect_tables_and_attribute(tmp_path):
    from euzoom.site import detect_tables, set_euclid_table, MER_TABLES

    def fake(q):
        if "TAP_SCHEMA" in q:
            return [{"column_name": "Right_Ascension"}, {"column_name": "declination"}]
        if "wide_mode" in q:
            return [{"right_ascension": "1"}]
        if "deep_visits" in q:
            raise OSError("boom")
        return []
    found, errs = detect_tables(214.0, 43.5, tap=fake)
    assert found == ["dr1.mer_catalogue_wide_mode"] and len(errs) == 1 and "deep_visits" in errs[0] and len(MER_TABLES) == 5
    f = tmp_path / "p.html"; f.write_text('<div data-proxy="/euzoom-tap"></div>')
    set_euclid_table(str(f), found); set_euclid_table(str(f), found)             # idempotent
    assert f.read_text() == '<div data-proxy="/euzoom-tap" data-euclid-table="dr1.mer_catalogue_wide_mode"></div>'


def test_euclid_table_override(tmp_path):
    from euzoom.site import main
    tif = str(tmp_path / "a.tif"); make_tiff(tif)
    main([tif, "-o", str(tmp_path / "o"), "--euclid-table", "dr1.mer_catalogue_wide_mode"])
    assert 'data-euclid-table="dr1.mer_catalogue_wide_mode"' in (tmp_path / "o" / "a.html").read_text()
    assert 'euclid_table="dr1.mer_catalogue_wide_mode"' in (tmp_path / "o" / "a_wordpress.html").read_text()


def test_link_does_not_touch_real_folder(tmp_path, capsys):
    from euzoom.site import link_web
    (tmp_path / "id" / "web").mkdir(parents=True); (tmp_path / "web").mkdir()
    link_web(str(tmp_path / "id"), str(tmp_path / "web"))
    assert not os.path.islink(tmp_path / "id" / "web") and "left alone" in capsys.readouterr().err


def test_cli_subcommand(tmp_path):
    from euzoom.cli import main
    make_tiff(str(tmp_path / "a.tif"))
    main(["site", str(tmp_path / "a.tif"), "-o", str(tmp_path / "o"), "--no-wordpress", "--no-probe"])
    assert (tmp_path / "o" / "a" / "index.html").exists() and (tmp_path / "o" / "a.html").exists()


def test_bundled_plugin_matches_source():
    root = os.path.join(os.path.dirname(__file__), "..")
    for src, bundled in (("euzoom.php", "euzoom.php"), ("tapguard.php", "tapguard.php"), ("uninstall.php", "uninstall.php"), ("readme.txt", "readme.txt"), ("assets/block.js", "block.js")):
        a = open(os.path.join(root, "wordpress/euzoom", src), "rb").read()
        b = open(os.path.join(root, "src/euzoom/static/wp", bundled), "rb").read()
        assert a == b, f"{src}: run scripts/build_wp.sh to refresh src/euzoom/static/wp"


def test_probe_mer_tables_script():
    import importlib.util
    spec = importlib.util.spec_from_file_location("probe", os.path.join(os.path.dirname(__file__), "..", "scripts", "probe_mer_tables.py"))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    p3 = m.pick(list(range(10)), 3)
    assert len(p3) == 3 and p3[0] == 0 and p3[-1] == 9 and m.pick([1, 2], 3) == [1, 2]

    def fake(q):
        if "TAP_SCHEMA" in q:
            return [{"column_name": "right_ascension"}, {"column_name": "declination"}]
        # EWS tiles live in wide_survey; HSC3 tile 3 is in wide_mode, the others in wide_survey
        n = {"wide_survey": 5}
        if "wide_mode" in q and "213." in q:
            n = {"wide_mode": 7}
        return [{"n": str(next(iter(n.values())) if any(k in q for k in n) else 0)}]
    rows = [("EWS", i, 10.0 + i, -30.0) for i in range(5)] + [("HSC3", 1, 100.0, 40.0), ("HSC3", 2, 150.0, 40.0), ("HSC3", 3, 213.9, 43.5)]
    s = m.run(rows, 3, 0.05, tap=fake, out=lambda *a: None)
    assert s["EWS"]["consistent"] and s["EWS"]["tables"] == ["dr1.mer_catalogue_wide_survey"]
    assert not s["HSC3"]["consistent"] and s["HSC3"]["tables"] is None


def test_map_mer_tables_and_lookup(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("mapper", os.path.join(os.path.dirname(__file__), "..", "scripts", "map_mer_tables.py"))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    sets = {"dr1.mer_catalogue_wide_survey": [1, 2], "dr1.mer_catalogue_wide_mode": [3], "dr1.mer_catalogue_deep_survey": [4, 2],
            "dr1.mer_catalogue_deep_mode": [], "dr1.mer_catalogue_deep_visits": [4]}

    def sync(t):
        if t.endswith("deep_mode"):
            raise TimeoutError("slow")
        return sets[t]
    res = m.build(sync=sync, asyn=lambda t: sets[t], log=lambda *a: None)
    assert res["tables"][0] == "wide_survey" and res["masks"]["1"] == [1] and res["masks"]["5"] == [2] and res["masks"]["2"] == [3]
    f = tmp_path / "m.json"; f.write_text(json.dumps(res))
    from euzoom.site import tables_from_map
    assert tables_from_map("000000002", str(f)) == ["dr1.mer_catalogue_wide_survey", "dr1.mer_catalogue_deep_survey"]
    assert tables_from_map("000000099", str(f)) is None and tables_from_map(None, str(f)) is None


def test_resolve_input(tmp_path, monkeypatch):
    from euzoom.site import resolve_input
    for sub, fname in (("111", "111.tif"), ("222", "TILE222.tif"), ("333", "whatever.tiff")):
        d = tmp_path / sub
        d.mkdir()
        (d / fname).write_bytes(b"x")
    assert resolve_input(str(tmp_path / "111")) == str(tmp_path / "111" / "111.tif")
    assert resolve_input(str(tmp_path / "222") + "/") == str(tmp_path / "222" / "TILE222.tif")
    assert resolve_input(str(tmp_path / "333")) == str(tmp_path / "333" / "whatever.tiff")
    f = str(tmp_path / "111" / "111.tif")
    assert resolve_input(f) == f
    (tmp_path / "333" / "b.tif").write_bytes(b"x")
    with pytest.raises(SystemExit):
        resolve_input(str(tmp_path / "333"))
    monkeypatch.chdir(tmp_path)
    assert resolve_input("111") == os.path.join("111", "111.tif")


def test_site_directory_argument(tmp_path):
    from euzoom.site import main
    (tmp_path / "555").mkdir()
    make_tiff(str(tmp_path / "555" / "555.tif"))
    main([str(tmp_path / "555"), "--no-probe", "--no-tiles-zip"])
    assert (tmp_path / "web" / "555.html").exists()


def test_site_several_inputs(tmp_path, monkeypatch, capsys):
    """euzoom-site 101793111 101793119 NGC6543/NGC6543.tif : bare numbers, directories and files mixed, one shared web/ folder."""
    from euzoom.site import main
    for d, f in (("101793111", "TILE101793111.tif"), ("101793119", "101793119.tif"), ("NGC6543", "NGC6543.tif")):
        (tmp_path / d).mkdir()
        make_tiff(str(tmp_path / d / f))
    monkeypatch.chdir(tmp_path)
    main(["101793111", "101793119", "NGC6543/NGC6543.tif", "--no-probe", "--no-tiles-zip"])
    out = tmp_path / "web"
    assert sorted(p for p in os.listdir(out) if p.endswith(".html") and "_wordpress" not in p) == ["101793119.html", "NGC6543.html", "TILE101793111.html"]
    assert all((out / n / "info.json").exists() for n in ("TILE101793111", "101793119", "NGC6543"))
    assert os.path.islink(tmp_path / "NGC6543" / "web") and os.path.islink(tmp_path / "101793111" / "web")
    assert "3 of 3 built" in capsys.readouterr().out
    # a typo anywhere stops everything before the first tile is built
    with pytest.raises(SystemExit, match="no such file"):
        main(["101793111", "999999999", "--no-probe", "-o", str(tmp_path / "o2")])
    assert not (tmp_path / "o2" / "TILE101793111").exists()
    with pytest.raises(SystemExit, match="exists"):
        main(["101793111", "--no-probe"])
    with pytest.raises(SystemExit, match="single input"):
        main(["101793111", "101793119", "--name", "x", "--no-probe"])
    with pytest.raises(SystemExit, match="would both become"):
        main(["101793111", "101793111/TILE101793111.tif", "--no-probe", "-o", str(tmp_path / "o3")])


def test_site_one_failure_does_not_stop_the_others(tmp_path, monkeypatch, capsys):
    import euzoom.site as site
    for d in ("101793111", "101793119"):
        (tmp_path / d).mkdir()
        make_tiff(str(tmp_path / d / f"TILE{d}.tif"))
    real = site.write_page
    def flaky(out, name, title):
        if name == "TILE101793111":
            raise RuntimeError("disk on fire")
        return real(out, name, title)
    monkeypatch.setattr(site, "write_page", flaky)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit) as e:
        site.main(["101793111", "101793119", "--no-probe", "--no-tiles-zip", "--no-wordpress"])
    assert e.value.code == 1
    assert (tmp_path / "web" / "TILE101793119.html").exists()
    io = capsys.readouterr()
    assert "1 of 2 built; failed:" in io.out and "disk on fire" in io.err


def test_site_plugin_zip_written_once_per_folder(tmp_path, monkeypatch):
    import euzoom.site as site
    for d in ("101793111", "101793119"):
        (tmp_path / d).mkdir()
        make_tiff(str(tmp_path / d / f"TILE{d}.tif"))
    calls = []
    monkeypatch.setattr(site, "build_plugin_zip", lambda p: calls.append(p) or open(p, "wb").close())
    monkeypatch.chdir(tmp_path)
    site.main(["101793111", "101793119", "--no-probe", "--no-tiles-zip"])
    assert len(calls) == 1
