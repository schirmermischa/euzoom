/*!
 * EuZoom 0.1 – a small, dependency-free viewer for gigapixel astronomical images.
 * Tile pyramid + WCS come from `euzoom tile` (see the Python package). MIT license.
 *
 *   <div data-euzoom data-src="/tiles/TILE123/" data-height="600px" data-catalogs="simbad,ned"></div>
 *   or: EuZoom.create(element, { src, height, catalogs, catalogProxy, ... })
 */
(function (root) {
  'use strict';
  var D2R = Math.PI / 180, R2D = 180 / Math.PI;

  /* ------------------------------------------------------------------ WCS */
  // FITS conventions: 1-based pixel coordinates, y up. Zenithal projections TAN/SIN/ARC, native pole
  // at the reference point (LONPOLE = 180 deg), linear part from CD or CDELT+PC/CROTA2.
  function WCS(k) {
    var crval1 = k.CRVAL1 != null ? k.CRVAL1 : k.RA, crval2 = k.CRVAL2 != null ? k.CRVAL2 : k.DEC;
    if (k.CRPIX1 == null || k.CRPIX2 == null || crval1 == null || crval2 == null) throw new Error('incomplete WCS');
    var cd;
    if (k.CD1_1 != null && k.CD2_2 != null) {
      cd = [[k.CD1_1, k.CD1_2 || 0], [k.CD2_1 || 0, k.CD2_2]];
    } else if (k.CDELT1 != null && k.CDELT2 != null) {
      var d1 = k.CDELT1, d2 = k.CDELT2;
      if (k.PC1_1 != null || k.PC1_2 != null || k.PC2_1 != null || k.PC2_2 != null) {
        var p = [[k.PC1_1 != null ? k.PC1_1 : 1, k.PC1_2 || 0], [k.PC2_1 || 0, k.PC2_2 != null ? k.PC2_2 : 1]];
        cd = [[d1 * p[0][0], d1 * p[0][1]], [d2 * p[1][0], d2 * p[1][1]]];
      } else {
        var r = (k.CROTA2 || 0) * D2R;
        cd = [[d1 * Math.cos(r), -d2 * Math.sin(r)], [d1 * Math.sin(r), d2 * Math.cos(r)]];
      }
    } else throw new Error('no pixel scale');
    var det = cd[0][0] * cd[1][1] - cd[0][1] * cd[1][0];
    if (!isFinite(det) || det === 0) throw new Error('singular CD matrix');
    var proj = /(TAN|SIN|ARC)/.exec(String(k.CTYPE1 || 'TAN')); proj = proj ? proj[1] : 'TAN';
    var inv = [[cd[1][1] / det, -cd[0][1] / det], [-cd[1][0] / det, cd[0][0] / det]];
    var a0 = crval1 * D2R, d0 = crval2 * D2R, sd0 = Math.sin(d0), cd0 = Math.cos(d0);
    return {
      pixelScaleArcsec: Math.sqrt(Math.abs(det)) * 3600,
      proj: proj,
      // FITS pixel (1-based) -> [ra, dec] degrees
      pix2world: function (px, py) {
        var x = (cd[0][0] * (px - k.CRPIX1) + cd[0][1] * (py - k.CRPIX2)) * D2R;
        var y = (cd[1][0] * (px - k.CRPIX1) + cd[1][1] * (py - k.CRPIX2)) * D2R;
        var R = Math.hypot(x, y), phi = R === 0 ? 0 : Math.atan2(x, -y), th;
        if (proj === 'TAN') th = Math.atan2(1, R); else if (proj === 'SIN') th = Math.acos(Math.min(1, R)); else th = Math.PI / 2 - R;
        var dphi = phi - Math.PI, st = Math.sin(th), ct = Math.cos(th);
        var dec = Math.asin(st * sd0 + ct * cd0 * Math.cos(dphi));
        var ra = a0 + Math.atan2(-ct * Math.sin(dphi), st * cd0 - ct * sd0 * Math.cos(dphi));
        return [((ra * R2D) % 360 + 360) % 360, dec * R2D];
      },
      // [ra, dec] degrees -> FITS pixel, or null if outside the projection's domain
      world2pix: function (ra, dec) {
        var a = ra * D2R, d = dec * D2R, da = a - a0;
        var st = Math.sin(d) * sd0 + Math.cos(d) * cd0 * Math.cos(da);
        var phi = Math.PI + Math.atan2(-Math.cos(d) * Math.sin(da), Math.sin(d) * cd0 - Math.cos(d) * sd0 * Math.cos(da));
        var th = Math.asin(Math.max(-1, Math.min(1, st))), R;
        if (proj === 'TAN') { if (st <= 1e-6) return null; R = Math.cos(th) / st; }
        else if (proj === 'SIN') { if (st < 0) return null; R = Math.cos(th); }
        else R = Math.PI / 2 - th;
        var x = R * Math.sin(phi) * R2D, y = -R * Math.cos(phi) * R2D;
        return [k.CRPIX1 + inv[0][0] * x + inv[0][1] * y, k.CRPIX2 + inv[1][0] * x + inv[1][1] * y];
      }
    };
  }

  function angSep(r1, d1, r2, d2) { // haversine, degrees
    var a = Math.sin((d2 - d1) * D2R / 2), b = Math.sin((r2 - r1) * D2R / 2);
    return 2 * R2D * Math.asin(Math.sqrt(a * a + Math.cos(d1 * D2R) * Math.cos(d2 * D2R) * b * b));
  }
  function pad(n, w) { n = String(n); while (n.length < w) n = '0' + n; return n; }
  function fmtRA(deg, dp) {
    var s = Math.round(deg / 15 * 3600 * Math.pow(10, dp)) / Math.pow(10, dp), h = Math.floor(s / 3600) % 24;
    s -= Math.floor(s / 3600) * 3600; var m = Math.floor(s / 60); s -= m * 60;
    return pad(h, 2) + 'h' + pad(m, 2) + 'm' + (s < 10 ? '0' : '') + s.toFixed(dp) + 's';
  }
  function fmtDec(deg, dp) {
    var sign = deg < 0 ? '−' : '+', s = Math.round(Math.abs(deg) * 3600 * Math.pow(10, dp)) / Math.pow(10, dp);
    var d = Math.floor(s / 3600); s -= d * 3600; var m = Math.floor(s / 60); s -= m * 60;
    return sign + pad(d, 2) + '°' + pad(m, 2) + '′' + (s < 10 ? '0' : '') + s.toFixed(dp) + '″';
  }
  function fmtFov(deg) {
    var as = deg * 3600;
    return as < 120 ? as.toFixed(1) + '″' : as < 7200 ? (as / 60).toFixed(1) + '′' : deg.toFixed(2) + '°';
  }

  /* ------------------------------------------------------------- catalogs */
  var SERVICES = {
    simbad: {
      label: 'SIMBAD', color: '#19d3ff', shape: 'circle',
      urls: ['https://simbad.cds.unistra.fr/simbad/sim-tap/sync', 'https://simbad.harvard.edu/simbad/sim-tap/sync'],
      query: function (ra, dec, rad, max, minimal) {
        return 'SELECT TOP ' + (max + 1) + ' main_id, ra, dec, otype' + (minimal ? '' : ', galdim_majaxis') +
          " FROM basic WHERE CONTAINS(POINT('ICRS', ra, dec), CIRCLE('ICRS', " + ra.toFixed(8) + ', ' + dec.toFixed(8) + ', ' +
          rad.toFixed(8) + ')) = 1 AND ra IS NOT NULL AND dec IS NOT NULL';
      },
      extra: {},
      row: function (r) { return { name: r.main_id, ra: +r.ra, dec: +r.dec, type: r.otype, size: r.galdim_majaxis ? +r.galdim_majaxis * 60 : 0 }; },
      link: function (o) { return 'https://simbad.cds.unistra.fr/simbad/sim-id?Ident=' + encodeURIComponent(o.name); }
    },
    ned: {
      label: 'NED', color: '#ffb020', shape: 'square',
      urls: ['https://ned.ipac.caltech.edu/tap/sync'],
      query: function (ra, dec, rad, max) {
        return 'SELECT prefname, ra, dec, z, pretype FROM objdir ' +
          "WHERE CONTAINS(POINT('J2000', ra, dec), CIRCLE('J2000', " + ra.toFixed(8) + ', ' + dec.toFixed(8) + ', ' +
          rad.toFixed(8) + ')) = 1 ORDER BY n_crosref DESC';
      },
      extra: function (max) { return { MAXREC: max + 1 }; },
      row: function (r) { return { name: r.prefname, ra: +r.ra, dec: +r.dec, type: r.pretype, z: r.z, size: 0 }; },
      link: function (o) { return 'https://ned.ipac.caltech.edu/byname?objname=' + encodeURIComponent(o.name); }
    }
  };

  function parseCSV(text) { // RFC 4180 -> array of objects keyed by (lower-cased) header
    var rows = [], row = [], f = '', q = false, i = 0, n = text.length, c;
    while (i < n) {
      c = text[i];
      if (q) { if (c === '"') { if (text[i + 1] === '"') { f += '"'; i++; } else q = false; } else f += c; }
      else if (c === '"') q = true;
      else if (c === ',') { row.push(f); f = ''; }
      else if (c === '\n' || c === '\r') { if (c === '\r' && text[i + 1] === '\n') i++; row.push(f); f = ''; if (row.length > 1 || row[0] !== '') rows.push(row); row = []; }
      else f += c;
      i++;
    }
    if (f !== '' || row.length) { row.push(f); rows.push(row); }
    if (!rows.length) return [];
    var head = rows[0].map(function (h) { return h.trim().toLowerCase(); });
    return rows.slice(1).map(function (r) { var o = {}; head.forEach(function (h, j) { o[h] = (r[j] || '').trim(); }); return o; });
  }

  /* --------------------------------------------------------------- viewer */
  var CSS_ID = 'euzoom-css';
  function el(tag, cls, parent, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; if (parent) parent.appendChild(e); return e; }

  function Viewer(box, opts) {
    var self = this;
    var o = {}; Object.keys(opts || {}).forEach(function (k) { if (opts[k] !== undefined && opts[k] !== '') o[k] = opts[k]; });
    this.opts = Object.assign({ height: '600px', catalogs: ['simbad', 'ned'], maxRows: 5000, maxZoom: 8, cacheTiles: 220, navigator: 'fullscreen' }, o);
    if (typeof this.opts.catalogs === 'string') this.opts.catalogs = this.opts.catalogs.split(',').map(function (s) { return s.trim(); }).filter(Boolean);
    this.src = this.opts.src.replace(/\/?$/, '/');
    this.box = box; box.classList.add('euz'); box.style.height = this.opts.height; box.tabIndex = 0;
    this.canvas = el('canvas', 'euz-canvas', box);
    this.ctx = this.canvas.getContext('2d');
    this.cache = new Map(); this.inflight = 0; this.dirty = false;
    this.cats = {}; this.pinned = null; this.hover = null; this.cursor = null; this.sexa = true;
    this.view = { cx: 0, cy: 0, s: 1 };
    this._ui();
    box.classList.add('euz-loading');
    var pre = this.opts.info || (this.opts.infoKey && root.EUZOOM_INFO && root.EUZOOM_INFO[this.opts.infoKey]);   // info.js: works from file://
    (pre ? Promise.resolve(pre) : fetch(this.src + 'info.json').then(function (r) { if (!r.ok) throw new Error('info.json: HTTP ' + r.status); return r.json(); }))
      .then(function (info) { self._init(info); })
      .catch(function (e) { box.classList.remove('euz-loading'); self._status('Cannot load ' + self.src + 'info.json (' + e.message + ')'); });
  }
  var P = Viewer.prototype;

  P._ui = function () {
    var self = this, box = this.box;
    var tb = el('div', 'euz-toolbar', box);
    function btn(label, title, fn) { var b = el('button', 'euz-btn', tb, label); b.type = 'button'; b.title = title; b.setAttribute('aria-label', title); b.addEventListener('click', function (e) { e.stopPropagation(); fn(); box.focus(); }); return b; }
    btn('+', 'Zoom in', function () { self.zoomStep(1); });
    btn('−', 'Zoom out', function () { self.zoomStep(-1); });
    btn('⤢', 'Fit image', function () { self.fit(); });
    this.fsBtn = btn('⛶', 'Fullscreen', function () { self.toggleFullscreen(); });
    this.catBox = el('div', 'euz-cats', box);
    this.statusEl = el('div', 'euz-status', box);
    this.readout = el('div', 'euz-readout', box, 'Loading...');
    this.readout.title = 'Click to copy the decimal coordinates';
    this.readout.addEventListener('click', function () { if (self.cursorText && navigator.clipboard) navigator.clipboard.writeText(self.cursorText.deg).catch(function () {}); });
    this.scaleEl = el('div', 'euz-scale', box); this.scaleBar = el('div', 'euz-scalebar', this.scaleEl); this.scaleTxt = el('span', '', this.scaleEl);
    this.nav = el('div', 'euz-nav', box); this.navView = el('div', 'euz-navv', this.nav);
    this.tip = el('div', 'euz-tip', box); this.tip.style.display = 'none';
    this.popup = el('div', 'euz-popup', box); this.popup.style.display = 'none';
  };

  P._init = function (info) {
    var self = this, box = this.box;
    this.info = info; this.W = info.width; this.H = info.height; this.T = info.tileSize; this.fmt = info.format;
    try { this.wcs = info.wcs ? WCS(info.wcs) : null; } catch (e) { this.wcs = null; this._status('WCS unusable: ' + e.message); }
    if (this.opts.title !== false) { var t = this.opts.title || info.title; if (t) el('div', 'euz-title', box, t); }
    if (this.wcs) {
      this.opts.catalogs.forEach(function (name) {
        var svc = SERVICES[name]; if (!svc) return;
        var lab = el('label', 'euz-cat', self.catBox), cb = el('input', '', lab); cb.type = 'checkbox';
        var sw = el('i', 'euz-sw euz-' + svc.shape, lab); sw.style.borderColor = svc.color;
        el('span', '', lab, svc.label);
        self.cats[name] = { svc: svc, on: false, rows: [], q: null, mode: (self.opts.catalogProxy && self.opts.proxyFirst) ? 'proxy' : 'direct', msg: '' };
        cb.addEventListener('change', function () { self.cats[name].on = cb.checked; if (!cb.checked) self._catStatus(); if (cb.checked) self._queueCatalogs(0); self._draw(); });
      });
    } else this.catBox.style.display = 'none';
    this._resize();
    this.fit();
    box.classList.remove('euz-loading');
    this._bind(); this._navBind();
    if (root.ResizeObserver) new ResizeObserver(function () { self._resize(); }).observe(box);
    else root.addEventListener('resize', function () { self._resize(); });
    this._readout();
    if (this.opts.onReady) this.opts.onReady(this);
  };

  P._resize = function () {
    var r = this.box.getBoundingClientRect(), dpr = root.devicePixelRatio || 1;
    this.w = Math.max(50, r.width); this.h = Math.max(50, r.height); this.dpr = dpr;
    this.canvas.width = Math.round(this.w * dpr); this.canvas.height = Math.round(this.h * dpr);
    if (this.info) { this._clamp(); this._draw(); }
  };

  P._status = function (t) { this.statusEl.textContent = t || ''; this.statusEl.style.display = t ? 'block' : 'none'; };

  /* --- view model: image px (continuous, origin top-left, y down) <-> screen css px --- */
  P.fitScale = function () { return Math.min(this.w / this.W, this.h / this.H); };
  P._clamp = function () {
    var v = this.view, fs = this.fitScale();
    v.s = Math.min(this.opts.maxZoom, Math.max(fs * 0.9, v.s));
    var hw = this.w / 2 / v.s, hh = this.h / 2 / v.s;   // keep image touching the viewport
    v.cx = hw * 2 >= this.W ? this.W / 2 : Math.min(this.W - hw, Math.max(hw, v.cx));
    v.cy = hh * 2 >= this.H ? this.H / 2 : Math.min(this.H - hh, Math.max(hh, v.cy));
  };
  P.toImg = function (sx, sy) { var v = this.view; return [(sx - this.w / 2) / v.s + v.cx, (sy - this.h / 2) / v.s + v.cy]; };
  P.toScr = function (ix, iy) { var v = this.view; return [(ix - v.cx) * v.s + this.w / 2, (iy - v.cy) * v.s + this.h / 2]; };
  // image px (continuous) <-> FITS px: pixel centre i (0-based col) sits at continuous i+0.5 and FITS i+1
  P.imgToWorld = function (ix, iy) { return this.wcs ? this.wcs.pix2world(ix + 0.5, this.H - iy + 0.5) : null; };
  P.worldToImg = function (ra, dec) { var p = this.wcs && this.wcs.world2pix(ra, dec); return p ? [p[0] - 0.5, this.H - p[1] + 0.5] : null; };

  P.fit = function () { this._zid = (this._zid || 0) + 1; this._zt = null; this.view = { cx: this.W / 2, cy: this.H / 2, s: this.fitScale() }; this._clamp(); this._draw(); this._queueCatalogs(); };
  P.zoomBy = function (f, sx, sy) {
    sx = sx == null ? this.w / 2 : sx; sy = sy == null ? this.h / 2 : sy;
    this._zid = (this._zid || 0) + 1; this._zt = null;
    var before = this.toImg(sx, sy); this.view.s *= f; this._clampScaleOnly();
    this.view.cx = before[0] - (sx - this.w / 2) / this.view.s; this.view.cy = before[1] - (sy - this.h / 2) / this.view.s;
    this._clamp(); this._draw(); this._queueCatalogs();
  };
  // Discrete magnifications: exact powers of two (1:4, 1:2, 1:1, 2:1 ... image pixels per display pixel), so the
  // sampling is always an integer ratio of the plate scale; the fit-to-window scale is the lowest, off-grid stop.
  P.zoomStops = function () {
    var fit = this.fitScale(), out = [fit];
    for (var k = -12; k <= 6; k++) { var z = Math.pow(2, k); if (z > fit * 1.02 && z <= this.opts.maxZoom + 1e-9) out.push(z); }
    return out;
  };
  P.zoomStep = function (dir, sx, sy) {      // dir > 0 zoom in, < 0 zoom out; relative to the zoom being animated to
    var cur = this._zt || this.view.s, st = this.zoomStops(), t = cur;
    if (dir > 0) { for (var i = 0; i < st.length; i++) if (st[i] > cur * 1.001) { t = st[i]; break; } }
    else { for (var j = st.length - 1; j >= 0; j--) if (st[j] < cur / 1.001) { t = st[j]; break; } }
    if (t !== cur) this._animZoom(t, sx, sy);
  };
  P._animZoom = function (target, sx, sy) {
    sx = sx == null ? this.w / 2 : sx; sy = sy == null ? this.h / 2 : sy;
    var self = this, s0 = this.view.s, t0 = performance.now(), D = 140, anchor = this.toImg(sx, sy);
    this._zt = target; var id = this._zid = (this._zid || 0) + 1;
    (function frame(now) {
      if (id !== self._zid) return;
      var u = Math.min(1, (now - t0) / D), e = 1 - Math.pow(1 - u, 3), v = self.view;
      v.s = u >= 1 ? target : s0 * Math.pow(target / s0, e);
      v.cx = anchor[0] - (sx - self.w / 2) / v.s; v.cy = anchor[1] - (sy - self.h / 2) / v.s;
      self._clamp(); self._render();
      if (u < 1) requestAnimationFrame(frame); else { self._zt = null; self._queueCatalogs(); }
    })(t0);
  };
  P._clampScaleOnly = function () { this.view.s = Math.min(this.opts.maxZoom, Math.max(this.fitScale() * 0.9, this.view.s)); };
  P.panBy = function (dx, dy) { this.view.cx -= dx / this.view.s; this.view.cy -= dy / this.view.s; this._clamp(); this._draw(); this._queueCatalogs(); };
  P.centerOn = function (ra, dec, fovDeg) {
    var p = this.worldToImg(ra, dec); if (!p) return;
    if (fovDeg && this.wcs) this.view.s = this.w / (fovDeg * 3600 / this.wcs.pixelScaleArcsec);
    this.view.cx = p[0]; this.view.cy = p[1]; this._clamp(); this._draw(); this._queueCatalogs();
  };
  P.toggleFullscreen = function () {
    var b = this.box; if (document.fullscreenElement === b) document.exitFullscreen(); else if (b.requestFullscreen) b.requestFullscreen();
  };

  /* --- tiles --- */
  P._key = function (z, x, y) { return z + '/' + x + '_' + y; };
  P._tile = function (z, x, y, load) {
    var k = this._key(z, x, y), t = this.cache.get(k), self = this;
    if (t) { this.cache.delete(k); this.cache.set(k, t); return t; }   // LRU refresh
    if (!load) return null;
    t = { img: new Image(), ok: false, state: 0 }; this.cache.set(k, t);
    return t;
  };
  P._startLoad = function (t, z, x, y) {
    var self = this; t.state = 1; this.inflight++;
    t.img.onload = function () { t.ok = true; t.state = 2; self.inflight--; self._draw(); self._pump(); };
    t.img.onerror = function () { t.state = 3; self.inflight--; self._pump(); };
    t.img.src = this.src + z + '/' + x + '_' + y + '.' + this.fmt;
  };
  P._evict = function () {
    var max = this.opts.cacheTiles, self = this;
    if (this.cache.size <= max) return;
    var it = this.cache.keys();
    while (this.cache.size > max) { var k = it.next().value, t = this.cache.get(k); if (t.state === 1) continue; this.cache.delete(k); }
  };
  P._pump = function () {
    var p = this.pending; if (!p) return;
    while (p.length && this.inflight < 8) { var q = p.shift(); if (q.t.state === 0) this._startLoad(q.t, q.z, q.x, q.y); }
  };

  P._level = function () { return Math.max(0, Math.min(this.info.maxLevel, Math.floor(Math.log2(1 / (this.view.s * (this.dpr > 1 ? this.dpr * 0.75 : 1)))))); };

  P._draw = function () { if (this.dirty || !this.info) return; this.dirty = true; var self = this; requestAnimationFrame(function () { self.dirty = false; self._render(); }); };

  P._render = function () {
    var ctx = this.ctx, v = this.view, dpr = this.dpr, T = this.T, info = this.info;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = '#05070a'; ctx.fillRect(0, 0, this.w, this.h);
    ctx.imageSmoothingEnabled = v.s < 1.5; ctx.imageSmoothingQuality = 'high';
    var z = this._level(), f = Math.pow(2, z), lv = info.levels[z];
    var tl = this.toImg(0, 0), br = this.toImg(this.w, this.h);
    var x0 = Math.max(0, Math.floor(tl[0] / f / T)), y0 = Math.max(0, Math.floor(tl[1] / f / T));
    var x1 = Math.min(Math.ceil(lv.width / T) - 1, Math.floor(br[0] / f / T)), y1 = Math.min(Math.ceil(lv.height / T) - 1, Math.floor(br[1] / f / T));
    var need = [], cxT = v.cx / f / T, cyT = v.cy / f / T;
    // backdrop: coarsest level first so holes never show black while tiles load
    if (z < info.maxLevel) this._drawTiles(info.maxLevel, 0, 0, 0, 0, need, true);
    this._drawTiles(z, x0, y0, x1, y1, need, false);
    need.sort(function (a, b) { return (Math.abs(a.x - cxT) + Math.abs(a.y - cyT)) - (Math.abs(b.x - cxT) + Math.abs(b.y - cyT)); });
    this.pending = need; this._pump(); this._evict();
    this._drawCats(ctx);
    this._drawScale();
    this._readout();
    this._navUpdate();
  };

  P._drawTiles = function (z, x0, y0, x1, y1, need, backdrop) {
    var ctx = this.ctx, v = this.view, T = this.T, f = Math.pow(2, z), lv = this.info.levels[z], sx, sy;
    for (var y = y0; y <= y1; y++) for (var x = x0; x <= x1; x++) {
      var tw = Math.min(T, lv.width - x * T), th = Math.min(T, lv.height - y * T);
      var a = this.toScr(x * T * f, y * T * f), b = this.toScr((x * T + tw) * f, (y * T + th) * f);
      var dx = Math.floor(a[0]), dy = Math.floor(a[1]), dw = Math.ceil(b[0]) - dx, dh = Math.ceil(b[1]) - dy;
      var t = this._tile(z, x, y, true);
      if (t.state === 0) { if (!backdrop || z === this.info.maxLevel) need.push({ t: t, z: z, x: x, y: y }); }
      if (t.ok) { ctx.drawImage(t.img, 0, 0, tw, th, dx, dy, dw, dh); continue; }
      if (backdrop) continue;
      // fall back to the finest loaded ancestor
      for (var zz = z + 1; zz <= this.info.maxLevel; zz++) {
        var sh = zz - z, ax = x >> sh, ay = y >> sh, at = this._tile(zz, ax, ay, false);
        if (at && at.ok) {
          var k = Math.pow(2, sh), alv = this.info.levels[zz];
          var sxp = (x * T / k) - ax * T, syp = (y * T / k) - ay * T;
          var sw = Math.min(tw / k, alv.width - ax * T - sxp), shh = Math.min(th / k, alv.height - ay * T - syp);
          ctx.drawImage(at.img, sxp, syp, sw, shh, dx, dy, dw, dh); break;
        }
      }
    }
  };

  /* --- catalog overlay --- */
  P._drawCats = function (ctx) {
    var v = this.view, w = this.w, h = this.h, self = this;
    this.hits = [];
    Object.keys(this.cats).forEach(function (name) {
      var c = this.cats[name]; if (!c.on || !c.rows.length) return;
      ctx.lineWidth = 1.6; ctx.strokeStyle = c.svc.color; ctx.globalAlpha = 0.95;
      var ps = this.wcs.pixelScaleArcsec;
      for (var i = 0; i < c.rows.length; i++) {
        var o = c.rows[i], sx = (o.ix - v.cx) * v.s + w / 2, sy = (o.iy - v.cy) * v.s + h / 2;
        if (sx < -50 || sy < -50 || sx > w + 50 || sy > h + 50) continue;
        var r = Math.max(6, Math.min(400, o.size > 0 ? o.size / 2 / ps * v.s : 0));
        ctx.beginPath();
        if (c.svc.shape === 'circle') ctx.arc(sx, sy, r, 0, 6.2832); else ctx.rect(sx - r * 1.3, sy - r * 1.3, r * 2.6, r * 2.6);
        ctx.stroke();
        this.hits.push({ o: o, x: sx, y: sy, r: Math.max(r, 8), svc: c.svc });
      }
    }, this);
    ctx.globalAlpha = 1;
    if (this.pinned) { var q = this.pinned, p = this.toScr(q.ix, q.iy); ctx.strokeStyle = '#fff'; ctx.lineWidth = 1; ctx.beginPath(); ctx.arc(p[0], p[1], 14, 0, 6.2832); ctx.stroke(); this._place(this.popup, p[0], p[1]); }
  };
  P._place = function (e, x, y) { e.style.left = Math.min(this.w - e.offsetWidth - 6, Math.max(6, x + 16)) + 'px'; e.style.top = Math.min(this.h - e.offsetHeight - 30, Math.max(40, y + 10)) + 'px'; };

  P._queueCatalogs = function (delay) {
    var self = this; if (!this.wcs) return;
    clearTimeout(this._cq); this._cq = setTimeout(function () { Object.keys(self.cats).forEach(function (n) { if (self.cats[n].on) self._fetchCat(n); }); }, delay == null ? 450 : delay);
  };

  P._viewCone = function () {
    var c = this.imgToWorld(this.view.cx, this.view.cy), a = this.toImg(0, 0), b = this.toImg(this.w, this.h);
    var halfDiag = Math.hypot(Math.min(b[0], this.W) - Math.max(a[0], 0), Math.min(b[1], this.H) - Math.max(a[1], 0)) / 2 * this.wcs.pixelScaleArcsec / 3600;
    return { ra: c[0], dec: c[1], rad: halfDiag };
  };

  P._fetchCat = function (name) {
    var self = this, c = this.cats[name], svc = c.svc, vc = this._viewCone();
    if (c.q && angSep(c.q.ra, c.q.dec, vc.ra, vc.dec) + vc.rad <= c.q.rad * 0.999 && !c.q.err) return;   // already covered
    if (c.q && c.q.abort) c.q.abort.abort();
    var q = { ra: vc.ra, dec: vc.dec, rad: vc.rad * 1.3, abort: root.AbortController ? new AbortController() : null };
    c.q = q; this._status('Querying ' + svc.label + '…');
    this._tap(name, q, false).then(function (rows) {
      if (c.q !== q) return;
      var capped = rows.length > self.opts.maxRows; if (capped) rows = rows.slice(0, self.opts.maxRows);
      c.rows = []; rows.forEach(function (r) {
        var o = svc.row(r); if (!isFinite(o.ra) || !isFinite(o.dec)) return;
        var p = self.worldToImg(o.ra, o.dec); if (!p) return; o.ix = p[0]; o.iy = p[1];
        if (o.ix < -5 || o.iy < -5 || o.ix > self.W + 5 || o.iy > self.H + 5) return; c.rows.push(o);
      });
      self._status(svc.label + ': ' + c.rows.length + ' objects' + (capped ? ' (limit reached – zoom in for more)' : ''));
      self._draw();
    }).catch(function (e) {
      if (c.q !== q || (e && e.name === 'AbortError')) return;
      q.err = true; c.msg = svc.label + ' query failed: ' + e.message; self._catStatus();
    });
  };

  P._catStatus = function () {
    var m = []; for (var n in this.cats) if (this.cats[n].on && this.cats[n].msg) m.push(this.cats[n].msg);
    this._status(m.join('\n'));
  };

  P._tap = function (name, q, minimal) {
    var self = this, c = this.cats[name], svc = c.svc, max = this.opts.maxRows;
    var params = { REQUEST: 'doQuery', LANG: 'ADQL', FORMAT: 'csv', QUERY: svc.query(q.ra, q.dec, q.rad, max, minimal) };
    var extra = typeof svc.extra === 'function' ? svc.extra(max) : svc.extra; for (var k in extra) params[k] = extra[k];
    var body = new URLSearchParams(params).toString();
    function post(url) {
      return fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded' }, body: body, signal: q.abort && q.abort.signal })
        .then(function (r) { return r.text().then(function (t) { if (!r.ok) { var e = new Error('HTTP ' + r.status); e.http = r.status; e.body = t; throw e; } return t; }); });
    }
    function viaProxy() { return post(self.opts.catalogProxy + (self.opts.catalogProxy.indexOf('?') < 0 ? '?' : '&') + 'service=' + name); }
    function direct(i) {
      return post(svc.urls[i]).catch(function (e) {
        if (e.name === 'AbortError' || e.http === 400) throw e;
        if (i + 1 < svc.urls.length) return direct(i + 1);
        throw e;
      });
    }
    var go = (c.mode === 'proxy' && this.opts.catalogProxy) ? viaProxy() : direct(0).catch(function (e) {
      if (e.name === 'AbortError' || e.http === 400 || !self.opts.catalogProxy) {
        if (!(e.http) && e.name !== 'AbortError') e.message = 'server unreachable (CORS or network); set a catalogProxy';
        throw e;
      }
      c.mode = 'proxy'; return viaProxy();
    });
    return go.then(function (t) { return parseCSV(t); }, function (e) {
      if (e.http === 400 && !minimal) return self._tap(name, q, true);     // optional column rejected: retry minimal
      throw e;
    });
  };

  /* --- scale bar --- */
  P._drawScale = function () {
    if (!this.wcs) { this.scaleEl.style.display = 'none'; return; }
    this.scaleEl.style.display = 'flex';
    var arcsecPerScreen = this.wcs.pixelScaleArcsec / this.view.s, target = arcsecPerScreen * 110;
    var steps = [0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 30, 60, 120, 300, 600, 1200, 1800, 3600, 7200, 18000, 36000, 72000, 180000, 360000], best = steps[0];
    for (var i = 0; i < steps.length; i++) if (steps[i] <= target) best = steps[i];
    this.scaleBar.style.width = (best / arcsecPerScreen) + 'px';
    this.scaleTxt.textContent = best < 60 ? best + '″' : best < 3600 ? best / 60 + '′' : best / 3600 + '°';
  };

  /* --- cursor readout: sexagesimal AND decimal, pixel, FOV, magnification, arcsec per display pixel --- */
  function fmtScale(as) { return as >= 120 ? (as / 60).toFixed(2) + '′' : (as >= 10 ? as.toFixed(1) : as >= 1 ? as.toFixed(2) : as.toFixed(3)) + '″'; }
  P._readout = function () {
    if (!this.info) return;
    var cur = this.cursor, v = this.view, line1 = [], line2 = [];
    if (cur) {
      if (this.wcs) {
        var wd = this.imgToWorld(cur[0], cur[1]);
        var dra = wd[0].toFixed(6), ddec = (wd[1] >= 0 ? '+' : '') + wd[1].toFixed(6);
        this.cursorText = { deg: dra + ', ' + ddec };
        line1.push('RA ' + fmtRA(wd[0], 2) + '  Dec ' + fmtDec(wd[1], 1));
        line1.push('α ' + dra + '°  δ ' + ddec + '°');
      }
      line1.push('x,y ' + (Math.floor(cur[0]) + 1) + ', ' + (this.H - Math.floor(cur[1])));
    } else line1.push(this.wcs ? 'Move the cursor over the image' : 'No WCS in this image – pixel coordinates only');
    // v.s = display (CSS) pixels per image pixel
    line2.push('Zoom ×' + (v.s >= 10 ? v.s.toFixed(1) : v.s >= 1 ? v.s.toFixed(2) : v.s.toFixed(3)) + (v.s < 1 ? ' (1:' + (1 / v.s).toFixed(2) + ')' : ''));
    if (this.wcs) {
      line2.push(fmtScale(this.wcs.pixelScaleArcsec / v.s) + '/display px');
      line2.push('FOV ' + fmtFov(this.w / v.s * this.wcs.pixelScaleArcsec / 3600) + ' wide');
    }
    this.readout.textContent = line1.join('   |   ') + '\n' + line2.join('   |   ');
  };

  /* --- navigator: outline of the image + the visible rectangle (like euniverse' full-screen navigator) --- */
  P._navShown = function () {
    var m = this.opts.navigator;
    return m === 'always' || (m === 'fullscreen' && this.box.classList.contains('euz-fs'));
  };
  P._navUpdate = function () {
    var nav = this.nav, mode = this.opts.navigator;
    if (!this._navShown()) { nav.style.display = 'none'; return; }
    nav.style.display = 'block';
    var L = 100, k = L / Math.max(this.W, this.H), nw = Math.round(this.W * k), nh = Math.round(this.H * k);
    nav.style.width = nw + 'px'; nav.style.height = nh + 'px';
    var a = this.toImg(0, 0), b = this.toImg(this.w, this.h);
    var x0 = Math.max(0, a[0]) / this.W, y0 = Math.max(0, a[1]) / this.H, x1 = Math.min(this.W, b[0]) / this.W, y1 = Math.min(this.H, b[1]) / this.H;
    var st = this.navView.style;
    st.left = (x0 * 100) + '%'; st.top = (y0 * 100) + '%'; st.width = Math.max(0, x1 - x0) * 100 + '%'; st.height = Math.max(0, y1 - y0) * 100 + '%';
    if (mode === 'always') nav.classList.add('euz-on');
  };
  P._navPoke = function () {            // fade in on mouse movement, fade out 1.5 s after it stops (fullscreen mode)
    if (this.opts.navigator !== 'fullscreen' || !this._navShown()) return;
    var self = this; this.nav.classList.add('euz-on'); clearTimeout(this._navT);
    if (!this._navDrag) this._navT = setTimeout(function () { self.nav.classList.remove('euz-on'); }, 1500);
  };
  P._navBind = function () {
    var self = this, nav = this.nav;
    function go(e) {
      var r = nav.getBoundingClientRect();
      self.view.cx = Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)) * self.W;
      self.view.cy = Math.min(1, Math.max(0, (e.clientY - r.top) / r.height)) * self.H;
      self._clamp(); self._draw(); self._queueCatalogs();
    }
    nav.addEventListener('pointerdown', function (e) { e.stopPropagation(); nav.setPointerCapture(e.pointerId); self._navDrag = true; clearTimeout(self._navT); go(e); });
    nav.addEventListener('pointermove', function (e) { e.stopPropagation(); if (self._navDrag) go(e); });
    nav.addEventListener('pointerup', function (e) { self._navDrag = false; self._navPoke(); });
    nav.addEventListener('wheel', function (e) { e.stopPropagation(); }, { passive: true });
  };

  /* --- interaction --- */
  P._bind = function () {
    var self = this, cv = this.canvas, box = this.box, ptrs = new Map(), drag = null, pinch = null, moved = 0;
    function pos(e) { var r = cv.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; }
    cv.style.touchAction = 'none';
    cv.addEventListener('pointerdown', function (e) {
      cv.setPointerCapture(e.pointerId); ptrs.set(e.pointerId, pos(e)); moved = 0;
      if (ptrs.size === 1) drag = pos(e); else if (ptrs.size === 2) { var a = Array.from(ptrs.values()); pinch = { d: Math.hypot(a[0][0] - a[1][0], a[0][1] - a[1][1]) }; }
      box.classList.add('euz-grab');
    });
    cv.addEventListener('pointermove', function (e) {
      var p = pos(e); self.cursor = self.toImg(p[0], p[1]);
      if (self.cursor[0] < 0 || self.cursor[1] < 0 || self.cursor[0] >= self.W || self.cursor[1] >= self.H) self.cursor = null;
      if (ptrs.has(e.pointerId)) {
        ptrs.set(e.pointerId, p);
        if (ptrs.size === 1 && drag) { moved += Math.abs(p[0] - drag[0]) + Math.abs(p[1] - drag[1]); self.panBy(p[0] - drag[0], p[1] - drag[1]); drag = p; }
        else if (ptrs.size === 2 && pinch) {
          var a = Array.from(ptrs.values()), d = Math.hypot(a[0][0] - a[1][0], a[0][1] - a[1][1]);
          self.zoomBy(d / pinch.d, (a[0][0] + a[1][0]) / 2, (a[0][1] + a[1][1]) / 2); pinch.d = d; moved += 10;
        }
      } else self._hoverAt(p);
      self._readout(); self._navPoke();
    });
    function up(e) {
      var wasClick = moved < 4 && ptrs.size === 1; ptrs.delete(e.pointerId);
      if (ptrs.size < 2) pinch = null; drag = ptrs.size === 1 ? Array.from(ptrs.values())[0] : null;
      if (!ptrs.size) box.classList.remove('euz-grab');
      if (wasClick && e.type === 'pointerup') self._click(pos(e));
    }
    cv.addEventListener('pointerup', up); cv.addEventListener('pointercancel', up);
    cv.addEventListener('pointerleave', function () { self.cursor = null; self._readout(); self.tip.style.display = 'none'; });
    var wAcc = 0, wLock = 0, wLast = 0;
    cv.addEventListener('wheel', function (e) {
      e.preventDefault(); var p = pos(e), now = performance.now(), dy = e.deltaMode === 1 ? e.deltaY * 33 : e.deltaMode === 2 ? e.deltaY * 400 : e.deltaY;
      if (now - wLast > 250) wAcc = 0; wLast = now;           // new gesture
      wAcc += dy; self.cursor = self.toImg(p[0], p[1]);
      if (Math.abs(wAcc) >= 50 && now > wLock) { self.zoomStep(wAcc < 0 ? 1 : -1, p[0], p[1]); wAcc = 0; wLock = now + 160; }   // lock swallows trackpad inertia
      self._readout();
    }, { passive: false });
    cv.addEventListener('dblclick', function (e) { var p = pos(e); self.zoomStep(e.shiftKey ? -1 : 1, p[0], p[1]); });
    box.addEventListener('keydown', function (e) {
      var s = 80, m = { ArrowLeft: [s, 0], ArrowRight: [-s, 0], ArrowUp: [0, s], ArrowDown: [0, -s] }[e.key];
      if (m) { self.panBy(m[0], m[1]); e.preventDefault(); }
      else if (e.key === '+' || e.key === '=') self.zoomStep(1); else if (e.key === '-') self.zoomStep(-1);
      else if (e.key === '0' || e.key === 'Home') self.fit(); else if (e.key === 'Escape') self._unpin();
    });
    document.addEventListener('fullscreenchange', function () { box.classList.toggle('euz-fs', document.fullscreenElement === box); setTimeout(function () { self._resize(); self._navUpdate(); if (document.fullscreenElement === box) self._navPoke(); }, 50); });
    
  };

  P._hit = function (p) {
    var best = null, bd = 1e9; (this.hits || []).forEach(function (h) { var d = Math.hypot(h.x - p[0], h.y - p[1]); if (d <= h.r + 3 && d < bd) { bd = d; best = h; } }); return best;
  };
  P._hoverAt = function (p) {
    var h = this._hit(p), t = this.tip;
    if (!h) { t.style.display = 'none'; this.canvas.style.cursor = ''; return; }
    t.textContent = h.o.name + (h.o.type ? '  ·  ' + h.o.type : ''); t.style.display = 'block'; this.canvas.style.cursor = 'pointer'; this._place(t, p[0], p[1]);
  };
  P._click = function (p) {
    var h = this._hit(p); if (!h) { this._unpin(); return; }
    var o = h.o, pop = this.popup; pop.textContent = '';
    el('b', '', pop, o.name); el('div', '', pop, (h.svc.label) + (o.type ? ' · ' + o.type : '') + (o.z ? ' · z=' + o.z : ''));
    el('div', '', pop, fmtRA(o.ra, 2) + '  ' + fmtDec(o.dec, 1));
    var a = el('a', '', pop, 'Open in ' + h.svc.label + ' ↗'); a.href = h.svc.link(o); a.target = '_blank'; a.rel = 'noopener noreferrer';
    pop.style.display = 'block'; this.pinned = o; this.tip.style.display = 'none'; this._draw();
  };
  P._unpin = function () { this.pinned = null; this.popup.style.display = 'none'; this._draw(); };

  /* --------------------------------------------------------------- public */
  var CSS = '.euz{position:relative;overflow:hidden;background:#05070a;color:#e8eef5;font:13px/1.35 system-ui,sans-serif;border-radius:4px;outline:none;user-select:none;-webkit-user-select:none}' +
    '.euz-canvas{display:block;width:100%;height:100%;cursor:grab}.euz-grab .euz-canvas{cursor:grabbing}' +
    '.euz-toolbar{position:absolute;left:8px;top:8px;display:flex;flex-direction:column;gap:4px}' +
    '.euz-btn{width:30px;height:30px;border:1px solid #ffffff30;background:#0b1118cc;color:#e8eef5;border-radius:4px;font-size:16px;line-height:1;cursor:pointer;padding:0}.euz-btn:hover{background:#1b2735}' +
    '.euz-cats{position:absolute;right:8px;top:8px;display:flex;flex-direction:column;gap:2px;background:#0b1118cc;border:1px solid #ffffff30;border-radius:4px;padding:5px 8px}' +
    '.euz-cat{display:flex;align-items:center;gap:6px;cursor:pointer}.euz-cat input{margin:0}' +
    '.euz-sw{width:10px;height:10px;border:2px solid;display:inline-block}.euz-circle{border-radius:50%}' +
    '.euz-title{position:absolute;left:48px;top:10px;font-weight:600;text-shadow:0 1px 3px #000;pointer-events:none}' +
    '.euz-status{position:absolute;right:8px;top:80px;max-width:60%;white-space:pre-line;background:#0b1118cc;padding:2px 8px;border-radius:4px;display:none;font-size:12px}' +
    '.euz-readout{position:absolute;left:0;right:0;bottom:0;padding:4px 10px;background:#0b1118d9;font:12px/1.45 ui-monospace,Menlo,Consolas,monospace;cursor:pointer;white-space:pre;overflow:hidden;text-overflow:ellipsis}' +
    '.euz-scale{position:absolute;left:10px;bottom:48px;display:none;flex-direction:column;align-items:flex-start;gap:2px;font-size:12px;text-shadow:0 1px 3px #000;pointer-events:none}.euz-scalebar{height:0;border-bottom:2px solid #fff;border-left:2px solid #fff;border-right:2px solid #fff;box-sizing:border-box;height:7px}' +
    '.euz-nav{position:absolute;right:24px;bottom:58px;display:none;box-sizing:content-box;border:1px solid #ffffffb0;background:#00000040;opacity:0;transition:opacity .5s;pointer-events:none;cursor:move;z-index:2}.euz-nav.euz-on{opacity:1;transition-duration:.15s;pointer-events:auto}' +
    '.euz-navv{position:absolute;box-sizing:border-box;border:1px solid #fff;background:#ffffff33;pointer-events:none}' +
    '.euz-tip,.euz-popup{position:absolute;background:#0b1118f2;border:1px solid #ffffff40;border-radius:4px;padding:4px 8px;pointer-events:none;z-index:3;max-width:320px}.euz-popup{pointer-events:auto;user-select:text;padding:8px 10px}.euz-popup a{color:#6cc4ff}' +
    '.euz-loading:after{content:"Loading\\2026";position:absolute;inset:0;display:flex;align-items:center;justify-content:center;color:#8a97a6}';
  function ensureCSS() { if (!document.getElementById(CSS_ID)) { var s = document.createElement('style'); s.id = CSS_ID; s.textContent = CSS; document.head.appendChild(s); } }

  function create(elm, opts) { ensureCSS(); return new Viewer(elm, opts); }
  function autoInit() {
    Array.prototype.forEach.call(document.querySelectorAll('[data-euzoom]'), function (e) {
      if (e._euz) return; var d = e.dataset;
      e._euz = create(e, { src: d.src, height: d.height || '600px', catalogs: d.catalogs != null ? d.catalogs : 'simbad,ned', catalogProxy: d.proxy || undefined, proxyFirst: d.proxyFirst === '1', infoKey: d.info || undefined, navigator: d.navigator || undefined, title: d.title === 'none' ? false : d.title, maxRows: d.maxRows ? +d.maxRows : undefined });
    });
  }
  if (document.readyState !== 'loading') autoInit(); else document.addEventListener('DOMContentLoaded', autoInit);
  root.EuZoom = { create: create, init: autoInit, WCS: WCS, parseCSV: parseCSV, version: '0.1.0' };
})(typeof window !== 'undefined' ? window : globalThis);
