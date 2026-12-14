"""Browser tests (Playwright + chromium): astrometry on known stars, readout, stepped zoom, mocked SIMBAD/NED."""
import functools
import re
import http.server
import threading
import urllib.parse

import pytest

pytest.importorskip("playwright")
from playwright.sync_api import sync_playwright

pytestmark = pytest.mark.e2e
V = "document.querySelector('[data-euzoom]')._euz"


@pytest.fixture(scope="module")
def page(tiles):
    d, marks, info = tiles
    h = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(d))
    h.log_message = lambda *a, **k: None
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    with sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as e:
            pytest.skip(f"chromium not available: {e}")
        pg = b.new_page(viewport={"width": 1100, "height": 800})
        pg.errors = []
        pg.on("pageerror", lambda e: pg.errors.append(str(e)))
        fake = lambda mk: ("main_id,otype,sp_type,sp_bibcode,rvz_redshift,rvz_bibcode,plx_value,ra,dec,oid\n"
                           "\"* A\",\"*\",G2V,1990A&A...1..1X,,,1.5,%f,%f,42\n" % (mk["ra"], mk["dec"]))
        pg.sent = []
        def tap(route):
            q = urllib.parse.parse_qs(route.request.post_data)["QUERY"][0]
            h = {"Access-Control-Allow-Origin": "*"}
            if "FROM ident" in q:
                return route.fulfill(status=200, body="id\n* A\nHD 1\nTYC 1-2-3\n", headers=h)
            if "FROM otypedef" in q:
                return route.fulfill(status=200, body="otype,label,description\n*,*,Star\n", headers=h)
            pg.sent.append(route.request.post_data)
            route.fulfill(status=200, body=fake(marks[3]), headers=h)
        pg.route("**/sim-tap/sync", tap)
        def ned(route):
            h = {"Access-Control-Allow-Origin": "*"}
            if "ObjectLookup" in route.request.url:
                return route.fulfill(status=200, headers=h, content_type="application/json", body='{"ResultCode":3,"Preferred":{"Redshift":{"Value":0.1234,"RefCode":"2001ApJ...1..1Y","Uncertainty":0.0002,"QualityFlag":"SPEC"}},"Aliases":["2MASX J1","SDSS J1"]}')
            pg.sent_ned.append(route.request.post_data)
            route.fulfill(status=200, body="prefname,ra,dec,z,pretype,zflag,n_crosref\nNED OBJ,%f,%f,0.1,G,SPEC,12\n" % (marks[5]["ra"], marks[5]["dec"]), headers=h)
        pg.sent_ned = []
        pg.route("**/ned.ipac.caltech.edu/**", ned)
        pg.sent_euclid = []
        pg.sent_z = []
        def euclid(route):
            q = urllib.parse.parse_qs(route.request.post_data)["QUERY"][0]
            h = {"Access-Control-Allow-Origin": "*"}
            if "TAP_SCHEMA.columns" in q:       # this fake archive uses `ra`/`dec`/`source_id`, to check that names are looked up
                return route.fulfill(status=200, headers=h, body="column_name\nsource_id\nra\ndec\npoint_like_prob\nflux_vis_psf\nflux_vis_2fwhm_aper\nflux_y_2fwhm_aper\nflux_j_2fwhm_aper\nflux_h_2fwhm_aper\n")
            if "dr1.phz_photo_z" in q:
                pg.sent_z.append(q)
                return route.fulfill(status=200, headers=h, body="object_id,phz_mode_1,phz_median\n-1234567890123456,0.4321,0.44\n")
            if "dr1.spectro_z_spe" in q:
                pg.sent_z.append(q)       # two candidates: the better-ranked one must win (here rank 1 beats rank 2 although listed last)
                return route.fulfill(status=200, headers=h, body="object_id,spe_z,spe_z_err,spe_z_prob,spe_rank\n-1234567890123456,1.5,0.001,0.1,2\n-1234567890123456,0.5,0.0002,0.99,1\n")
            pg.sent_euclid.append(route.request.post_data)
            route.fulfill(status=200, headers=h, body="object_id,right_ascension,declination,point_like_prob,flux_detection_total,flux_vis_2fwhm_aper,flux_y_2fwhm_aper,flux_j_2fwhm_aper,flux_h_2fwhm_aper\n-1234567890123456,%f,%f,0.98,12.5,10,0,100,3631\n" % (marks[0]["ra"], marks[0]["dec"]))
        pg.route("**/eas.esac.esa.int/**", euclid)
        pg.goto(f"http://127.0.0.1:{srv.server_port}/index.html")
        pg.wait_for_function(f"{V} && {V}.info")
        yield pg, marks, info
        b.close()
    srv.shutdown()


def test_stars_on_wcs_positions(page):
    pg, marks, _ = page
    for mk in marks:
        pg.evaluate("([ra,dec])=>{const v=%s; v.view.s=4; v.centerOn(ra,dec)}" % V, [mk["ra"], mk["dec"]])
        pg.wait_for_timeout(500)
        r = pg.evaluate("""([ra,dec])=>{const v=%s,p=v.worldToImg(ra,dec),s=v.toScr(p[0],p[1]);
            return {img:p,rgb:Array.from(v.ctx.getImageData(Math.round(s[0]*v.dpr),Math.round(s[1]*v.dpr),1,1).data)}}""" % V, [mk["ra"], mk["dec"]])
        assert abs(r["img"][0] - (mk["x"] + .5)) < 1e-3 and abs(r["img"][1] - (mk["y"] + .5)) < 1e-3
        assert min(r["rgb"][:3]) > 230


def test_readout_has_both_formats(page):
    pg, marks, info = page
    mk = marks[0]
    pg.evaluate("([ra,dec])=>{const v=%s; v.view.s=6; v.centerOn(ra,dec)}" % V, [mk["ra"], mk["dec"]])
    pg.wait_for_timeout(400)
    sc = pg.evaluate("([ra,dec])=>{const v=%s,p=v.worldToImg(ra,dec);return v.toScr(p[0],p[1])}" % V, [mk["ra"], mk["dec"]])
    box = pg.locator(".euz-canvas").bounding_box()
    pg.mouse.move(box["x"] + sc[0], box["y"] + sc[1])
    pg.wait_for_timeout(100)
    t = pg.inner_text(".euz-readout")
    assert "RA: " in t and "Dec: " in t and "Zoom ×6.00" in t and "/px" in t and "display" not in t and "\n" not in t
    assert re.search(r"RA: \d\d:\d\d:\d\d\.\d\d ", t) and re.search(r"Dec: \u2212\d\d:\d\d:\d\d\.\d ", t) and "(1:" not in t and " × " in t.split("FOV")[1]
    assert "°" not in t and "-" not in t.split("Zoom")[0]                    # negative Dec uses the true minus sign in both formats
    assert f"x,y: {mk['x'] + 1}, {info['height'] - mk['y']}" in t
    pg.mouse.move(550, 795)                                  # leave the canvas: prefixes stay, values go
    pg.wait_for_timeout(100)
    t = pg.inner_text(".euz-readout")
    assert "RA:" in t and "x,y:" in t and ":" not in t.split("Dec:")[0].replace("RA:", "") and "Move the cursor" not in t


def test_held_arrow_key_glides(page):
    """A tap on an arrow key steps 80 px; holding it glides smoothly (many small moves, no auto-repeat steps) and stops on release."""
    pg, _, _ = page
    pg.evaluate(f"{V}.fit()")
    pg.evaluate(f"{V}.view.s *= 8; {V}._clamp(); {V}._draw(); {V}.box.focus()")
    pos = lambda: pg.evaluate(f"{V}.view.cx * {V}.view.s")
    x0 = pos()
    pg.keyboard.press("ArrowRight")                                                    # a tap: one step of 80 px
    assert pos() - x0 == pytest.approx(80, abs=1)
    pg.wait_for_timeout(300)
    x1 = pos()
    pg.evaluate(f"(() => {{ window.__moves = 0; const v = {V}, p = v.panBy; v.panBy = function () {{ window.__moves++; return p.apply(this, arguments); }}; }})()")
    pg.keyboard.down("ArrowRight")
    for _ in range(4):
        pg.keyboard.down("ArrowRight")                                                 # what the OS auto-repeat sends: ignored
    pg.wait_for_timeout(1000)
    pg.keyboard.up("ArrowRight")
    x2 = pos()
    moves = pg.evaluate("window.__moves")
    assert x2 - x1 > 80 + 400, x2 - x1                                                   # a held key travels much further than a step, at a steady speed
    assert moves > 20, moves                                                             # in many frame-sized moves: a glide
    pg.wait_for_timeout(300)
    assert pos() == pytest.approx(x2, abs=0.5)                                           # stops when the key is released
    pg.evaluate(f"delete {V}.panBy")                                                       # drop the counter (the prototype's panBy is back)


def test_page_keys_pan_one_screen_minus_50px(page):
    pg, _, _ = page
    pg.evaluate(f"{V}.fit()")
    pg.evaluate(f"{V}.view.s *= 8; {V}._clamp(); {V}._draw()")          # zoomed in, so there is room to pan
    pg.evaluate(f"{V}.panBy(0, 0)")
    pg.evaluate(f"{V}.box.focus()")
    h, w = pg.evaluate(f"[{V}.h, {V}.w]")
    def centre():
        return pg.evaluate(f"[{V}.view.cx * {V}.view.s, {V}.view.cy * {V}.view.s]")
    c0 = centre()
    pg.keyboard.press("PageDown")
    c1 = centre()
    assert c1[1] - c0[1] == pytest.approx(h - 50, abs=1) and c1[0] == pytest.approx(c0[0], abs=1)
    pg.keyboard.press("PageUp")
    assert centre()[1] == pytest.approx(c0[1], abs=1)
    pg.keyboard.press("Shift+ArrowRight")
    c2 = centre()
    assert c2[0] - c0[0] == pytest.approx(w - 50, abs=1) and c2[1] == pytest.approx(c0[1], abs=1)
    pg.keyboard.press("Shift+ArrowLeft")
    assert centre()[0] == pytest.approx(c0[0], abs=1)
    pg.keyboard.press("Shift+ArrowDown")
    assert centre()[1] - c0[1] == pytest.approx(h - 50, abs=1)
    pg.keyboard.press("ArrowUp")                                         # plain arrows are still small steps
    assert centre()[1] - c0[1] == pytest.approx(h - 50 - 80, abs=1)


def test_wheel_zoom_is_smooth(page):
    pg, _, _ = page
    pg.evaluate(f"{V}.fit()")
    box = pg.locator(".euz-canvas").bounding_box()
    pg.mouse.move(box["x"] + 300, box["y"] + 300)
    s0 = pg.evaluate(f"{V}.view.s")
    anchor = pg.evaluate(f"{V}.toImg(300, 300)")
    pg.mouse.wheel(0, -100)                                    # one notch: about 10 %, not a factor of 2
    pg.wait_for_timeout(900)
    s1 = pg.evaluate(f"{V}.view.s")
    assert 1.07 < s1 / s0 < 1.14, s1 / s0
    assert pg.evaluate(f"{V}.toImg(300, 300)") == pytest.approx(anchor, abs=0.05)      # the point under the cursor stays put
    for _ in range(3):
        pg.mouse.wheel(0, -100)
        pg.wait_for_timeout(50)                                # quick succession: accumulates towards one target
    pg.wait_for_timeout(1200)
    assert pg.evaluate(f"{V}.view.s") / s1 == pytest.approx(1.1052 ** 3, rel=0.03)
    for _ in range(30):
        pg.mouse.wheel(0, 100)
        pg.wait_for_timeout(40)
    pg.wait_for_timeout(1500)
    assert pg.evaluate(f"{V}.view.s") <= pg.evaluate(f"{V}.fitScale()") * 1.0001            # zoom out stops at the fit scale
    pg.evaluate(f"{V}.zoomStep(1)")                                                          # the buttons still use the stops
    pg.wait_for_timeout(300)
    assert pg.evaluate(f"{V}.view.s") == pytest.approx(pg.evaluate(f"{V}.zoomStops()[1]"))


def test_catalog_overlay(page):
    pg, marks, _ = page
    pg.evaluate(f"{V}.fit()")
    for cb in pg.locator(".euz-cat input").all():
        cb.check()
    pg.wait_for_timeout(1500)
    n = pg.evaluate(f"Object.fromEntries(Object.entries({V}.cats).map(([k,c])=>[k,c.rows.length]))")
    assert n == {"simbad": 1, "ned": 1, "euclid": 1}      # the synthetic field is small enough for the Euclid MER query
    assert "SELECT+TOP+1000001" in pg.sent[0]
    q = urllib.parse.parse_qs(pg.sent_ned[0])["QUERY"][0]       # ORDER BY columns must be in the SELECT list (NED: HTTP 400 otherwise)
    select = q.split(" FROM ")[0]
    assert "ORDER BY n_crosref" in q and "n_crosref" in select
    assert pg.errors == []


def test_table_and_details(page):
    pg, marks, _ = page
    pg.evaluate(f"{V}.fit()")
    pg.click(".euz-btn[title^='Table']") if pg.locator(".euz-btn[title^='Table']").count() else pg.evaluate(f"{V}._openTable()")
    pg.wait_for_selector(".euz-table", state="visible")
    tabs = pg.locator(".euz-tab").all_inner_texts()
    assert sorted(tabs) == ["Euclid (1)", "NED (1)", "SIMBAD (1)"]
    pg.locator(".euz-tab", has_text="SIMBAD").click()
    row = pg.locator(".euz-ot tbody tr:visible").first
    sx = row.locator("td").nth(2).inner_text()
    assert ":" in sx
    pg.locator("input[value=decimal]").check()
    pg.wait_for_timeout(100)
    dc = pg.locator(".euz-ot tbody tr:visible").first.locator("td").nth(2).inner_text()
    assert ":" not in dc and abs(float(dc) - marks[3]["ra"]) < 1e-5
    assert pg.locator(".euz-ot tbody tr:visible").first.locator("td").nth(1).inner_text() == "Star"
    pg.evaluate(f"{{const v={V}; v.view.s=4; v.centerOn(v.imgToWorld(100,100)[0], v.imgToWorld(100,100)[1])}}")   # zoomed in: centring is not clamped
    pg.wait_for_timeout(300)
    pg.locator(".euz-ot tbody tr:visible").first.dblclick()
    pg.wait_for_selector(".euz-details", state="visible")
    pg.wait_for_function("document.querySelector('.euz-alias').textContent.includes('HD 1')")
    txt = pg.inner_text(".euz-details")
    assert "RA, Dec" not in txt and pg.locator(".euz-details th", has_text="Dec").count() >= 1 and "Alternative names (2)" in txt and "Spectral type" in txt and "Image position" not in txt
    assert pg.locator(".euz-details a[href*='adsabs']").count() == 1
    c = pg.evaluate(f"{V}.view.cx")
    assert abs(c - (marks[3]["x"] + .5)) < 2        # double click also centred the view
    pg.locator(".euz-tab", has_text="NED").click()
    pg.locator(".euz-ot tbody tr:visible").first.dblclick()
    pg.wait_for_function("document.querySelector('.euz-alias').textContent.includes('SDSS J1')")
    assert "Redshift uncertainty" not in pg.inner_text(".euz-details") and "0.1 \u00b1 0.0002" in pg.inner_text(".euz-details")   # one row, error rounded to the decimals of z (0.1 -> 1 decimal would be 0.0: one significant digit)
    assert "SPEC \u2014 spectroscopic" in pg.inner_text(".euz-details")                # the quality flag is spelled out
    pg.evaluate("localStorage.removeItem('euzoom.coordfmt')")
    assert pg.errors == []


def test_navigator_in_page(page):
    pg, _, _ = page
    pg.evaluate(f"{{const v={V}; for (const d of [v._dd, v._td]) if (d) d.close(); v.view.s=4; v._draw()}}")   # dialogs would cover the canvas
    box = pg.locator(".euz-canvas").bounding_box()
    pg.mouse.move(box["x"] + 200, box["y"] + 200)
    pg.mouse.move(box["x"] + 210, box["y"] + 205)
    op = lambda: pg.evaluate("+getComputedStyle(document.querySelector('.euz-nav')).opacity")
    pg.wait_for_timeout(100)
    assert op() == 0                                     # not yet: appears only after a short delay
    for i in range(15):                                  # keep moving for 1.5 s
        pg.mouse.move(box["x"] + 210 + i * 3, box["y"] + 205)
        pg.wait_for_timeout(100)
    assert pg.evaluate("getComputedStyle(document.querySelector('.euz-nav')).display") == "block" and op() > 0.9
    pg.wait_for_timeout(2600)
    assert op() == 0


