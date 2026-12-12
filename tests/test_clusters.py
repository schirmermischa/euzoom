"""scripts/fetch_clusters.py (VizieR TAP stubbed) and the cluster / Hickson / Arp parts of scripts/make_tiling.py dso_extra (offline)."""
import importlib.util
import pathlib
import sys

import pytest

root = pathlib.Path(__file__).parent.parent / "scripts"


def load(name):
    spec = importlib.util.spec_from_file_location(name, root / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


fc, mt = load("fetch_clusters"), load("make_tiling")


def stub(tables):
    """a fake TAP service: tables = {table name: (columns, rows)}"""
    def run(q):
        if "TAP_SCHEMA.columns" in q:
            cat = q.split("LIKE '")[1].split("/%")[0]
            return "table_name,column_name\n" + "".join(f"{t},{c}\n" for t, (cols, _) in tables.items() if t.startswith(cat + "/") for c in cols)
        t = q.split('"')[1]
        cols, rows = tables[t]
        return ",".join(cols) + "\n" + "".join(",".join(str(x) for x in r) + "\n" for r in rows)
    return run


def test_fetch_picks_table_and_columns_and_units():
    run = stub({"J/A+A/594/A27/psz2": (["Name", "RAJ2000", "DEJ2000", "z", "MSZ", "SNR"], [["PSZ2 G006.68-35.55", 304.4, -35.2, 0.089, 4.5, 6.0]]),
                "J/A+A/594/A27/other": (["Name", "foo"], [["x", 1]])})
    fc.SPECS["PSZ2"]["prefer"] = r"/psz2$"
    rows, note = fc.fetch_one("PSZ2", run)
    assert rows == [["PSZ2", "PSZ2 G006.68-35.55", 304.4, -35.2, 0.089, 4.5]] and "psz2" in note and "M500=MSZ" in note


def test_fetch_masses_in_solar_masses_sexagesimal_and_macs_in_mcxc():
    run = stub({"J/A+A/685/A106/main": (["Name", "RA", "Dec", "zbest", "M500"], [["1eRASS J0001", 10.0, -5.0, 0.3, 3.0e14], ["1eRASS J0002", 11.0, -5.0, 0.4, 5.0e14]]),
                "J/A+A/534/A109/mcxc": (["MCXC", "RAJ2000", "DEJ2000", "z", "M500", "AName"],
                                        [["MCXC J0011.7-1523", "00 11 42.0", "-15 23 00", 0.38, 6.1, "MACS J0011.7-1523"], ["MCXC J0020.0+0000", 5.0, 0.0, 0.1, 1.0, ""]])})
    rows, _ = fc.fetch_one("eRASS1", run)
    assert [r[5] for r in rows] == [3.0, 5.0] and rows[0][4] == 0.3                       # 3e14 solar masses -> 3.0 (1e14 Msun)
    rows, _ = fc.fetch_one("MCXC", run)
    macs = [r for r in rows if r[0] == "MACS"]
    assert len(rows) == 3 and macs[0][1] == "MACS J0011.7-1523" and abs(macs[0][2] - 2.925) < 1e-6 and abs(macs[0][3] + 15.38333) < 1e-4


def test_fetch_unusable_catalogue_is_an_error(tmp_path):
    import pytest
    with pytest.raises(RuntimeError, match="no tables"):
        fc.fetch_one("ACT", stub({}))
    with pytest.raises(RuntimeError, match="no table with positions"):
        fc.fetch_one("ACT", stub({"J/ApJS/253/3/x": (["a", "b"], [])}))


def test_sz_merge_priority_masks_and_aliases(tmp_path):
    (tmp_path / "clusters.csv").write_text(
        "cat,name,ra,dec,z,m500\n"
        "PSZ2,PSZ2 G1,10.0,-30.0,0.50,6.0\n"
        "SPT-SZ,SPT-CL J0040-3000,10.0005,-30.0003,0.52,\n"          # same cluster 2" away: SPT names it, PSZ2 gives the mass, SPT the redshift
        "ACT,ACT-CL J0000+1000,150.0,10.0,0.7,3.0\n"
        "MACS,MACS J1000.0+1000,150.5,10.0,0.6,\n"                    # 30' from the ACT cluster: another one
        "BCG,NGC 1,20.0,20.0,0.03,\n")                                # old brightest-cluster-galaxy rows are ignored
    sz, attr, alias = mt.sz_clusters(str(tmp_path / "clusters.csv"))
    assert [c[0] for c in sz] == ["SPT-CL J0040-3000", "ACT-CL J0000+1000", "MACS J1000.0+1000"] and "bcg" not in attr
    a = attr["sz"]
    assert a["SPT-CL J0040-3000"] == [0.52, 6.0, (1 << mt.CATS.index("SPT-SZ")) | (1 << mt.CATS.index("PSZ2"))]
    assert a["MACS J1000.0+1000"][1] is None
    assert ("PSZ2 G1", 10.0, -30.0, "sz") in alias or any(x[0] == "PSZ2 G1" and x[3] == "sz" for x in alias)


def test_dso_extra_with_only_clusters_and_stellarium_groups(tmp_path):
    (tmp_path / "clusters.csv").write_text("cat,name,ra,dec,z,m500\nACT,ACT-CL J1,150.0,10.0,0.7,3.0\nBCG,NGC 1,20.0,20.0,0.03,\n")
    ex = mt.dso_extra(str(tmp_path), {"gal": [], "cl": []})
    assert [o[0] for o in ex["dso"]["sz"]] == ["ACT-CL J1"] and "bcg" not in ex["attr"] and "bcg" not in ex["dso"] and ex["cats"][0] == "ACO"
    def hrow(ra, dec, hcg, z="0.04"):
        f = ["0"] * 45
        f[1], f[2], f[3], f[4], f[5], f[10], f[37] = str(ra), str(dec), "15", "99", "Gx", z, hcg
        return "\t".join(f) + "\n"
    def arow(ra, dec, arp):
        f = ["0"] * 45
        f[1], f[2], f[3], f[4], f[5], f[31] = str(ra), str(dec), "13", "99", "IG", str(arp)
        return "\t".join(f) + "\n"
    (tmp_path / "stellarium.txt").write_text("# --- DATA ---\n" + hrow(359.99, 7.0, "5a") + hrow(0.01, 7.2, "5b") + hrow(100, 10, "7a", "99") + arow(10, 10, 244) + arow(10.01, 10.0, 244) + arow(50, -10, 36))
    ex = mt.dso_extra(str(tmp_path), {"gal": [], "cl": []})
    hcg = {o[0]: o for o in ex["dso"]["hcg"]}
    assert sorted(hcg) == ["HCG 5", "HCG 7"] and abs(((hcg["HCG 5"][1] + 180) % 360) - 180) < 0.02 and abs(hcg["HCG 5"][2] - 7.1) < 1e-6      # members averaged across RA = 0
    assert ex["attr"]["hcg"]["HCG 5"][0] == 0.04 and "HCG 7" not in ex["attr"]["hcg"]                                                          # 99 = no redshift
    assert sorted(o[0] for o in ex["dso"]["arp"]) == ["Arp 244", "Arp 36"]


def test_csv_file_instead_of_the_service(tmp_path):
    f = tmp_path / "act.csv"
    f.write_text("# a comment\nName;RAJ2000;DEJ2000;z;M500cCal\nACT-CL J0000-0000;10.5;-20.25;0.3;5.5\nACT-CL J0001+0000;00 04 00;+01 00 00;;\n")
    cols, rows = fc.read_csv_file(str(f))
    out, note = fc.convert("ACT", cols, rows)
    assert out[0] == ["ACT", "ACT-CL J0000-0000", 10.5, -20.25, 0.3, 5.5] and out[1][2] == 1.0 and out[1][3] == 1.0 and out[1][4] is None and "M500=M500cCal" in note
    import pytest
    with pytest.raises(RuntimeError, match="no RA"):
        fc.convert("ACT", ["a", "b"], [])
    assert fc.main([str(tmp_path), "--csv", f"ACT={f}"]) == 0 and "ACT-CL J0000-0000" in (tmp_path / "clusters.csv").read_text()


VOT = """<?xml version="1.0"?><VOTABLE xmlns="http://www.ivoa.net/xml/VOTable/v1.3"><RESOURCE name="J/A+A/594/A27">
<TABLE name="J/A+A/594/A27/psz2"><FIELD name="Name"/><FIELD name="RAJ2000"/><FIELD name="DEJ2000"/><FIELD name="z"/><FIELD name="MSZ"/>
<DATA><TABLEDATA><TR><TD>PSZ2 G006.68-35.55</TD><TD>304.4</TD><TD>-35.2</TD><TD>0.089</TD><TD>4.5</TD></TR><TR><TD>PSZ2 G2</TD><TD>1</TD><TD>2</TD><TD></TD><TD></TD></TR></TABLEDATA></DATA></TABLE>
<TABLE name="J/A+A/594/A27/notes"><FIELD name="a"/><DATA><TABLEDATA><TR><TD>x</TD></TR></TABLEDATA></DATA></TABLE></RESOURCE></VOTABLE>"""


def test_web_interface_votable():
    seen = []
    rows, note = fc.fetch_one_web("PSZ2", lambda url: seen.append(url) or VOT)
    assert rows == [["PSZ2", "PSZ2 G006.68-35.55", 304.4, -35.2, 0.089, 4.5], ["PSZ2", "PSZ2 G2", 1.0, 2.0, None, None]] and "psz2" in note
    assert seen[0].startswith("https://vizier.cds.unistra.fr/viz-bin/votable?") and "-source=J/A%2BA/594/A27&" in seen[0] and "out.max=unlimited" in seen[0]


def test_web_interface_skips_dead_mirrors_and_notice_pages():
    def run(url):
        if "cds.unistra" in url:
            return "<html><title>Page unavailable - CDS</title></html>"          # HTTP 200 with a maintenance page
        if "iucaa" in url:
            raise RuntimeError("timed out")
        return VOT
    rows, _ = fc.fetch_one_web("PSZ2", run)
    assert rows[0][1] == "PSZ2 G006.68-35.55"
    import pytest
    with pytest.raises(RuntimeError, match="no VizieR site answered"):
        fc.fetch_one_web("PSZ2", lambda u: "<html>down</html>")


def test_mass_units_from_the_votable_and_macs_anywhere_in_the_mcxc_row():
    assert fc.mass_factor("1e13Msun") == 0.1 and fc.mass_factor("10+14solMass") == 1.0 and fc.mass_factor("solMass") == 1e-14 and fc.mass_factor("") is None and fc.mass_factor("deg") is None
    vot = ('<VOTABLE><RESOURCE><TABLE name="J/A+A/685/A106/emain"><FIELD name="Name"/><FIELD name="RAJ2000"/><FIELD name="DEJ2000"/><FIELD name="zBest"/><FIELD name="M500" unit="1e13Msun"/>'
           '<DATA><TABLEDATA><TR><TD>1eRASS J0001</TD><TD>10.0</TD><TD>-5.0</TD><TD>0.3</TD><TD>30</TD></TR></TABLEDATA></DATA></TABLE>'
           '<TABLE name="J/A+A/534/A109/mcxc"><FIELD name="MCXC"/><FIELD name="Simbad"/><FIELD name="RAJ2000"/><FIELD name="DEJ2000"/><FIELD name="z"/><FIELD name="M500"/>'
           '<DATA><TABLEDATA><TR><TD>J0011.7-1523</TD><TD>MACS J0011.7-1523</TD><TD>2.9</TD><TD>-15.4</TD><TD>0.38</TD><TD>6.1</TD></TR></TABLEDATA></DATA></TABLE></RESOURCE></VOTABLE>')
    rows, note = fc.fetch_one_web("eRASS1", run=lambda url: vot)
    assert rows[0][5] == 3.0 and "x0.1" in note                                          # 30 x 1e13 Msun = 3 x 1e14
    rows, _ = fc.fetch_one_web("MCXC", run=lambda url: vot)
    assert [r[1] for r in rows if r[0] == "MACS"] == ["MACS J0011.7-1523"]               # found in the Simbad column, not only in AName
    assert fc.SPECS["MACS"].get("derived") == "MCXC"


def test_merge_without_metadata_files_says_so(tmp_path):
    with pytest.raises(SystemExit) as e:
        mt.merge(str(tmp_path))
    assert "DR1_*_MER_public.fits" in str(e.value)



def test_make_tiling_defaults_to_d3_celestial_in_the_repo_and_says_so_when_it_is_missing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["make_tiling.py", "--tiling", "x.fits"])
    with pytest.raises(SystemExit) as e:
        mt.main()
    assert "d3-celestial/data" in str(e.value) and "git clone" in str(e.value)
