"""Touch / phone / tablet tests: real two-finger gestures through the DevTools protocol (Playwright + chromium, touch emulation)."""
import functools
import http.server
import threading

import pytest

pytest.importorskip("playwright")
from playwright.sync_api import sync_playwright

pytestmark = pytest.mark.e2e
V = "document.querySelector('[data-euzoom]')._euz"
GS = f"(() => {{ const s = {V}._gd.st; return [s.R, s.lam, s.phi]; }})()"


def _touch(cdp, kind, pts):
    cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": [{"x": x, "y": y, "id": i} for i, (x, y) in enumerate(pts)]})


def _pinch(cdp, cx, cy, d0, d1, n=12):
    _touch(cdp, "touchStart", [(cx - d0 / 2, cy), (cx + d0 / 2, cy)])
    for k in range(1, n + 1):
        d = d0 + (d1 - d0) * k / n
        _touch(cdp, "touchMove", [(cx - d / 2, cy), (cx + d / 2, cy)])
    _touch(cdp, "touchEnd", [])


def _drag(cdp, x0, y0, x1, y1, n=8):
    _touch(cdp, "touchStart", [(x0, y0)])
    for k in range(1, n + 1):
        _touch(cdp, "touchMove", [(x0 + (x1 - x0) * k / n, y0 + (y1 - y0) * k / n)])
    _touch(cdp, "touchEnd", [])


def _tap(cdp, x, y):
    _touch(cdp, "touchStart", [(x, y)])
    _touch(cdp, "touchEnd", [])


@pytest.fixture(scope="module")
def phone(tiles):
    d, _, _ = tiles
    h = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(d))
    h.log_message = lambda *a, **k: None
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    with sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as e:
            pytest.skip(f"chromium not available: {e}")
        ctx = b.new_context(viewport={"width": 390, "height": 760}, has_touch=True, is_mobile=True, device_scale_factor=2)
        pg = ctx.new_page()
        pg.errors = []
        pg.on("pageerror", lambda e: pg.errors.append(str(e)))
        pg.goto(f"http://127.0.0.1:{srv.server_port}/index.html")
        pg.wait_for_function(f"{V} && {V}.W")
        pg.wait_for_timeout(500)
        yield pg, ctx.new_cdp_session(pg)
        b.close()
    srv.shutdown()


def _open_globe(pg):
    if not pg.evaluate(f"!!({V}._gd && {V}._gd.visible())"):
        pg.locator(".euz-toolbar .euz-btn").last.tap()
    pg.wait_for_function(f"{V}._gd && {V}._gd.sky")
    prev = None
    for _ in range(40):                                                     # wait until the initial fly-to has come to rest
        pg.wait_for_timeout(150)
        cur = pg.evaluate(GS)
        if prev and max(abs(x - y) for x, y in zip(cur, prev)) < 1e-6:
            break
        prev = cur
    return pg.evaluate("(() => { const r = document.querySelector('.euz-gcv').getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()")


def test_main_viewer_pinch_and_double_tap(phone):
    pg, cdp = phone
    s0 = pg.evaluate(f"{V}.view.s")
    _pinch(cdp, 195, 300, 80, 200)
    pg.wait_for_timeout(200)
    s1 = pg.evaluate(f"{V}.view.s")
    assert s1 > s0 * 2, (s0, s1)                                           # pinch out zooms in
    _pinch(cdp, 195, 300, 200, 80)
    pg.wait_for_timeout(200)
    assert abs(pg.evaluate(f"{V}.view.s") - s0) < 0.02 * s0
    _tap(cdp, 200, 300)
    pg.wait_for_timeout(60)
    _tap(cdp, 200, 300)
    pg.wait_for_timeout(400)
    s2 = pg.evaluate(f"{V}.view.s")
    assert s2 > s0 * 1.5 and s2 < s0 * 3, (s0, s2)                         # double-tap zooms in one step, not two (touch + dblclick)
    pg.evaluate(f"{V}.fit()")


def test_globe_pinch_zooms_and_does_not_rotate(phone):
    pg, cdp = phone
    c = _open_globe(pg)
    a = pg.evaluate(GS)
    _pinch(cdp, c[0], c[1], 80, 220)
    pg.wait_for_timeout(200)
    b = pg.evaluate(GS)
    assert b[0] > a[0] * 2 and abs(b[1] - a[1]) < 1e-6 and abs(b[2] - a[2]) < 1e-6, (a, b)      # zoomed in, the centre stays
    _pinch(cdp, c[0], c[1], 220, 80)
    pg.wait_for_timeout(200)
    assert abs(pg.evaluate(GS)[0] - a[0]) < 0.05 * a[0]
    sz = pg.evaluate(f"{V}._globeSize({V}._gd)")
    for _ in range(3):                                                      # the zoom is clamped to the same limits as the wheel
        _pinch(cdp, c[0], c[1], 30, 600, 20)
    assert abs(pg.evaluate(GS)[0] / (sz / (2 * 0.0043633)) - 1) < 1e-3
    for _ in range(3):
        _pinch(cdp, c[0], c[1], 340, 20, 20)
    assert abs(pg.evaluate(GS)[0] / (0.3 * sz) - 1) < 1e-6