def test_navigator_takes_focus(page):
    pg, _, _ = page
    pg.evaluate(f"{{const v={V}; for (const d of [v._dd, v._td]) if (d) d.close(); v.view.s=4; v._draw()}}")
    box = pg.locator(".euz-canvas").bounding_box()
    for i in range(12):
        pg.mouse.move(box["x"] + 300 + i * 5, box["y"] + 300)
        pg.wait_for_timeout(100)
    before = pg.inner_text(".euz-readout")
    n = pg.locator(".euz-nav").bounding_box()
    pg.mouse.move(n["x"] + n["width"] / 2, n["y"] + n["height"] / 2, steps=8)
    pg.wait_for_timeout(200)
    assert pg.evaluate("getComputedStyle(document.querySelector('.euz-nav')).cursor") == "default"
    assert pg.evaluate("document.activeElement === document.querySelector('[data-euzoom]')")
    assert "RA: 0" in before or "RA: 1" in before
    # inside the navigator the readout follows the pointer: the position corresponds to the spot in the thumbnail
    W, H = pg.evaluate(f"[{V}.W, {V}.H]")
    for fx, fy in [(0.25, 0.25), (0.75, 0.6)]:
        pg.mouse.move(n["x"] + n["width"] * fx, n["y"] + n["height"] * fy, steps=3)
        pg.wait_for_timeout(100)
        t = pg.inner_text(".euz-readout")
        x, y = [int(v) for v in t.split("x,y:")[1].split("|")[0].split(",")]
        assert abs(x - fx * W) < W * 0.04 and abs((H - y) - fy * H) < H * 0.04, (t, fx, fy)
        assert "RA: 0" in t or "RA: 1" in t
    assert pg.evaluate("getComputedStyle(document.querySelector('.euz-nav')).borderTopColor") != "rgba(140, 140, 140, 0.5)"   # outer square brightens on hover
    pg.wait_for_timeout(2500)                                                                         # and it does not fade while hovered
    assert pg.evaluate("+getComputedStyle(document.querySelector('.euz-nav')).opacity") > 0.9
    pg.mouse.move(box["x"] + 5, box["y"] + 5, steps=3)


def test_pointer_cursor(page):
    pg, marks, _ = page
    box = pg.locator("[data-euzoom]").bounding_box()
    pg.mouse.move(box["x"] + box["width"] / 3, box["y"] + box["height"] / 3, steps=3)
    assert pg.evaluate("getComputedStyle(document.querySelector('.euz-canvas')).cursor") == "default"
    pg.mouse.down()
    pg.mouse.move(box["x"] + box["width"] / 3 + 10, box["y"] + box["height"] / 3 + 5, steps=3)
    assert pg.evaluate("getComputedStyle(document.querySelector('.euz-canvas')).cursor") == "grabbing"
    pg.mouse.up()
    assert pg.evaluate("getComputedStyle(document.querySelector('.euz-canvas')).cursor") == "default"


def test_euclid_overlay(page):
    pg, marks, _ = page
    mk = marks[0]
    pg.evaluate(f"{{const v={V}; for (const d of [v._dd, v._td]) if (d) d.close(); v.centerOn({mk['ra']}, {mk['dec']}, 0.01)}}")
    pg.wait_for_function(f"{V}.cats.euclid.state === 'ready'")
    qs = [urllib.parse.parse_qs(x)["QUERY"][0] for x in pg.sent_euclid[-2:]]
    assert sorted(q.split(" FROM ")[1].split()[0] for q in qs) == ["dr1.mer_catalogue_deep_survey", "dr1.mer_catalogue_wide_survey"]
    q = qs[0]
    assert "CONTAINS(POINT('ICRS', ra, dec)" in q and "TOP 1000001" in q
    sel = q.split(" FROM ")[0]
    assert "source_id AS object_id" in sel and "ra AS right_ascension" in sel and "dec AS declination" in sel and "flux_vis_psf AS flux_detection_total" in sel
    assert "flux_vis_2fwhm_aper AS flux_vis_2fwhm_aper" in sel and "flux_h_2fwhm_aper AS flux_h_2fwhm_aper" in sel
    from euzoom import tapguard
    assert [tapguard.check("euclid", x) for x in qs + pg.sent_z[-4:]] == [None] * (len(qs) + len(pg.sent_z[-4:]))   # `euzoom serve` / the WordPress relay must accept everything the viewer sends
    zq = " ".join(pg.sent_z[-4:])
    assert "FROM dr1.phz_photo_z_wide AS p JOIN dr1.mer_catalogue_wide_survey AS m ON p.object_id = m.object_id" in zq
    assert "CONTAINS(POINT('ICRS', m.ra, m.dec)" in zq and "spectro_z" not in zq      # spectroscopic redshifts are switched off
    assert "ORDER BY flux_detection_total" in q                                                         # alias is in the select list
    assert pg.evaluate(f"{V}.cats.euclid.rows.length") == 1            # both tables return the same object: merged to one row
    pg.evaluate(f"{V}._openTable()")
    pg.locator(".euz-tab", has_text="Euclid").click()
    assert pg.locator(".euz-tab", has_text="Euclid").inner_text() == "Euclid (1)"
    row = pg.locator(".euz-ot:visible tbody tr").first
    assert row.locator("td").first.inner_text() == "-1234567890123456"
    assert not row.locator("td").nth(1).is_visible()                    # no type / redshift columns for this catalogue
    heads = pg.locator(".euz-ot:visible thead th:visible").all_inner_texts()
    assert heads == ["Name", "RA", "Dec", "VIS", "Y", "J", "H", "z phot"]
    cells = row.locator("td:visible").all_inner_texts()
    assert cells[3:] == ["21.40", "\u2013", "18.90", "15.00", "0.432"]            # AB mag = 23.9 - 2.5 log10(flux / uJy); no valid flux -> dash
    row.dblclick()
    pg.wait_for_selector(".euz-details", state="visible")
    t = pg.inner_text(".euz-details")
    assert "RA, Dec" not in t and "Object ID" in t and not pg.locator(".euz-dname").is_visible()
    lab = [l.strip() for l in pg.locator(".euz-details th").all_inner_texts()]
    assert lab[:3] == ["Object ID", "RA", "Dec"] and lab[3].startswith("IE") and lab[4].startswith("YE"), lab
    for gone in ["Point-like", "Total detection", "PDF median", "Image position", "magnitude", "flux", "VIS", "aperture"]:
        assert gone not in t.replace("no valid flux", ""), gone
    assert "I\u00a0" not in t and "(AB" not in t and "(most likely" not in t and "21.400 (10.00 \u00b5Jy)" in t and "no valid flux (0 \u00b5Jy)" in t
    assert pg.evaluate("[...document.querySelectorAll('.euz-details th')].map(e => e.innerHTML).filter(h => h.includes('<sub>E</sub>')).length") == 4
    assert "Photo-z\t0.432" in t and "0.432" in t and "0.4321" not in t and "Spectro" not in t
    assert not pg.locator(".euz-details .euz-alias").is_visible()
    assert pg.locator(".euz-details .euz-dt").inner_text() == "Euclid: -1234567890123456"
    assert pg.evaluate("[...document.querySelectorAll('.euz-details th i')].map(e => e.textContent + e.nextSibling.textContent).join()") == "IE,YE,JE,HE"   # italic band, normal subscript
    assert pg.locator(".euz-details").bounding_box()["height"] < 330                  # sized to its content
    pg.evaluate(f"{{const v={V}; for (const d of [v._dd, v._td]) if (d) d.close()}}")
    assert pg.errors == []


def test_euclid_only_for_small_fields(page):
    pg, marks, _ = page
    mk = marks[0]
    pg.evaluate(f"{{const v={V}; for (const d of [v._dd, v._td]) if (d) d.close(); v.centerOn({mk['ra']}, {mk['dec']}, 0.01)}}")
    pg.wait_for_function(f"{V}.cats.euclid.state === 'ready'")
    assert pg.evaluate(f"{V}.cats.euclid.rows.length") == 1
    fov = pg.evaluate(f"{V}._fovMin()")
    assert 0 < fov < 5                                                  # smaller side of the field, arcmin
    n = len(pg.sent_euclid)
    pg.evaluate(f"{{const v={V}; v.cats.euclid.svc.maxFovArcmin = {fov} / 2; v.cats.euclid.q = null; v._queueCatalogs(0)}}")
    pg.wait_for_function(f"{V}.cats.euclid.state === 'zoom'")          # field too large: no query, cached objects stay
    assert len(pg.sent_euclid) == n and pg.evaluate(f"{V}.cats.euclid.rows.length") == 1
    assert pg.evaluate(f"{V}.cats.euclid.msg").startswith("Euclid: zoom in: loading objects when FOV < ")
    pg.evaluate(f"{{const v={V}; v.cats.euclid.svc.maxFovArcmin = 5; v.cats.euclid.q = null; v._queueCatalogs(0)}}")
    pg.wait_for_function(f"{V}.cats.euclid.state === 'ready'")
    assert len(pg.sent_euclid) == n + 2          # one query per table


def test_euclid_accumulates_and_toggles(page):
    pg, marks, _ = page
    mk = marks[0]
    pg.evaluate(f"{{const v={V}; for (const d of [v._dd, v._td]) if (d) d.close(); v.cats.euclid.store = {{}}; v.cats.euclid.rows = []; v.cats.euclid.q = null; v.centerOn({mk['ra']}, {mk['dec']}, 0.01)}}")
    pg.wait_for_function(f"{V}.cats.euclid.state === 'ready' && {V}.cats.euclid.rows.length === 1")
    # an object from an earlier answer survives an answer that no longer contains it
    pg.evaluate(f"{{const v={V}, c=v.cats.euclid, o=Object.assign({{}}, c.rows[0], {{name: 'old', ix: c.rows[0].ix + 3}}); c.store.old = o; c.rows.push(o)}}")
    pg.evaluate(f"{{const v={V}; v.cats.euclid.q = null; v._queueCatalogs(0)}}")
    pg.wait_for_function(f"{V}.cats.euclid.state === 'ready'")
    assert pg.evaluate(f"{V}.cats.euclid.rows.length") == 2
    # objects remain when the field gets too large; the checkbox only hides / shows them
    pg.evaluate(f"{{const v={V}; v.cats.euclid.svc.maxFovArcmin = 1e-4; v.cats.euclid.q = null; v._queueCatalogs(0)}}")
    pg.wait_for_function(f"{V}.cats.euclid.state === 'zoom'")
    assert pg.evaluate(f"{V}.cats.euclid.rows.length") == 2
    pg.evaluate(f"{{const v={V}; v.cats.euclid.svc.maxFovArcmin = 5}}")
    cb = pg.locator(".euz-cat", has_text="Euclid").locator("input")
    cb.uncheck(); assert pg.evaluate(f"{V}.cats.euclid.rows.length") == 2 and not pg.evaluate(f"{V}.cats.euclid.on")
    cb.check(); pg.wait_for_function(f"{V}.cats.euclid.state === 'ready'")
    assert pg.evaluate(f"{V}.cats.euclid.rows.length") == 2
    assert pg.errors == []


def test_euclid_400_lists_tables(page):
    pg, marks, _ = page
    mk = marks[0]
    def esa(route):
        q = urllib.parse.parse_qs(route.request.post_data)["QUERY"][0]
        h = {"Access-Control-Allow-Origin": "*"}
        if "TAP_SCHEMA.columns" in q:
            return route.fulfill(status=200, headers=h, body="column_name\nobject_id\nright_ascension\ndeclination\n")
        if "TAP_SCHEMA" in q:
            return route.fulfill(status=200, headers=h, body="table_name\ndr1.mer_catalogue\n")
        route.fulfill(status=400, headers=h, body="Cannot parse query '" + q + "' " + "x" * 400 + " Unknown table dr1.mer_catalogue_wide_survey")
    pg.route("**/eas.esac.esa.int/**", esa)
    try:
        pg.evaluate(f"{{const v={V}; v.cats.euclid.q = null; v.centerOn({mk['ra']}, {mk['dec']}, 0.011)}}")
        pg.wait_for_function(f"{V}.cats.euclid.state === 'error'")
        m = pg.evaluate(f"{V}.cats.euclid.err")
        assert "Unknown table dr1.mer_catalogue_wide_survey" in m and "dr1.mer_catalogue" in m and "data-euclid-table" in m
        assert len(m) < 900
    finally:
        pg.unroute("**/eas.esac.esa.int/**", esa)
    pg.evaluate(f"{{const v={V}; v.cats.euclid.q = null; v.centerOn({mk['ra']}, {mk['dec']}, 0.01)}}")
    pg.wait_for_function(f"{V}.cats.euclid.state === 'ready'")


def test_euclid_table_without_radec_explains(page):
    pg, marks, _ = page
    mk = marks[0]
    def esa(route):
        q = urllib.parse.parse_qs(route.request.post_data)["QUERY"][0]
        h = {"Access-Control-Allow-Origin": "*"}
        if "TAP_SCHEMA.columns" in q:
            return route.fulfill(status=200, headers=h, body="column_name\nobject_id\nflux_vis_psf\nglon\n")
        route.fulfill(status=500, headers=h, body="should not be queried")
    pg.route("**/eas.esac.esa.int/**", esa)
    try:
        pg.evaluate(f"{{const v={V}; v._euCols = {{}}; v.cats.euclid.q = null; v.centerOn({mk['ra']}, {mk['dec']}, 0.012)}}")
        pg.wait_for_function(f"{V}.cats.euclid.state === 'error'")
        assert "no RA/Dec columns" in pg.evaluate(f"{V}.cats.euclid.err")
    finally:
        pg.unroute("**/eas.esac.esa.int/**", esa)
        pg.evaluate(f"{{const v={V}; v._euCols = {{}}; v.cats.euclid.q = null; v.centerOn({mk['ra']}, {mk['dec']}, 0.01)}}")
    pg.wait_for_function(f"{V}.cats.euclid.state === 'ready'")


def test_euclid_redshift_failure_keeps_objects(page):
    pg, marks, _ = page
    mk = marks[0]
    def esa(route):
        q = urllib.parse.parse_qs(route.request.post_data)["QUERY"][0]
        h = {"Access-Control-Allow-Origin": "*"}
        if "TAP_SCHEMA.columns" in q:
            return route.fulfill(status=200, headers=h, body="column_name\nobject_id\nright_ascension\ndeclination\n")
        if "dr1.phz_photo_z" in q or "dr1.spectro_z_spe" in q:
            return route.fulfill(status=400, headers=h, body="Cannot parse query ... Unknown table")
        route.fulfill(status=200, headers=h, body="object_id,right_ascension,declination\n7,%f,%f\n" % (mk["ra"], mk["dec"]))
    pg.route("**/eas.esac.esa.int/**", esa)
    try:
        pg.evaluate(f"{{const v={V}; v._euCols = {{}}; v.cats.euclid.store = {{}}; v.cats.euclid.q = null; v.centerOn({mk['ra']}, {mk['dec']}, 0.013)}}")
        pg.wait_for_function(f"{V}.cats.euclid.state === 'ready' && {V}.cats.euclid.msg.includes('unavailable')")
        assert pg.evaluate(f"{V}.cats.euclid.rows.length") == 1               # objects stay, redshift cells stay empty
        m = pg.evaluate(f"{V}.cats.euclid.msg")
        assert "photo-z unavailable" in m and "spectro" not in m
    finally:
        pg.unroute("**/eas.esac.esa.int/**", esa)
        pg.evaluate(f"{{const v={V}; v._euCols = {{}}; v.cats.euclid.q = null; v.centerOn({mk['ra']}, {mk['dec']}, 0.01)}}")
    pg.wait_for_function(f"{V}.cats.euclid.state === 'ready'")



def test_actual_size_button(page):
    pg, marks, _ = page
    pg.evaluate(f"{V}.fit()")
    pg.locator(".euz-btn[aria-label^='Actual size']").click()
    pg.wait_for_function(f"{V}.view.s === 1 && !{V}._zt")
    labels = pg.locator(".euz-toolbar .euz-btn").evaluate_all("els => els.slice(0, 3).map(e => e.getAttribute('aria-label'))")
    assert labels == ["Zoom in", "Actual size (1 display pixel = 1 image pixel)", "Zoom out"], labels
    assert pg.errors == []



def test_table_all_or_in_view(page):
    pg, marks, _ = page
    mk = marks[0]
    pg.evaluate(f"{{const v={V}; for (const d of [v._dd, v._td]) if (d) d.close(); v.cats.euclid.store = {{}}; v.cats.euclid.rows = []; v.cats.euclid.q = null; v.centerOn({mk['ra']}, {mk['dec']}, 0.01)}}")
    pg.wait_for_function(f"{V}.cats.euclid.state === 'ready' && {V}.cats.euclid.rows.length === 1")
    pg.evaluate(f"{{const c={V}.cats.euclid, o=Object.assign({{}}, c.rows[0], {{name: 'far', ix: c.rows[0].ix + 5000}}); c.rows.push(o)}}")
    pg.evaluate(f"{V}._openTable()")
    pg.locator(".euz-tab", has_text="Euclid").click()
    cb = pg.locator(".euz-ttop input[type=checkbox]")
    assert not cb.is_checked()
    assert pg.locator(".euz-tab", has_text="Euclid").inner_text() == "Euclid (2)"          # unchecked: all rows
    cb.check()
    assert pg.locator(".euz-tab", has_text="Euclid").inner_text() == "Euclid (1)"          # checked: only the field of view
    cb.uncheck()
    pg.evaluate(f"{{const c={V}.cats.euclid; c.rows.pop(); {V}._td.close()}}")
    assert pg.errors == []


