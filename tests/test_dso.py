"""scripts/make_tiling.py dso_extra: OpenNGC + PGC + ACO -> skyextra.json (offline, synthetic input)."""
import base64
import importlib.util
import pathlib

import numpy as np

spec = importlib.util.spec_from_file_location("make_tiling", pathlib.Path(__file__).parent.parent / "scripts" / "make_tiling.py")
mt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mt)

HEAD = "Name;Type;RA;Dec;Const;MajAx;MinAx;PosAng;B-Mag;V-Mag;J-Mag;H-Mag;K-Mag;SurfBr;Hubble;Pax;Pm-RA;Pm-Dec;RadVel;Redshift;Cstar U-Mag;Cstar B-Mag;Cstar V-Mag;M;NGC;IC;Cstar Names;Identifiers;Common names;NED notes;OpenNGC notes;Sources\n"


def row(name, typ, ra, dec, b="", v="", m="", common=""):
    f = [name, typ, ra, dec] + [""] * 28
    f[8], f[9], f[23], f[28] = b, v, m, common
    return ";".join(f) + "\n"


def test_dso_extra(tmp_path):
    (tmp_path / "openngc.csv").write_text(
        HEAD + row("NGC0224", "G", "00:42:44.35", "+41:16:08.6", "4.29", "3.44", "031", "Andromeda Galaxy")      # = base 'M 31': alias only
        + row("NGC1300", "G", "03:19:41.08", "-19:24:41.1", "11.4", "10.4")
        + row("NGC0104", "GCl", "00:24:05.36", "-72:04:53.2", "", "4.09", "", "47 Tuc Cluster")
        + row("NGC6720", "PN", "18:53:35.01", "+33:01:42.9", "9.70", "8.80", "057", "Ring Nebula")
        + row("IC0434", "HII", "05:41:00.88", "-02:27:13.6", "11.00")                                          # not drawn, but a known name
        + row("NGC0999", "Dup", "00:10:00.0", "+10:00:00", "")
        + row("NGC0111", "G", "", ""))                                                                        # no position: skipped
    (tmp_path / "pgc.csv").write_text("main_id,ra,dec,bmag,vmag,pgc\nNGC  1300,49.92,-19.411,11.4,10.4,PGC 12412\nX,10.0,-5.0,,14.9,PGC 200\nY,20.0,5.0,16.0,,PGC 300\nZ,30.0,5.0,14.0,,PGC 400\n")
    (tmp_path / "aco.csv").write_text("main_id,ra,dec,aco,z\nACO  2744,3.5875,-30.3833,ACO  2744,0.308\nACO S 295,10.0,-20.0,ACO S 295,\n")
    base = {"gal": [["M 31", 10.685, 41.269, 3.4]], "gc": [], "pn": [], "cl": [["ACO 2744", 3.5875, -30.3833, 14.0]]}
    ex = mt.dso_extra(str(tmp_path), base, pgc_maglim=15.0)
    gal = {o[0]: o for o in ex["dso"]["gal"]}
    assert set(gal) == {"NGC 1300"} and gal["NGC 1300"][3] == 11.4                      # galaxies use B; M 31 was already known
    assert ex["dso"]["gc"][0][:1] == ["NGC 104"] and ex["dso"]["gc"][0][3] == 4.1        # clusters and nebulae use V
    assert ex["dso"]["pn"][0][0] == "M 57"                                               # the Messier number is the drawn name
    assert [o[0] for o in ex["dso"]["cl"]] == ["ACO S 295"]                              # ACO 2744 is in the base list already
    al = {n[0] for n in ex["names"]}
    assert {"NGC 224", "M 31", "Andromeda Galaxy", "NGC 6720", "Ring Nebula", "47 Tuc Cluster", "NGC 999", "NGC 6720"} <= al
    assert "ACO 2744" in al                                                              # duplicate cluster: name kept for the search
    a = np.frombuffer(base64.b64decode(ex["pgc"]["b"]), dtype=[("ra", "<u2"), ("de", "<u2"), ("id", "<u4"), ("mag", "u1")])
    assert [(int(x["id"]), x["mag"] / 10) for x in a] == [(400, 14.0), (200, 14.9)]       # PGC of NGC 1300 dropped (45"), faint one dropped, sorted by mag
    assert abs(a[1]["ra"] / 65535 * 360 - 10.0) < 0.01 and abs(a[1]["de"] / 65535 * 180 - 90 + 5.0) < 0.01