def test_globe_one_finger_rotates_and_double_tap_resets(phone):
    pg, cdp = phone
    c = _open_globe(pg)
    pg.evaluate(f"{V}._globeGoTo({V}._gd, false)")
    home = pg.evaluate(GS)
    _drag(cdp, c[0], c[1], c[0] + 60, c[1] + 40)
    moved = pg.evaluate(GS)
    assert abs(moved[1] - home[1]) > 0.01 and abs(moved[2] - home[2]) > 0.01, (home, moved)
    _tap(cdp, c[0], c[1] - 40)
    pg.wait_for_timeout(60)
    _tap(cdp, c[0], c[1] - 40)
    pg.wait_for_timeout(1500)
    back = pg.evaluate(GS)
    d = abs(((back[1] - home[1]) + 3.14159) % 6.28318 - 3.14159)
    assert d < 0.01 and abs(back[2] - home[2]) < 0.01, (home, back)           # double-tap: back to this tile


def test_globe_pinch_then_one_finger_keeps_rotating(phone):
    pg, _ = phone
    c = _open_globe(pg)
    out = pg.evaluate("""([cx, cy]) => {
      const cv = document.querySelector('.euz-gcv'), g = document.querySelector('[data-euzoom]')._euz._gd;
      const ev = (t, id, x, y) => cv.dispatchEvent(new PointerEvent(t, {pointerId: id, pointerType: 'touch', isPrimary: id === 1, clientX: x, clientY: y, bubbles: true, buttons: t === 'pointerup' ? 0 : 1}));
      const R0 = g.st.R; ev('pointerdown', 1, cx - 40, cy); ev('pointerdown', 2, cx + 40, cy); ev('pointermove', 2, cx + 80, cy); ev('pointermove', 1, cx - 80, cy);
      const R1 = g.st.R, a = [g.st.lam, g.st.phi], sel = g.selTxt.textContent;
      ev('pointerup', 2, cx + 80, cy);                                       // one finger lifted: the other carries on rotating
      ev('pointermove', 1, cx - 60, cy + 20); const b = [g.st.lam, g.st.phi]; ev('pointerup', 1, cx - 60, cy + 20);
      return [R1 / R0, Math.abs(b[0] - a[0]) + Math.abs(b[1] - a[1]), sel, g.selTxt.textContent];
    }""", c)
    assert out[0] > 1.8 and out[1] > 0.005, out                             # zoomed ~2x, then it rotates
    assert out[2] == out[3] == "" or out[2] == out[3], out                  # lifting a finger after a pinch is never a click


def test_globe_buttons_hint_and_touch_targets(phone):
    pg, _ = phone
    _open_globe(pg)
    assert "pinch" in pg.locator(".euz-ghint").inner_text() and "double-tap" in pg.locator(".euz-ghint").inner_text()
    assert pg.locator(".euz-dpop").evaluate("e => getComputedStyle(e).display") == "none"      # no pop-out window on a touch device
    a = pg.evaluate(GS)[0]
    pg.locator(".euz-dzoom").first.tap()
    pg.wait_for_timeout(100)
    b = pg.evaluate(GS)[0]
    pg.locator(".euz-dzoom").last.tap()
    pg.wait_for_timeout(100)
    assert b > a * 1.3 and abs(pg.evaluate(GS)[0] - a) < 1, (a, b)
    sizes = pg.evaluate("[...document.querySelectorAll('.euz-globe .euz-dx, .euz-toolbar .euz-btn')].filter(e => e.offsetParent).map(e => Math.min(e.offsetWidth, e.offsetHeight))")
    assert min(sizes) >= 36, sizes                                          # finger-sized targets


def test_globe_dialog_fits_phone_and_drags_by_touch(phone):
    pg, cdp = phone
    _open_globe(pg)
    r = pg.evaluate("(() => { const r = document.querySelector('.euz-globe').getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom, innerWidth, innerHeight]; })()")
    assert r[0] >= 0 and r[2] <= r[4] and r[3] <= r[5], r                    # the dialog fits the phone screen
    hb = pg.evaluate("(() => { const r = document.querySelector('.euz-globe .euz-dt').getBoundingClientRect(); return [r.left + 20, r.top + 8]; })()")
    _drag(cdp, hb[0], hb[1], hb[0], hb[1] + 100)
    r2 = pg.evaluate("(() => { const r = document.querySelector('.euz-globe').getBoundingClientRect(); return r.top; })()")
    assert r2 - r[1] > 60, (r[1], r2)                                       # the header drags by touch (touch-action: none)
    assert pg.errors == []


def test_viewer_leaves_room_to_scroll_the_page(phone):
    pg, _ = phone
    pg.evaluate(f"{V}.box.style.height = '700px'")                             # a typical [euzoom height=...] on a 760 px phone
    h = pg.evaluate(f"{V}.box.offsetHeight")
    assert h <= 0.8 * 760 + 1, h                                              # the viewer takes every swipe (touch-action: none), so keep a strip of page free