def test_selection_ring_goes_away(page):
    pg, marks, _ = page
    mk = marks[0]
    pg.evaluate(f"{{const v={V}; for (const d of [v._dd, v._td]) if (d) d.close(); v.cats.euclid.q = null; v.centerOn({mk['ra']}, {mk['dec']}, 0.01)}}")
    pg.wait_for_function(f"{V}.cats.euclid.state === 'ready' && {V}.cats.euclid.rows.length > 0")
    sel = f"{{const v={V}; v.selectObject(v.cats.euclid.rows[0], 'euclid', {{details: true}})}}"
    pg.evaluate(sel); assert pg.evaluate(f"!!{V}.pinned")
    pg.locator(".euz-details .euz-dx").click()                     # closing the dialog removes the ring
    assert pg.evaluate(f"{V}.pinned") is None
    pg.evaluate(sel); assert pg.evaluate(f"!!{V}.pinned")
    pg.locator(".euz-cat", has_text="Euclid").locator("input").uncheck()          # hiding the catalogue removes it too
    assert pg.evaluate(f"{V}.pinned") is None and not pg.locator(".euz-details").is_visible()
    pg.locator(".euz-cat", has_text="Euclid").locator("input").check()
    pg.wait_for_function(f"{V}.cats.euclid.state === 'ready'")
    assert pg.errors == []


def test_magnifier_and_catalog_box_style(page):
    pg, marks, _ = page
    pg.evaluate(f"{{const v={V}; for (const d of [v._dd, v._td]) if (d) d.close(); v.fit()}}")
    m, c = pg.locator(".euz-mag").bounding_box(), pg.locator(".euz-cats").bounding_box()
    assert abs(m["width"] - c["width"]) < 1.5 and abs(m["width"] - m["height"]) < 1.5 and m["y"] + m["height"] <= c["y"]
    box = pg.locator("[data-euzoom]").bounding_box()
    pg.mouse.move(box["x"] + box["width"] * 0.5, box["y"] + box["height"] * 0.5, steps=4)
    pg.wait_for_timeout(500)
    n = pg.evaluate("(() => { const c = document.querySelector('.euz-mag canvas'); const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; const s = new Set(); for (let i = 0; i < d.length; i += 4 * 17) s.add(d[i] >> 3); return s.size; })()")
    assert n >= 2, n                                                       # image content, not an empty box
    assert pg.evaluate("getComputedStyle(document.querySelector('.euz-cats')).color") == "rgb(185, 192, 201)"
    assert pg.locator(".euz-sw").count() == 0
    assert pg.evaluate("getComputedStyle(document.querySelector('.euz-mag'), ':before').backgroundColor") == "rgb(255, 48, 48)"      # red cross-hair in the middle
    assert pg.evaluate("[...document.querySelectorAll('.euz-cb')].every(e => getComputedStyle(e).borderTopColor.startsWith('rgb'))")
    assert pg.errors == []



def test_right_click_copies_decimal_coordinates(page):
    pg, marks, _ = page
    box = pg.locator("[data-euzoom]").bounding_box()
    assert pg.locator(".euz-readout").get_attribute("title") is None
    pg.evaluate(f"{V}.copied = null")
    pg.mouse.move(box["x"] + box["width"] * 0.4, box["y"] + box["height"] * 0.4)
    pg.mouse.down(button="right")
    assert pg.evaluate(f"{V}.copied") is None                       # the copy happens on mouseup (Firefox clipboard rule), not on mousedown/contextmenu
    pg.mouse.up(button="right")
    assert pg.evaluate(f"{V}.copied")
    pg.mouse.click(box["x"] + box["width"] * 0.5, box["y"] + box["height"] * 0.5, button="right")
    t = pg.evaluate(f"{V}.copied")
    assert re.fullmatch(r"-?\d+\.\d{6}, [+-]\d+\.\d{6}", t) and "\u2212" not in t, t
    assert "Copied" in pg.inner_text(".euz-status")
    assert pg.evaluate("(() => { const t = document.querySelector('.euz-cp'); return t.value.slice(t.selectionStart, t.selectionEnd); })()") == t   # selected text -> primary selection



def test_globe_dialog(page):
    pg, marks, _ = page
    pg.evaluate(f"{{const v={V}; for (const d of [v._dd, v._td, v._gd]) if (d && d.visible()) d.close(); v.fit()}}")
    btns = pg.locator(".euz-toolbar .euz-btn").evaluate_all("els => els.map(e => e.textContent)")
    assert btns[-1] == "\U0001f310", btns                                    # globe: last button of the menu
    pg.locator(".euz-toolbar .euz-btn").last.click()
    pg.wait_for_function(f"{V}._gd && {V}._gd.sky")
    pg.wait_for_function(f"/15° wide/.test({V}._gd.info.textContent) || /^15 wide/.test({V}._gd.info.textContent) || {V}._gd.info.textContent.startsWith('15°')", timeout=8000)
    assert pg.locator(".euz-globe .euz-dt").inner_text().startswith("Sky map")
    # centre pixel is inside the orange footprint of this tile; the neighbouring DR1 tiles are muted yellow
    px = pg.evaluate("""(() => { const c = document.querySelector('.euz-gcv'), x = c.getContext('2d'); const r = [c.width / 2 | 0, c.height / 2 | 0];
        return Array.from(x.getImageData(r[0], r[1], 1, 1).data); })()""")
    assert px[0] > 150 and px[0] > px[2] + 80 and px[1] < px[0], px
    assert pg.evaluate(f"Object.keys({V}._gd.sky.tiles).length") == 14
    # footprints come from the archive: 32' (wide) / 17' (deep) polygons, 1' overlap, nominal centre first
    geo = pg.evaluate(f"""(() => {{ const T = {V}._gd.sky.tiles, ews = T.EWS.filter(t => t[3]), deep = T['EDF-F'].filter(t => t[3]);
        const h = t => (Math.max(t[3][1], t[3][3], t[3][5], t[3][7]) - Math.min(t[3][1], t[3][3], t[3][5], t[3][7])) / 1000;
        return [ews.length / T.EWS.length, h(ews[0]), h(deep[0]), {V}._gd.sky.tileSize]; }})()""")
    assert geo[0] > 0.99 and abs(geo[1] - 0.5333) < 0.003 and abs(geo[2] - 0.2833) < 0.003 and abs(geo[3] - 0.5333) < 1e-3, geo
    pg.wait_for_function(f"!!{V}._gd.mwImg")                              # Milky Way raster decoded
    assert pg.evaluate(f"{V}._gd.mwImg.w") == 1440
    pg.locator(".euz-globe input[data-layer=stars]").uncheck()           # stars would take the hover before the tile does
    # hovering a catalogue tile shows its number: put the pointer on the centre of the first EWS tile (rotate there first)
    pg.evaluate(f"{{const g={V}._gd, t=g.sky.tiles.EWS[0]; cancelAnimationFrame(g._raf); g.st.lam = t[1] * Math.PI / 180; g.st.phi = t[2] * Math.PI / 180; {V}._globeDraw()}}")
    cb = pg.locator(".euz-gcv").bounding_box()
    pg.mouse.move(cb["x"] + cb["width"] / 2, cb["y"] + cb["height"] / 2, steps=3)
    tip = pg.locator(".euz-gtip")
    tip.wait_for(state="visible", timeout=3000)
    assert tip.inner_text() == f"Tile {pg.evaluate(f'{V}._gd.sky.tiles.EWS[0][0]')} \u00b7 EWS", tip.inner_text()
    assert pg.evaluate("[...document.querySelectorAll('.euz-globe canvas')].length") == 1
    tip_text = tip.inner_text()
    pg.mouse.click(cb["x"] + cb["width"] / 2, cb["y"] + cb["height"] / 2)                    # click: cyan highlight, this (orange) tile stays
    assert pg.evaluate(f"{V}._gd.sel && {V}._gd.sel.t[0]") == int(tip_text.split()[1])
    assert "Selected: tile" in pg.locator(".euz-gsel").inner_text() and pg.evaluate(f"!!{V}._gd.footprint")
    px = pg.evaluate("""(() => { const c = document.querySelector('.euz-gcv'); const d = c.getContext('2d').getImageData(c.width / 2 | 0, c.height / 2 | 0, 1, 1).data; return Array.from(d); })()""")
    assert px[2] > px[0] + 60 and px[1] > px[0], px                                          # cyan at the tile centre
    pg.evaluate(f"{{const g={V}._gd; cancelAnimationFrame(g._raf); g.st.lam += 1.2; {V}._globeDraw()}}")                 # rotate to empty sky and click there
    pg.mouse.click(cb["x"] + cb["width"] / 2, cb["y"] + cb["height"] / 2)
    assert pg.evaluate(f"{V}._gd.sel") is None
    gridbox = pg.locator(".euz-globe input[data-layer=grid]")
    assert gridbox.is_checked() and pg.evaluate(f"{V}._gd.layers.grid")
    gridbox.uncheck(); assert not pg.evaluate(f"{V}._gd.layers.grid"); gridbox.check()
    boxes = pg.locator(".euz-globe input[data-parent]")
    assert boxes.count() == 15 and boxes.first.evaluate("e => e.nextSibling.textContent") == "EWS"
    assert boxes.evaluate_all("els => els.filter(e => !e.checked).map(e => e.dataset.parent)") == ["DR2", "DR3"]   # the releases start off; F-014 (= SELFCAL) is not offered ...
    assert pg.evaluate(f"!!{V}._gd.off['F-014']")                                                                  # ... and stays hidden
    desel = pg.locator(".euz-gdesel")
    assert desel.text_content() == "Deselect all"
    desel.click()
    assert boxes.evaluate_all("els => els.every(e => !e.checked)") and pg.evaluate(f"Object.keys({V}._gd.off).length") == 16 and desel.text_content() == "Select all"
    desel.click()
    assert boxes.evaluate_all("els => els.filter(e => !e.checked).map(e => e.dataset.parent)") == ["DR2", "DR3"] and sorted(pg.evaluate(f"Object.keys({V}._gd.off)")) == ["DR2", "DR3", "F-014"]
    boxes.first.uncheck(); boxes.first.check()
    # double-click a survey: slew to it (not for the all-sky EWS and OTHER)
    pg.evaluate(f"{{const g = {V}._gd; (g.win || window).cancelAnimationFrame(g._raf); g.st.lam = 1; g.st.phi = 0.2; {V}._globeDraw(); }}")
    for nm in ("EWS", "OTHER"):
        if pg.locator(f".euz-globe input[data-parent={nm}]").count():
            pg.locator(f".euz-globe label:has(input[data-parent={nm}])").dblclick(); pg.wait_for_timeout(300)
            assert pg.evaluate(f"[{V}._gd.st.lam, {V}._gd.st.phi]") == [1, 0.2], nm
    sv = [x for x in boxes.evaluate_all("els => els.map(e => e.dataset.parent)") if x not in ("EWS", "OTHER")][0]
    v = pg.evaluate(f"{V}._surveyView({V}._gd, '{sv}')")
    pg.locator(f".euz-globe label:has(input[data-parent={sv}])").dblclick()
    pg.wait_for_function(f"Math.abs({V}._gd.st.lam * 180 / Math.PI - {v['ra']}) < 0.01 && Math.abs({V}._gd.st.phi * 180 / Math.PI - {v['dec']}) < 0.01", timeout=4000)
    assert pg.locator(f".euz-globe input[data-parent={sv}]").is_checked()                      # the two clicks cancel out
    # layers: default on = constellations, grid, stars, zodiacal band (the Magellanic Clouds are always drawn, no toggle); deep-sky groups off; each toggles
    pg.locator(".euz-globe input[data-layer=stars]").check()
    lay = pg.evaluate("Object.fromEntries([...document.querySelectorAll('.euz-globe input[data-layer]')].map(e => [e.dataset.layer, e.checked]))")
    assert lay == {"con": True, "grid": True, "stars": True, "gal": False, "gc": False, "pn": False, "cl": False, "nb": False, "hcg": False, "arp": False, "sz": False, "ecl": True, "ebv": False}, lay
    st = pg.evaluate(f"[{V}._gd.stars.n, {V}._gd.stars.mag[0], {V}._gd.stars.mag[{V}._gd.stars.n - 1], {V}._gd.sky.dso.gal.length, {V}._gd.sky.dso.cl.length]")
    assert st[0] > 40000 and st[1] < -1 and 7.5 < st[2] < 8.9 and st[3] > 9000 and st[4] == 94, st            # Sirius first, V<=8 last
    for k in ("gal", "gc", "pn", "cl", "stars", "con"):
        pg.locator(f".euz-globe input[data-layer={k}]").set_checked(k in ("gal", "gc", "pn", "cl"))
        pg.evaluate(f"{{const g={V}._gd; g.st.lam = 3.4; g.st.phi = 0.2; {V}._globeDraw(); g.st.lam = 0.6; g.st.phi = 0.5; g.st.R *= 1.0; {V}._globeDraw()}}")
    assert pg.evaluate(f"({V}._gd.layers.gal && {V}._gd.layers.cl && !{V}._gd.layers.stars && !{V}._gd.layers.con)") and pg.errors == []
    for k in ("stars", "con"):
        pg.locator(f".euz-globe input[data-layer={k}]").check()
    for k in ("gal", "gc", "pn", "cl"):
        pg.locator(f".euz-globe input[data-layer={k}]").uncheck()
    pg.wait_for_function(f"{V}._gd.extraOk === true", timeout=10000); cb = pg.locator(".euz-gcv").bounding_box()         # the filter row appears with the extra data and moves the canvas
    # cursor: arrow, fist only while the button is held
    cur = lambda: pg.evaluate("getComputedStyle(document.querySelector('.euz-gcv')).cursor")
    pg.mouse.move(cb["x"] + 20, cb["y"] + 20); assert cur() == "default"
    pg.mouse.down(); assert cur() == "grabbing"; pg.mouse.up(); assert cur() == "default"
    assert "DR1 tiles" not in pg.locator(".euz-globe .euz-gleg").inner_text()           # legend: only 'this tile' + grid
    # hovering a survey label highlights its tiles in cyan without rotating the view
    pg.evaluate(f"{{const g={V}._gd; cancelAnimationFrame(g._raf); g.st.lam = g.sky.tiles.EWS[0][1] * Math.PI / 180; g.st.phi = g.sky.tiles.EWS[0][2] * Math.PI / 180; {V}._globeDraw()}}")
    lam1 = pg.evaluate(f"{V}._gd.st.lam")
    pg.mouse.move(cb["x"] + 5, cb["y"] + 5)
    boxes.first.locator("xpath=..").hover()
    assert pg.evaluate(f"{V}._gd.hl") == "EWS" and pg.evaluate(f"{V}._gd.st.lam") == lam1
    px = pg.evaluate("""(() => { const c = document.querySelector('.euz-gcv'); const d = c.getContext('2d').getImageData(c.width / 2 | 0, c.height / 2 | 0, 1, 1).data; return Array.from(d); })()""")
    assert px[2] > px[0] + 40 and px[1] > px[0], px                                                  # EWS tile under the centre turns cyan
    pg.mouse.move(cb["x"] + 5, cb["y"] + 5); assert pg.evaluate(f"{V}._gd.hl") is None
    boxes.first.hover()                                                   # deselecting a highlighted survey removes its cyan highlight
    assert pg.evaluate(f"{V}._gd.hl") == "EWS"
    boxes.first.uncheck(); assert pg.evaluate(f"{V}._gd.hl") is None
    boxes.first.check()
    boxes.first.uncheck()                                                 # a parent can be hidden on its own
    assert pg.evaluate(f"!!{V}._gd.off.EWS") and pg.errors == []
    boxes.first.check()
    assert pg.evaluate(f"!{V}._gd.off.EWS")
    pg.locator(".euz-globe .euz-dx[title=Close]").click()
    assert not pg.evaluate(f"{V}._gd.visible()") and pg.errors == []





def test_globe_pop_out_window(page):
    pg, _, _ = page
    pg.evaluate(f"{{const v={V}; for (const d of [v._dd, v._td, v._gd]) if (d && d.visible()) d.close()}}")
    pg.locator(".euz-toolbar .euz-btn").last.click()
    pg.wait_for_function(f"{V}._gd && {V}._gd.sky")
    with pg.expect_popup() as pi:
        pg.locator(".euz-globe .euz-dpop").click()                          # pop-out button
    pop = pi.value
    pop.wait_for_selector(".euz-gcv")
    pop.wait_for_function("document.querySelector('.euz-gcv').clientWidth > 200")
    assert pg.evaluate(f"!!{V}._gd.win") and pg.locator(".euz-globe").count() == 0          # the dialog moved out of the page
    assert pop.evaluate("document.querySelector('.euz-gcv').width") > 200
    pop.evaluate(f"1")                                                      # popup alive
    pop.locator("input[data-layer=gal]").check()
    assert pg.evaluate(f"{V}._gd.layers.gal")                               # controls in the popup drive the same state
    pop.locator("input[data-layer=gal]").uncheck()
    assert pg.evaluate(f"!{V}._gd.layers.gal")
    pop.close()                                                             # closing the window docks it back
    pg.wait_for_function(f"!{V}._gd.win", timeout=5000)
    assert pg.locator(".euz-globe").count() == 1 and pg.evaluate(f"{V}._gd.visible()") and pg.errors == []