def test_dso_extra_nothing_to_do(tmp_path):
    assert mt.dso_extra(str(tmp_path), {"gal": []}) is None


def srow(typ, ra, dec, b="99", v="99", **ids):
    """One data row of Stellarium's catalog.txt (45 tab-separated columns)."""
    col = {"ngc": 16, "ic": 17, "m": 18, "sh2": 21, "vdb": 22, "rcw": 23, "lbn": 25, "ced": 30, "pk": 33, "png": 34, "snrg": 35, "aco": 36}
    f = ["0"] * 45
    f[0], f[1], f[2], f[3], f[4], f[5] = "1", str(ra), f"{dec:+}", b, v, typ
    for k, x in ids.items():
        f[col[k]] = str(x)
    return "\t".join(f) + "\n"


def test_png_designation_matches_the_official_ones():
    assert mt._png(299.9017, 22.7211) == "PN G 060.8-03.6"        # M 27
    assert mt._png(269.6392, 66.6331) == "PN G 096.4+29.9"        # NGC 6543
    assert mt._png(283.3963, 33.0291) == "PN G 063.1+13.9"        # M 57


def test_stellarium_catalogue(tmp_path):
    (tmp_path / "stellarium.txt").write_text(
        "# Stellarium DSO catalog\n# --- DATA ---\n"
        + srow("PN", 299.9017, 22.7211, "7.3", "7.4", m=27, png="060.8-03.6", pk="060-03.1")       # = base 'M 27' 10" away: dropped, names kept
        + srow("PN", 100.0, 20.0, "14.0", "13.5", png="190.5+10.1")
        + srow("PN", 269.6392, 66.6331, "99", "99")                                                # no designation in the table: computed
        + srow("PN?", 10.0, 10.0, png="100.0+10.0")                                                 # candidates are left out
        + srow("DN", 50.0, 10.0, ngc=1)                                                             # dark nebulae too
        + srow("Gx", 60.0, 10.0, ngc=2)
        + srow("HII", 85.28, 28.08, "99", "0", sh2=240, lbn=800)
        + srow("HII", 120.0, 10.0)                                                                  # a nebula nobody can name: skipped
        + srow("SNR", 83.6, 22.0, "99", "8.4", m=1, ngc=1952, snrg="184.6-05.8")
        + srow("ClG", 3.6, -30.4, "17.1", "99", aco="2744")                                         # = base 'ACO 9999' 2' away: same cluster, different name
        + srow("ClG", 10.0, -20.0, "17.0", "99", aco="S295")
        + srow("ClG", 200.0, 30.0, "16.0", "99"))                                                   # a cluster without an ACO number: not used
    base = {"gal": [], "gc": [], "pn": [["M 27", 299.902, 22.721, 7.4]], "cl": [["ACO 9999", 3.6 + 2 / 60 / 0.86, -30.4, 14.0]]}
    ex = mt.dso_extra(str(tmp_path), base)
    assert sorted(o[0] for o in ex["dso"]["pn"]) == ["PN G 096.4+29.9", "PN G 190.5+10.1"]
    pn = {o[0]: o for o in ex["dso"]["pn"]}
    assert pn["PN G 190.5+10.1"][3] == 13.5 and pn["PN G 096.4+29.9"][3] is None                  # V else B; 99 = unknown
    assert sorted(o[0] for o in ex["dso"]["nb"]) == ["M 1", "Sh 2-240"]                          # the Messier number is the name, NGC 1952 an alias
    nb = {o[0]: o for o in ex["dso"]["nb"]}
    assert nb["Sh 2-240"][3] is None                                                              # 0 is not a magnitude
    assert [o[0] for o in ex["dso"]["cl"]] == ["ACO S 295"] and ex["dso"]["cl"][0][3] is None      # ACO 2744 is 'ACO 9999' within 3': one cluster; magnitudes of clusters are not used
    names = {n[0]: n for n in ex["names"]}
    assert {"PN G 060.8-03.6", "PK 060-03.1", "ACO 2744", "LBN 800", "SNR G184.6-05.8", "NGC 1952"} <= set(names)
    assert names["PN G 060.8-03.6"][3] == "pn" and names["ACO 2744"][3] == "cl" and names["LBN 800"][3] == "nb"          # aliases carry the group (NED link for galaxies and clusters)
