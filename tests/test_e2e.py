"""Browser tests (Playwright + chromium): astrometry on known stars, readout, stepped zoom, mocked SIMBAD/NED."""
import functools
import http.server
import threading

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
        fake = lambda mk: "main_id,ra,dec,otype,galdim_majaxis\n\"* A\",%f,%f,\"*\",\n" % (mk["ra"], mk["dec"])
        pg.sent = []
        def tap(route):
            pg.sent.append(route.request.post_data)
            route.fulfill(status=200, body=fake(marks[3]), headers={"Access-Control-Allow-Origin": "*"})
        pg.route("**/sim-tap/sync", tap)
        pg.route("**/ned.ipac.caltech.edu/**", lambda r: r.fulfill(status=200, body="prefname,ra,dec,z,pretype\nNED OBJ,%f,%f,0.1,G\n" % (marks[5]["ra"], marks[5]["dec"]), headers={"Access-Control-Allow-Origin": "*"}))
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
    box = pg.locator("canvas").bounding_box()
    pg.mouse.move(box["x"] + sc[0], box["y"] + sc[1])
    pg.wait_for_timeout(100)
    t = pg.inner_text(".euz-readout")
    assert "RA " in t and "α " in t and "Zoom ×6.00" in t and "/display px" in t
    assert f"x,y {mk['x'] + 1}, {info['height'] - mk['y']}" in t


def test_wheel_snaps_to_stops(page):
    pg, _, _ = page
    pg.evaluate(f"{V}.fit()")
    box = pg.locator("canvas").bounding_box()
    pg.mouse.move(box["x"] + 300, box["y"] + 300)
    stops = pg.evaluate(f"{V}.zoomStops()")
    seen = []
    for _ in range(4):
        pg.mouse.wheel(0, -100)
        pg.wait_for_timeout(300)
        seen.append(pg.evaluate(f"{V}.view.s"))
    assert seen == pytest.approx(stops[1:5])
    assert all(abs(s - 2 ** round(__import__("math").log2(s))) < 1e-9 for s in seen)


def test_catalog_overlay(page):
    pg, marks, _ = page
    pg.evaluate(f"{V}.fit()")
    for cb in pg.locator(".euz-cat input").all():
        cb.check()
    pg.wait_for_timeout(1500)
    n = pg.evaluate(f"Object.fromEntries(Object.entries({V}.cats).map(([k,c])=>[k,c.rows.length]))")
    assert n == {"simbad": 1, "ned": 1}
    assert "SELECT+TOP+5001" in pg.sent[0]
    assert pg.errors == []