def test_globe_star_and_dso_hover_click(page):
    pg, _, _ = page
    pg.evaluate(f"{{const v={V}; for (const d of [v._dd, v._td, v._gd]) if (d && d.visible()) d.close()}}")
    pg.locator(".euz-toolbar .euz-btn").last.click()
    pg.wait_for_function(f"{V}._gd && {V}._gd.sky && {V}._gd.stars")
    cb = pg.locator(".euz-gcv").bounding_box()
    def at(ra, dec, fov_r):
        pg.evaluate(f"{{const g={V}._gd; (g.win||window).cancelAnimationFrame(g._raf); g.st.lam = {ra} * Math.PI / 180; g.st.phi = {dec} * Math.PI / 180; g.st.R = {fov_r}; {V}._globeDraw()}}")
        return pg.evaluate(f"(() => {{ const q = {V}._gd.proj({ra}, {dec}); return [q[0], q[1], q[2]]; }})()")
    q = at(101.2872, -16.7161, 900)                                          # Sirius, zoomed in
    assert q[2]
    pg.mouse.move(cb["x"] + q[0], cb["y"] + q[1], steps=2)
    tip = pg.locator(".euz-gtip"); tip.wait_for(state="visible", timeout=3000)
    assert tip.inner_text().startswith("HIP 32349 \u00b7 star \u00b7 mag -1.4"), tip.inner_text()
    pg.mouse.click(cb["x"] + q[0], cb["y"] + q[1])
    sel = pg.locator(".euz-gsel")
    assert "HIP 32349" in sel.inner_text() and "Ident=HIP%2032349" in sel.locator("a").get_attribute("href") and sel.locator("a").get_attribute("target") == "_blank"
    assert pg.evaluate(f"{V}._gd.selObj.name") == "HIP 32349" and pg.evaluate(f"!{V}._gd.sel")
    pg.locator(".euz-globe input[data-layer=cl]").check()                    # galaxy cluster: Coma (ACO 1656)
    q = at(194.953, 27.981, 900)
    pg.mouse.move(cb["x"] + q[0] + 30, cb["y"] + q[1] + 30); pg.mouse.move(cb["x"] + q[0], cb["y"] + q[1], steps=2)
    tip.wait_for(state="visible", timeout=3000)
    assert tip.inner_text().startswith("ACO 1656 \u00b7 galaxy cluster (ACO)"), tip.inner_text()
    pg.mouse.click(cb["x"] + q[0], cb["y"] + q[1])
    assert pg.evaluate(f"{V}._gd.selObj.name") == "ACO 1656" and pg.errors == []
    q = at(194.953 + 40, 27.981, 900)                                        # empty sky: selection clears
    pg.mouse.click(cb["x"] + cb["width"] / 2, cb["y"] + cb["height"] / 2)
    assert pg.evaluate(f"{V}._gd.selObj") is None and pg.locator(".euz-gsel").inner_text() == ""


def _open_globe(pg):
    pg.evaluate(f"{{const v={V}; for (const d of [v._dd, v._td, v._gd]) if (d && d.visible()) d.close()}}")
    pg.locator(".euz-toolbar .euz-btn").last.click()
    pg.wait_for_function(f"{V}._gd && {V}._gd.sky && {V}._gd.stars")


def _search(pg, text):
    pg.locator(".euz-gq").fill(text)
    pg.locator(".euz-gq").press("Enter")


def test_globe_mosaic_outlines_its_tiles(page):
    """A mosaic (info.tiles, read from the TIFF metadata) is outlined tile by tile in orange; hovering still names the tile under the pointer."""
    pg, _, _ = page
    _open_globe(pg)
    g = f"{V}._gd"
    pg.wait_for_function(f"{g}.info.textContent.startsWith('15°')", timeout=8000)                                         # the opening animation is over
    ids = pg.evaluate(f"{g}.sky.tiles.EWS.slice(0, 3).map(t => t[0])")
    pg.locator(".euz-globe input[data-layer=stars]").uncheck()
    try:
        pg.evaluate(f"{{const v = {V}, g = {g}, t = g.sky.tiles.EWS[0]; cancelAnimationFrame(g._raf); v.info.tiles = {ids}; g.mos = undefined; g.st.lam = t[1] * Math.PI / 180; g.st.phi = t[2] * Math.PI / 180; g.st.R = 1500; v._globeDraw(); }}")
        assert pg.evaluate(f"[{g}.mos.found.length, {g}.mos.missing, {g}.fp]") == [3, 0, None]                          # the tiles, not the image footprint
        px = pg.evaluate("""(() => { const c = document.querySelector('.euz-gcv'); return Array.from(c.getContext('2d').getImageData(c.width / 2 | 0, c.height / 2 | 0, 1, 1).data); })()""")
        assert px[0] > 110 and px[0] > px[2] + 80 and px[1] < 0.7 * px[0], px                                                # orange at the centre of the first tile
        # the second tile is orange too, the pixel beside the third tile's centre is not the plain yellow of the catalogue
        q = pg.evaluate(f"(() => {{ const t = {g}.sky.tiles.EWS[1], p = {g}.proj(t[1], t[2]); const c = document.querySelector('.euz-gcv'), d = c.getContext('2d').getImageData(Math.round(p[0] * c.width / c.clientWidth), Math.round(p[1] * c.height / c.clientHeight), 1, 1).data; return Array.from(d); }})()")
        assert q[0] > 110 and q[0] > q[2] + 80 and q[1] < 0.7 * q[0], q
        cb = pg.locator(".euz-gcv").bounding_box()
        pg.mouse.move(cb["x"] + cb["width"] / 2, cb["y"] + cb["height"] / 2, steps=3)
        tip = pg.locator(".euz-gtip")
        tip.wait_for(state="visible", timeout=3000)
        assert tip.inner_text() == f"Tile {ids[0]} \u00b7 EWS", tip.inner_text()                                         # the usual tile label, not "this tile"
        # a mosaic whose tiles are not in the sky map falls back to the single image footprint
        pg.evaluate(f"{{const v = {V}, g = {g}; v.info.tiles = [900000001, 900000002]; g.mos = undefined; v._globeDraw(); }}")
        assert pg.evaluate(f"{g}.mos") is None and pg.evaluate(f"{g}.fp.length") == 4
    finally:
        pg.evaluate(f"{{const v = {V}, g = {g}; delete v.info.tiles; g.mos = undefined; }}")
        pg.locator(".euz-globe input[data-layer=stars]").check()


def test_globe_search_names_coordinates_and_tiles(page):
    pg, _, _ = page
    _open_globe(pg)
    g = f"{V}._gd"
    # tile choice: a deep tile beats a wide tile; a hidden parent is used only when nothing else covers the position
    r = pg.evaluate(f"""(() => {{
        const wide = [5, 10, 0], deep = [6, 10.02, 0.01, [-140, -140, 140, -140, 140, 140, -140, 140]];
        const g = {{ sky: {{ tileSize: 0.5333, tiles: {{ W: [wide], D: [deep] }} }}, off: {{}} }};
        const a = {V}._tileAt(g, 10, 0);                                     // covered by both
        g.off.D = true; const b = {V}._tileAt(g, 10, 0);                     // deep parent hidden: wide wins
        g.off.D = false; const c = {V}._tileAt(g, 10.2, 0.0), d = {V}._tileAt(g, 40, 40);
        return [a.best.k, a.best.deep, a.n, b.best.k, c.best && c.best.k, d.best];
    }})()""")
    assert r == ["D", True, 2, "W", "W", None], r
    # a real tile of the DR1 data: the first COSMOS tile (deep) and the first EWS tile (wide) are found by their coordinates
    for parent, kind in (("COSMOS", "deep"), ("EWS", "wide")):
        t = pg.evaluate(f"{g}.sky.tiles['{parent}'][0]")
        pg.evaluate(f"{g}.selObj = null; {g}.sel = null")
        _search(pg, f"{t[1]} {t[2]}")
        pg.wait_for_function(f"{g}.selObj && {g}.sel", timeout=5000)
        txt = pg.locator(".euz-gsel").inner_text()
        assert f"{kind} tile" in txt, txt
        if kind == "deep":
            assert pg.evaluate(f"{g}.sel.k") == "COSMOS", txt
    # sexagesimal input in three spellings
    for text, ra, dec in (("12 34 56 +12 34 56", 188.7333, 12.5822), ("12h34m56s -12d34m56s", 188.7333, -12.5822), ("12:34:56.0 +12:34:56", 188.7333, 12.5822)):
        pg.evaluate(f"{g}.selObj = null")
        _search(pg, text)
        pg.wait_for_function(f"{g}.selObj && Math.abs({g}.selObj.ra - {ra}) < 0.001 && Math.abs({g}.selObj.dec - ({dec})) < 0.001", timeout=5000)
    # designations: the Messier number, the NGC number of the same galaxy and its common name give the same position
    for text in ("M 51", "m51", "NGC 5194", "ngc5194", "Whirlpool"):
        pg.evaluate(f"{g}.selObj = null")
        _search(pg, text)
        pg.wait_for_function(f"{g}.selObj !== null", timeout=5000)
        ra, dec = pg.evaluate(f"[{g}.selObj.ra, {g}.selObj.dec]")
        assert abs(ra - 202.47) < 0.05 and abs(dec - 47.195) < 0.05, (text, ra, dec)
    assert pg.evaluate(f"{g}.extraOk") is True
    pg.evaluate(f"{g}.selObj = null")
    _search(pg, "Fornax")                                                     # a constellation: a wide field
    pg.wait_for_function(f"{g}.selObj !== null", timeout=5000)
    assert pg.evaluate(f"{g}.selObj.name") == "Fornax" and pg.errors == []


def test_globe_search_flies_to_the_object(page):
    pg, _, _ = page
    _open_globe(pg)
    g = f"{V}._gd"
    _search(pg, "NGC 1300")
    pg.wait_for_function(f"{g}.selObj && {g}.selObj.name === 'NGC 1300'", timeout=5000)
    pg.wait_for_function(f"Math.abs((({g}.st.lam * 180 / Math.PI - {g}.selObj.ra) % 360 + 540) % 360 - 180) < 0.002 && Math.abs({g}.st.phi * 180 / Math.PI - {g}.selObj.dec) < 0.002", timeout=6000)
    assert pg.evaluate(f"(() => {{ const q = {g}.proj({g}.selObj.ra, {g}.selObj.dec), c = document.querySelector('.euz-gcv'); return Math.hypot(q[0] - c.clientWidth / 2, q[1] - c.clientHeight / 2); }})()") < 3
    # the search must not drive the viewer: arrow keys in the field do not pan the image
    x0 = pg.evaluate(f"{V}.view ? JSON.stringify({V}.view) : ''")
    pg.locator(".euz-gq").press("ArrowLeft")
    assert pg.evaluate(f"{V}.view ? JSON.stringify({V}.view) : ''") == x0


def test_globe_search_online_fallback(page):
    pg, _, _ = page
    _open_globe(pg)
    g = f"{V}._gd"
    seen = []
    def sesame(route):
        seen.append(route.request.url)
        h = {"Access-Control-Allow-Origin": "*"}
        if "NoSuchThing" in route.request.url:
            return route.fulfill(status=200, headers=h, body="# NoSuchThing\t#Q0\n#!SNV: Nothing found\n")
        if "OnlySimbad" in route.request.url:                                  # SIMBAD knows it, NED does not
            return route.fulfill(status=200, headers=h, body="# OnlySimbad 1\t#Q1\n#=S=Simbad (CDS):   1    3ms\n%@ 1\n%J 10.5 -20.25 = 00:42:00.00 -20:15:00.0\n%I.0 OnlySimbad 1\n#=N=NED:   0    5ms\n#!N!: nothing found\n#====Done (2026-Dec-08,12:00:00z)!\n")
        route.fulfill(status=200, headers=h, body="# Zw 3146\t#Q1\n#=S=Simbad (CDS):   1    3ms\n%@ 1\n%J 155.9 4.19 = 10:23:36.00 +04:11:24.0\n%I.0 ZwCl 1021.7+0430\n#=N=NED:   1    5ms\n%@ 2\n%J 155.9 4.19 = 10:23:36.00 +04:11:24.0\n%I.0 ZwCl 3146\n#====Done (2026-Dec-08,12:00:00z)!\n")
    pg.route("**/nph-sesame/**", sesame)
    _search(pg, "Zw 3146")                                                   # not in the shipped list: CDS Sesame
    pg.wait_for_function(f"{g}.selObj && {g}.selObj.name === 'Zw 3146'", timeout=5000)
    assert abs(pg.evaluate(f"{g}.selObj.ra") - 155.9) < 1e-6 and "Zw%203146" in seen[-1]
    hrefs = pg.evaluate(f"[...{g}.selTxt.querySelectorAll('a')].map(a => a.href)")
    assert len(hrefs) == 2 and "simbad" in hrefs[0] and "ned.ipac.caltech.edu/byname?objname=ZwCl%203146" in hrefs[1], hrefs      # NED has it, under its own name
    _search(pg, "OnlySimbad 1")
    pg.wait_for_function(f"{g}.selObj && {g}.selObj.name === 'OnlySimbad 1'", timeout=5000)
    assert pg.evaluate(f"[...{g}.selTxt.querySelectorAll('a')].map(a => a.textContent)") == ["SIMBAD \u2197"]      # NED does not: no link
    _search(pg, "NoSuchThing 99")
    pg.wait_for_function(f"/not known/.test({g}.selTxt.textContent)", timeout=5000)
    pg.unroute("**/nph-sesame/**")
    pg.route("**/nph-sesame/**", lambda r: r.abort())                         # Sesame unreachable (CORS, offline): NED's resolver is tried next
    _search(pg, "Zw 9999")
    pg.wait_for_function(f"/NED has no position|not found|Cannot resolve/.test({g}.selTxt.textContent)", timeout=8000)
    pg.unroute("**/nph-sesame/**")


def test_globe_search_links_simbad_and_ned(page):
    pg, _, _ = page
    _open_globe(pg)
    g = f"{V}._gd"
    links = lambda: pg.evaluate(f"[...{g}.selTxt.querySelectorAll('a')].map(a => a.href)")
    for text, name, ned in (("NGC 1300", "NGC 1300", "objname=NGC%201300"),               # a galaxy: SIMBAD and NED
                            ("Abell 2744", "ACO 2744", "objname=Abell%202744"),             # a galaxy cluster: NED knows it as Abell
                            ("ACO S 1", "ACO S 1", "objname=Abell%20S1"),                   # southern supplement: NED wants no blank between S and the number
                            ("M 57", "M 57", None),                                         # a planetary nebula of the Milky Way: not in NED
                            ("Sh 2-240", "Sh 2-240", None), ("NGC 104", "NGC 104", None),   # nebula, globular cluster
                            ("Fornax", "Fornax", None)):                                    # a constellation: no object pages at all
        pg.evaluate(f"{g}.selObj = null")
        _search(pg, text)
        pg.wait_for_function(f"{g}.selObj !== null", timeout=5000)
        hs = links()
        if name == "Fornax":
            assert hs == [], hs
            continue
        assert pg.evaluate(f"{g}.selObj.name") == name and "simbad" in hs[0] and (len(hs) == 2 and ned in hs[1] if ned else len(hs) == 1), (text, hs)
    # clicking an object on the globe gives the same links
    pg.evaluate(f"{g}.selTxt.textContent = ''")
    pg.evaluate(f"""(() => {{ const g = {g}, o = g.sky.dso.gal.find(x => x[0] === 'NGC 1300'); {V}._globeGoTo(g, false, {{ ra: o[1], dec: o[2], fov: 2 }}); g.layers.gal = true; {V}._globeDraw(); }})()""")
    c = pg.evaluate("(() => { const r = document.querySelector('.euz-gcv').getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()")
    pg.mouse.click(c[0], c[1])
    pg.wait_for_function(f"/NGC 1300/.test({g}.selTxt.textContent)", timeout=5000)
    assert len(links()) == 2 and "ned.ipac" in links()[1]


def test_globe_search_finds_a_tile_by_its_number(page):
    pg, _, _ = page
    _open_globe(pg)
    g = f"{V}._gd"
    t = pg.evaluate(f"{g}.sky.tiles['EDF-N'][0]")
    for text in (str(t[0]), f"TILE{t[0]}", f"tile {t[0]}", f" {t[0]} "):
        pg.evaluate(f"{g}.sel = null; {g}.selObj = null; {g}.selTxt.textContent = ''")
        _search(pg, text)
        pg.wait_for_function(f"{g}.sel && {g}.sel.t[0] === {t[0]}", timeout=5000)
        txt = pg.evaluate(f"{g}.selTxt.textContent")
        assert txt.startswith(f"Tile {t[0]}") and "EDF-N" in txt and pg.evaluate(f"{g}.selObj") is None, txt
    pg.wait_for_function(f"Math.abs((({g}.st.lam * 180 / Math.PI - {t[1]}) % 360 + 540) % 360 - 180) < 0.3 && Math.abs({g}.st.phi * 180 / Math.PI - {t[2]}) < 0.3", timeout=6000)
    assert pg.evaluate(f"(() => {{ const q = {g}.proj({t[1]}, {t[2]}), c = document.querySelector('.euz-gcv'); return Math.hypot(q[0] - c.clientWidth / 2, q[1] - c.clientHeight / 2); }})()") < 0.2 * pg.evaluate("document.querySelector('.euz-gcv').clientHeight")
    _search(pg, "999999999")
    pg.wait_for_function(f"/999999999 is not in the DR1 tiling/.test({g}.selTxt.textContent)", timeout=5000)
    # only nine digits make a tile number: eight digits go to the name resolvers
    pg.route("**/nph-sesame/**", lambda r: r.fulfill(status=200, headers={"Access-Control-Allow-Origin": "*"}, body="# x\t#Q0\n#!SNV: Nothing found\n"))
    _search(pg, "12345678")
    pg.wait_for_function(f"/not known/.test({g}.selTxt.textContent)", timeout=5000)
    pg.unroute("**/nph-sesame/**")
    assert pg.errors == []


def test_globe_tiles_with_a_class_of_objects(page):
    pg, _, _ = page
    _open_globe(pg)
    g = f"{V}._gd"
    # the footprints are tested, not the tile centres: a synthetic tile with an object inside its polygon but far from its centre, and one just outside
    r = pg.evaluate(f"""(() => {{
        const g = {{ sky: {{ tileSize: 0.5333, tiles: {{ A: [[1, 10, 0, [-250, -250, 250, -250, 250, 250, -250, 250]]], B: [[1, 10, 0, [-250, -250, 250, -250, 250, 250, -250, 250]], [2, 20, 1]] }},
          dso: {{ pn: [['in', 10.2, 0.2, 9], ['out', 10.3, 0, 9], ['sq', 20.1, 1.2, 9], ['wrap', 359.99, -80, 9]] }} }}, off: {{}} }};
        const res = {V}._tilesWith(g, 'pn', 14);
        return res.map(x => [x.id, x.parents.join('/'), x.n, x.names.join(',')]);
    }})()""")
    assert r == [["1", "A/B", 1, "in"], ["2", "B", 1, "sq"]], r                      # one row per tile, the surveys that list it joined; 'out' is 0.3 deg from the centre, outside +-0.25
    # real data: Cat's Eye (NGC 6543) is in the north ecliptic pole deep field
    pg.select_option(".euz-gtws", "pn")
    pg.locator(".euz-gtw button", has_text="List").click()
    pg.wait_for_function("/tiles? with a planetary nebula/.test(document.querySelector('.euz-gtwm').textContent)", timeout=8000)
    rows = pg.locator(".euz-gtr").evaluate_all("els => els.map(e => e.innerText.replace(/\\s+/g, ' '))")
    assert len(rows) >= 5 and any("EDF-N" in x and "NGC 6543" in x for x in rows), rows
    n = int(pg.evaluate("document.querySelector('.euz-gtwm').textContent.split(' ')[0]"))
    api = pg.evaluate(f"{V}.tilesWith('pn').then(r => [r.length, Object.keys(r[0]).join(','), r[0].n])")
    assert api[0] == n and api[1] == "id,parents,n,names,objs,ra,dec" and api[2] >= 1                  # the same list for scripts
    assert "Unknown class" in pg.evaluate(f"{V}.tilesWith('zz').then(() => 'ok', e => e.message)")
    assert n == len(rows) and pg.evaluate(f"{g}.twSet.length") >= n
    for cls in ("cl", "gc", "nb", "gal"):
        pg.select_option(".euz-gtws", cls)                                           # changing the class refreshes the list
        pg.wait_for_function(f"{g}.twRes && {g}.twRes.cls === '{cls}'", timeout=8000)
        assert pg.locator(".euz-gtr").count() == pg.evaluate(f"{g}.twRes.length") > 0, cls
    pg.select_option(".euz-gtws", "pn")
    pg.wait_for_function(f"{g}.twRes.cls === 'pn'")
    pg.evaluate(f"{g}._tmp = 1")
    csv = pg.evaluate(f"{V}._globeTilesCsv({g}, ',')")
    assert csv.splitlines()[0] == "tile,surveys,object,ra_deg,dec_deg,z,m500_1e14msun" and len(csv.splitlines()) > n and "NGC 6543" in csv     # one line per object
    # the list: plural class names, no object counts, coordinates as selectable decimal degrees, a copy icon per target in the last column
    assert pg.evaluate("[...document.querySelectorAll('.euz-gtws option')].map(o => o.textContent)") [:5] == ["Planetary nebulae", "Galaxy clusters (Abell/ACO)", "Globular clusters", "Galactic nebulae", "Galaxies (to mag 14)"]
    assert not any(re.search(r"\d+ \u00d7", x) for x in rows), rows
    first = pg.locator(".euz-gtr").first
    assert re.fullmatch(r"\d{1,3}\.\d{5}, [+-]\d{1,2}\.\d{5}", first.locator(".euz-gtp div").first.inner_text()), first.inner_text()
    assert pg.evaluate("getComputedStyle(document.querySelector('.euz-gtp')).userSelect") == "text"
    assert first.locator(".euz-gtk .euz-gcp").count() == first.locator(".euz-gtp div:not(:empty)").count() >= 1
    pg.evaluate("Object.defineProperty(navigator, 'clipboard', { value: { writeText: t => { window.__clip = t; return Promise.resolve(); } }, configurable: true })")
    sel0 = pg.evaluate(f"JSON.stringify({g}.sel)")
    first.locator(".euz-gcp").first.click()
    assert pg.evaluate("window.__clip") == first.locator(".euz-gtp div").first.inner_text() and pg.evaluate(f"JSON.stringify({g}.sel)") == sel0      # copies; the row's fly-to is not triggered
    # clicking a row selects the tile and flies there; clearing removes the outlines
    pg.locator(".euz-gtr").first.click()
    pg.wait_for_function(f"{g}.sel && String({g}.sel.t[0]) === {g}.twRes[0].id", timeout=5000)
    # the coordinates have the catalogue's precision (5 decimals for NGC 6543, not the 3 of the base catalogue), no padding, and the colour of the other text
    assert pg.evaluate("getComputedStyle(document.querySelector('.euz-gtp')).color === getComputedStyle(document.querySelector('.euz-gtn')).color")
    cat = [l for l in csv.splitlines() if "NGC 6543" in l][0].split(",")[:5]
    assert re.fullmatch(r"269\.\d{5}", cat[3]) and re.fullmatch(r"\+?66\.\d{5}", cat[4]), cat
    assert all(not re.search(r"\.\d*0,|\.\d*0$", l) for l in csv.splitlines()[1:]), "padded zeros"
    # the clicked tile's targets are ringed at their positions, named, and hoverable, whatever layers are on
    pg.wait_for_function(f"{g}.twMark && {g}.objs.some(o => o[3][0] === 'NGC 6543' || o[3][0] === {g}.twMark.objs[0][0])", timeout=5000)
    pg.wait_for_timeout(1500)
    mk = pg.evaluate(f"(() => {{ const q = {g}.twMark.objs[0], o = {g}.objs.find(o => o[3][0] === q[0] && o[3][1] === q[1]); return o ? [o[0], o[1], q[0]] : null; }})()")
    assert mk is not None, "no marker"
    pg.locator(".euz-gtw button", has_text="\u2715").click()
    assert pg.evaluate(f"{g}.twSet") is None and pg.locator(".euz-gtr").count() == 0 and pg.errors == []
    # a search for one object closes the list and the outlines
    pg.locator(".euz-gtw button", has_text="List").click()
    pg.wait_for_function(f"{g}.twRes && {g}.twList.style.display === 'block'", timeout=8000)
    _search(pg, "NGC 1300")
    pg.wait_for_function(f"{g}.selObj && {g}.twRes === null", timeout=8000)
    assert pg.evaluate(f"{g}.twList.style.display") == "none" and pg.evaluate(f"{g}.twSet") is None and pg.errors == []


def test_globe_new_groups_and_cluster_filter(page):
    pg, _, _ = page
    _open_globe(pg)
    g = f"{V}._gd"
    pg.evaluate(f"{V}._globeExtra({g})")
    pg.wait_for_function(f"{g}.extraOk === true", timeout=10000)
    # the shipped skyextra.json now carries the SZ / X-ray clusters: start from a globe without them, so that the data merged below are the only ones
    pg.evaluate(f"""(() => {{ const g = {g}, D = g.sky.dso; delete D.sz; g.cats = []; g.nameIdx = null; g.layers.sz = false;
        for (const k of ['sz']) if (g.togLb && g.togLb[k]) g.togLb[k].style.display = 'none';
        for (const o of g.twSel.options) if (o.value === 'sz') o.hidden = true;
        {V}._globeFilterUI(g, true, false, 0); {V}._globeDraw(); }})()""")
    # Hickson groups and Arp galaxies from Stellarium: their redshifts show the filter row, but there are no masses / catalogues
    n = pg.evaluate(f"[{g}.sky.dso.hcg.length, {g}.sky.dso.arp.length, {g}.sky.dso.sz === undefined]")
    assert 80 <= n[0] <= 100 and 300 <= n[1] <= 340 and n[2], n
    assert pg.locator(".euz-gcf").is_visible() and not pg.locator(".euz-gcf span:has(.euz-gfi)").is_visible() and not pg.locator("input[data-layer=sz]").is_visible()
    # search finds them, and the popup of a clicked object carries redshift
    _search(pg, "HCG 7")
    pg.wait_for_function(f"{g}.selObj && /HCG 7/.test({g}.selObj.name)", timeout=8000)
    _search(pg, "Arp 244")
    pg.wait_for_function(f"{g}.selObj && /Arp 244/.test({g}.selObj.name)", timeout=8000)
    # a data file with SZ clusters: layer, masses, catalogues, the filter, the tile list
    c = pg.evaluate(f"{g}.sky.tiles.EWS[0].slice(1, 3)")                                                      # a real tile: the list needs clusters inside the footprints
    ra, dec = c
    pg.evaluate(f"""{V}._globeMerge({g}, {{ cats: ['ACO', 'SPT-SZ', 'SPT-ECS', 'PSZ2', 'ACT', 'MCXC', 'MACS', 'eRASS1'],
        dso: {{ sz: [['SPT-CL J0000-0000', {ra}, {dec}, null], ['ACT-CL J1', {ra}, {dec + 0.03}, null], ['PSZ2 G3', {ra}, {dec - 0.03}, null], ['MACS J4', {ra}, {dec + 0.06}, null]] }},
        attr: {{ sz: {{ 'SPT-CL J0000-0000': [0.5, 6.0, 2 | 8], 'ACT-CL J1': [1.1, 2.0, 16], 'PSZ2 G3': [0.1, 9.5, 8], 'MACS J4': [0.4, null, 64] }} }} }})""")
    assert pg.locator("input[data-layer=sz]").is_visible() and pg.locator(".euz-gcf span:has(.euz-gfi)").is_visible() and pg.locator(".euz-gcf select").is_visible()
    assert pg.evaluate("[...document.querySelectorAll('.euz-gcf select option')].map(o => o.textContent)") == ["All catalogues", "SPT-SZ", "PSZ2", "ACT", "MACS"]
    pg.evaluate(f"{V}._globeGoTo({g}, false, {{ ra: {ra}, dec: {dec}, fov: 3 }}); {g}.layers.sz = true; {V}._globeDraw()")
    cnt = lambda: pg.evaluate(f"{g}.objs.filter(o => o[4] === 'sz').length")
    pg.wait_for_function(f"{g}.objs.filter(o => o[4] === 'sz').length === 4", timeout=5000)
    pg.fill(".euz-gfi[aria-label='z \u2265']", "0.45"); pg.wait_for_function(f"{g}.objs.filter(o => o[4] === 'sz').length === 2", timeout=3000)       # 0.5 and 1.1
    pg.fill(".euz-gfi[aria-label='z \u2264']", "1.0"); pg.wait_for_function(f"{g}.objs.filter(o => o[4] === 'sz').length === 1", timeout=3000)
    pg.fill(".euz-gfi[aria-label='M500 \u2265']", "7"); pg.wait_for_function(f"{g}.objs.filter(o => o[4] === 'sz').length === 0", timeout=3000)
    pg.fill(".euz-gfi[aria-label='M500 \u2265']", ""); pg.fill(".euz-gfi[aria-label='z \u2264']", ""); pg.fill(".euz-gfi[aria-label='z \u2265']", "")
    pg.select_option(".euz-gcf select", label="PSZ2")                                                          # catalogue: PSZ2 only (bit 8)
    pg.wait_for_function(f"{g}.objs.filter(o => o[4] === 'sz').length === 2", timeout=3000)                  # SPT-CL (SPT-SZ + PSZ2) and PSZ2 G3
    pg.locator(".euz-gcf button").click()
    pg.wait_for_function(f"{g}.flt === null && {g}.objs.filter(o => o[4] === 'sz').length === 4", timeout=3000)
    # hover text and the tile list carry z and mass
    t = pg.evaluate(f"{V}._globeObjText({g}.objs.find(o => o[3][0] === 'SPT-CL J0000-0000') && Object.assign({{}}, {{ name: 'x', kind: 'SZ / X-ray cluster', z: 0.5, M: 6, cats: 10 }}))")
    assert t == "x \u00b7 SZ / X-ray cluster \u00b7 z 0.5 \u00b7 M500 6.00\u00d710\u00b9\u2074 M\u2609 \u00b7 SPT-SZ, PSZ2", t
    pg.select_option(".euz-gtws", "sz")
    pg.fill(".euz-gfi[aria-label='z \u2265']", "0.45")
    pg.wait_for_function(f"{g}.flt && {g}.flt.zmin === 0.45", timeout=3000)                                    # the filter is read 250 ms after the last keystroke
    pg.locator(".euz-gtw button", has_text="List").click()
    pg.wait_for_function(f"{g}.twRes && {g}.twRes.cls === 'sz' && {g}.twRes.length > 0", timeout=8000)
    res = pg.evaluate(f"{V}.tilesWith('sz').then(r => r.flatMap(x => x.objs.map(o => o[0])))")
    assert sorted(res) == ["ACT-CL J1", "SPT-CL J0000-0000"], res                                            # the API follows the filter (z >= 0.45)
    rows = pg.locator(".euz-gtr").evaluate_all("els => els.map(e => e.innerText.replace(/\\s+/g, ' '))")
    assert any("0.5 \u00b7 6" in x for x in rows) and "z \u00b7 M500" in pg.locator(".euz-gth").inner_text(), rows
    assert "z,m500" in pg.evaluate(f"{V}._globeTilesCsv({g}, ',')").splitlines()[0] and pg.errors == []


def test_globe_symbol_click_keeps_target_and_offers_links(page):
    pg, _, _ = page
    _open_globe(pg)
    g = f"{V}._gd"
    pg.evaluate("Object.defineProperty(navigator, 'clipboard', { value: { writeText: t => { window.__clip = t; return Promise.resolve(); } }, configurable: true })")
    _search(pg, "NGC 1300")
    pg.wait_for_function(f"{g}.selObj && {g}.selPos && {g}.selPos[2]", timeout=8000)
    pg.wait_for_timeout(1500)                                                       # the fly-to
    sp = pg.evaluate(f"{g}.selPos")
    cb = pg.evaluate("(() => { const r = document.querySelector('.euz-gcv').getBoundingClientRect(); return [r.left, r.top]; })()")
    pop = pg.locator(".euz-gpop")
    assert not pop.is_visible()
    pg.mouse.click(cb[0] + sp[0], cb[1] + sp[1])                                    # click on the marker: it stays, a popup offers the links
    pop.wait_for(state="visible", timeout=3000)
    assert pg.evaluate(f"{g}.selObj !== null") and "NGC 1300" in pop.inner_text() and re.search(r"\d+\.\d{5}, [+-]\d+\.\d{5}", pop.inner_text())
    assert [a.inner_text() for a in pop.locator("a").all()] == ["SIMBAD \u2197", "NED \u2197"] and "ned.ipac" in pop.locator("a").nth(1).get_attribute("href")
    pg.mouse.click(cb[0] + sp[0], cb[1] + sp[1], button="right")                    # right-click: the decimal coordinates go to the clipboard
    pg.wait_for_function("window.__clip", timeout=3000)
    ra, dec = pg.evaluate(f"[{g}.selObj.ra, {g}.selObj.dec]")
    assert pg.evaluate("window.__clip") == f"{ra:.5f}, {'+' if dec >= 0 else ''}{dec:.5f}" and pg.evaluate(f"{g}.selObj !== null")
    pg.mouse.click(cb[0] + 40, cb[1] + 40)                                          # outside any object: the selection and the popup go
    pg.wait_for_function(f"{g}.selObj === null", timeout=3000)
    assert not pop.is_visible() and pg.errors == []


def test_magnifier_is_four_times_the_main_zoom(page):
    pg, _, _ = page
    pg.evaluate(f"{{const v={V}; for (const d of [v._dd, v._td, v._gd]) if (d && d.visible()) d.close(); v.fit()}}")
    pairs = pg.evaluate(f"""(() => {{
        const v = {V}, out = [], orig = v._drawTiles, s0 = v.view.s; let main = s0; v.cursor = [v.W / 2, v.H / 2];
        v._drawTiles = function () {{ if (this.ctx === this.magCtx) out.push([main, this.view.s]); return orig.apply(this, arguments); }};
        for (const s of [s0, 0.3, 1, 2.5]) {{ main = s; v.view.s = s; v._renderMag(); }}
        v._drawTiles = orig; v.view.s = s0; return out; }})()""")
    assert len(pairs) >= 4 and all(abs(m / main - 4) < 1e-9 for main, m in pairs), pairs      # the magnifier shows 4 x the magnification of the main view, at every zoom


def test_globe_extra_catalogue_pgc_blob(page):
    import base64
    import struct
    pg, _, _ = page
    _open_globe(pg)
    rows = [(1.0, 2.0, 100, 125), (10.0, -5.0, 200, 255)]                     # RA, Dec, PGC, mag x10 (255 = unknown)
    blob = b"".join(struct.pack("<HHIB", round(r / 360 * 65535), round((d + 90) / 180 * 65535), n, m) for r, d, n, m in rows)
    body = '{"dso":{"cl":[["ACO 9",5,5,null]]},"pgc":{"n":2,"b":"%s"},"names":[["Testname",7,8]]}' % base64.b64encode(blob).decode()
    pg.route("**/skyextra-test.json", lambda r: r.fulfill(status=200, body=body, content_type="application/json"))
    out = pg.evaluate(f"""(async () => {{
        const v = {V}, old = v.opts.skyextra; v.opts.skyextra = new URL('skyextra-test.json', location.href).href;
        const g = {{ sky: {{ dso: {{ gal: [['PGC 1', 0, 0, 3]], cl: [] }} }} }};
        await v._globeExtra(g); v.opts.skyextra = old;
        return [g.sky.dso.gal.map(o => [o[0], +o[1].toFixed(2), +o[2].toFixed(2), o[3]]), g.sky.dso.cl.map(o => o[0]), g.names, g.sky.dso.gal[1].length];
    }})()""")
    assert out[0] == [["PGC 1", 0, 0, 3], ["PGC 100", 1.0, 2.0, 12.5], ["PGC 200", 10.0, -5.0, None]], out
    assert out[1] == ["ACO 9"] and out[2] == [["Testname", 7, 8]] and out[3] == 10
    # a missing file is not an error: the d3-celestial objects remain
    pg.route("**/skyextra-missing.json", lambda r: r.fulfill(status=404, body="no"))
    ok = pg.evaluate(f"""(async () => {{ const v = {V}; v.opts.skyextra = new URL('skyextra-missing.json', location.href).href;
        const g = {{ sky: {{ dso: {{ gal: [] }} }} }}; await v._globeExtra(g); v.opts.skyextra = undefined; return [g.extraOk, g.names.length]; }})()""")
    assert ok == [False, 0] and pg.errors == []


def test_simbad_and_ned_cones_are_clipped(page):
    pg, _, _ = page
    out = pg.evaluate(f"""(() => {{
        const v = {V}, keep = [v._tap, v.wcs.pixelScaleArcsec, v.cats.simbad.q, v.cats.ned.q], got = {{}};
        v.wcs.pixelScaleArcsec = 60;                                            // a 50 degree wide image: the view cone would be tens of degrees
        v._tap = (name, q) => {{ got[name] = q.rad; return new Promise(() => {{}}); }};
        for (const n of ['simbad', 'ned']) {{ v.cats[n].q = null; v._fetchCat(n); }}
        [v._tap, v.wcs.pixelScaleArcsec, v.cats.simbad.q, v.cats.ned.q] = keep;
        return got;
    }})()""")
    assert 0 < out["simbad"] <= 0.5 and 0 < out["ned"] <= 0.5, out


def test_globe_magellanic_clouds_and_ecliptic_band(page):
    import math
    pg, _, _ = page
    _open_globe(pg)
    pg.wait_for_function(f"!!{V}._gd.mwImg")
    g = f"{V}._gd"
    pg.evaluate(f"{{const g = {g}; g.layers.con = g.layers.grid = g.layers.stars = false; for (const k in g.sky.tiles) g.off[k] = true; g.hl = null; g.sel = null; g.selObj = null; g.footprint = null; g.twSet = null; }}")
    def shade(ra, dec, fov, layer):
        """brightness of the canvas centre with the layer on minus off (everything else is the same)"""
        out = []
        for on in (True, False):
            out.append(pg.evaluate(f"""(() => {{ const g = {g}; g.layers['{layer}'] = {str(on).lower()};
                const sz = {V}._globeSize(g); g.st.lam = {ra} * Math.PI / 180; g.st.phi = {dec} * Math.PI / 180; g.st.R = sz / (2 * Math.sin({fov} / 2 * Math.PI / 180));
                (g.win || window).cancelAnimationFrame(g._raf); {V}._globeDraw();
                const c = document.querySelector('.euz-gcv'), d = c.getContext('2d').getImageData(c.width / 2 | 0, c.height / 2 | 0, 1, 1).data; return d[0] + d[1] + d[2]; }})()"""))
        pg.evaluate(f"{g}.layers['{layer}'] = true")
        return out[0] - out[1]
    assert shade(80.894, -69.756, 12, "mc") > 40                                  # LMC centre
    assert shade(13.187, -72.829, 12, "mc") > 40                                  # SMC centre
    assert shade(80.894, -50.0, 12, "mc") == 0                                    # 20 degrees away: nothing
    eps = math.radians(23.4393)
    def ecl(lam, beta):                                                           # ecliptic -> equatorial (deg)
        l, b = math.radians(lam), math.radians(beta)
        ra = math.atan2(math.sin(l) * math.cos(eps) - math.tan(b) * math.sin(eps), math.cos(l))
        return math.degrees(ra) % 360, math.degrees(math.asin(math.sin(b) * math.cos(eps) + math.cos(b) * math.sin(eps) * math.sin(l)))
    d0, d15, d45, d80 = (shade(*ecl(200, b), 12, "ecl") for b in (0, 15, 45, 80))
    assert d0 >= 20 and d0 > d15 > d45 >= d80 >= 0, (d0, d15, d45, d80)             # the band fades towards the ecliptic poles
    assert 0.45 < d15 / d0 < 0.9 and d45 / d0 < 0.4, (d0, d15, d45)                  # (1/(1 + (b/22)^2))^1.5: 0.56 at 15 deg, 0.08 at 45 deg
    assert pg.errors == []


def test_globe_lasso_middle_button(page):
    pg, _, _ = page
    _open_globe(pg)
    g = f"{V}._gd"
    pg.evaluate("Object.defineProperty(navigator, 'clipboard', { value: { writeText: t => { window.__clip = t; return Promise.resolve(); } }, configurable: true })")
    pg.evaluate(f"{g}.off = {{}}")                                                  # earlier tests may have switched surveys off
    _search(pg, "NGC 1300")
    pg.wait_for_function(f"{g}.selObj && {g}.selPos && {g}.selPos[2]", timeout=8000)
    pg.wait_for_timeout(1500)
    cb = pg.evaluate("(() => { const r = document.querySelector('.euz-gcv').getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; })()")
    pg.evaluate(f"""(() => {{ const g = {g}, k = Object.keys(g.sky.tiles).filter(k => !g.off[k] && g.sky.tiles[k].length)[0], t = g.sky.tiles[k][0];
        cancelAnimationFrame(g._raf); g.st.lam = t[1] * Math.PI / 180; g.st.phi = t[2] * Math.PI / 180; g.st.R = 60 / ((g.sky.tileSize || 0.5333) * Math.PI / 180); {V}._globeDraw(); }})()""")
    cx, cy = pg.evaluate(f"""(() => {{ const g = {g}; let best = [1e9, 0, 0];
        for (const k of Object.keys(g.sky.tiles)) if (!g.off[k]) for (const t of g.sky.tiles[k]) {{ const q = g.proj(t[1], t[2]); const d = Math.hypot(q[0] - g.view.w / 2, q[1] - g.view.h / 2); if (q[2] && d < best[0]) best = [d, q[0], q[1]]; }}
        return [best[1], best[2]]; }})()""")                                          # centre of the tile nearest to the view centre
    # square polygon of 4 middle-clicks around the centre; the expected tiles are counted independently in screen space
    half = min(pg.evaluate(f"{g}.edge") * 1.6, min(cb[2], cb[3]) * 0.3)
    sq = [(cx - half, cy - half), (cx + half, cy - half), (cx + half, cy + half), (cx - half, cy + half)]
    def inside(f):                                                                   # tiles whose centre is within f x half of the centre (orthographic screen space)
        return pg.evaluate(f"""(() => {{
            const g = {g}, h = {half}, cx = {cx}, cy = {cy}, ids = new Set();
            for (const k of Object.keys(g.sky.tiles)) if (!g.off[k]) for (const t of g.sky.tiles[k]) {{
                const q = g.proj(t[1], t[2]); if (q[2] && Math.abs(q[0] - cx) < h * {f} && Math.abs(q[1] - cy) < h * {f}) ids.add(String(t[0]));
            }}
            return [...ids].sort((a, b) => a - b);
        }})()""")
    exp_in, exp_out = inside(0.9), inside(1.1)                                      # the lasso is gnomonic: tiles within 10 % of the edge may go either way
    for x, y in sq:
        pg.mouse.click(cb[0] + x, cb[1] + y, button="middle")
    assert pg.evaluate(f"{g}.ls.mode") == "poly" and not pg.evaluate(f"{g}.ls.done")
    pg.mouse.click(cb[0] + sq[0][0], cb[1] + sq[0][1], button="middle")             # click on the first vertex closes
    pg.wait_for_function(f"{g}.ls && {g}.ls.done", timeout=3000)
    ids = pg.evaluate(f"{g}.ls.ids")
    assert len(exp_in) >= 1 and set(exp_in) <= set(ids) <= set(exp_out) and ids == sorted(ids, key=int), (ids, exp_in, exp_out)
    exp = ids
    assert pg.evaluate("window.__clip") == " ".join(exp) and f"Lasso: {len(exp)} tile" in pg.locator(".euz-gsel").inner_text()
    msg = pg.locator(".euz-gsel").inner_text()
    assert ", copied to clipboard: " in msg and msg.rstrip().endswith(" ".join(exp[:3]) + (" [...]" if len(exp) > 3 else "")), msg
    pg.mouse.click(cb[0] + 30, cb[1] + 30)                                          # left click: lasso gone
    pg.wait_for_function(f"{g}.ls === null", timeout=3000)
    # freehand: a circle drawn with the button held down, closed on release
    pg.evaluate("window.__clip = null")
    import math
    r = half * 1.5
    pg.mouse.move(cb[0] + cx + r, cb[1] + cy)
    pg.mouse.down(button="middle")
    for i in range(1, 41):
        a = 2 * math.pi * i / 40
        pg.mouse.move(cb[0] + cx + r * math.cos(a), cb[1] + cy + r * math.sin(a))
    pg.mouse.up(button="middle")
    pg.wait_for_function(f"{g}.ls && {g}.ls.done && {g}.ls.mode === 'free'", timeout=3000)
    pg.wait_for_function("window.__clip", timeout=3000)
    assert set(exp) <= set(pg.evaluate("window.__clip").split())
    assert pg.errors == []


def test_ned_details_take_the_redshift_from_the_lookup_and_spell_out_flags(page):
    pg, marks, _ = page
    pg.evaluate(f"""{V}._showDetails({{ name: 'NED OBJ', ra: {marks[5]['ra']}, dec: {marks[5]['dec']}, ix: 5, iy: 5, f: {{ prefname: 'NED OBJ', zflag: 'SLS?' }} }}, 'ned')""")   # the table row has no z
    pg.wait_for_function("document.querySelector('.euz-alias').textContent.includes('SDSS J1')")
    rows = {tr.locator("th").inner_text(): tr.locator("td").inner_text() for tr in pg.locator(".euz-details tr").all() if tr.locator("th").count()}
    assert rows["Redshift"] == "0.1234 \u00b1 0.0002" and "Redshift uncertainty" not in rows
    assert rows["Redshift quality flag"] == "SLS? \u2014 spectroscopic, multiple spectral lines (uncertain)", rows
    assert pg.errors == []


def test_globe_planck_ebv_layer(page):
    import base64
    import io
    from PIL import Image
    pg, _, _ = page
    _open_globe(pg)
    pg.wait_for_function(f"!!{V}._gd.mwImg")
    g = f"{V}._gd"
    # a synthetic E(B-V) raster (what scripts/make_ebv.py writes): code 230 (E = 10^(-2.5 + 230/255 * 4) = 1.6 mag) within 5 deg of the galactic plane, 0 elsewhere
    w, h = 144, 72
    im = Image.new("L", (w, h), 0)
    im.paste(230, (0, h // 2 - 5, w, h // 2 + 5))
    buf = io.BytesIO(); im.save(buf, "PNG")
    pg.evaluate(f"{{const g = {g}; g.layers.con = g.layers.grid = g.layers.stars = g.layers.mc = g.layers.ecl = false; for (const k in g.sky.tiles) g.off[k] = true; g.hl = null; g.sel = null; g.selObj = null; g.footprint = null; g.twSet = null; g.mwImg = null; }}")
    assert pg.locator("input[data-layer=ebv]").count() == 1 and not pg.evaluate(f"{g}.layers.ebv")
    pg.evaluate(f"{V}._globeEbv({g}, {{w: {w}, h: {h}, lo: -2.5, hi: 1.5, png: '{base64.b64encode(buf.getvalue()).decode()}'}})")
    pg.wait_for_function(f"!!{g}.ebvImg", timeout=3000)
    def shade(ra, dec, on):
        return pg.evaluate(f"""(() => {{ const g = {g}; g.layers.ebv = {str(on).lower()};
            const sz = {V}._globeSize(g); g.st.lam = {ra} * Math.PI / 180; g.st.phi = {dec} * Math.PI / 180; g.st.R = sz / (2 * Math.sin(10 * Math.PI / 180));
            (g.win || window).cancelAnimationFrame(g._raf); {V}._globeDraw();
            const c = document.querySelector('.euz-gcv'), d = c.getContext('2d').getImageData(c.width / 2 | 0, c.height / 2 | 0, 1, 1).data; return d[0] + d[1] + d[2]; }})()""")
    assert shade(266.405, -28.936, True) - shade(266.405, -28.936, False) > 150           # galactic centre: dust shown, orange-yellow
    assert shade(192.859, 27.128, True) == shade(192.859, 27.128, False)                   # north galactic pole: code 0 = transparent
    # the maps have their own row below the layers; the cursor readout at the bottom gives RA / Dec and the value of each switched-on map
    assert pg.locator(".euz-gmaps input[data-layer]").evaluate_all("els => els.map(e => e.dataset.layer)") == ["ecl", "ebv"]
    assert pg.locator(".euz-gtog:not(.euz-gmaps) input[data-layer=ebv], .euz-gtog:not(.euz-gmaps) input[data-layer=ecl]").count() == 0
    assert pg.locator(".euz-gmaps label").evaluate_all("els => els.map(e => e.textContent)") == ["Zodi at L2", "E(B-V) Planck"]
    pg.evaluate(f"{{const g = {g}; g.layers.ebv = true; g.st.lam = 266.405 * Math.PI / 180; g.st.phi = -28.936 * Math.PI / 180; {V}._globeDraw(); }}")
    cb = pg.locator(".euz-gcv").bounding_box()
    pg.mouse.move(cb["x"] + cb["width"] / 2, cb["y"] + cb["height"] / 2)
    t = pg.locator(".euz-grd").inner_text()
    assert t.startswith("RA: ") and "Dec: " in t and "E(B-V)=12." in t and "Zodi" not in t, t                      # code 230 = 12.8 mag at the galactic centre
    pg.evaluate(f"{g}.layers.ecl = true; {V}._globeReadout({g})")
    assert "Zodi=" in pg.locator(".euz-grd").inner_text()
    pg.evaluate(f"{g}.layers.ebv = false; {g}.layers.ecl = false; {V}._globeReadout({g})")
    assert "E(B-V)" not in pg.locator(".euz-grd").inner_text()
    pg.mouse.move(cb["x"] + cb["width"] + 40, cb["y"] + cb["height"] / 2)                                            # pointer off the globe: dashes
    assert pg.locator(".euz-grd").text_content() == "RA: \u2013   |   Dec: \u2013"


def test_globe_release_layers_dr2_dr3(page):
    import base64
    import struct
    pg, _, _ = page
    _open_globe(pg)
    g = f"{V}._gd"
    assert pg.locator("input[data-parent=DR2]").count() == 1 and pg.locator("input[data-parent=DR3]").count() == 1
    pg.evaluate(f"""(() => {{ const g = {g}; for (const k in g.off) delete g.off[k]; g.off['F-014'] = g.off.DR2 = g.off.DR3 = true;           // the page is shared with earlier tests: default state
        document.querySelectorAll('.euz-globe input[data-parent]').forEach(e => {{ e.checked = !g.off[e.dataset.parent]; }}); }})()""")
    ew = pg.evaluate(f"{g}.sky.tiles.EWS.slice(0, 2).map(t => [t[0], t[1], t[2]])")
    ra0, dec0 = 20.0, 30.0                                                                                  # two synthetic new tiles, away from the real survey
    def pack(tiles):
        return base64.b64encode(b"".join(struct.pack("<IHH", i, round(r * 100) % 36000, round((d + 90) * 100)) for i, r, d in tiles)).decode()
    dr2 = [(ew[0][0], ew[0][1], ew[0][2]), (900001, ra0, dec0)]                                           # DR2 = one tile that DR1 (EWS) already shows + one new
    dr3 = [(900002, ra0 + 1.0, dec0)]                                                                       # DR3 adds one more
    pg.evaluate(f"{V}._globeExtra({g})"); pg.wait_for_function(f"{g}.extraOk === true", timeout=10000)
    pg.evaluate(f"{V}._globeMerge({g}, {{releases: {{order: ['DR2', 'DR3'], DR2: {{n: 2, b: '{pack(dr2)}'}}, DR3: {{n: 1, b: '{pack(dr3)}'}}}}}})")
    ids = lambda k: sorted(t[0] for t in pg.evaluate(f"{g}.sky.tiles.{k}"))
    assert ids("DR2") == sorted([ew[0][0], 900001]) and ids("DR3") == sorted([ew[0][0], 900001, 900002])    # off: every tile of the release
    pg.locator("input[data-parent=DR2]").check()                                                            # DR2 on, EWS on: only the additional tile
    assert ids("DR2") == [900001] and ids("DR3") == sorted([ew[0][0], 900001, 900002])                      # DR3 still off: all its tiles
    pg.locator("input[data-parent=DR3]").check()                                                            # DR3 on over DR2 and EWS: only its own new tile
    assert ids("DR2") == [900001] and ids("DR3") == [900002]
    pg.locator("input[data-parent=EWS]").uncheck()                                                          # EWS off: DR2 shows its tile of EWS too
    assert ids("DR2") == sorted([ew[0][0], 900001]) and ids("DR3") == [900002]
    pg.locator("input[data-parent=EWS]").check()
    # colours: teal for DR2, magenta for DR3, nothing else drawn
    pg.evaluate(f"{{const g = {g}; g.layers.con = g.layers.grid = g.layers.stars = g.layers.mc = g.layers.ecl = g.layers.ebv = false; for (const k in g.sky.tiles) g.off[k] = true; g.mwImg = null; g.hl = null; g.sel = null; g.selObj = null; g.footprint = null; g.twSet = null; }}")
    def px(name, ra, dec):
        return pg.evaluate(f"""(() => {{ const g = {g}; g.off.DR2 = g.off.DR3 = true; g.off['{name}'] = false; {V}._globeRelSync(g);
            const sz = {V}._globeSize(g); g.st.lam = {ra} * Math.PI / 180; g.st.phi = {dec} * Math.PI / 180; g.st.R = sz / (2 * Math.sin(4 * Math.PI / 180));
            (g.win || window).cancelAnimationFrame(g._raf); {V}._globeDraw();
            const c = document.querySelector('.euz-gcv'), d = c.getContext('2d').getImageData(c.width / 2 | 0, c.height / 2 | 0, 1, 1).data; return [d[0], d[1], d[2]]; }})()""")
    a = px("DR2", ra0, dec0)
    assert a[1] > a[0] + 15 and a[2] > a[0] + 15, a                                                          # teal
    b = px("DR3", ra0 + 1.0, dec0)
    assert b[0] > b[1] + 10 and b[2] > b[1] + 10, b                                                          # magenta
    # a build without release data: the box unchecks itself with a hint
    pg.evaluate(f"{{const g = {g}; g.rel = null; g.relHave = false; g.extraOk = true; g.off.DR2 = true; }}")
    pg.locator("input[data-parent=DR2]").uncheck(); pg.locator("input[data-parent=DR2]").click()
    pg.wait_for_function("/No DR2 tile list/.test(document.querySelector('.euz-ghint').textContent)", timeout=3000)
    assert not pg.locator("input[data-parent=DR2]").is_checked()


def test_overlays_cds_maps_in_the_field(page):
    """Overlays panel: field-dependent list from a (mocked) CDS registry, hips2fits cutout placed through the image WCS (the test image is rotated by 15 degrees)."""
    import io
    import json
    import numpy as np
    from PIL import Image
    from astropy.wcs import WCS
    pg, _, info = page
    pg.evaluate("document.querySelectorAll('.euz-dlg .euz-dx').forEach(b => { if (b.offsetParent) b.click(); })")      # the page is shared: close dialogs left open by earlier tests
    pg.evaluate("try { sessionStorage.clear(); } catch (e) { }"); pg.evaluate(f"{V}.fit()")
    moc, cut = [], []
    recs = {"X-ray": [dict(ID="erosita/dr1/count/024", obs_title="eROSITA-DE DR1 Band 024 (0.2-2.3 keV) Count Image", obs_regime="X-ray", hips_pixel_scale=0.00179, moc_sky_fraction=1.0),
                      dict(ID="erosita/dr1/exposure/024", obs_title="eROSITA-DE DR1 Band 024 (0.2-2.3 keV) Exposure Image", obs_regime="X-ray", hips_pixel_scale=0.00179, moc_sky_fraction=1.0),
                      dict(ID="ov-gso/P/BAT/100-150keV", obs_title="Swift/BAT 100-150keV", obs_regime="X-ray", hips_pixel_scale=0.0143, moc_sky_fraction=1.0),
                      dict(ID="ov-gso/P/BAT/14-20keV", obs_title="Swift/BAT 14-20keV", obs_regime="X-ray", hips_pixel_scale=0.0143, moc_sky_fraction=1.0),
                      dict(ID="ov-gso/P/BAT/20-24keV", obs_title="Swift/BAT 20-24keV", obs_regime="X-ray", hips_pixel_scale=0.0143, moc_sky_fraction=1.0),
                      dict(ID="JAXA/P/MAXI/GSC/Image", obs_title="MAXI GSC", obs_regime="X-ray", hips_pixel_scale=0.0143, moc_sky_fraction=1.0),
                      dict(ID="JAXA/P/MAXI/GSC/Image/forBrightSource", obs_title="MAXI GSC", obs_regime="X-ray", hips_pixel_scale=0.0143, moc_sky_fraction=1.0),
                      dict(ID="ex/ROSAT/hard", obs_title="ROSAT 0.9-2.0 keV", obs_regime="X-ray", hips_pixel_scale=0.0009, moc_sky_fraction=1.0),
                      dict(ID="ex/ROSAT/soft", obs_title="ROSAT 0.1-0.4 keV", obs_regime="X-ray", hips_pixel_scale=0.0009, moc_sky_fraction=1.0),
                      dict(ID="ex/dup/a", obs_title="Twin map", obs_regime="X-ray", hips_pixel_scale=0.0009, moc_sky_fraction=1.0),
                      dict(ID="ex/dup/b", obs_title="Twin map", obs_regime="X-ray", hips_pixel_scale=0.0009, moc_sky_fraction=1.0),
                      dict(ID="xmm/pn/color", obs_title="XMM PN colour", obs_regime="X-ray", hips_pixel_scale=0.0009, moc_sky_fraction=0.02),            # pointed: data in this field
                      dict(ID="ex/half/empty", obs_title="Half-sky survey, not here", obs_regime="X-ray", hips_pixel_scale=0.0009, moc_sky_fraction=0.6),     # covers 60 % of the sky, but not this field: checked, dropped
                      dict(ID="ex/corner/only", obs_title="Data only outside the image", obs_regime="X-ray", hips_pixel_scale=0.0009, moc_sky_fraction=0.3),    # data in a corner of the circumscribing square, not in the image: dropped
                      dict(ID="cxc/hips/empty", obs_title="Chandra elsewhere", obs_regime="X-ray", hips_pixel_scale=0.0001, moc_sky_fraction=0.001)],    # pointed: no data here, to be dropped
            "Radio": [dict(ID="CDS/P/RACS-low", obs_title="RACS low", obs_regime="Radio", hips_pixel_scale=0.0007, moc_sky_fraction=1.0)],
            "Millimeter": [dict(ID="CDS/P/Planck/R2/HFI/color", obs_title="Planck HFI colour", obs_regime="Millimeter", hips_pixel_scale=0.03, moc_sky_fraction=1.0)],     # FITS cutout fails: falls back to the colour image
            "Infrared": [dict(ID="CDS/P/SCUBA/SCUBA-250", obs_title="SCUBA 250", obs_regime="Infrared", hips_pixel_scale=0.001, moc_sky_fraction=0.03),
                         dict(ID="CDS/P/SCUBA/color", obs_title="SCUBA RGB composition", obs_regime="Infrared", hips_pixel_scale=0.001, hips_tile_format="png jpeg", moc_sky_fraction=0.02),
                         dict(ID="ESAVO/P/Herschel/color", obs_title="Herschel RGB color composition", obs_regime="Infrared", hips_pixel_scale=0.0004, hips_tile_format="png", moc_sky_fraction=0.45),   # never listed
                         dict(ID="ESAVO/P/Herschel/SPIRE-250", obs_title="Herschel SPIRE 250", obs_regime="Infrared", hips_pixel_scale=0.0004, moc_sky_fraction=1.0),
                         dict(ID="CDS/P/allWISE/W3", obs_title="WISE W3", obs_regime="Infrared", hips_pixel_scale=0.0003)]}
    cors = {"Access-Control-Allow-Origin": "*"}
    def moc_route(route):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(route.request.url).query)
        moc.append(q)
        route.fulfill(status=200, headers=cors, content_type="application/json", body=json.dumps(recs[q["obs_regime"][0]]))
    def hips_route(route):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(route.request.url).query)
        cut.append(q)
        W, H = int(q["width"][0]), int(q["height"][0])
        yy, xx = np.mgrid[0:H, 0:W]
        g = 1000 * np.exp(-((xx - 0.7 * W) ** 2 + (yy - 0.4 * H) ** 2) / (2 * (0.06 * W) ** 2)) + 1          # one blob, right of and above the centre (row 0 = top)
        if q["hips"][0] in ("CDS/P/RACS-low", "cxc/hips/empty", "ex/half/empty") or W == H == 128 and q["hips"][0] == "erosita/dr1/count/024":    # no data at all / data only in the right half of the field
            g = np.full((H, W), np.nan) if q["hips"][0] in ("CDS/P/RACS-low", "cxc/hips/empty", "ex/half/empty") else np.where(xx >= W / 2, g, np.nan)
        if q["hips"][0] == "ex/corner/only":
            g = np.where((xx < 2) & (yy < 2), 5.0, np.nan)
        if q["format"][0] == "png":                                                                              # a colour composite: reddish blob on black, no data (black) in the left half of the field
            rgb = np.zeros((H, W, 3), dtype="uint8"); m = np.nan_to_num(g > 20) & (xx >= (W / 2 if W == H == 128 else 0)); rgb[m] = (200, 60, 60)
            b2 = io.BytesIO(); Image.fromarray(rgb, "RGB").save(b2, "PNG")
            return route.fulfill(status=200, headers=cors, content_type="image/png", body=b2.getvalue())
        if q["hips"][0] == "CDS/P/Planck/R2/HFI/color":
            return route.fulfill(status=500, headers=cors, body="no FITS for this HiPS")
        from astropy.io import fits
        buf = io.BytesIO(); fits.PrimaryHDU(g[::-1].astype("float32")).writeto(buf)                              # FITS: row 0 = south
        route.fulfill(status=200, headers=cors, content_type="application/fits", body=buf.getvalue())
    pg.route("**/MocServer/**", moc_route); pg.route("**/hips2fits*", hips_route)
    try:
        assert pg.locator(".euz-ov").count() == 0 and not moc                                                  # nothing is requested until the button is used
        pg.locator(".euz-btn[aria-label^=Overlays]").click()
        pg.wait_for_function("document.querySelectorAll('.euz-ovr').length === 10", timeout=5000)               # exposure map and the WISE map are dropped
        assert {m["obs_regime"][0] for m in moc} == {"X-ray", "Radio", "Millimeter", "Infrared"} and all(m["dataproduct_type"] == ["image"] for m in moc)
        assert pg.locator(".euz-ovtg").evaluate_all("els => els.map(e => e.textContent.replace(/^\\S+\\s/, ''))") == ["X-ray (6)", "Sub-mm / far-IR (3)", "Radio (1)"]
        assert "10 maps" in pg.locator(".euz-ovm").text_content()
        # three stacked sections, each with its own slider in a header outside the scrolling list; defaults: contours 100 %
        assert pg.locator(".euz-ovp").count() == 3 and pg.locator(".euz-ovsl").count() == 3 and pg.locator(".euz-ovl .euz-ovsl").count() == 0
        assert pg.locator(".euz-ovsl").evaluate_all("els => els.map(e => +e.value)") == [1, 1, 1]
        assert pg.locator(".euz-ovl").evaluate_all("els => els.map(e => getComputedStyle(e).display)") == ["none", "none", "none"]            # the three menus start folded
        pg.locator(".euz-ovtg").first.click()
        assert pg.locator(".euz-ovl").first.is_visible()
        xr = pg.locator(".euz-ovp").first.locator(".euz-ovr label").evaluate_all("els => els.map(e => e.textContent)")                                # Swift/BAT by energy, the two MAXI maps told apart
        assert not [t for t in xr if "BAT" in t or "MAXI" in t], xr                                                                              # far too coarse: not listed
        assert not pg.evaluate(f"{V}.ov.recs.filter(r => /herschel/i.test(r.id)).length")                                                          # Herschel is not listed
        assert [t for t in xr if "ROSAT" in t] == ["ROSAT 0.1-0.4 keV", "ROSAT 0.9-2.0 keV"], xr
        assert [t for t in xr if "Twin" in t] == ["Twin map \u00b7 ex/dup/a", "Twin map \u00b7 ex/dup/b"], xr
        # only the maps that cover a small part of the sky were checked, with a 32 x 32 cutout of the whole image each (three at a time); the one without data is gone
        pr = [c for c in cut if c["width"] == ["32"]]
        assert sorted(c["hips"][0] for c in pr) == ["CDS/P/SCUBA/SCUBA-250", "CDS/P/SCUBA/color", "cxc/hips/empty", "ex/corner/only", "ex/half/empty", "xmm/pn/color"], pr
        assert pg.locator("input[data-ov='cxc/hips/empty']").count() == 0 and pg.locator("input[data-ov='xmm/pn/color']").count() == 1
        n = len(moc)
        pg.evaluate(f"{V}.view.s *= 1.01; {V}._queueCatalogs(0)"); pg.wait_for_timeout(1000)
        assert len(moc) == n                                                                                    # the list still covers the view: no new registry query
        pg.locator("input[data-ov='erosita/dr1/count/024']").check()
        pg.wait_for_function(f"{V}.ov.layers['erosita/dr1/count/024'].state === 'ok' && {V}.ov.layers['erosita/dr1/count/024'].cut", timeout=5000)
        ov0, q = cut[-2], cut[-1]                                                                               # the coverage of the whole image first, then the view
        assert int(ov0["width"][0]) == int(ov0["height"][0]) == 128 and q["format"] == ["fits"]
        fr = pg.evaluate(f"{V}.ov.layers['erosita/dr1/count/024'].ovw.frac")
        assert 0.4 < fr < 0.6, fr                                                                               # the right half of the field has data
        assert re.search(r"covers 5\d% of the field", pg.locator(".euz-ovr:has(input[data-ov='erosita/dr1/count/024']) .euz-ovt").text_content())
        # the covered part is shown in the navigator for two seconds
        assert pg.locator(".euz-nav").is_visible() and pg.locator(".euz-navc").is_visible()
        assert pg.evaluate("(() => { const c = document.querySelector('.euz-navc'), d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let n = 0; for (let i = 3; i < d.length; i += 4) if (d[i] > 0) n++; return n / (c.width * c.height); })()") > 0.2
        pg.wait_for_function("getComputedStyle(document.querySelector('.euz-navc')).display === 'none'", timeout=4000)
        # a map without any data in the field says so and fetches no cutout of the view
        pg.locator(".euz-ovtg").nth(2).click()
        pg.locator("input[data-ov='CDS/P/RACS-low']").check()
        pg.wait_for_function(f"/no data in this field/.test(document.querySelector(\".euz-ovr:has(input[data-ov='CDS/P/RACS-low']) .euz-ovt\").textContent)", timeout=5000)
        assert len([c for c in cut if c["hips"] == ["CDS/P/RACS-low"]]) == 1
        pg.locator("input[data-ov='CDS/P/RACS-low']").uncheck(); pg.locator(".euz-ovtg").nth(2).click()
        q = [c for c in cut if c["hips"] == ["erosita/dr1/count/024"]][-1]
        assert q["hips"] == ["erosita/dr1/count/024"] and q["projection"] == ["TAN"]
        W, H, F = int(q["width"][0]), int(q["height"][0]), float(q["fov"][0])
        # where the blob must land: cutout WCS (TAN, north up, east left) -> sky -> image WCS (independent of the viewer's own code, through astropy)
        s = F / max(W, H)
        wc = WCS(naxis=2); wc.wcs.ctype = ["RA---TAN", "DEC--TAN"]; wc.wcs.crval = [float(q["ra"][0]), float(q["dec"][0])]; wc.wcs.crpix = [W / 2 + 0.5, H / 2 + 0.5]; wc.wcs.cdelt = [-s, s]
        sky = wc.wcs_pix2world([[0.7 * W + 1 - 0.5, H - 0.4 * H + 0.5 - 0.5]], 1)[0]                          # 0-based pixel centre (0.7 W - 0.5, 0.4 H - 0.5) from the top
        wi = WCS(info["wcs"]) if isinstance(info.get("wcs"), dict) else WCS(naxis=2)
        px = wi.wcs_world2pix([sky], 0)[0]
        ex, ey = px[0] + 0.5, info["height"] - px[1] - 0.5
        c = pg.evaluate(f"""(() => {{ const c = {V}.ov.layers['erosita/dr1/count/024'].cut; const a = Array.from(c.contours[3]).filter(Number.isFinite); let sx = 0, sy = 0, n = 0;
            for (let i = 0; i + 1 < a.length; i += 2) {{ sx += a[i]; sy += a[i + 1]; n++; }} return [sx / n, sy / n, c.contours.map(x => x.length)]; }})()""")
        tol = 3 * s * 3600 / 0.1                                                                                # three cutout pixels, in image pixels
        assert c[2][3] > 0 and all(x > 0 for x in c[2]), c
        assert abs(c[0] - ex) < tol and abs(c[1] - ey) < tol, (c[:2], ex, ey, tol)
        # contour levels: automatic, fixed for the whole field (the same after a new cutout at another zoom), editable; the status bar shows the value under the cursor
        lvi = pg.locator(".euz-ovr:has(input[data-ov='erosita/dr1/count/024']) .euz-ovlv")
        assert lvi.is_visible()
        auto = [float(x) for x in lvi.input_value().split(",")]
        assert len(auto) == 4 and auto == sorted(auto) and len(set(auto)) == 4, auto
        pg.evaluate(f"{{const e = {V}, l = e.ov.layers['erosita/dr1/count/024']; e.view.s *= 6; l.cut = null; l.state = 'idle'; e._ovFetch(l); }}")
        pg.wait_for_function(f"{V}.ov.layers['erosita/dr1/count/024'].state === 'ok' && {V}.ov.layers['erosita/dr1/count/024'].cut", timeout=5000)
        assert [float(x) for x in lvi.input_value().split(",")] == auto                                          # zoomed in: same levels
        pg.evaluate(f"{V}.fit()")
        pg.evaluate(f"{{const e = {V}, l = e.ov.layers['erosita/dr1/count/024']; l.cut = null; l.state = 'idle'; e._ovFetch(l); }}")
        pg.wait_for_function(f"{V}.ov.layers['erosita/dr1/count/024'].cut && {V}.ov.layers['erosita/dr1/count/024'].state === 'ok'", timeout=5000)
        lvi.fill("2, 5"); lvi.dispatch_event("change")
        assert pg.evaluate(f"{V}.ov.layers['erosita/dr1/count/024'].cut.contours.length") == 2 and pg.evaluate(f"{V}.ov.layers['erosita/dr1/count/024'].levels") == [2, 5]
        lvi.fill(""); lvi.dispatch_event("change")
        assert pg.evaluate(f"{V}.ov.layers['erosita/dr1/count/024'].cut.contours.length") == 4
        bb = pg.locator(".euz-canvas, canvas").first.bounding_box()
        scr = pg.evaluate(f"{V}.toScr({ex}, {ey})"); cb = pg.evaluate(f"(() => {{ const r = {V}.canvas.getBoundingClientRect(); return [r.left, r.top]; }})()")
        pg.mouse.move(cb[0] + scr[0], cb[1] + scr[1])
        pg.wait_for_function("/eROSITA-DE DR1 Band[^|]*: [0-9.]+/.test(document.querySelector('.euz-readout').textContent)", timeout=3000)
        # colour style: the blob shows on the canvas
        sel = ".euz-ovr:has(input[data-ov='erosita/dr1/count/024']) select"
        pg.select_option(sel, "colour")
        assert pg.locator(".euz-ovsl[data-group=xray]").evaluate("e => +e.value") == 0.4                         # a colour map starts at 40 % (slider untouched)
        pg.locator(".euz-ovsl[data-group=xray]").evaluate("e => { e.value = 0.9; e.dispatchEvent(new Event('input')); }")
        pg.select_option(sel, "contour"); pg.select_option(sel, "colour")
        assert pg.locator(".euz-ovsl[data-group=xray]").evaluate("e => +e.value") == 0.9                         # once moved, the slider is the user's
        def canvas_at(on):
            return pg.evaluate(f"""(() => {{ const e = {V}; e.ov.layers['erosita/dr1/count/024'].on = {str(on).lower()}; const p = e.toScr({ex}, {ey}); e._render();
                const d = e.ctx.getImageData(Math.round(p[0] * e.dpr), Math.round(p[1] * e.dpr), 1, 1).data; return d[0] + d[1] + d[2]; }})()""")
        assert canvas_at(True) > canvas_at(False) + 60
        pg.evaluate(f"{V}.ov.layers['erosita/dr1/count/024'].on = true")
        # a menu can be dragged over the image, and a click on its title still folds it
        rad = pg.locator(".euz-ovtg").nth(2); bx = rad.bounding_box()
        assert pg.locator(".euz-ovl").nth(2).evaluate("e => getComputedStyle(e).display") == "none"
        pg.mouse.move(bx["x"] + 8, bx["y"] + bx["height"] / 2); pg.mouse.down(); pg.mouse.move(bx["x"] + 150, bx["y"] + 120, steps=4); pg.mouse.move(bx["x"] + 408, bx["y"] + 260, steps=4); pg.mouse.up()
        fl = pg.locator(".euz-ovfloat"); assert fl.count() == 1
        fb = fl.bounding_box(); assert abs(fb["x"] - (bx["x"] - 10 + 400)) < 40 and fb["y"] > bx["y"] + 100, (fb, bx)
        assert pg.locator(".euz-ovl").nth(2).evaluate("e => getComputedStyle(e).display") == "none"             # not folded or unfolded by the drag
        # the whole card can be grabbed (here: its padding), not only the title
        sub = pg.locator(".euz-ovp").nth(1); sb = sub.bounding_box()
        pg.mouse.move(sb["x"] + 3, sb["y"] + 3); pg.mouse.down(); pg.mouse.move(sb["x"] + 200, sb["y"] + 100, steps=4); pg.mouse.move(sb["x"] + 330, sb["y"] + 40, steps=4); pg.mouse.up()
        assert pg.locator(".euz-ovfloat").count() == 2 and pg.locator(".euz-ovfloat:has(.euz-ovsl[data-group=submm]) .euz-ovl").evaluate("e => getComputedStyle(e).display") == "none"           # moved, fold state unchanged
        # colour composites (PNG) and the fall-back to a colour image when the FITS cutout fails
        pg.wait_for_timeout(150)                                                                                 # (a click right after a drag is swallowed on purpose)
        pg.locator(".euz-ovfloat:has(.euz-ovsl[data-group=submm]) .euz-ovtg").click()                            # unfold the (moved) sub-mm menu
        pg.locator("input[data-ov='CDS/P/SCUBA/color']").check()
        pg.wait_for_function(f"{V}.ov.layers['CDS/P/SCUBA/color'].state === 'ok' && {V}.ov.layers['CDS/P/SCUBA/color'].cut", timeout=5000)
        hq = [c for c in cut if c["hips"] == ["CDS/P/SCUBA/color"]]; assert hq and all(c["format"] == ["png"] for c in hq)      # no FITS request for a composite
        assert pg.evaluate(f"{V}.ov.layers['CDS/P/SCUBA/color'].rgb") and not pg.locator(".euz-ovr:has(input[data-ov='CDS/P/SCUBA/color']) select").is_visible()
        assert pg.locator(".euz-ovsl[data-group=submm]").evaluate("e => +e.value") == 0.4
        hp = pg.evaluate(f"{V}.toScr({ex}, {ey})")
        def blob():
            return pg.evaluate(f"""(() => {{ const e = {V}; e._render(); const p = e.toScr({ex}, {ey}); const d = e.ctx.getImageData(Math.round(p[0] * e.dpr), Math.round(p[1] * e.dpr), 1, 1).data; return [d[0], d[1], d[2]]; }})()""")
        pg.evaluate(f"{V}.ov.layers['erosita/dr1/count/024'].on = false")
        on = blob(); pg.evaluate(f"{V}.ov.layers['CDS/P/SCUBA/color'].on = false"); off = blob(); pg.evaluate(f"{V}.ov.layers['CDS/P/SCUBA/color'].on = true")
        assert on[0] - off[0] > 20 and on[0] - off[0] > on[1] - off[1] + 10, (on, off)                           # reddish composite on top of the image
        pg.locator("input[data-ov='CDS/P/Planck/R2/HFI/color']").check()
        pg.wait_for_function(f"{V}.ov.layers['CDS/P/Planck/R2/HFI/color'].state === 'ok' && {V}.ov.layers['CDS/P/Planck/R2/HFI/color'].rgb", timeout=5000)
        assert [c["format"][0] for c in cut if c["hips"] == ["CDS/P/Planck/R2/HFI/color"]][:2] == ["fits", "png"]
        pg.evaluate(f"{V}.ov.layers['erosita/dr1/count/024'].on = true")
        # the button is a toggle: closing the menus keeps the overlays on the image, and nothing is queried from the registry any more
        btn = pg.locator(".euz-btn[aria-label^=Overlays]")
        assert "euz-act" in btn.get_attribute("class")
        btn.click()
        assert "euz-act" not in btn.get_attribute("class") and not pg.locator(".euz-ovh").is_visible() and not pg.locator(".euz-ovfloat").evaluate_all("els => els.some(e => e.offsetParent)")
        assert canvas_at(True) > canvas_at(False) + 60
        pg.evaluate(f"{V}.ov.layers['erosita/dr1/count/024'].on = true")
        n2 = len(moc); pg.evaluate(f"{V}.view.s *= 3; {V}._queueCatalogs(0)"); pg.wait_for_timeout(1200)
        assert len(moc) == n2 and not pg.errors, pg.errors
        btn.click(); pg.locator(".euz-ovclr").click()                                                          # Clear: every overlay off
        assert pg.evaluate(f"Object.values({V}.ov.layers).every(l => !l.on)") and not pg.locator("input[data-ov]:checked").count()
    finally:
        pg.unroute("**/MocServer/**"); pg.unroute("**/hips2fits*")
        pg.evaluate(f"{{const e = {V}; if (e.ov && e.ov.on) e._ovToggle(); if (e.ov) e.ov = {{on: false, q: null, recs: [], layers: {{}}, alpha: {{xray: 1, submm: 1, radio: 1}}, touched: {{}}, fold: {{}}, pos: {{}}, msg: '', timer: null}}; e.fit(); }}")


def test_overlays_cds_unreachable(page):
    pg, _, _ = page
    pg.evaluate(f"{V}.fit()")
    pg.route("**/MocServer/**", lambda r: r.abort())
    try:
        pg.evaluate(f"{{const e = {V}; e.ov.q = null; if (!e.ov.on) e._ovToggle(); else e._ovQuery(true); }}")
        pg.wait_for_function("/not reachable/.test(document.querySelector('.euz-ovm').textContent)", timeout=5000)
    finally:
        pg.unroute("**/MocServer/**")
        pg.evaluate(f"{{const e = {V}; if (e.ov.on) e._ovToggle(); e.fit(); }}")


def test_overlays_skip_coarse_maps(page):
    """Maps whose estimated resolution (2.5 HiPS pixels) is coarser than data-overlays-min-res (default 5 arcmin) are not listed."""
    import json
    pg, _, _ = page
    recs = [dict(ID="ex/fine", obs_title="Fine", obs_regime="Millimeter", hips_pixel_scale=0.0007, moc_sky_fraction=1.0),
            dict(ID="ex/edge", obs_title="Edge", obs_regime="Millimeter", hips_pixel_scale=0.0286, moc_sky_fraction=1.0),       # 4.3'
            dict(ID="ex/coarse", obs_title="Coarse", obs_regime="Millimeter", hips_pixel_scale=0.0573, moc_sky_fraction=1.0),   # 8.6'
            dict(ID="ex/haslam", obs_title="Coarse 2", obs_regime="Millimeter", hips_pixel_scale=0.1145, moc_sky_fraction=1.0)]
    def moc_route(route):
        body = recs if "Millimeter" in route.request.url else []
        route.fulfill(status=200, headers={"Access-Control-Allow-Origin": "*"}, content_type="application/json", body=json.dumps(body))
    pg.route("**/MocServer/**", moc_route)
    try:
        pg.evaluate("sessionStorage.clear()")
        pg.evaluate(f"{{const e = {V}; if (e.ov && e.ov.on) e._ovToggle(); e.opts.overlaysMinRes = undefined; e._ovInit(); e._ovToggle(); }}")
        pg.wait_for_function(f"{V}.ov.recs.length > 0", timeout=6000)
        assert pg.evaluate(f"{V}.ov.recs.map(r => r.id).sort()") == ["ex/edge", "ex/fine"]
        assert pg.evaluate(f"{V}.ov.coarse") == 2
        assert "2 coarser than 5" in pg.locator(".euz-ovh").inner_text()
        pg.evaluate(f"{{const e = {V}; e._ovToggle(); e.opts.overlaysMinRes = 0; e._ovInit(); e._ovToggle(); }}")      # 0 = no limit
        pg.wait_for_function(f"{V}.ov.recs.length > 0", timeout=6000)
        assert pg.evaluate(f"{V}.ov.recs.length") == 4
    finally:
        pg.unroute("**/MocServer/**")
        pg.evaluate(f"{{const e = {V}; e.opts.overlaysMinRes = undefined; if (e.ov && e.ov.on) e._ovToggle(); e._ovInit(); }}")


def test_overlays_radio_allowlist(page):
    """Only the extragalactic radio surveys are listed (VLASS, LoTSS, RACS, FIRST, NVSS, TGSS, WENSS, SUMSS); GLEAM, VLSSr, Galactic and single-dish maps are not."""
    import json
    pg, _, _ = page
    ids = ["NRAO/P/VLASS-Quicklook-MedianStack", "astron.nl/P/lotss_dr2_low", "CSIRO/P/RACS/mid/I", "CDS/P/NVSS", "astron.nl/P/tgssadr", "CDS/P/WENSS", "CDS/P/SUMSS", "CDS/P/FIRST",
           "CDS/P/VLSSr", "ov-gso/P/GLEAM/072-103", "CDS/P/THOR/HI", "ov-gso/P/EFFELSBERG/21cm", "CDS/P/Haslam408", "ov-gso/P/CGPS/VGPS/CONT"]
    recs = [dict(ID=i, obs_title=i, obs_regime="Radio", hips_pixel_scale=0.0007, moc_sky_fraction=1.0) for i in ids]
    def moc_route(route):
        body = recs if "Radio" in route.request.url else []
        route.fulfill(status=200, headers={"Access-Control-Allow-Origin": "*"}, content_type="application/json", body=json.dumps(body))
    pg.route("**/MocServer/**", moc_route)
    try:
        pg.evaluate("sessionStorage.clear()")
        pg.evaluate(f"{{const e = {V}; if (e.ov && e.ov.on) e._ovToggle(); e._ovInit(); e._ovToggle(); }}")
        pg.wait_for_function(f"{V}.ov.recs.length > 0", timeout=6000)
        assert pg.evaluate(f"{V}.ov.recs.map(r => r.id)") == ids[:8]
    finally:
        pg.unroute("**/MocServer/**")
        pg.evaluate(f"{{const e = {V}; if (e.ov && e.ov.on) e._ovToggle(); e._ovInit(); }}")


def test_overlays_prefetch_in_the_background(page):
    """data-overlays-prefetch: the registry is asked shortly after loading, without opening the menus; opening them later does not ask again."""
    import json
    pg, _, _ = page
    moc = []
    def moc_route(route):
        moc.append(route.request.url)
        route.fulfill(status=200, headers={"Access-Control-Allow-Origin": "*"}, content_type="application/json", body=json.dumps([]))
    pg.route("**/MocServer/**", moc_route)
    try:
        pg.evaluate(f"{{const e = {V}; if (e.ov && e.ov.on) e._ovToggle(); e.opts.overlaysPrefetch = true; e._ovInit(); }}")
        assert not moc
        pg.wait_for_function(f"{V}.ov.q && !{V}.ov.q.err", timeout=6000); pg.wait_for_timeout(500)
        assert len(moc) == 4 and not pg.evaluate(f"{V}.ov.on")                                                  # one request per regime, nothing opened
        pg.locator(".euz-btn[aria-label^=Overlays]").click(); pg.wait_for_timeout(300)
        assert len(moc) == 4 and "No maps found" in pg.locator(".euz-ovm").text_content()                       # the prefetched answer is used
    finally:
        pg.unroute("**/MocServer/**")
        pg.evaluate(f"{{const e = {V}; if (e.ov && e.ov.on) e._ovToggle(); e.opts.overlaysPrefetch = false; e._ovInit(); e.fit(); }}")
