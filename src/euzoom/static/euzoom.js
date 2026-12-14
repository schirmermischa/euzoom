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
    return pad(h, 2) + ':' + pad(m, 2) + ':' + (s < 10 ? '0' : '') + s.toFixed(dp);
  }
  function fmtDec(deg, dp) {
    var sign = deg < 0 ? '−' : '+', s = Math.round(Math.abs(deg) * 3600 * Math.pow(10, dp)) / Math.pow(10, dp);
    var d = Math.floor(s / 3600); s -= d * 3600; var m = Math.floor(s / 60); s -= m * 60;
    return sign + pad(d, 2) + ':' + pad(m, 2) + ':' + (s < 10 ? '0' : '') + s.toFixed(dp);
  }
  function fmtFov(deg) {
    var as = deg * 3600;
    return as < 120 ? as.toFixed(1) + '″' : as < 7200 ? (as / 60).toFixed(1) + '′' : deg.toFixed(2) + '°';
  }

  /* ------------------------------------------------------------- catalogs */
  // Columns and labels follow euniverse. Everything is fetched in one query; an HTTP 400 (a column this
  // release lacks) falls back to the `minimal` column set.
  var SIMBAD_FIELDS = [
    ['main_id', 'Main identifier'], ['otype', 'Object type'], ['sp_type', 'Spectral type'], ['sp_bibcode', 'Spectral type reference'],
    ['rvz_redshift', 'Redshift'], ['rvz_radvel', 'Radial velocity (km/s)'], ['rvz_type', 'Redshift / velocity type'], ['rvz_bibcode', 'Redshift reference'],
    ['plx_value', 'Parallax (mas)'], ['plx_bibcode', 'Parallax reference'], ['pmra', 'Proper motion in RA (mas/yr)'], ['pmdec', 'Proper motion in Dec (mas/yr)'],
    ['pm_bibcode', 'Proper motion reference'], ['galdim_majaxis', 'Galaxy major axis (arcmin)'], ['galdim_minaxis', 'Galaxy minor axis (arcmin)'],
    ['galdim_angle', 'Galaxy position angle (deg)'], ['galdim_bibcode', 'Galaxy size reference'], ['coo_err_maj', 'Position error, major axis (mas)'],
    ['coo_err_min', 'Position error, minor axis (mas)'], ['coo_err_angle', 'Position error angle (deg)'], ['coo_bibcode', 'Position reference'],
    ['nbref', 'Number of references']];
  // NED redshift flag: 1 character technique + 2 characters method + 1 character quality (blank = secure, ? = uncertain), e.g. 'SLS' / 'SLS?'; the lookup service may give the technique's abbreviation (SPEC, PHOT ...)
  var Z_TECH = { S: 'spectroscopic', P: 'photometric', M: 'modelled', L: 'several techniques', I: 'inferred', U: 'technique unknown' };
  var Z_TECH_ABBR = { SPEC: 'spectroscopic', PHOT: 'photometric', MOD: 'modelled', MULT: 'several techniques', INFD: 'inferred', UNK: 'technique unknown' };
  var Z_METH = { '1L': 'single spectral line', CO: 'continuum (Balmer / 4000 Å break)', FO: 'friends of friends', LE: 'lensing model', LS: 'multiple spectral lines', LU: 'assumed luminosity of a brightest cluster galaxy',
    MF: 'matched filter', ML: 'machine learning', MU: 'several methods', PA: 'PAH features', SE: 'spectral energy distribution', ST: 'statistical (e.g. average of N measurements)',
    SN: 'supernova expansion velocity', TO: 'tomography (lensing object)', UN: 'method unknown' };
  function zPlusMinus(z, u) {              // 'z \u00b1 u', the error rounded to the decimals of z (at one significant digit when that would give zero)
    var m = /^\s*[-+]?\d*\.(\d+)\s*$/.exec(String(z)), d = m ? m[1].length : 4, t = u.toFixed(Math.min(d, 20));
    if (!(+t) && u > 0) t = String(+u.toPrecision(1));
    return String(z).trim() + ' \u00b1 ' + t;
  }
  function zFlagText(f) {
    f = String(f || '').replace(/\s+$/, ''); if (!f) return '';
    var up = f.toUpperCase(); if (Z_TECH_ABBR[up]) return f + ' — ' + Z_TECH_ABBR[up];
    var m = /^([SPMLIU])([A-Z0-9]{2})([?]?)$/.exec(up); if (!m || !Z_METH[m[2]]) return f;
    return f + ' — ' + Z_TECH[m[1]] + ', ' + Z_METH[m[2]] + (m[3] ? ' (uncertain)' : ' (secure)');
  }
  var NED_FIELDS = [['prefname', 'Preferred name'], ['pretype', 'Object type'], ['z', 'Redshift'], ['zflag', 'Redshift quality flag'], ['n_crosref', 'Cross-references (n_crosref)']];
  var REF_PRIORITY = [['rvz_bibcode', 'redshift'], ['sp_bibcode', 'spectral type'], ['plx_bibcode', 'parallax'], ['pm_bibcode', 'proper motion'], ['galdim_bibcode', 'galaxy size'], ['coo_bibcode', 'position']];
  var NED_TYPES = {
    G: 'Galaxy', GGroup: 'Group of galaxies', GPair: 'Galaxy pair', GTrpl: 'Galaxy triplet', GClstr: 'Cluster of galaxies', PofG: 'Part of galaxy',
    QSO: 'Quasi-stellar object', Q_Lens: 'Lensed quasar', RadioS: 'Radio source', IrS: 'Infrared source', UvS: 'Ultraviolet source', UvES: 'UV-excess source',
    XrayS: 'X-ray source', GammaS: 'Gamma-ray source', VisS: 'Visual source', AbLS: 'Absorption-line system', EmLS: 'Emission-line source',
    SNR: 'Supernova remnant', SN: 'Supernova', HII: 'HII region', PN: 'Planetary nebula', MCld: 'Molecular cloud', '*': 'Star', '**': 'Double star',
    '!*': 'Galactic star', Other: 'Other'};
  var NED_LOOKUP_URL = 'https://ned.ipac.caltech.edu/srs/ObjectLookup';
  var SERVICES = {
    simbad: {
      label: 'SIMBAD', color: '#19d3ff', shape: 'circle', fields: SIMBAD_FIELDS, uncapped: true, maxRad: 0.5, maxRows: 1000000,       // small catalogue: always the full field
      urls: ['https://simbad.cds.unistra.fr/simbad/sim-tap/sync', 'https://simbad.harvard.edu/simbad/sim-tap/sync'],
      query: function (ra, dec, rad, max, minimal) {
        var cols = minimal ? 'main_id, ra, dec, otype, galdim_majaxis, oid' : SIMBAD_FIELDS.map(function (f) { return f[0]; }).concat(['ra', 'dec', 'oid']).join(', ');
        return 'SELECT TOP ' + (max + 1) + ' ' + cols + " FROM basic WHERE CONTAINS(POINT('ICRS', ra, dec), CIRCLE('ICRS', " +
          ra.toFixed(8) + ', ' + dec.toFixed(8) + ', ' + rad.toFixed(8) + ')) = 1 AND ra IS NOT NULL AND dec IS NOT NULL';
      },
      extra: function (max) { return { MAXREC: max + 1 }; },
      row: function (r) { return { name: r.main_id, ra: +r.ra, dec: +r.dec, type: r.otype, z: r.rvz_redshift, oid: r.oid, size: r.galdim_majaxis ? +r.galdim_majaxis * 60 : 0, f: r }; },
      ref: function (o) { for (var i = 0; i < REF_PRIORITY.length; i++) { var v = (o.f[REF_PRIORITY[i][0]] || '').trim(); if (v) return [v, REF_PRIORITY[i][1]]; } return null; },
      link: function (o) { return 'https://simbad.cds.unistra.fr/simbad/sim-id?Ident=' + encodeURIComponent(o.name); }
    },
    ned: {
      label: 'NED', color: '#ffb020', shape: 'square', fields: NED_FIELDS, maxRad: 0.5,       // cone radius limit in degrees (the relays refuse larger cones)
     
      urls: ['https://ned.ipac.caltech.edu/tap/sync'],
      // every column used in ORDER BY must also be selected (NED answers HTTP 400 otherwise); `minimal` is the 400 fallback
      query: function (ra, dec, rad, max, minimal) {
        return 'SELECT ' + (minimal ? 'prefname, ra, dec' : 'prefname, ra, dec, z, pretype, zflag, n_crosref') + ' FROM objdir ' +
          "WHERE CONTAINS(POINT('J2000', ra, dec), CIRCLE('J2000', " + ra.toFixed(8) + ', ' + dec.toFixed(8) + ', ' +
          rad.toFixed(8) + ')) = 1' + (minimal ? '' : ' ORDER BY n_crosref DESC');
      },
      extra: function (max) { return { MAXREC: max + 1 }; },
      row: function (r) { return { name: r.prefname, ra: +r.ra, dec: +r.dec, type: r.pretype, z: r.z, size: 0, f: r }; },
      ref: null,    // NED's object directory carries no per-object bibcode (see the details dialog)
      link: function (o) { return 'https://ned.ipac.caltech.edu/byname?objname=' + encodeURIComponent(o.name); }
    }
  };
  // Euclid MER object catalogues from the ESA Euclid Science Archive (public TAP, anonymous). DR1 splits them into several tables
  // (dr1.mer_catalogue_wide_survey, ..._deep_survey, ..._wide_mode, ..._deep_mode, ..._deep_visits); by default the wide and deep
  // survey tables are both queried and merged. data-euclid-table takes a comma-separated list. (dr1.mer_final_catalogue is a table of
  // data products, not of sources.) Column names are looked up once per table in TAP_SCHEMA.columns and aliased to
  // object_id / right_ascension / declination.
  // MER fluxes are in microjansky: m_AB = 23.9 - 2.5 log10(flux / uJy). Non-positive fluxes have no magnitude.
  var EUCLID_BANDS = [['vis', 'VIS'], ['y', 'Y'], ['j', 'J'], ['h', 'H']];
  function abMag(f) { f = parseFloat(f); return f > 0 && isFinite(f) ? 23.9 - 2.5 * Math.log10(f) : NaN; }
  function magText(f) { var m = abMag(f); return isFinite(m) ? m.toFixed(2) : '\u2013'; }
  function magFlux(f) { var m = abMag(f); return isFinite(m) ? m.toFixed(3) + ' (' + parseFloat(f).toPrecision(4) + ' \u00b5Jy)' : 'no valid flux (' + f + ' \u00b5Jy)'; }
  // Spectroscopic redshifts (SPE) are switched off: all code is kept, set to true to bring them back (query, dialog, table, marker label)
  var EUCLID_SPECTRO = false;
  // labels: {x} is shown as a subscript
  var EUCLID_FIELDS = [['object_id', 'Object ID']].concat(
    EUCLID_BANDS.map(function (b) { return ['flux_' + b[0] + '_2fwhm_aper', (b[0] === 'vis' ? 'I' : b[1]) + '{E}', magFlux]; }),
    [['phz_mode_1', 'Photo-z', function (v) { return zNum(v, 3); }]],
    EUCLID_SPECTRO ? [['spe_z', 'Spectro-z (best candidate)'], ['spe_z_err', 'Spectro-z error'], ['spe_z_prob', 'Spectro-z probability'], ['spe_rank', 'Spectro-z candidate rank']] : []);
  // redshift tables that go with each MER table (the archive's suffixes differ between MER, PHZ and SPE). Verified by joining on object_id:
  // wide_mode objects (tile 102140334) have their photo-z in phz_photo_z_deep_mode, not in phz_photo_z_wide.
  var EUCLID_Z = {
    'dr1.mer_catalogue_wide_survey': { phz: 'dr1.phz_photo_z_wide', spe: 'dr1.spectro_z_spe_galaxy_candidates_wide_survey' },
    'dr1.mer_catalogue_wide_mode':   { phz: 'dr1.phz_photo_z_deep_mode', spe: 'dr1.spectro_z_spe_galaxy_candidates_wide' },
    'dr1.mer_catalogue_deep_survey': { phz: 'dr1.phz_photo_z_deep_survey', spe: 'dr1.spectro_z_spe_galaxy_candidates_deep' },
    'dr1.mer_catalogue_deep_mode':   { phz: 'dr1.phz_photo_z_deep_mode', spe: 'dr1.spectro_z_spe_galaxy_candidates_deep' },
    'dr1.mer_catalogue_deep_visits': { phz: 'dr1.phz_photo_z_deep_visits', spe: 'dr1.spectro_z_spe_galaxy_candidates_deep_visits' }
  };
  function zNum(x, dp) { x = parseFloat(x); return isFinite(x) ? x.toFixed(dp) : '\u2013'; }
  function euclidTables(o) {
    var l = String((o && o.euclidTable) || 'dr1.mer_catalogue_wide_survey,dr1.mer_catalogue_deep_survey').split(',').map(function (t) { return t.replace(/[^\w.]/g, ''); }).filter(Boolean);
    return l.length ? l : ['dr1.mer_catalogue_wide_survey', 'dr1.mer_catalogue_deep_survey'];
  }
  SERVICES.euclid = {
    label: 'Euclid', color: '#ff5ad1', shape: 'diamond', fields: EUCLID_FIELDS, plain: true, coordsAt: 1, maxFovArcmin: 5, maxRad: 0.5, maxRows: 1000000, uncapped: true,
    urls: ['https://eas.esac.esa.int/tap-server/tap/sync'],
    tables: euclidTables,
    xcols: EUCLID_BANDS.map(function (b) { return { h: b[1], tip: b[1] + ' AB magnitude, 2 FWHM aperture (PSF-matched); \u2013 = no valid flux', get: function (o) { return magText(o.f['flux_' + b[0] + '_2fwhm_aper']); }, num: function (o) { var m = abMag(o.f['flux_' + b[0] + '_2fwhm_aper']); return isFinite(m) ? m : null; } }; }).concat([
      { h: 'z phot', tip: 'Photometric redshift: most likely value (highest peak of the PHZ redshift PDF, phz_mode_1)', get: function (o) { return zNum(o.f.phz_mode_1, 3); }, num: function (o) { var x = parseFloat(o.f.phz_mode_1); return isFinite(x) ? x : null; } }]).concat(!EUCLID_SPECTRO ? [] : [
      { h: 'z spec', tip: 'Spectroscopic redshift of the best-ranked SPE galaxy candidate (spe_z)', get: function (o) { return zNum(o.f.spe_z, 4); }, num: function (o) { var x = parseFloat(o.f.spe_z); return isFinite(x) ? x : null; } }]),
    // look up which of the usual column names this table has
    prepare: function (v, t) {
      v._euCols = v._euCols || {};
      if (v._euCols[t]) return Promise.resolve();
      return v._tapRaw('euclid', "SELECT TOP 2000 column_name FROM TAP_SCHEMA.columns WHERE table_name = '" + t + "'", {}, null).then(function (rows) {
        var have = {}; rows.forEach(function (r) { var n = r.column_name || ''; have[n.toLowerCase()] = n; });
        var pick = function (l) { for (var i = 0; i < l.length; i++) if (have[l[i]]) return have[l[i]]; return null; };
        var m = { n: rows.length, id: pick(['object_id', 'objectid', 'source_id']), ra: pick(['right_ascension', 'ra']), dec: pick(['declination', 'dec']),
                  prob: pick(['point_like_prob']), flux: pick(['flux_detection_total', 'flux_vis_psf']), band: {} };
        EUCLID_BANDS.forEach(function (b) { m.band[b[0]] = pick(['flux_' + b[0] + '_2fwhm_aper']); });
        if (m.n && (!m.ra || !m.dec)) throw new Error('table ' + t + ' has no RA/Dec columns I recognise; columns containing "ra"/"dec": ' +
          Object.keys(have).filter(function (k) { return /ra|dec/.test(k); }).slice(0, 15).join(', '));
        v._euCols[t] = m;
      }, function (e) { if (e.http) v._euCols[t] = { n: 0 }; else throw e; });     // no schema information: use the default names
    },
    query: function (ra, dec, rad, max, minimal, opts, v, t) {
      var m = (v && v._euCols && v._euCols[t]) || { n: 0 }, known = m.n > 0;
      var R = m.ra || 'right_ascension', D = m.dec || 'declination', cols = [(m.id || 'object_id') + ' AS object_id', R + ' AS right_ascension', D + ' AS declination'];
      var flux = known ? m.flux : 'flux_detection_total';
      if (!minimal) {
        if (known ? m.prob : true) cols.push((m.prob || 'point_like_prob') + ' AS point_like_prob');
        if (flux) cols.push(flux + ' AS flux_detection_total');
        EUCLID_BANDS.forEach(function (b) { var c = known ? m.band[b[0]] : 'flux_' + b[0] + '_2fwhm_aper'; if (c) cols.push(c + ' AS flux_' + b[0] + '_2fwhm_aper'); });
      }
      return 'SELECT TOP ' + (max + 1) + ' ' + cols.join(', ') + ' FROM ' + t +
        " WHERE 1=CONTAINS(POINT('ICRS', " + R + ', ' + D + "), CIRCLE('ICRS', " + ra.toFixed(8) + ', ' + dec.toFixed(8) + ', ' + rad.toFixed(8) + '))' +
        (!minimal && flux ? ' ORDER BY flux_detection_total DESC' : '');      // brightest first, in case the archive truncates anyway
    },
    // several tables: drop repeated object IDs, brightest first
    merge: function (parts) {
      var seen = {}, out = [];
      parts.forEach(function (rows) { rows.forEach(function (r) { var k = r.object_id; if (k !== undefined && k !== '' && seen[k]) return; seen[k] = true; out.push(r); }); });
      var f = function (r) { var x = parseFloat(r.flux_detection_total); return isFinite(x) ? x : -Infinity; };
      if (parts.length > 1) out.sort(function (a, b) { return f(b) - f(a); });
      return out;
    },
    extra: function (max) { return { MAXREC: max + 1 }; },     // the archive's default row limit is lower
    // photo-z and spectro-z come from other tables, joined on object_id inside the same cone; a failure there does not hide the objects
    enrich: function (v, q, t, rows) {
      var z = EUCLID_Z[t], c = v.cats.euclid;
      if (!z || !rows.length) return Promise.resolve(rows);
      var m = (v._euCols && v._euCols[t]) || {}, R = m.ra || 'right_ascension', D = m.dec || 'declination';
      var from = function (tab, a) { return ' FROM ' + tab + ' AS ' + a + ' JOIN ' + t + ' AS m ON ' + a + '.object_id = m.object_id'; };
      var where = " WHERE 1=CONTAINS(POINT('ICRS', m." + R + ', m.' + D + "), CIRCLE('ICRS', " + q.ra.toFixed(8) + ', ' + q.dec.toFixed(8) + ', ' + q.rad.toFixed(8) + '))';
      var run = function (sql, what) {
        return v._tapRaw('euclid', sql, {}, q.abort).catch(function (e) {
          if (e.name === 'AbortError') throw e;
          c.zwarn = (c.zwarn ? c.zwarn + '; ' : '') + what + ' unavailable (' + e.message.slice(-120) + ')'; return [];
        });
      };
      return Promise.all([
        run('SELECT TOP 1000000 p.object_id AS object_id, p.phz_mode_1 AS phz_mode_1' + from(z.phz, 'p') + where, 'photo-z'),
        EUCLID_SPECTRO ? run('SELECT TOP 1000000 s.object_id AS object_id, s.spe_z AS spe_z, s.spe_z_err AS spe_z_err, s.spe_z_prob AS spe_z_prob, s.spe_rank AS spe_rank' + from(z.spe, 's') + where, 'spectro-z') : Promise.resolve([])
      ]).then(function (res) {
        var ph = {}, sp = {};
        res[0].forEach(function (r) { ph[r.object_id] = r; });
        res[1].forEach(function (r) {            // best candidate: lowest rank, then highest probability
          var o = sp[r.object_id], rk = parseFloat(r.spe_rank), pr = parseFloat(r.spe_z_prob);
          if (!o || rk < o._rk || (rk === o._rk && pr > o._pr)) { r._rk = rk; r._pr = pr; sp[r.object_id] = r; }
        });
        rows.forEach(function (r) {
          var p = ph[r.object_id], s = sp[r.object_id];
          if (p) r.phz_mode_1 = p.phz_mode_1;
          if (s) { r.spe_z = s.spe_z; r.spe_z_err = s.spe_z_err; r.spe_z_prob = s.spe_z_prob; r.spe_rank = s.spe_rank; }
        });
        return rows;
      });
    },
    row: function (r) {
      var zs = EUCLID_SPECTRO ? parseFloat(r.spe_z) : NaN, zp = parseFloat(r.phz_mode_1);
      return { name: String(r.object_id), ra: +r.right_ascension, dec: +r.declination, type: '', size: 0, f: r,
               z: isFinite(zs) ? zs.toFixed(4) : isFinite(zp) ? zp.toFixed(3) : '', zlabel: isFinite(zs) ? 'z_spec' : 'z_phot' };
    },
    ref: null,
    link: null,
    // a 400 usually means this archive release names the table differently: list what it has
    diagnose: function (v) {
      return v._tapRaw('euclid', "SELECT TOP 30 table_name FROM TAP_SCHEMA.tables WHERE table_name LIKE '%mer%catalogue%'", {}, null).then(function (rows) {
        return rows.length ? ' | Tables like "mer\u2026catalogue" in this archive: ' + rows.map(function (r) { return r.table_name; }).join(', ') + ' (set data-euclid-table to the right one)' : '';
      }).catch(function () { return ''; });
    }
  };
  function adsUrl(b) { return 'https://ui.adsabs.harvard.edu/abs/' + encodeURIComponent(String(b).trim()) + '/abstract'; }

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
    this.opts = Object.assign({ height: '600px', catalogs: ['simbad', 'ned'], maxRows: 5000, maxZoom: 8, cacheTiles: 220, navigator: 'fade' }, o);
    if (typeof this.opts.catalogs === 'string') this.opts.catalogs = this.opts.catalogs.split(',').map(function (s) { return s.trim(); }).filter(Boolean);
    this.src = this.opts.src.replace(/\/?$/, '/');
    this.box = box; box.classList.add('euz'); box.style.height = this.opts.height; box.tabIndex = 0;
    this.canvas = el('canvas', 'euz-canvas', box);
    this.ctx = this.canvas.getContext('2d');
    this.cache = new Map(); this.inflight = 0; this.dirty = false;
    this._z = 10; this.cats = {}; this.pinned = null; this.pinnedSvc = null; this.hover = null; this.cursor = null; this.sexa = true;
    this.view = { cx: 0, cy: 0, s: 1 };
    this._ui();
    box.classList.add('euz-loading');
    var pre = this.opts.info || (this.opts.infoKey && root.EUZOOM_INFO && root.EUZOOM_INFO[this.opts.infoKey]);   // info.js: works from file://
    (pre ? Promise.resolve(pre) : fetch(this.src + 'info.json').then(function (r) { if (!r.ok) throw new Error('info.json: HTTP ' + r.status); return r.json(); }))
      .then(function (info) { self._init(info); })
      .catch(function (e) { box.classList.remove('euz-loading'); self._status('Cannot load ' + self.src + 'info.json (' + e.message + ')'); });
  }
  var P = Viewer.prototype;

  // muted version of a #rrggbb colour (lower saturation, medium lightness) for the checkboxes
  function soften(hex) {
    var r = parseInt(hex.slice(1, 3), 16) / 255, g = parseInt(hex.slice(3, 5), 16) / 255, b = parseInt(hex.slice(5, 7), 16) / 255;
    var mx = Math.max(r, g, b), mn = Math.min(r, g, b), h = 0, d = mx - mn;
    if (d) h = mx === r ? ((g - b) / d + (g < b ? 6 : 0)) : mx === g ? (b - r) / d + 2 : (r - g) / d + 4;
    return 'hsl(' + Math.round(h * 60) + ',34%,56%)';
  }
  P._ui = function () {
    var self = this, box = this.box;
    var tb = el('div', 'euz-toolbar', box);
    function btn(label, title, fn) { var b = el('button', 'euz-btn', tb, label); b.type = 'button'; b.title = title; b.setAttribute('aria-label', title); b.addEventListener('click', function (e) { e.stopPropagation(); fn(); box.focus(); }); return b; }
    btn('+', 'Zoom in', function () { self.zoomStep(1); });
    btn('\u25cb', 'Actual size (1 display pixel = 1 image pixel)', function () { self._animZoom(Math.min(self.opts.maxZoom, Math.max(1, self.fitScale()))); });
    btn('−', 'Zoom out', function () { self.zoomStep(-1); });
    btn('⤢', 'Fit image', function () { self.fit(); });
    this.fsBtn = btn('⛶', 'Fullscreen', function () { self.toggleFullscreen(); });
    if (!box.requestFullscreen) this.fsBtn.style.display = 'none';           // iPhone Safari has no element fullscreen
    this.tblBtn = btn('☷', 'Table of objects (SIMBAD / NED)', function () { self._openTable(); }); this.tblBtn.style.display = 'none';
    this.ovBtn = btn('\u25ce', 'Overlays: X-ray, sub-mm and radio maps that cover this field (from the CDS)', function () { self._ovToggle(); }); this.ovBtn.style.display = 'none';
    this.globeBtn = btn('\ud83c\udf10', 'Sky map: constellations and the DR1 tiling', function () { self._globeOpen(); }); this.globeBtn.style.display = 'none';
    this.side = el('div', 'euz-side', box);                  // magnifier above the catalogue selection, both the same width
    this.magWrap = el('div', 'euz-mag', this.side); this.magCv = el('canvas', '', this.magWrap); this.magCtx = this.magCv.getContext('2d');
    this.catBox = el('div', 'euz-cats', this.side);
    this.statusEl = el('div', 'euz-status', box);
    this.readout = el('div', 'euz-readout', box, 'Loading...');
    this.scaleEl = el('div', 'euz-scale', box); this.scaleBar = el('div', 'euz-scalebar', this.scaleEl); this.scaleTxt = el('span', '', this.scaleEl);
    this.nav = el('div', 'euz-nav', box); this.navView = el('div', 'euz-navv', this.nav);
    this.tip = el('div', 'euz-tip', box); this.tip.style.display = 'none';
  };

  P._init = function (info) {
    var self = this, box = this.box;
    this.info = info; this.W = info.width; this.H = info.height; this.T = info.tileSize; this.fmt = info.format;
    try { this.wcs = info.wcs ? WCS(info.wcs) : null; } catch (e) { this.wcs = null; this._status('WCS unusable: ' + e.message); }
    if (this.opts.title !== false) { var t = this.opts.title; if (t) el('div', 'euz-title', box, t); }
    if (this.wcs) {
      this.opts.catalogs.forEach(function (name) {
        var svc = SERVICES[name]; if (!svc) return;
        var lab = el('label', 'euz-cat', self.catBox), cb = el('input', '', lab); cb.type = 'checkbox';
        cb.className = 'euz-cb'; cb.style.setProperty('--c', soften(svc.color));          // checkbox in a muted shade of the catalogue colour
        el('span', '', lab, svc.label);
        self.cats[name] = { svc: svc, on: false, state: 'idle', rows: [], q: null, mode: (self.opts.catalogProxy && self.opts.proxyFirst) ? 'proxy' : 'direct', msg: '' };
        cb.addEventListener('change', function () { self.cats[name].on = cb.checked; if (!cb.checked && self.pinnedSvc === name) { self._unpin(); if (self._dd && self._dd.visible() && self._dd._svc === name) self._dd.close(); } if (!cb.checked) self._catStatus(); if (cb.checked) self._queueCatalogs(0); self._tableUpdate(name); self._draw(); });
      });
      if (Object.keys(this.cats).length) this.tblBtn.style.display = '';
      if (this.opts.skymap !== 'none') this.globeBtn.style.display = '';
      if (this.opts.overlays !== false) this._ovInit();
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
  // holding an arrow key: after a short delay the image glides at a steady speed (frame-rate independent, eased in) until the key is released
  var GLIDE_DELAY = 200, GLIDE_SPEED = 500;                                                           // ms before it starts, screen px per second
  P._glideKey = function (key, dir) {
    var self = this, h = this._held = this._held || {};
    if (!dir) { delete h[key]; if (!Object.keys(h).length) this._glideStop(); return; }
    h[key] = dir;
    clearTimeout(this._glT); this._glT = setTimeout(function () { if (Object.keys(h).length) self._glide(); }, GLIDE_DELAY);
  };
  P._glideStop = function () { this._held = {}; clearTimeout(this._glT); if (this._gl) root.cancelAnimationFrame(this._gl); this._gl = 0; };
  P._glide = function () {
    var self = this, t0 = root.performance.now(), last = t0;
    if (this._gl) return;
    function step(t) {
      var h = self._held || {}, dx = 0, dy = 0, k;
      for (k in h) { dx += h[k][0]; dy += h[k][1]; }
      if (!Object.keys(h).length) { self._gl = 0; return; }
      var dt = Math.min(0.05, (t - last) / 1000), n = Math.hypot(dx, dy), v = GLIDE_SPEED * Math.min(1, 0.25 + (t - t0) / 300);
      last = t;
      if (n) self.panBy(dx / n * v * dt, dy / n * v * dt);
      self._gl = root.requestAnimationFrame(step);
    }
    this._gl = root.requestAnimationFrame(step);
  };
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
    this._ovDraw(ctx);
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

  // magnifier: plain image at 4x the magnification of the main view (view.s * 4 display px per image px), centred on the cursor (no overlays)
  P._drawMag = function () {
    if (this._magQ || !this.info || !this.magCv) return; var self = this; this._magQ = true;
    requestAnimationFrame(function () { self._magQ = false; self._renderMag(); });
  };
  P._renderMag = function () {
    var cv = this.magCv, cs = Math.round(this.magWrap.clientWidth); if (!cs || !this.info) return;
    var dpr = this.dpr || 1, px = Math.round(cs * dpr);
    if (cv.width !== px) { cv.width = px; cv.height = px; }
    var ctx = this.magCtx, cur = this.cursor;
    var keep = { ctx: this.ctx, view: this.view, w: this.w, h: this.h };
    var T = this.T, info = this.info, need = [];
    try {
      this.ctx = ctx; this.w = cs; this.h = cs;
      this.view = { cx: cur ? cur[0] : this.W / 2, cy: cur ? cur[1] : this.H / 2, s: 4 * keep.view.s };
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.fillStyle = '#05070a'; ctx.fillRect(0, 0, cs, cs);
      if (cur) {
        ctx.imageSmoothingEnabled = this.view.s < 1.5; ctx.imageSmoothingQuality = 'high';
        var z = this._level(), f = Math.pow(2, z), lv = info.levels[z], tl = this.toImg(0, 0), br = this.toImg(cs, cs);
        var x0 = Math.max(0, Math.floor(tl[0] / f / T)), y0 = Math.max(0, Math.floor(tl[1] / f / T));
        var x1 = Math.min(Math.ceil(lv.width / T) - 1, Math.floor(br[0] / f / T)), y1 = Math.min(Math.ceil(lv.height / T) - 1, Math.floor(br[1] / f / T));
        if (z < info.maxLevel) this._drawTiles(info.maxLevel, 0, 0, 0, 0, need, true);
        this._drawTiles(z, x0, y0, x1, y1, need, false);
      }
    } finally { this.ctx = keep.ctx; this.view = keep.view; this.w = keep.w; this.h = keep.h; }
    if (need.length) { this.pending = (this.pending || []).concat(need); this._pump(); }
  };

  /* --- catalog overlay --- */
  P._drawCats = function (ctx) {
    var v = this.view, w = this.w, h = this.h, self = this;
    this.hits = [];
    Object.keys(this.cats).forEach(function (name) {
      var c = this.cats[name]; if (!c.on || !c.rows.length) return;
      ctx.lineWidth = 1; ctx.strokeStyle = c.svc.color; ctx.globalAlpha = 0.7;
      var ps = this.wcs.pixelScaleArcsec; 
      for (var i = 0; i < c.rows.length; i++) {
        var o = c.rows[i], sx = (o.ix - v.cx) * v.s + w / 2, sy = (o.iy - v.cy) * v.s + h / 2;
        if (sx < -50 || sy < -50 || sx > w + 50 || sy > h + 50) continue;
        var r = Math.max(6, Math.min(400, o.size > 0 ? o.size / 2 / ps * v.s : 0));
        ctx.beginPath();
        if (c.svc.shape === 'circle') { ctx.moveTo(sx + r, sy); ctx.arc(sx, sy, r, 0, 6.2832); }
        else if (c.svc.shape === 'diamond') { var d = r * 1.5; ctx.moveTo(sx, sy - d); ctx.lineTo(sx + d, sy); ctx.lineTo(sx, sy + d); ctx.lineTo(sx - d, sy); ctx.closePath(); }
        else ctx.rect(sx - r * 1.3, sy - r * 1.3, r * 2.6, r * 2.6);
        ctx.stroke();
        this.hits.push({ o: o, x: sx, y: sy, r: Math.max(r, 8), svc: c.svc, name: name });
      }
    }, this);
    ctx.globalAlpha = 1;
    if (this.pinned && this.cats[this.pinnedSvc] && this.cats[this.pinnedSvc].on) { var q = this.pinned, p = this.toScr(q.ix, q.iy); ctx.strokeStyle = '#fff'; ctx.lineWidth = 1; ctx.beginPath(); ctx.arc(p[0], p[1], 14, 0, 6.2832); ctx.stroke(); }
  };
  P._place = function (e, x, y) { e.style.left = Math.min(this.w - e.offsetWidth - 6, Math.max(6, x + 16)) + 'px'; e.style.top = Math.min(this.h - e.offsetHeight - 30, Math.max(40, y + 10)) + 'px'; };

  P._queueCatalogs = function (delay) {
    var self = this; if (!this.wcs) return;
    this._ovQueue();
    clearTimeout(this._cq); this._cq = setTimeout(function () {
      Object.keys(self.cats).forEach(function (n) { if (self.cats[n].on) self._fetchCat(n); });
      if (self._td && self._td.visible()) self._tableUpdate();
    }, delay == null ? 450 : delay);
  };

  // ---- Overlays: X-ray, sub-mm and radio maps (CDS HiPS) that cover the field ---------------------------------------------------------------------
  // The CDS MocServer lists the HiPS maps whose coverage includes the view; a ticked map is fetched as a grey PNG cutout from hips2fits (TAN, north up, covering the view)
  // and drawn as contours or in colour, placed through the image's own WCS. Nothing is requested until the button is used.
  var OV_GROUPS = [['xray', 'X-ray', '#3fd7ff', ['X-ray']], ['submm', 'Sub-mm / far-IR', '#ffd24a', ['Millimeter', 'Infrared']], ['radio', 'Radio', '#ff7a6a', ['Radio']]];
  var OV_SUBMM = /scuba|planck|\bact\b|\bspt\b|sub-?mm|alma|apex|atlasgal|laboca/i;
  var OV_RAMP = { xray: [[0, 0, 0, 0], [.35, 40, 30, 170], [.65, 200, 50, 130], [.85, 250, 160, 40], [1, 255, 250, 220]], submm: [[0, 0, 0, 0], [.4, 20, 110, 70], [.75, 170, 210, 50], [1, 255, 255, 200]], radio: [[0, 0, 0, 0], [.4, 150, 30, 30], [.75, 250, 130, 40], [1, 255, 240, 170]] };
  var OV_LEVELS = [70, 110, 150, 190];
  // Radio: Euclid sees the extragalactic sky, so only the surveys that matter there are listed (AGN, radio galaxies, cluster halos and relics): VLASS, LoTSS, RACS, FIRST, NVSS, TGSS, WENSS, SUMSS.
  var OV_RADIO = /VLASS|LoTSS|RACS|(^|[\/_-])FIRST([\/_-]|$)|NVSS|TGSS|WENSS|SUMSS/i;
  // X-ray: Swift/BAT (about 20' PSF) and MAXI GSC (about 1.5 deg) are far too coarse, although their HiPS pixels are small.
  var OV_XRAY_SKIP = /BAT|MAXI/i;
  var OV_SKIP = /herschel|spire|pacs/i;      // Herschel (PACS, SPIRE, colour composite): patchy pointed coverage, not worth listing
  function ovGroup(rec) {
    var rg = [].concat(rec.obs_regime || []).join(' '), tx = (rec.ID || '') + ' ' + (rec.obs_title || '');
    if (/x-?ray/i.test(rg)) return 'xray';
    if (/radio/i.test(rg)) return 'radio';
    if (/millimeter|submillimeter/i.test(rg)) return 'submm';
    if (/infrared/i.test(rg) && OV_SUBMM.test(tx)) return 'submm';
    return null;
  }
  function ovRamp(grp, v) {                                   // v 0..1 -> [r, g, b]
    var s = OV_RAMP[grp], i = 1; while (i < s.length - 1 && v > s[i][0]) i++;
    var a = s[i - 1], b = s[i], f = Math.min(1, Math.max(0, (v - a[0]) / (b[0] - a[0])));
    return [a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f, a[3] + (b[3] - a[3]) * f];
  }
  function ovSegments(g, W, H, lv, out) {                     // marching squares on a W x H grid (pixel centres at i + 0.5): flat [x1, y1, x2, y2, ...]
    for (var j = 0; j < H - 1; j++) for (var i = 0; i < W - 1; i++) {
      var a = g[j * W + i], b = g[j * W + i + 1], c = g[(j + 1) * W + i + 1], d = g[(j + 1) * W + i];
      var k = (a >= lv ? 1 : 0) | (b >= lv ? 2 : 0) | (c >= lv ? 4 : 0) | (d >= lv ? 8 : 0);
      if (k === 0 || k === 15) continue;
      var T = [i + 0.5 + (lv - a) / (b - a), j + 0.5], R = [i + 1.5, j + 0.5 + (lv - b) / (c - b)], B = [i + 0.5 + (lv - d) / (c - d), j + 1.5], L = [i + 0.5, j + 0.5 + (lv - a) / (d - a)];
      var pr = { 1: [L, T], 2: [T, R], 3: [L, R], 4: [R, B], 5: [L, T, R, B], 6: [T, B], 7: [L, B], 8: [L, B], 9: [T, B], 10: [T, R, L, B], 11: [R, B], 12: [L, R], 13: [T, R], 14: [L, T] }[k];
      for (var q = 0; q < pr.length; q += 2) out.push(pr[q][0], pr[q][1], pr[q + 1][0], pr[q + 1][1]);
    }
  }
  function ovBlur(g, W, H, r) {                               // two box-blur passes of radius r (separable)
    var t = new Float32Array(g.length), x, y, k, s, n;
    for (var pass = 0; pass < 2; pass++) {
      for (y = 0; y < H; y++) for (x = 0; x < W; x++) { s = 0; n = 0; for (k = -r; k <= r; k++) if (x + k >= 0 && x + k < W) { s += g[y * W + x + k]; n++; } t[y * W + x] = s / n; }
      for (y = 0; y < H; y++) for (x = 0; x < W; x++) { s = 0; n = 0; for (k = -r; k <= r; k++) if (y + k >= 0 && y + k < H) { s += t[(y + k) * W + x]; n++; } g[y * W + x] = s / n; }
    }
  }
  P._ovInit = function () { this.ov = { on: false, q: null, recs: [], layers: {}, alpha: { xray: 1, submm: 1, radio: 1 }, touched: {}, fold: { xray: true, submm: true, radio: true }, pos: {}, probe: {}, msg: '', timer: null }; this.ovBtn.style.display = '';  var self = this; if (this.opts.overlaysPrefetch) setTimeout(function () { if (!self.ov.q) self._ovQuery(false); }, 1500); };
  P._ovToggle = function () {
    var self = this, o = this.ov; if (!o) return;
    if (!this.ovPanel) {
      var p = this.ovPanel = el('div', 'euz-ov', this.box), hd = this.ovHead = el('div', 'euz-ovh', p), top = el('div', 'euz-ovt1', hd);
      el('span', '', top, 'Overlays');
      var cl = el('button', 'euz-ovclr', top, 'Clear'); cl.type = 'button'; cl.title = 'Switch every overlay off';
      cl.addEventListener('click', function () { self._ovClear(); });
      var x = el('button', 'euz-dx', top, '✕'); x.type = 'button'; x.title = 'Close the menus (the overlays stay)'; x.setAttribute('aria-label', 'Close'); x.addEventListener('click', function () { self._ovToggle(); });
      this.ovMsg = el('div', 'euz-ovm', hd);
      this._ovCard(hd, top, 'head');
    }
    o.on = !o.on; this._ovShow(); this.ovBtn.classList.toggle('euz-act', o.on);
    if (o.on) { this._ovQuery(false); if (o.recs.length) { this._ovCount(); this._ovRender(); } else this._ovMsg(); } else this._draw();
  };
  P._ovShow = function () {                                       // the menus (cards) are shown or hidden together, wherever they were dragged to
    var on = this.ov.on; this.ovPanel.style.display = on ? '' : 'none';
    [].forEach.call(this.box.querySelectorAll('.euz-ovfloat'), function (c) { c.style.display = on ? '' : 'none'; });
  };
  P._ovClear = function () {
    var self = this, o = this.ov;
    Object.keys(o.layers).forEach(function (k) { var ly = o.layers[k]; if (!ly.on) return; ly.on = false; ly.tok++; self._ovLayerMsg(ly); if (ly.cbEl) ly.cbEl.checked = false; });
    this._draw();
  };
  // a card (menu) is dragged by its title bar; once moved it floats over the image and keeps its place when the list is rebuilt
  P._ovCard = function (card, grip, key) {
    var self = this, o = this.ov;
    ['wheel', 'mousedown', 'pointerdown', 'dblclick', 'contextmenu'].forEach(function (ev) { card.addEventListener(ev, function (e) { e.stopPropagation(); }); });
    card.style.touchAction = 'none';
    function place(x, y) { card.style.left = x + 'px'; card.style.top = y + 'px'; }
    function float() { if (card.parentNode !== self.box) self.box.appendChild(card); card.classList.add('euz-ovfloat'); }
    if (o.pos[key]) { float(); place(o.pos[key][0], o.pos[key][1]); }
    card.addEventListener('pointerdown', function (e) {                                       // the whole card is a handle, except its controls and the list
      if (e.button !== 0 || (e.target.closest && e.target.closest('input,select,label,.euz-ovl,button:not(.euz-ovtg)'))) return;
      var br = self.box.getBoundingClientRect(), cr = card.getBoundingClientRect(), dx = e.clientX - cr.left, dy = e.clientY - cr.top, x0 = e.clientX, y0 = e.clientY, moved = false, w = cr.width;
      function mv(ev) {
        if (!moved && Math.hypot(ev.clientX - x0, ev.clientY - y0) < 4) return;                 // a click on the title still folds the list
        if (!moved) { moved = true; float(); card.style.width = w + 'px'; }
        var x = Math.min(Math.max(0, br.width - w), Math.max(0, ev.clientX - br.left - dx)), y = Math.min(Math.max(0, br.height - 40), Math.max(0, ev.clientY - br.top - dy));
        place(x, y); o.pos[key] = [x, y];
      }
      function up() {
        document.removeEventListener('pointermove', mv); document.removeEventListener('pointerup', up); document.removeEventListener('pointercancel', up);
        if (moved) { var h = function (ev) { ev.stopPropagation(); ev.preventDefault(); }; card.addEventListener('click', h, true); setTimeout(function () { card.removeEventListener('click', h, true); }, 60); }      // no fold after a drag
      }
      document.addEventListener('pointermove', mv); document.addEventListener('pointerup', up); document.addEventListener('pointercancel', up);
    });
  };
  P._ovMsg = function (t) { if (t !== undefined) this.ov.msg = t; if (this.ovMsg) this.ovMsg.textContent = this.ov.msg; };
  P._ovQueue = function () {
    var self = this, o = this.ov; if (!o) return;
    var any = Object.keys(o.layers).some(function (k) { return o.layers[k].on; }); if (!o.on && !any) return;
    clearTimeout(o.timer); o.timer = setTimeout(function () { if (o.on) self._ovQuery(false); self._ovFetchAll(); }, 700);
  };
  // the list is for the whole image (not the current view), so panning and zooming never repeat the query
  P._ovQuery = function (force) {
    var self = this, o = this.ov, q = o.q;
    if (!force && q && !q.err) return;
    if (q && q.abort) q.abort.abort();
    var ce = this.imgToWorld(this.W / 2, this.H / 2), nq = { ra: ce[0], dec: ce[1], rad: Math.max(Math.hypot(this.W, this.H) / 2 * this.wcs.pixelScaleArcsec / 3600 * 1.02, 0.02), abort: root.AbortController ? new AbortController() : null };
    o.q = nq; this._ovMsg('Searching the CDS registry…');
    var base = this.opts.cdsMoc || 'https://alasky.cds.unistra.fr/MocServer/query';
    var regs = [].concat.apply([], OV_GROUPS.map(function (g) { return g[3]; }));
    Promise.all(regs.map(function (rg) {
      var url = base + '?RA=' + nq.ra.toFixed(5) + '&DEC=' + nq.dec.toFixed(5) + '&SR=' + nq.rad.toFixed(4) + '&dataproduct_type=image&hips_service_url=*&obs_regime=' + encodeURIComponent(rg) +
        '&fields=ID,obs_title,obs_regime,hips_pixel_scale,obs_description,hips_tile_format,moc_sky_fraction&fmt=json&get=record';
      return fetch(url, nq.abort ? { signal: nq.abort.signal } : undefined).then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); });
    })).then(function (arrs) {
      if (o.q !== nq) return;
      var seen = {}, recs = [], coarse = 0, minRes = self.opts.overlaysMinRes != null && isFinite(self.opts.overlaysMinRes) ? self.opts.overlaysMinRes : 5;
      [].concat.apply([], arrs).forEach(function (r) {
        var grp = ovGroup(r); if (!grp || !r.ID || seen[r.ID] || (grp === 'radio' && !OV_RADIO.test(r.ID)) || (grp === 'xray' && OV_XRAY_SKIP.test(r.ID + ' ' + (r.obs_title || ''))) || OV_SKIP.test(r.ID + ' ' + (r.obs_title || '')) || /exposure|\/exp(\/|$)|_exp\b/i.test(r.ID + ' ' + (r.obs_title || ''))) return;
        var fr = parseFloat([].concat(r.moc_sky_fraction === undefined ? '' : r.moc_sky_fraction)[0]);
        var ps0 = +[].concat(r.hips_pixel_scale || 0)[0] || 0;
        if (minRes > 0 && ps0 * 3600 / 60 * 2.5 > minRes) { seen[r.ID] = 1; coarse++; return; }   // beam ~ 2.5 HiPS pixels (the registry has no beam size): too coarse to be worth overlaying
        seen[r.ID] = 1; recs.push({ id: r.ID, title: [].concat(r.obs_title || r.ID)[0], grp: grp, ps: +[].concat(r.hips_pixel_scale || 0.002)[0] || 0.002, desc: String([].concat(r.obs_description || '')[0] || ''),
          rgb: !!r.hips_tile_format && !/fits/i.test([].concat(r.hips_tile_format).join(' ')), frac: isFinite(fr) ? fr : null });
      });
      o.recs = recs; o.coarse = coarse; self._ovProbeStart(); self._ovCount(); self._ovRender();
    }).catch(function (e) {
      if (o.q !== nq || (e && e.name === 'AbortError')) return;
      nq.err = true; self._ovMsg('CDS is not reachable (' + ((e && e.message) || e) + ')');
    });
  };
  // maps that cover a large part of the sky (eROSITA, ROSAT, Planck, NVSS, ...) are listed as they are; the others (pointed observations, small surveys) are listed only when a small
  // cutout of the whole image really holds data. At most three requests run at a time, each is a few kB; results are remembered for the session.
  var OV_WIDE = 0.98;      // only (nearly) all-sky maps are listed without a check: surveys covering 40-90 % of the sky can still miss the field
  function ovWide(r) { return r.frac !== null && r.frac >= OV_WIDE; }
  P._ovShown = function (r) { var o = this.ov, st = o.probe[r.id], ly = o.layers[r.id]; return ovWide(r) || st === 'yes' || !!(ly && ly.on); };
  P._ovCount = function () {
    var self = this, o = this.ov, n = o.recs.filter(function (r) { return self._ovShown(r); }).length, pend = o.recs.filter(function (r) { return !ovWide(r) && o.probe[r.id] === 'pending'; }).length;
    this._ovMsg(pend ? 'Checking ' + pend + ' more maps for data in this field… (' + n + ' listed)' : n ? n + ' maps cover this field' + (o.coarse ? ' (' + o.coarse + ' coarser than ' + (this.opts.overlaysMinRes != null && isFinite(this.opts.overlaysMinRes) ? this.opts.overlaysMinRes : 5) + '′ left out)' : '') : 'No maps found for this field');
  };
  P._ovProbeStart = function () {
    var self = this, o = this.ov, ce = this.imgToWorld(this.W / 2, this.H / 2), F = Math.hypot(this.W, this.H) * this.wcs.pixelScaleArcsec / 3600 * 1.05, todo = [], run = 0, tick = null;
    o.recs.forEach(function (r) {
      if (ovWide(r) || o.probe[r.id]) return;
      var key = 'euz-ovq|' + r.id + '|' + ce[0].toFixed(2) + ',' + ce[1].toFixed(2), v = null;
      try { v = root.sessionStorage.getItem(key); } catch (e) { v = null; }
      if (v === 'yes' || v === 'no') { o.probe[r.id] = v; return; }
      o.probe[r.id] = 'pending'; todo.push([r, key]);
    });
    function inside(f) {      // data inside the image itself, not just in the larger square that circumscribes the rotated image
      var g = ovGrey(f), C = { ra: ce[0], dec: ce[1], F: F, W: f.w, H: f.h }, i, j, pt;
      if (!g.nc) return false;
      for (j = 0; j < f.h; j++) for (i = 0; i < f.w; i++) if (g.cov[j * f.w + i]) { pt = self._ovToImg(C, i + 0.5, j + 0.5); if (pt && pt[0] >= 0 && pt[1] >= 0 && pt[0] <= self.W && pt[1] <= self.H) return true; }
      return false;
    }
    function later() { clearTimeout(tick); tick = setTimeout(function () { var a = document.activeElement; if (a && a.classList && a.classList.contains('euz-ovlv')) { later(); return; } self._ovCount(); self._ovRender(); }, 250); }
    function next() {
      while (run < 3 && todo.length) {
        (function (it) {
          var r = it[0], ps = { id: r.id, rgb: r.rgb, tok: 0, grp: r.grp }; run++;
          ovLoad(self, ps, 0, 32, 32, F, ce[0], ce[1]).then(function (f) {
            o.probe[r.id] = f && inside(f) ? 'yes' : 'no'; r.rgb = ps.rgb;
            try { root.sessionStorage.setItem(it[1], o.probe[r.id]); } catch (e) { /* storage off */ }
          }).catch(function () { o.probe[r.id] = 'err'; }).then(function () { run--; later(); next(); });
        })(todo.shift());
      }
    }
    if (todo.length) next();
  };
  // listing order: instrument families (finest pixels first), inside a family by energy / wavelength band
  function ovBand(t) { var m = /(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)\s*(kev|mev|gev|tev)/i.exec(t); return m ? +m[1] * { kev: 1, mev: 1e3, gev: 1e6, tev: 1e9 }[m[3].toLowerCase()] : null; }
  function ovFamily(t) { return t.replace(/\d+(?:\.\d+)?\s*-\s*\d+(?:\.\d+)?\s*(kev|mev|gev|tev)/i, '').replace(/[\s\-–]+$/, '').replace(/\s+/g, ' ').toLowerCase(); }
  function ovSort(rows) {
    var best = {}; rows.forEach(function (r) { var f = ovFamily(r.title); best[f] = Math.min(best[f] === undefined ? Infinity : best[f], r.ps); });
    return rows.slice().sort(function (a, b) {
      var fa = ovFamily(a.title), fb = ovFamily(b.title);
      if (fa !== fb) return best[fa] - best[fb] || (fa < fb ? -1 : 1);
      var ea = ovBand(a.title), eb = ovBand(b.title);
      return ea !== null && eb !== null && ea !== eb ? ea - eb : a.ps - b.ps || (a.title < b.title ? -1 : a.title > b.title ? 1 : a.id < b.id ? -1 : 1);
    });
  }
  P._ovRender = function () {
    var self = this, o = this.ov, P = this.ovPanel; if (!P) return;
    [].slice.call(this.box.querySelectorAll('.euz-ovp')).forEach(function (n) { n.parentNode.removeChild(n); });
    OV_GROUPS.forEach(function (G) {
      var rows = ovSort(o.recs.filter(function (r) { return r.grp === G[0] && self._ovShown(r); })); if (!rows.length) return;
      var sec = el('div', 'euz-ovp', P), hd = el('div', 'euz-ovg', sec), tg = el('button', 'euz-ovtg', hd), L = el('div', 'euz-ovl', sec);
      var gr = el('span', 'euz-ovgr', hd, '\u22ee\u22ee'); gr.title = 'Drag to move this menu'; hd.insertBefore(gr, tg);
      tg.type = 'button'; tg.style.color = G[2]; tg.title = 'Show or hide the list';
      var fold = function () { tg.textContent = (o.fold[G[0]] ? '▸ ' : '▾ ') + G[1] + ' (' + rows.length + ')'; L.style.display = o.fold[G[0]] ? 'none' : ''; };
      fold(); tg.addEventListener('click', function () { o.fold[G[0]] = !o.fold[G[0]]; fold(); });
      var sl = el('input', 'euz-ovsl', hd); sl.type = 'range'; sl.min = 0.1; sl.max = 1; sl.step = 0.05; sl.value = o.alpha[G[0]]; sl.dataset.group = G[0]; sl.title = 'Opacity of the ' + G[1] + ' maps';
      sl.addEventListener('input', function () { o.alpha[G[0]] = +sl.value; o.touched[G[0]] = true; self._draw(); });
      self._ovCard(sec, hd, G[0]);
      if (!o.on) sec.style.display = 'none';
      var dup = {}; rows.forEach(function (r) { dup[r.title] = (dup[r.title] || 0) + 1; });
      rows.forEach(function (r) {
        var ly = o.layers[r.id] || (o.layers[r.id] = { id: r.id, title: r.title, grp: r.grp, ps: r.ps, rgb: r.rgb, on: false, style: r.rgb ? 'colour' : 'contour', state: 'idle', cut: null, tok: 0, levels: null });
        var row = el('div', 'euz-ovr', L), lab = el('label', '', row), cb = el('input', 'euz-cb', lab); cb.type = 'checkbox'; cb.checked = ly.on; cb.dataset.ov = r.id; cb.style.setProperty('--c', G[2]); ly.cbEl = cb;
        var tx = el('span', '', lab, r.title); if (dup[r.title] > 1) el('small', 'euz-ovid', tx, ' · ' + r.id);                      // the same title twice: the identifier tells them apart
        tx.title = r.id + ' · pixel ' + (r.ps * 3600 >= 10 ? (r.ps * 3600).toFixed(0) : (r.ps * 3600).toFixed(1)) + '″' + (r.desc ? '\n' + r.desc.slice(0, 300) : '');
        var st = el('select', 'euz-ovs', row); [['contour', 'Contours'], ['colour', 'Colour']].forEach(function (x) { var op = el('option', '', st, x[1]); op.value = x[0]; });
        st.value = ly.style;
        var lv = el('input', 'euz-ovlv', row); lv.type = 'text'; lv.spellcheck = false; lv.placeholder = 'levels'; lv.title = 'Contour levels in the units of the map, e.g. 0.5, 1, 2, 4 (up to 8). Empty: automatic, fixed for the whole field.';
        var sm = el('span', 'euz-ovt', row); ly.stEl = sm; ly.selEl = st; ly.lvEl = lv; self._ovLayerMsg(ly); sm.addEventListener('click', function () { if (ly.on && ly.ovw) self._ovFlash(ly); });
        cb.addEventListener('change', function () {
          ly.on = cb.checked; self._ovLayerMsg(ly);
          if (ly.on && ly.rgb && !o.touched[G[0]]) { o.alpha[G[0]] = 0.4; sl.value = 0.4; }                                                 // a colour composite starts at 40 % like any colour map
          if (ly.on) self._ovFetch(ly); else { ly.tok++; if (ly.abort) ly.abort.abort(); self._draw(); }
        });
        st.addEventListener('change', function () {
          ly.style = st.value;
          if (!o.touched[G[0]]) { o.alpha[G[0]] = ly.style === 'colour' ? 0.4 : 1; sl.value = o.alpha[G[0]]; }                          // untouched slider: 100 % for contours, 40 % for a colour map
          self._ovLayerMsg(ly); self._draw();
        });
        lv.addEventListener('change', function () {
          var v = lv.value.split(/[\s,;]+/).filter(Boolean).map(Number).filter(function (x) { return isFinite(x); });
          ly.levels = v.length ? v.sort(function (a, b) { return a - b; }).filter(function (x, i, a) { return !i || x !== a[i - 1]; }).slice(0, 8) : null;
          if (ly.cut) { self._ovContours(ly, ly.cut); self._draw(); }
          self._ovLayerMsg(ly);
        });
        lv.addEventListener('keydown', function (e) { e.stopPropagation(); });
      });
    });
  };
  function fmtLv(v) { return String(parseFloat(v.toPrecision(3))); }
  P._ovLayerMsg = function (ly) {
    if (!ly.stEl) return;
    var t = '', w = ly.ovw;
    if (ly.on) {
      if (ly.state === 'loading') t = 'loading…';
      else if (ly.state === 'err') t = 'failed: ' + (ly.err || '');
      else if (w && w.frac === 0) t = 'no data in this field';
      else if (ly.state === 'ok') t = (w ? 'covers ' + (w.frac < 0.01 ? '<1' : Math.round(w.frac * 100)) + '% of the field' : '') + (ly.note ? (w ? ' · ' : '') + ly.note : '');
    }
    ly.stEl.textContent = t; ly.stEl.style.cursor = ly.on && w && w.frac ? 'pointer' : ''; ly.stEl.title = ly.on && w && w.frac ? 'Click to show where the data lie in the navigator' : '';
    var showSel = ly.on && !ly.rgb, showLv = showSel && ly.style === 'contour' && !!ly.cut && ly.state === 'ok';
    ly.selEl.style.display = showSel ? '' : 'none'; ly.selEl.value = ly.style;
    ly.lvEl.style.display = showLv ? '' : 'none';
    if (showLv) { var lv = ly.levels || ly.autoLev || []; if (document.activeElement !== ly.lvEl) ly.lvEl.value = lv.map(fmtLv).join(', '); ly.lvEl.classList.toggle('euz-ovauto', !ly.levels); }
  };
  P._ovReadout = function (wd) {
    var o = this.ov, out = [], self = this;
    Object.keys(o.layers).forEach(function (k) {
      var ly = o.layers[k]; if (!ly.on || ly.rgb || !ly.cut) return;
      var v = self._ovValueAt(ly, wd[0], wd[1]); out.push((ly.title.length > 22 ? ly.title.slice(0, 21) + '\u2026' : ly.title) + ': ' + (v === null ? '\u2013' : fmtLv(v)));
    });
    return out.join('   |   ');
  };
  P._ovFetchAll = function () { var self = this; Object.keys(this.ov.layers).forEach(function (k) { if (self.ov.layers[k].on) self._ovFetch(self.ov.layers[k]); }); };
  function fitsRead(buf) {                                      // minimal FITS image reader: header cards, then BITPIX 8/16/32/-32/-64 data (big endian), up to 3 planes
    var u8 = new Uint8Array(buf), hdr = {}, pos = 0, end = false, k, card, key, v;
    while (!end && pos + 2880 <= u8.length) {
      for (k = 0; k < 36; k++) {
        card = String.fromCharCode.apply(null, u8.subarray(pos + k * 80, pos + k * 80 + 80)); key = card.slice(0, 8).trim();
        if (key === 'END') { end = true; break; }
        if (card.charAt(8) === '=') { v = card.slice(10); v = v.charAt(0) === "'" ? v.replace(/^'([^']*)'.*$/, '$1').trim() : v.split('/')[0].trim(); hdr[key] = v === '' ? '' : isNaN(+v) ? v : +v; }
      }
      pos += 2880;
    }
    var bp = hdr.BITPIX, w = hdr.NAXIS1, h = hdr.NAXIS2, np = hdr.NAXIS > 2 ? hdr.NAXIS3 : 1;
    if (!end || !w || !h || [8, 16, 32, -32, -64].indexOf(bp) < 0) throw new Error('not a FITS image');
    var n = w * h * np, dv = new DataView(buf, pos), out = new Float32Array(n), bs = hdr.BSCALE === undefined ? 1 : hdr.BSCALE, bz = hdr.BZERO || 0, x;
    if (pos + n * Math.abs(bp) / 8 > buf.byteLength) throw new Error('truncated FITS');
    for (var i = 0; i < n; i++) {
      x = bp === -32 ? dv.getFloat32(i * 4) : bp === -64 ? dv.getFloat64(i * 8) : bp === 16 ? dv.getInt16(i * 2) : bp === 32 ? dv.getInt32(i * 4) : dv.getUint8(i);
      out[i] = bp > 0 && hdr.BLANK !== undefined && x === hdr.BLANK ? NaN : x * bs + bz;
    }
    return { w: w, h: h, np: np, data: out };
  }
  // colour (RGB) cutout as PNG -> the same structure as a FITS cutout (planes R, G, B; row 0 = south), plus the pixels themselves for drawing
  function pngRead(url) {
    return new Promise(function (res, rej) {
      var im = new Image(); im.crossOrigin = 'anonymous';
      im.onload = function () {
        try {
          var W = im.naturalWidth, H = im.naturalHeight, cv = document.createElement('canvas'); cv.width = W; cv.height = H; var x = cv.getContext('2d'); x.drawImage(im, 0, 0);
          var id = x.getImageData(0, 0, W, H), d = new Float32Array(3 * W * H), N = W * H, p, y, c;
          for (y = 0; y < H; y++) for (p = 0; p < W; p++) for (c = 0; c < 3; c++) d[c * N + (H - 1 - y) * W + p] = id.data[(y * W + p) * 4 + c];
          res({ w: W, h: H, np: 3, data: d, rgba: id });
        } catch (e) { rej(new Error('image blocked (no CORS)')); }
      };
      im.onerror = function () { rej(new Error('no cutout')); };
      im.src = url;
    });
  }
  // cutout -> val (top row first), coverage mask, the stretch (percentiles of the covered pixels, or the given one) and grey 0..255 (asinh)
  function ovGrey(f, st) {
    var W = f.w, H = f.h, N = W * H, val = new Float32Array(N), cov = new Uint8Array(N), nc = 0, i, p, y, x, s, m;
    for (y = 0; y < H; y++) for (x = 0; x < W; x++) {
      i = y * W + x; s = 0; m = 0;
      for (p = 0; p < f.np; p++) { var q = f.data[p * N + (H - 1 - y) * W + x]; if (q === q) { s += q; m++; } }
      if (m === f.np && (f.np === 1 || s !== 0)) { val[i] = s / f.np; cov[i] = 1; nc++; }                              // colour (RGB) maps carry no NaN: all black = no data
    }
    var lo = 0, hi = 0;
    if (st) { lo = st.lo; hi = st.hi; }
    else if (nc) {
      var vs = new Float32Array(nc), k = 0; for (i = 0; i < N; i++) if (cov[i]) vs[k++] = val[i];
      vs.sort(); lo = vs[Math.floor(0.02 * (nc - 1))]; hi = vs[Math.floor(0.997 * (nc - 1))]; if (hi <= lo) hi = vs[nc - 1];
    }
    var g = new Float32Array(N), flat = !(nc && hi > lo), an = Math.asinh(10);
    if (!flat) for (i = 0; i < N; i++) if (cov[i]) g[i] = 255 * Math.asinh(10 * Math.min(1, Math.max(0, (val[i] - lo) / (hi - lo)))) / an;
    return { val: val, g: g, cov: cov, nc: nc, flat: flat, lo: lo, hi: hi };
  }
  function ovUrl(self, id, W, H, F, ra, dec, fmt) {
    return (self.opts.cdsHips2fits || 'https://alasky.cds.unistra.fr/hips-image-services/hips2fits') + '?hips=' + encodeURIComponent(id) + '&width=' + W + '&height=' + H + '&fov=' + F.toFixed(6) +
      '&projection=TAN&coordsys=icrs&ra=' + ra.toFixed(6) + '&dec=' + dec.toFixed(6) + '&format=' + fmt;
  }
  // one cutout of a map: FITS (data values), or PNG for colour composites; a map whose FITS cutout fails is tried as a colour image
  function ovLoad(self, ly, tok, W, H, F, ra, dec) {
    var png = function () { return pngRead(ovUrl(self, ly.id, W, H, F, ra, dec, 'png')).then(function (f) { if (tok !== ly.tok) return null; ly.rgb = true; if (ly.stEl) { ly.style = 'colour'; } return f; }); };
    if (ly.rgb) return png();
    return fetch(ovUrl(self, ly.id, W, H, F, ra, dec, 'fits')).then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.arrayBuffer(); }).then(function (b) { return tok !== ly.tok ? null : fitsRead(b); })
      .catch(function (e) { if (tok !== ly.tok) return null; return png().catch(function () { throw e; }); });
  }
  // coverage of the whole image: a small cutout around its centre, large enough for the rotated rectangle; gives the fraction of the image with data, the mask for the navigator and the fixed stretch
  P._ovOverview = function (ly, tok) {
    var self = this, ce = this.imgToWorld(this.W / 2, this.H / 2), sc = this.wcs.pixelScaleArcsec / 3600, F = Math.hypot(this.W, this.H) * sc * 1.05, N = 128;
    return ovLoad(this, ly, tok, N, N, F, ce[0], ce[1]).then(function (f) {
      if (!f) return;
      var r = ovGrey(f), C = { ra: ce[0], dec: ce[1], F: F, W: f.w, H: f.h }, mk = document.createElement('canvas'); mk.width = f.w; mk.height = f.h;
      var x = mk.getContext('2d'), id = x.createImageData(f.w, f.h), hx = parseInt(OV_GROUPS.filter(function (G) { return G[0] === ly.grp; })[0][2].slice(1), 16), nin = 0, cin = 0, i, j, pt;
      for (j = 0; j < f.h; j++) for (i = 0; i < f.w; i++) {
        pt = self._ovToImg(C, i + 0.5, j + 0.5); if (!pt || pt[0] < 0 || pt[1] < 0 || pt[0] > self.W || pt[1] > self.H) continue;
        nin++; if (r.cov[j * f.w + i]) {
          cin++; var o = (j * f.w + i) * 4; id.data[o] = hx >> 16; id.data[o + 1] = (hx >> 8) & 255; id.data[o + 2] = hx & 255; id.data[o + 3] = 150;
        }
      }
      x.putImageData(id, 0, 0);
      ly.stretch = !ly.rgb && !r.flat ? { lo: r.lo, hi: r.hi } : null;                                                      // the same stretch and contour levels at every zoom
      ly.ovw = { mask: mk, W: f.w, H: f.h, frac: nin ? cin / nin : 0, corner: [self._ovToImg(C, 0, 0), self._ovToImg(C, f.w, 0), self._ovToImg(C, 0, f.h)] };
    });
  };
  P._ovFlash = function (ly) {                                  // 2 s: the part of the image that the map covers, drawn in the navigator
    var self = this, w = ly.ovw; if (!w || !w.frac || !w.corner[0] || !w.corner[1] || !w.corner[2]) return;
    this._navForce = true; this._navUpdate(); var nav = this.nav; nav.style.display = 'block'; nav.classList.add('euz-on');
    var nw = parseFloat(nav.style.width) || 75, nh = parseFloat(nav.style.height) || 75, d = 2, cv = this.navCov || (this.navCov = el('canvas', 'euz-navc', nav));
    cv.width = Math.round(nw * d); cv.height = Math.round(nh * d); var x = cv.getContext('2d'), k = cv.width / this.W, a = w.corner[0], b = w.corner[1], c = w.corner[2];
    x.setTransform(k * (b[0] - a[0]) / w.W, k * (b[1] - a[1]) / w.W, k * (c[0] - a[0]) / w.H, k * (c[1] - a[1]) / w.H, k * a[0], k * a[1]); x.imageSmoothingEnabled = false; x.drawImage(w.mask, 0, 0);
    cv.style.display = ''; clearTimeout(this._ovFT);
    this._ovFT = setTimeout(function () { self._navForce = false; cv.style.display = 'none'; if (self.opts.navigator !== 'always') nav.classList.remove('euz-on'); self._navUpdate(); }, 2000);
  };
  P._ovFetch = function (ly) {
    var self = this, vc = this._viewCone(), v = this.view, c = ly.cut;
    if (ly.ovw && ly.ovw.frac === 0) return;                                               // the map has nothing in this image
    var F = Math.max(this.w, this.h) / v.s * this.wcs.pixelScaleArcsec / 3600 * 1.25, ar = this.w / this.h;
    if (c && ly.state === 'ok') {                                                           // keep the cutout while it still covers the view at a useful resolution
      var half = c.F * Math.min(c.W, c.H) / Math.max(c.W, c.H) / 2;
      if (angSep(c.ra, c.dec, vc.ra, vc.dec) + vc.rad <= half * 0.98 && !(c.F > F * 2.4 && c.F / Math.max(c.W, c.H) > ly.ps * 1.2)) return;
    }
    var N = Math.min(640, Math.max(96, Math.round(F / ly.ps))), W = ar >= 1 ? N : Math.max(32, Math.round(N * ar)), H = ar >= 1 ? Math.max(32, Math.round(N / ar)) : N;
    var tok = ++ly.tok; ly.state = 'loading'; this._ovLayerMsg(ly);
    var first = !ly.ovw, pre = first ? this._ovOverview(ly, tok).catch(function () { }) : Promise.resolve();    // coverage of the image first (once); a failure there is not fatal
    pre.then(function () {
      if (tok !== ly.tok) return null;
      if (ly.ovw && ly.ovw.frac === 0) { ly.state = 'ok'; ly.cut = null; self._ovLayerMsg(ly); self._draw(); return null; }
      if (first && ly.ovw) self._ovFlash(ly);
      return ovLoad(self, ly, tok, W, H, F, vc.ra, vc.dec).then(function (f) {
        if (!f || tok !== ly.tok) return;
        self._ovBuild(ly, f, { ra: vc.ra, dec: vc.dec, F: F, W: f.w, H: f.h }); ly.state = 'ok'; self._ovLayerMsg(ly); self._draw();
      });
    }).catch(function (e) { if (tok !== ly.tok) return; ly.state = 'err'; ly.err = (e && e.message) || 'no cutout'; self._ovLayerMsg(ly); });
  };
  // cutout pixel (continuous, 0 = left / top edge) -> image pixel: TAN centred on the cutout, north up, east left
  P._ovToImg = function (c, i, j) {
    var s = c.F / Math.max(c.W, c.H) * D2R, xi = -(i - c.W / 2) * s, eta = -(j - c.H / 2) * s, d0 = c.dec * D2R, sd = Math.sin(d0), cd = Math.cos(d0);
    var ra = c.ra + Math.atan2(xi, cd - eta * sd) * R2D, dec = Math.atan2(sd + eta * cd, Math.hypot(cd - eta * sd, xi)) * R2D;
    return this.worldToImg((ra % 360 + 360) % 360, dec);
  };
  // sky position -> value of the map there (cutout pixel by the TAN projection of the cutout), or null
  P._ovValueAt = function (ly, ra, dec) {
    var c = ly.cut; if (!c || !c.val) return null;
    var d0 = c.dec * D2R, d = dec * D2R, da = (ra - c.ra) * D2R, D = Math.sin(d0) * Math.sin(d) + Math.cos(d0) * Math.cos(d) * Math.cos(da); if (D <= 0) return null;
    var xi = Math.cos(d) * Math.sin(da) / D, eta = (Math.cos(d0) * Math.sin(d) - Math.sin(d0) * Math.cos(d) * Math.cos(da)) / D, s = c.F / Math.max(c.W, c.H) * D2R;
    var i = Math.floor(c.W / 2 - xi / s), j = Math.floor(c.H / 2 - eta / s);
    if (i < 0 || j < 0 || i >= c.W || j >= c.H || !c.cov[j * c.W + i]) return null;
    return c.val[j * c.W + i];
  };
  P._ovBuild = function (ly, f, c) {
    var W = c.W, H = c.H, r = ovGrey(f, ly.stretch), g = r.g, N = W * H;
    c.contours = null; c.col = null; c.corner = null; c.val = r.val; c.cov = r.cov; c.lo = r.lo; c.hi = r.hi;
    ly.note = !r.nc ? 'no data in this view' : r.flat && !ly.rgb ? 'no signal in this view' : r.nc < 0.98 * N ? 'data in ' + Math.max(1, Math.round(100 * r.nc / N)) + '% of the view' : '';
    var col = document.createElement('canvas'); col.width = W; col.height = H; var cx = col.getContext('2d'), id = cx.createImageData(W, H), rgb, k;
    for (k = 0; k < N; k++) {
      if (f.rgba) { id.data[k * 4] = f.rgba.data[k * 4]; id.data[k * 4 + 1] = f.rgba.data[k * 4 + 1]; id.data[k * 4 + 2] = f.rgba.data[k * 4 + 2]; id.data[k * 4 + 3] = r.cov[k] ? 255 : 0; }          // the composite as it is, black = no data
      else { rgb = ovRamp(ly.grp, g[k] / 255); id.data[k * 4] = rgb[0]; id.data[k * 4 + 1] = rgb[1]; id.data[k * 4 + 2] = rgb[2]; id.data[k * 4 + 3] = r.cov[k] ? Math.round(255 * Math.pow(g[k] / 255, 0.8)) : 0; }
    }
    cx.putImageData(id, 0, 0); c.col = col;
    c.corner = [this._ovToImg(c, 0, 0), this._ovToImg(c, W, 0), this._ovToImg(c, 0, H)];
    ly.cut = c;
    if (!ly.rgb && r.nc && !r.flat) this._ovContours(ly, c);
    else c.contours = [new Float32Array(0), new Float32Array(0), new Float32Array(0), new Float32Array(0)];
  };
  // contours of the data values at fixed levels: the ones typed in, else the automatic ones (the stretch of the whole-field cutout at grey 70, 110, 150, 190), the same at every zoom
  P._ovContours = function (ly, c) {
    var self = this, W = c.W, H = c.H, an = Math.asinh(10), lo = c.lo, hi = c.hi, a = new Float32Array(W * H);
    var lev = ly.levels || OV_LEVELS.map(function (gv) { return lo + (hi - lo) * Math.sinh(an * gv / 255) / 10; });
    if (!ly.levels) ly.autoLev = lev;
    for (var k = 0; k < a.length; k++) a[k] = c.cov[k] ? c.val[k] : lo;                                                     // uncovered pixels: the lowest value, no contour along the edge of the coverage
    ovBlur(a, W, H, 2);
    c.contours = lev.map(function (lv) {
      var seg = []; ovSegments(a, W, H, lv, seg); var out = new Float32Array(seg.length);
      for (var q = 0; q < seg.length; q += 2) { var p = self._ovToImg(c, seg[q], seg[q + 1]); out[q] = p ? p[0] : NaN; out[q + 1] = p ? p[1] : NaN; }
      return out;
    });
    this._ovLayerMsg(ly);
  };
  P._ovDraw = function (ctx) {
    var o = this.ov; if (!o) return;                                    // the overlays stay when the menus are closed
    var dpr = this.dpr, self = this;
    OV_GROUPS.slice().reverse().forEach(function (G) {
      Object.keys(o.layers).forEach(function (k) {
        var ly = o.layers[k], c = ly.cut; if (!ly.on || ly.grp !== G[0] || !c || ly.state === 'err') return;
        ctx.save();
        if (ly.style === 'colour' || !c.contours) {
          var q = c.corner; if (q[0] && q[1] && q[2]) {
            var a = self.toScr(q[0][0], q[0][1]), b = self.toScr(q[1][0], q[1][1]), d = self.toScr(q[2][0], q[2][1]);
            ctx.globalAlpha = o.alpha[ly.grp]; ctx.imageSmoothingEnabled = true;
            ctx.setTransform(dpr * (b[0] - a[0]) / c.W, dpr * (b[1] - a[1]) / c.W, dpr * (d[0] - a[0]) / c.H, dpr * (d[1] - a[1]) / c.H, dpr * a[0], dpr * a[1]);
            ctx.drawImage(c.col, 0, 0);
          }
        } else {
          ctx.strokeStyle = G[2]; ctx.lineCap = 'round';
          c.contours.forEach(function (s, li) {
            ctx.globalAlpha = Math.min(1, o.alpha[ly.grp] * (0.72 + 0.09 * li)); ctx.lineWidth = 1.2 + 0.3 * li; ctx.beginPath();
            for (var q = 0; q < s.length; q += 4) {
              if (s[q] !== s[q] || s[q + 2] !== s[q + 2]) continue;
              var p1 = self.toScr(s[q], s[q + 1]), p2 = self.toScr(s[q + 2], s[q + 3]);
              ctx.moveTo(p1[0], p1[1]); ctx.lineTo(p2[0], p2[1]);
            }
            ctx.stroke();
          });
        }
        ctx.restore();
      });
    });
  };

  P._fovMin = function () {         // smaller side of the field of view, arcmin
    return Math.min(this.w, this.h) / this.view.s * this.wcs.pixelScaleArcsec / 60;
  };
  P._inView = function (o) { var v = this.view; return Math.abs(o.ix - v.cx) <= this.w / 2 / v.s && Math.abs(o.iy - v.cy) <= this.h / 2 / v.s; };
  P._visibleRows = function (c) { var self = this; return c.rows.filter(function (o) { return self._inView(o); }); };
  P._viewCone = function () {
    var c = this.imgToWorld(this.view.cx, this.view.cy), a = this.toImg(0, 0), b = this.toImg(this.w, this.h);
    var halfDiag = Math.hypot(Math.min(b[0], this.W) - Math.max(a[0], 0), Math.min(b[1], this.H) - Math.max(a[1], 0)) / 2 * this.wcs.pixelScaleArcsec / 3600;
    return { ra: c[0], dec: c[1], rad: halfDiag };
  };

  P._fetchCat = function (name) {
    var self = this, c = this.cats[name], svc = c.svc, vc = this._viewCone();
    if (svc.maxFovArcmin && this._fovMin() > svc.maxFovArcmin) {    // dense catalogue: download only when zoomed in; cached objects stay
      if (c.q && c.q.abort) c.q.abort.abort();
      c.q = null; c.state = 'zoom'; c.msg = svc.label + ': zoom in: loading objects when FOV < ' + svc.maxFovArcmin + '\u2032';
      this._catStatus(); this._tableUpdate(name); this._draw(); return;
    }
    var need = svc.maxRad ? Math.min(vc.rad, svc.maxRad / 1.3) : vc.rad, clipped = !!svc.maxRad && vc.rad * 1.3 > svc.maxRad;   // SIMBAD/NED: at most 0.5 deg around the centre
    if (c.q && angSep(c.q.ra, c.q.dec, vc.ra, vc.dec) + need <= c.q.rad * 0.999 && !c.q.err) return;   // already covered
    if (c.q && c.q.abort) c.q.abort.abort();
    var q = { ra: vc.ra, dec: vc.dec, rad: svc.maxRad ? Math.min(vc.rad * 1.3, svc.maxRad) : vc.rad * 1.3, abort: root.AbortController ? new AbortController() : null };
    c.q = q; c.zwarn = ''; c.state = 'querying'; c.msg = svc.label + ': querying…'; this._catStatus(); this._tableUpdate(name);
    this._tap(name, q, false).then(function (rows) {
      if (c.q !== q) return;
      var lim = self._limit(svc), capped = rows.length > lim; if (capped) rows = rows.slice(0, lim);
      c.store = c.store || {};                              // objects accumulate while panning; new answers refresh known ones
      rows.forEach(function (r) {
        var o = svc.row(r); if (!isFinite(o.ra) || !isFinite(o.dec)) return;
        var p = self.worldToImg(o.ra, o.dec); if (!p) return; o.ix = p[0]; o.iy = p[1];
        if (o.ix < -5 || o.iy < -5 || o.ix > self.W + 5 || o.iy > self.H + 5) return; c.store[o.name] = o;
      });
      var keys = Object.keys(c.store), cap = 300000;
      if (keys.length > cap) {                               // memory bound: forget what is farthest from the view
        var vx = self.view.cx, vy = self.view.cy, d = function (k) { var o = c.store[k]; return (o.ix - vx) * (o.ix - vx) + (o.iy - vy) * (o.iy - vy); };
        keys.sort(function (x, y) { return d(x) - d(y); }); keys.slice(cap).forEach(function (k) { delete c.store[k]; }); keys = keys.slice(0, cap);
      }
      c.rows = keys.map(function (k) { return c.store[k]; });
      if (self.pinned && self.pinnedSvc === name) {        // keep the selection attached to the refreshed object
        var m = c.store[self.pinned.name]; if (m) self.pinned = m;
      }
      c.state = 'ready'; c.capped = capped;
      c.msg = svc.label + ': ' + c.rows.length + ' objects' + (capped ? ' (archive row limit reached, zoom in for more)' : '') + (clipped ? ' (central ' + svc.maxRad + '\u00b0 radius only, zoom in for the rest)' : '') + (c.zwarn ? ' \u2013 ' + c.zwarn : ''); self._catStatus();
      if (name === 'simbad') self._loadOtypes();
      self._tableUpdate(name); self._draw();
    }).catch(function (e) {
      if (c.q !== q || (e && e.name === 'AbortError')) return;
      q.err = true;
      var fail = function (extra) {
        if (c.q !== q) return;
        c.state = 'error'; c.err = e.message + extra; c.msg = svc.label + ' query failed: ' + c.err; self._catStatus(); self._tableUpdate(name);
      };
      if (svc.diagnose && e.http === 400) svc.diagnose(self).then(fail); else fail('');
    });
  };

  P._catStatus = function () {
    var m = []; for (var n in this.cats) if (this.cats[n].on && this.cats[n].msg) m.push(this.cats[n].msg);
    this._status(m.join('\n'));
  };

  function tidy(t) {   // server error text: strip markup; services echo the whole query first, so keep the end where the reason is
    t = t.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim();
    return t.length > 420 ? t.slice(0, 110) + ' \u2026 ' + t.slice(-300) : t;
  }
  // POST `body` to one of `urls` (direct) or to the same-origin proxy (`service=pservice`); remembers per catalog which works.
  P._request = function (name, urls, body, abort, pservice) {
    var self = this, c = this.cats[name] || { mode: 'direct' }, proxy = this.opts.catalogProxy;
    function post(url) {
      return fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded' }, body: body, signal: abort && abort.signal })
        .then(function (r) { return r.text().then(function (t) { if (!r.ok) { var e = new Error('HTTP ' + r.status + (t ? ': ' + tidy(t) : '')); e.http = r.status; e.body = t; throw e; } return t; }); });
    }
    function viaProxy() {
      return post(proxy + (proxy.indexOf('?') < 0 ? '?' : '&') + 'service=' + pservice).catch(function (e) {
        if (e.name !== 'AbortError' && (!e.http || e.http === 404 || e.http === 405)) e.message = 'no catalog proxy at ' + proxy + ' (open the page through "euzoom serve", or use the WordPress plugin)';
        throw e;
      });
    }
    function direct(i) {
      return post(urls[i]).catch(function (e) {
        if (e.name === 'AbortError' || e.http === 400) throw e;
        if (i + 1 < urls.length) return direct(i + 1);
        throw e;
      });
    }
    return (c.mode === 'proxy' && proxy) ? viaProxy() : direct(0).catch(function (e) {
      if (e.name === 'AbortError' || e.http === 400 || !proxy) {
        if (!(e.http) && e.name !== 'AbortError') e.message = 'server unreachable (CORS or network); set a catalogProxy';
        throw e;
      }
      c.mode = 'proxy'; return viaProxy();
    });
  };

  // ADQL text -> array of row objects (lower-cased column names)
  P._tapRaw = function (name, adql, extra, abort) {
    var params = { REQUEST: 'doQuery', LANG: 'ADQL', FORMAT: 'csv', QUERY: adql };
    for (var k in extra) params[k] = extra[k];
    return this._request(name, SERVICES[name].urls, new URLSearchParams(params).toString(), abort, name).then(parseCSV);
  };

  P._limit = function (svc) { return svc.uncapped ? svc.maxRows : svc.maxRows ? Math.min(svc.maxRows, this.opts.maxRows) : this.opts.maxRows; };
  P._tap = function (name, q, minimal) {
    var self = this, svc = SERVICES[name], max = this._limit(svc);
    var extra = typeof svc.extra === 'function' ? svc.extra(max) : svc.extra;
    var tables = svc.tables ? svc.tables(this.opts) : [null];
    function one(t, mini) {       // one table (or the only service endpoint)
      var ready = svc.prepare ? svc.prepare(self, t) : Promise.resolve();
      return ready.then(function () { return self._tapRaw(name, svc.query(q.ra, q.dec, q.rad, max, mini, self.opts, self, t), extra, q.abort); })
        .then(function (rows) { return svc.enrich ? svc.enrich(self, q, t, rows) : rows; }).catch(function (e) {
        if (e.http === 400 && !mini) return one(t, true);     // optional column rejected: retry with the minimal set
        if (t && e.name !== 'AbortError' && e.message.indexOf('[' + t + ']') < 0 && tables.length > 1) e.message = '[' + t + '] ' + e.message;
        throw e;
      });
    }
    return Promise.all(tables.map(function (t) { return one(t, !!minimal); })).then(function (parts) { return svc.merge ? svc.merge(parts) : parts[0]; });
  };

  P._nedLookup = function (name) {
    var body = 'json=' + encodeURIComponent(JSON.stringify({ name: { v: name }, aliases: { v: true } }));
    return this._request('ned', [NED_LOOKUP_URL], body, null, 'nedlookup').then(function (t) {
      var d; try { d = JSON.parse(t); } catch (e) { throw new Error('NED sent an unreadable answer'); }
      if (d.ResultCode !== 3) throw new Error("NED does not know the name '" + name + "'");
      return d;
    });
  };

  // SIMBAD object-type definitions (code -> [label, description]); cached 30 days in localStorage
  P._loadOtypes = function () {
    var self = this; if (this._otypes || this._otLoading || !this.cats.simbad) return;
    try { var s = JSON.parse(localStorage.getItem('euzoom.otypedef.v1') || 'null'); if (s && Date.now() - s.t < 30 * 864e5) { this._otypes = s.d; this._refreshTexts(); return; } } catch (e) { /* no storage */ }
    this._otLoading = true;
    this._tapRaw('simbad', 'SELECT otype, label, description FROM otypedef', {}, null).then(function (rows) {
      var m = {}; rows.forEach(function (r) { var ent = [r.label || '', r.description || '']; [r.otype, r.label].forEach(function (k) { if (k && !(k in m)) m[k] = ent; }); });
      self._otypes = m; try { localStorage.setItem('euzoom.otypedef.v1', JSON.stringify({ t: Date.now(), d: m })); } catch (e) { /* ignore */ }
      self._refreshTexts();
    }).catch(function () { self._otLoading = false; });
  };
  P._typeLabel = function (svcName, code) {
    if (!code) return '';
    if (svcName === 'ned') return NED_TYPES[code] || '';
    var e = this._otypes && this._otypes[code]; return e ? (e[1] || e[0]) : '';
  };

  /* --- details dialog and object table (modelled on euniverse) --- */
  function hmsColon(ra) { var t = Math.round(((ra % 360 + 360) % 360) / 15 * 360000), h = Math.floor(t / 360000) % 24, m = Math.floor(t % 360000 / 6000), s = (t % 6000) / 100; return pad(h, 2) + ':' + pad(m, 2) + ':' + (s < 10 ? '0' : '') + s.toFixed(2); }
  function dmsColon(dec) { var sg = dec < 0 ? '\u2212' : '+', t = Math.round(Math.abs(dec) * 360000), d = Math.floor(t / 360000), m = Math.floor(t % 360000 / 6000), s = (t % 6000) / 100; return sg + pad(d, 2) + ':' + pad(m, 2) + ':' + (s < 10 ? '0' : '') + s.toFixed(2); }
  P._coordFmt = function () { try { var v = localStorage.getItem('euzoom.coordfmt'); if (v === 'decimal' || v === 'sexagesimal') return v; } catch (e) { /* no storage */ } return this._fmtMem || 'sexagesimal'; };
  P._setCoordFmt = function (v) { this._fmtMem = v; try { localStorage.setItem('euzoom.coordfmt', v); } catch (e) { /* ignore */ } };
  P._coordText = function (o) {   // [ra, dec, ra tooltip, dec tooltip] in the chosen format
    var dec = o.dec.toFixed(6), sx = [hmsColon(o.ra), dmsColon(o.dec)], dc = [o.ra.toFixed(6), (o.dec >= 0 ? '+' : '') + dec.replace('-', '\u2212')];
    return this._coordFmt() === 'decimal' ? [dc[0], dc[1], sx[0], sx[1]] : [sx[0], sx[1], dc[0], dc[1]];
  };

  function makeDraggable(box, dlg, handle) {
    handle.addEventListener('pointerdown', function (e) {
      if (e.target.closest && e.target.closest('button')) return;
      var r = dlg.getBoundingClientRect(), b = box.getBoundingClientRect(), dx = e.clientX - r.left, dy = e.clientY - r.top;
      handle.setPointerCapture(e.pointerId);
      function mv(ev) { dlg.style.left = Math.max(0, Math.min(b.width - 60, ev.clientX - b.left - dx)) + 'px'; dlg.style.top = Math.max(0, Math.min(b.height - 30, ev.clientY - b.top - dy)) + 'px'; }
      function up() { handle.removeEventListener('pointermove', mv); handle.removeEventListener('pointerup', up); }
      handle.addEventListener('pointermove', mv); handle.addEventListener('pointerup', up); e.preventDefault();
    });
  }
  P._dialog = function (cls, title, w, h, left, top) {
    var self = this, d = el('div', 'euz-dlg ' + cls, this.box), hd = el('div', 'euz-dh', d), api = {};
    d.style.width = w + 'px'; d.style.height = h + 'px'; d.style.left = left + 'px'; d.style.top = top + 'px';
    api.root = d; api.title = el('span', 'euz-dt', hd, title);
    var x = el('button', 'euz-dx', hd, '✕'); x.type = 'button'; x.title = 'Close'; x.setAttribute('aria-label', 'Close');
    api.body = el('div', 'euz-db', d);
    api.close = function () { d.style.display = 'none'; self.box.focus(); };
    api.show = function () {
      var b = self.box.getBoundingClientRect(); d.style.display = 'flex'; d.style.zIndex = ++self._z;
      d.style.width = Math.min(parseInt(d.style.width, 10), b.width - 16) + 'px'; d.style.height = Math.min(parseInt(d.style.height, 10), b.height - 60) + 'px';
      d.style.left = Math.max(0, Math.min(parseInt(d.style.left, 10), b.width - d.offsetWidth)) + 'px'; d.style.top = Math.max(0, Math.min(parseInt(d.style.top, 10), b.height - 60)) + 'px';
    };
    api.visible = function () { return d.style.display === 'flex'; };
    x.addEventListener('click', function () { api.close(); });
    d.addEventListener('pointerdown', function () { d.style.zIndex = ++self._z; });
    ['wheel', 'dblclick'].forEach(function (ev) { d.addEventListener(ev, function (e) { e.stopPropagation(); }); });
    makeDraggable(this.box, d, hd);
    return api;
  };

  // ---- details dialog
  P._detailsDlg = function () {
    if (this._dd) return this._dd;
    var dd = this._dialog('euz-details', 'Object', 400, 520, 52, 44);
    dd.name = el('div', 'euz-dname', dd.body); dd.table = el('table', 'euz-props', dd.body);
    dd.aliasHead = el('div', 'euz-dsub', dd.body, 'Alternative names'); dd.alias = el('pre', 'euz-alias', dd.body);
    var self = this, close0 = dd.close;
    dd.close = function () { close0(); self._unpin(); };       // the selection ring goes with the dialog
    var foot = el('div', 'euz-dfoot', dd.root);
    dd.open = el('a', 'euz-dbtn', foot, 'Open'); dd.open.target = '_blank'; dd.open.rel = 'noopener noreferrer';
    var cl = el('button', 'euz-dbtn', foot, 'Close'); cl.type = 'button'; cl.addEventListener('click', function () { dd.close(); });
    dd.root.addEventListener('pointerup', function () { if (dd._fitH && Math.abs(dd.root.offsetHeight - dd._fitH) > 3) dd._manual = true; });
    return (this._dd = dd);
  };
  P._fillProps = function (dd) {
    dd.table.textContent = '';
    dd._rows.forEach(function (r) {
      var tr = el('tr', '', dd.table), th = el('th', '', tr), td = el('td', '', tr);
      var parts = String(r[0]).split(/\{(.)\}/);       // 'I{E}' -> italic I, normal subscript E
      parts.forEach(function (part, i) {
        if (i % 2) el('sub', '', th, part);
        else if (part) { if (i + 1 < parts.length) el('i', '', th, part); else th.appendChild(document.createTextNode(part)); }
      });
      if (r[2]) { var a = el('a', '', td, r[1]); a.href = adsUrl(r[1]); a.target = '_blank'; a.rel = 'noopener noreferrer'; a.title = 'Open the abstract in ADS'; } else td.textContent = r[1];
    });
  };
  P._fitDetails = function () {           // size the dialog to its content, unless the user resized it by hand
    var dd = this._dd; if (!dd || !dd.visible() || dd._manual) return;
    var r = dd.root, b = this.box.getBoundingClientRect(), chrome = r.offsetHeight - dd.body.clientHeight;
    var content = 0, cs = getComputedStyle(dd.body);
    Array.prototype.forEach.call(dd.body.children, function (c) { if (c.offsetParent !== null) content += c.offsetHeight + (parseFloat(getComputedStyle(c).marginBottom) || 0); });
    var h = Math.min(content + parseFloat(cs.paddingTop) + parseFloat(cs.paddingBottom) + chrome + 2, b.height - 60);
    r.style.height = Math.max(120, h) + 'px'; dd._fitH = r.offsetHeight;
  };
  P._showDetails = function (o, svcName) {
    var self = this, svc = SERVICES[svcName], dd = this._detailsDlg(), id = this._ddId = (this._ddId || 0) + 1;
    dd.title.textContent = svc.label + ': ' + o.name; dd.name.textContent = o.name; dd.name.style.display = svc.plain ? 'none' : '';       // for Euclid the ID is the first table row
    dd.open.style.display = svc.link ? '' : 'none'; if (svc.link) { dd.open.textContent = 'Open in ' + svc.label; dd.open.href = svc.link(o); }
    dd.aliasHead.style.display = dd.alias.style.display = svc.plain ? 'none' : '';
    var rows = [];                                                    // [label, value, isBibcode]
    svc.fields.forEach(function (f) {
      var v = (o.f[f[0]] || '').trim(); if (!v) return; if (f[2]) v = f[2](v);
      if (f[0] === 'otype' || f[0] === 'pretype') { var lab = self._typeLabel(svcName, v); if (lab && lab !== v) v = v + ' — ' + lab; }
      if (f[0] === 'zflag') v = zFlagText(v);
      rows.push([f[1], v, /_bibcode$/.test(f[0])]);
    });
    var ci = svc.coordsAt != null ? svc.coordsAt : 2;       // position of the coordinate rows
    rows.splice(Math.min(ci, rows.length), 0, ['RA', fmtRA(o.ra, 2) + '  ' + o.ra.toFixed(7), false]);
    rows.splice(Math.min(ci + 1, rows.length), 0, ['Dec', fmtDec(o.dec, 2) + '  ' + (o.dec >= 0 ? '+' : '') + o.dec.toFixed(7).replace('-', '\u2212'), false]);
    dd._rows = rows; dd._o = o; dd._svc = svcName; this._fillProps(dd);
    dd.aliasHead.textContent = 'Alternative names'; dd.alias.textContent = 'Loading …'; dd.show(); this._fitDetails();
    function done(names) {
      if (id !== self._ddId) return; var seen = {}, main = o.name.replace(/\s+/g, ' ').trim();
      names = names.map(function (n) { return String(n).replace(/\s+/g, ' ').trim(); }).filter(function (n) { if (!n || n === main || seen[n]) return false; return (seen[n] = true); });
      names.sort(function (a, b) { return a.toLowerCase() < b.toLowerCase() ? -1 : 1; });
      dd.aliasHead.textContent = 'Alternative names (' + names.length + ')'; dd.alias.textContent = names.length ? names.join('\n') : '(none listed)'; self._fitDetails();
    }
    function fail(e) { if (id !== self._ddId) return; dd.aliasHead.textContent = 'Alternative names'; dd.alias.textContent = 'Not available: ' + e.message; self._fitDetails(); }
    if (svc.plain) return;
    if (svcName === 'simbad') {
      var oid = parseInt(o.oid, 10);
      if (!oid) done([]); else this._tapRaw('simbad', 'SELECT id FROM ident WHERE oidref = ' + oid, {}, null).then(function (r) { done(r.map(function (x) { return x.id; })); }, fail);
    } else {
      this._nedLookup(o.name).then(function (d) {
        if (id !== self._ddId) return;
        var pref = d.Preferred || {}, red = pref.Redshift || {}, more = [];
        var zv = [red.Value, red.value, red.Redshift, red.z].filter(function (x) { return x !== undefined && x !== null && x !== '' && isFinite(parseFloat(x)); })[0], zr = null;
        dd._rows.forEach(function (r) { if (r[0] === 'Redshift') zr = r; });
        if (!zr && zv !== undefined) { zr = ['Redshift', String(parseFloat(zv)), false]; more.push(zr); }                    // the table row of an object can lack it
        var zu = parseFloat(red.Uncertainty);
        if (isFinite(zu) && zr) zr[1] = zPlusMinus(zr[1], zu);                                                               // one row: z \u00b1 error
        else if (isFinite(zu)) more.push(['Redshift uncertainty', String(zu), false]);
        if (red.QualityFlag && !dd._rows.some(function (r) { return r[0] === 'Redshift quality flag'; })) more.push(['Redshift quality', zFlagText(red.QualityFlag), false]);
        [[red.RefCode, 'Redshift reference'], [(pref.Position || {}).RefCode, 'Position reference'], [(pref.ObjType || {}).RefCode, 'Object type reference']].forEach(function (x) { if (x[0] && String(x[0]).trim()) more.push([x[1], String(x[0]).trim(), true]); });
        dd._rows = dd._rows.concat(more); self._fillProps(dd); self._fitDetails();
        done(d.Aliases || []);
      }, fail);
    }
  };

  // ---- table of objects, one tab per service
  var COLS = ['Name', 'Type', 'RA', 'Dec', 'Redshift', 'Reference'];
  P._tableDlg = function () {
    if (this._td) return this._td;
    var self = this, td = this._dialog('euz-table', 'Catalogue objects', 640, 380, Math.max(8, this.w - 660), 120), top = el('div', 'euz-ttop', td.body);
    el('span', 'euz-hint', top, 'Click a row to centre the view, double-click for the full record. Click a header to sort.');
    var vl = el('label', 'euz-fmt', top), vb = el('input', '', vl); vb.type = 'checkbox'; vb.checked = !!this._tblInView; el('span', '', vl, 'Only objects in FoV');
    vb.addEventListener('change', function () { self._tblInView = vb.checked; self._tableUpdate(); });
    var fm = el('span', 'euz-fmt', top); this._uid = this._uid || Math.random().toString(36).slice(2);
    [['decimal', 'DD.ddd'], ['sexagesimal', 'h:m:s']].forEach(function (f) {
      var l = el('label', '', fm), r = el('input', '', l); r.type = 'radio'; r.name = 'euz-fmt-' + self._uid; r.value = f[0]; r.checked = self._coordFmt() === f[0]; el('span', '', l, f[1]);
      r.addEventListener('change', function () { if (r.checked) { self._setCoordFmt(f[0]); self._tableUpdate(); } });
    });
    td.tabs = el('div', 'euz-tabs', td.body); td.pages = {};
    Object.keys(this.cats).forEach(function (name) {
      var page = { name: name, sort: { col: -1, dir: 1 }, list: [], shown: 0 };
      page.tab = el('button', 'euz-tab', td.tabs); page.tab.type = 'button'; page.tab.addEventListener('click', function () { self._selectTab(name); });
      page.wrap = el('div', 'euz-twrap', td.body); page.note = el('div', 'euz-note', page.wrap);
      page.table = el('table', 'euz-ot', page.wrap); var tr = el('tr', '', el('thead', '', page.table));
      page.cols = COLS.concat((SERVICES[name].xcols || []).map(function (x) { return x.h; }));
      page.ths = page.cols.map(function (c, i) { var th = el('th', '', tr, c); if (i >= COLS.length) th.title = SERVICES[name].xcols[i - COLS.length].tip || ''; if ((i === 5 && !SERVICES[name].ref) || ((i === 1 || i === 4) && SERVICES[name].plain)) th.style.display = 'none'; th.addEventListener('click', function () { self._sortPage(page, i); }); return th; });
      page.tbody = el('tbody', '', page.table);
      page.wrap.addEventListener('scroll', function () { if (page.wrap.scrollTop + page.wrap.clientHeight > page.wrap.scrollHeight - 160) self._moreRows(page, 300); });
      page.tbody.addEventListener('click', function (e) { var tr = e.target.closest && e.target.closest('tr'); if (!tr || e.target.closest('a')) return; self.selectObject(tr._o, name, { centre: true }); });
      page.tbody.addEventListener('dblclick', function (e) { var tr = e.target.closest && e.target.closest('tr'); if (tr) self.selectObject(tr._o, name, { centre: true, details: true }); });
      page.tbody.addEventListener('contextmenu', function (e) {
        var a = e.target.closest && e.target.closest('a[data-bib]'); if (!a) return; e.preventDefault();
        var b = a.dataset.bib, copy = function (t) { return function () { if (navigator.clipboard) navigator.clipboard.writeText(t).catch(function () {}); }; };
        self._menu([['Open in ADS', function () { root.open(adsUrl(b), '_blank', 'noopener'); }], ['Copy ADS link', copy(adsUrl(b))], ['Copy bibcode', copy(b)]], e.clientX, e.clientY);
      });
      td.pages[name] = page;
    });
    td.active = Object.keys(this.cats)[0];
    return (this._td = td);
  };
  P._menu = function (items, x, y) {
    var self = this, m = this._ctx || (this._ctx = el('div', 'euz-menu', this.box)), b = this.box.getBoundingClientRect();
    m.textContent = ''; items.forEach(function (it) { var d = el('div', 'euz-mi', m, it[0]); d.addEventListener('click', function () { m.style.display = 'none'; it[1](); }); });
    m.style.display = 'block'; m.style.zIndex = ++this._z + 5; m.style.left = Math.min(x - b.left, b.width - m.offsetWidth - 4) + 'px'; m.style.top = Math.min(y - b.top, b.height - m.offsetHeight - 4) + 'px';
    var off = function (e) { if (!m.contains(e.target)) { m.style.display = 'none'; document.removeEventListener('pointerdown', off, true); } };
    setTimeout(function () { document.addEventListener('pointerdown', off, true); }, 0);
  };
  // ---- sky globe: constellations + DR1 tiling (orthographic, east to the left, north up)
  var SKYMAP_URL = (function () { try { var s = document.currentScript && document.currentScript.src; return s ? s.replace(/[^\/]*$/, '') + 'skymap.json' : 'skymap.json'; } catch (e) { return 'skymap.json'; } })();
  // tile numbers of a mosaic (info.json "tiles", read from the TIFF metadata by the tiler): several -> the sky map outlines each of them, no single "this tile"; one -> that tile
  P._mosaicIds = function () { var t = this.info && this.info.tiles; return t && t.length ? t : null; };
  P._tileId = function () {
    var t = this._mosaicIds(); if (t) return t.length === 1 ? +t[0] : null;
    var m = /\d{9}/.exec(String(this.opts.title || '') + ' ' + this.src); return m ? +m[0] : null;
  };
  // the catalogue entries of the mosaic's tiles (all releases), looked up once: {ids: {id: 1}, found: [t, ...], missing: n} or null when this is not a mosaic or none of its tiles is in the sky map
  P._mosaic = function (g) {
    var ids = this._mosaicIds(); if (!ids || ids.length < 2 || !g.sky) return null;
    if (g.mos === undefined || g.mosFor !== ids) {
      var want = {}, found = [], got = {}; ids.forEach(function (i) { want[i] = 1; });
      Object.keys(g.sky.tiles).forEach(function (k) { g.sky.tiles[k].forEach(function (t) { if (want[t[0]] && !got[t[0]]) { got[t[0]] = 1; found.push(t); } }); });
      g.mosFor = ids; g.mos = found.length ? { ids: got, found: found, missing: ids.length - found.length } : null;
    }
    return g.mos;
  };
  P._globeDlg = function () {
    if (this._gd) return this._gd;
    var self = this, g = this._dialog('euz-globe', 'Sky map – DR1 tiling', 460, 660, 70, 40);
    g.cv = el('canvas', 'euz-gcv', g.body); g.info = el('div', 'euz-ginfo', g.body); g.ctx = g.cv.getContext('2d');
    g.st = { lam: 0, phi: 0, R: 100 }; g.rq = 0;
    g.par = el('div', 'euz-gpar', g.root); g.off = {};            // one checkbox per parent, filled when the data are loaded
    g.leg = el('div', 'euz-gleg', g.root);
    el('i', 'euz-gsw euz-go', el('span', '', g.leg), ''); g.leg.lastChild.appendChild(document.createTextNode(' this tile'));
    // layers: constellations, grid, stars, and the deep-sky groups (each can be switched on and off)
    g.layers = { con: true, grid: true, stars: true, mc: true, ecl: true, ebv: false, gal: false, gc: false, pn: false, cl: false, nb: false, hcg: false, arp: false, sz: false };
    g.togLb = {};
    g.tog = el('div', 'euz-gpar euz-gtog', g.root); g.root.insertBefore(g.tog, g.leg);
    function mkToggle(parent, L) {
      var lb = el('label', 'euz-gp', parent), cb = el('input', 'euz-cb', lb); cb.type = 'checkbox'; cb.checked = g.layers[L[0]]; cb.dataset.layer = L[0];
      cb.style.setProperty('--c', L[2]); el('span', '', lb, L[1]); g.togLb[L[0]] = lb; if (L[0] === 'sz') lb.style.display = 'none';       // these appear when the data file has them
      cb.addEventListener('change', function () { g.layers[L[0]] = cb.checked; if (cb.checked && g.sky && ['con', 'grid', 'stars', 'mc', 'ecl'].indexOf(L[0]) < 0) self._globeExtra(g); self._globeDraw();
        if (L[0] === 'ebv' && cb.checked && g.sky) self._globeExtra(g).then(function () { if (!g.ebvHave) self._globeNoEbv(g); });      // data come with skyextra.json
      });
    }
    [['con', 'Constellations', '#5b7da3'], ['grid', 'Grid', '#8fa3b8'], ['stars', 'Stars', '#e6e6dc'], ['gal', 'Galaxies', '#d08fd0'],
     ['gc', 'Globular clusters', '#3d8bff'], ['pn', 'Planetary nebulae', '#5fd0b0'], ['cl', 'Galaxy clusters', '#ff4040'], ['nb', 'Galactic nebulae', '#ffb347'], ['hcg', 'Hickson groups', '#ff8fb8'], ['arp', 'Arp galaxies', '#7bd88f'], ['sz', 'SZ / X-ray clusters', '#ff7a2e']].forEach(function (L) { mkToggle(g.tog, L); });
    g.maps = el('div', 'euz-gpar euz-gtog euz-gmaps', g.root); g.root.insertBefore(g.maps, g.leg); el('b', 'euz-gmh', g.maps, 'Maps');       // sky maps: shaded layers with a value at the cursor
    [['ecl', 'Zodi at L2', '#80a5e6'], ['ebv', 'E(B-V) Planck', '#e0783a']].forEach(function (L) { mkToggle(g.maps, L); });
    g.rd = el('div', 'euz-grd', g.root); g.root.insertBefore(g.rd, g.leg.nextSibling); g.rd1 = el('div', '', g.rd); g.rd2 = el('div', '', g.rd); g.ptr = null;                                            // cursor readout (bottom)
    g.cv.addEventListener('pointermove', function (e) { var r = g.cv.getBoundingClientRect(); g.ptr = [e.clientX - r.left, e.clientY - r.top]; self._globeReadout(g); });
    g.cv.addEventListener('pointerleave', function () { g.ptr = null; self._globeReadout(g); });
    // search: object name or coordinates -> the globe moves there; the deep tile (else the wide tile) that covers it turns cyan
    g.sr = el('form', 'euz-gsr', g.root); g.root.insertBefore(g.sr, g.body); g.sr.setAttribute('role', 'search');
    g.q = el('input', 'euz-gq', g.sr); g.q.type = 'text'; g.q.placeholder = 'Find: tile number, M 51, NGC 1300, PGC 2557, Abell 2744, Fornax, or 12 34 56 +12 34 56'; g.q.setAttribute('aria-label', 'Find an object or position');
    g.q.autocomplete = 'off'; g.q.spellcheck = false; g.qb = el('button', 'euz-gqb', g.sr, 'Go'); g.qb.type = 'submit';
    ['keydown', 'keyup', 'keypress'].forEach(function (ev) { g.q.addEventListener(ev, function (e) { e.stopPropagation(); }); });   // typing must not drive the viewer
    g.sr.addEventListener('submit', function (e) { e.preventDefault(); self._globeSearch(g, g.q.value); });
    // filter for clusters and groups: redshift, M500, catalogue (shown when the data file has them); drawn objects and the tile list follow it
    g.cf = el('div', 'euz-gcf', g.root); g.root.insertBefore(g.cf, g.sr.nextSibling); g.cf.style.display = 'none'; g.flt = null;
    el('span', '', g.cf, 'Filter (clusters, groups): z'); g.fzmin = el('input', 'euz-gfi', g.cf); g.fzmax = el('input', 'euz-gfi', g.cf);
    g.fmWrap = el('span', '', g.cf, 'M500 (\u00d710\u00b9\u2074 M\u2609)'); g.fmmin = el('input', 'euz-gfi', g.fmWrap); g.fmmax = el('input', 'euz-gfi', g.fmWrap);
    g.fcat = el('select', 'euz-gfc', g.cf); g.fcat.setAttribute('aria-label', 'Catalogue');
    g.fclr = el('button', 'euz-gqb', g.cf, '\u2715'); g.fclr.type = 'button'; g.fclr.title = 'Clear the filter';
    [[g.fzmin, 'min', 'z \u2265'], [g.fzmax, 'max', 'z \u2264'], [g.fmmin, 'min', 'M500 \u2265'], [g.fmmax, 'max', 'M500 \u2264']].forEach(function (x) {
      x[0].type = 'text'; x[0].placeholder = x[1]; x[0].setAttribute('aria-label', x[2]); x[0].autocomplete = 'off'; x[0].inputMode = 'decimal';
      ['keydown', 'keyup', 'keypress'].forEach(function (ev) { x[0].addEventListener(ev, function (e) { e.stopPropagation(); }); });
    });
    var fT = 0;
    function readFlt() {
      var n = function (i) { var v = parseFloat(i.value.replace(',', '.')); return isFinite(v) ? v : null; }, c = +g.fcat.value || 0;
      var f = { zmin: n(g.fzmin), zmax: n(g.fzmax), mmin: n(g.fmmin), mmax: n(g.fmmax), cat: c };
      g.flt = f.zmin === null && f.zmax === null && f.mmin === null && f.mmax === null && !c ? null : f;
      self._globeDraw(); if (g.twRes && FILT[g.twRes.cls]) self._globeTilesList(g, g.twRes.cls);
    }
    g.cf.addEventListener('input', function () { clearTimeout(fT); fT = setTimeout(readFlt, 250); }); g.fcat.addEventListener('change', readFlt);
    g.fclr.addEventListener('click', function () { [g.fzmin, g.fzmax, g.fmmin, g.fmmax].forEach(function (i) { i.value = ''; }); g.fcat.value = '0'; readFlt(); });
    // tiles that contain a class of objects (planetary nebula, Abell cluster, globular cluster, ...): listed, outlined on the globe, copyable
    g.tw = el('div', 'euz-gtw', g.root); g.root.insertBefore(g.tw, g.body);
    el('span', '', g.tw, 'Tiles with');
    g.twSel = el('select', 'euz-gtws', g.tw); g.twSel.setAttribute('aria-label', 'Class of objects');
    TW_CLASSES.forEach(function (c) { var o = el('option', '', g.twSel, c[1]); o.value = c[0]; });
    g.twGo = el('button', 'euz-gqb', g.tw, 'List'); g.twGo.type = 'button';
    g.twMsg = el('span', 'euz-gtwm', g.tw);
    g.twCopy = el('button', 'euz-gqb', g.tw, 'Copy'); g.twCsv = el('button', 'euz-gqb', g.tw, 'CSV'); g.twClr = el('button', 'euz-gqb', g.tw, '\u2715');
    [g.twCopy, g.twCsv, g.twClr].forEach(function (b) { b.type = 'button'; b.style.display = 'none'; });
    g.twCopy.title = 'Copy the list (tile, survey, object, RA, Dec in degrees), tab-separated'; g.twCsv.title = 'Download the list as CSV'; g.twClr.title = 'Clear the list and the outlines';
    g.twList = el('div', 'euz-gtl', g.root); g.root.insertBefore(g.twList, g.body); g.twList.style.display = 'none';
    g.twGo.addEventListener('click', function () { self._globeTilesList(g, g.twSel.value); });
    g.twSel.addEventListener('change', function () { if (g.twRes) self._globeTilesList(g, g.twSel.value); });
    g.twClr.addEventListener('click', function () { self._globeTilesClear(g); });
    g.twCopy.addEventListener('click', function () {
      var t = self._globeTilesCsv(g, '\t'); try { (g.win || root).navigator.clipboard.writeText(t).then(function () { g.twMsg.textContent = 'Copied ' + g.twRes.length + ' tiles.'; }, function () { g.twMsg.textContent = 'Copy failed (use CSV).'; }); } catch (e) { g.twMsg.textContent = 'Copy failed (use CSV).'; }
    });
    g.twCsv.addEventListener('click', function () {
      var d = (g.win || root).document, a = d.createElement('a'), u = URL.createObjectURL(new Blob([self._globeTilesCsv(g, ',')], { type: 'text/csv' }));
      a.href = u; a.download = 'euclid_tiles_with_' + g.twRes.cls + '.csv'; d.body.appendChild(a); a.click(); a.remove(); setTimeout(function () { URL.revokeObjectURL(u); }, 2000);
    });
    g.selTxt = el('span', 'euz-gsel', g.leg);
    var coarse = !!(root.matchMedia && root.matchMedia('(pointer: coarse)').matches);
    g.hint = el('span', 'euz-ghint', g.leg, coarse ? 'pinch: zoom · double-tap: reset' : 'dbl-click: reset · right-click object: copy coords · middle button: lasso tiles'); g._hint0 = g.hint.textContent;
    var close0 = g.close;
    g.close = function () { (g.win || root).cancelAnimationFrame(g._raf); if (g.win) self._globeDock(g); close0(); };
    // pop-out: the sky map can live in a separate browser window (move it to another screen); the button docks it back
    var hd = g.root.firstChild, xb = hd.querySelector('.euz-dx'), bx = el('span', 'euz-dbtns', hd);       // pop-out and close side by side, right
    [['+', 'Zoom in', 1.4], ['\u2212', 'Zoom out', 1 / 1.4]].forEach(function (z) {
      var zb = el('button', 'euz-dx euz-dzoom', bx, z[0]); zb.type = 'button'; zb.title = z[1]; zb.setAttribute('aria-label', z[1]); zb.addEventListener('click', function () { g._zoomBy(z[2]); });
    });
    g.popBtn = el('button', 'euz-dx euz-dpop', bx, '\u2197'); g.popBtn.type = 'button'; g.popBtn.title = 'Open in a separate window'; bx.appendChild(xb);
    if (coarse) g.popBtn.style.display = 'none';
    g.popBtn.addEventListener('click', function () { if (g.win) self._globeDock(g); else self._globePop(g); });
    root.addEventListener('pagehide', function () { if (g.win) try { g.win.close(); } catch (e) {} });
    var ro = root.ResizeObserver ? new root.ResizeObserver(function () { self._globeDraw(); }) : null; if (ro) ro.observe(g.body);
    // interaction
    var drag = null, moved = 0, ptrs = new Map(), pinch = null, tapT = 0, tapP = null;
    function gsize() { return self._globeSize(g); }
    function setR(R) { var sz = gsize(); g.st.R = Math.max(sz * 0.3, Math.min(sz / (2 * Math.sin(0.25 * D2R)), R)); self._globeDraw(); }
    g._zoomBy = function (k) { (g.win || root).cancelAnimationFrame(g._raf); setR(g.st.R * k); };
    function twoDist() { var a = Array.from(ptrs.values()); return Math.hypot(a[0][0] - a[1][0], a[0][1] - a[1][1]); }
    g.cv.addEventListener('pointerdown', function (e) {
      if (e.button === 1) { self._lassoDown(g, e); return; }          // middle button: lasso, never a rotation
      (g.win || root).cancelAnimationFrame(g._raf); try { g.cv.setPointerCapture(e.pointerId); } catch (x) { /* inactive pointer */ } ptrs.set(e.pointerId, [e.clientX, e.clientY]);
      if (ptrs.size === 1) { drag = [e.clientX, e.clientY]; moved = 0; g.cv.classList.add('euz-gdrag'); }
      else if (ptrs.size === 2) { drag = null; moved += 10; g.tip.style.display = 'none'; pinch = { d: Math.max(1, twoDist()), R: g.st.R }; }   // second finger: pinch instead of rotate
    });
    g.tip = el('div', 'euz-gtip', g.body); g.tip.style.display = 'none'; g.pp = el('div', 'euz-gpop', g.body);
    g.cv.addEventListener('pointerleave', function () { g.tip.style.display = 'none'; });
    g.cv.addEventListener('pointermove', function (e) {
      if (g.ls && (g.ls.down || (g.ls.mode === 'poly' && !g.ls.done))) { self._lassoMove(g, e); if (g.ls.down) return; }
      if (ptrs.has(e.pointerId)) ptrs.set(e.pointerId, [e.clientX, e.clientY]);
      if (pinch && ptrs.size === 2) { setR(pinch.R * twoDist() / pinch.d); return; }
      if (!drag) { if (!ptrs.size) self._globeHover(g, e); return; }
      g.tip.style.display = 'none'; var s = g.st, dx = e.clientX - drag[0], dy = e.clientY - drag[1]; drag = [e.clientX, e.clientY]; moved += Math.abs(dx) + Math.abs(dy);
      s.lam = (s.lam + dx / (s.R * Math.max(0.05, Math.cos(s.phi)))) % (2 * Math.PI); if (s.lam < 0) s.lam += 2 * Math.PI;
      s.phi = Math.max(-1.5, Math.min(1.5, s.phi + dy / s.R)); self._globeDraw();
    });
    function up(e) {
      if (e.button === 1) return;
      var wasDrag = !!drag, click = wasDrag && ptrs.size === 1 && moved < 4 && e.type === 'pointerup'; ptrs.delete(e.pointerId);
      if (ptrs.size < 2) pinch = null;
      if (ptrs.size === 1) { drag = Array.from(ptrs.values())[0]; moved += 10; }      // one finger left after a pinch: keep rotating from where it is, never a click
      else { drag = null; g.cv.classList.remove('euz-gdrag'); }
      if (click && e.pointerType === 'touch') {                    // double-tap = reset (iOS sends no dblclick for a canvas)
        var now = Date.now(), near = tapP && Math.hypot(e.clientX - tapP[0], e.clientY - tapP[1]) < 30;
        if (now - tapT < 350 && near) { tapT = 0; g._dtap = now; self._globeGoTo(g, true); } else { tapT = now; tapP = [e.clientX, e.clientY]; }
      }
      if (click && e.button === 0 && g.ls && g.ls.done) { g.ls = null; g.selTxt.textContent = ''; self._globeDraw(); }   // a left click clears the lasso (and does nothing else)
      else if (click && e.button === 0) {                         // click: a star / deep-sky object (popup + status line with SIMBAD/NED links), the selected target (stays, popup), else a catalogue tile (cyan); elsewhere: clear
        var h = self._globeHit(g, e);
        if (h && h.obj) {
          g.selTxt.textContent = ''; g.sel = null; g.selObj = h.obj; h.obj.ned = hasNed(h.obj.grp);
          g.selTxt.appendChild(document.createTextNode('Selected: ' + self._globeObjText(h.obj) + ' \u00b7 ' + posTxt(h.obj.ra, h.obj.dec) + ' \u00b7 '));
          addLinks(g.selTxt, h.obj.name, h.obj.ned); self._globeObjPopup(g);
        } else if (symAt(e) === g.selObj && g.selObj) {      // the symbol of the target that was searched for: it stays, and offers its links
          self._globeObjPopup(g);
        } else {
          g.selTxt.textContent = ''; g.selObj = null; g.sel = h && h.t ? { t: h.t, k: h.k } : null;
          g.selTxt.textContent = g.sel ? 'Selected: tile ' + g.sel.t[0] + ' \u00b7 ' + g.sel.k : '';
        }
        self._globeDraw();
      }
    }
    // the star / deep-sky symbol under the pointer, or the selected target's marker (which is not in the catalogue lists when it was searched by position or name)
    function symAt(e) {
      var r = g.cv.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top, ob = self._globeObj(g, x, y);
      if (ob) return ob;
      return g.selObj && g.selPos && g.selPos[2] && Math.hypot(x - g.selPos[0], y - g.selPos[1]) < 12 ? g.selObj : null;
    }
    // right-click on a symbol: copy its decimal coordinates. On mouseup, not in contextmenu: Firefox only allows clipboard writes inside click/mouseup/key handlers.
    g.cv.addEventListener('contextmenu', function (e) { if (symAt(e)) e.preventDefault(); });
    g.cv.addEventListener('mouseup', function (e) {
      if (e.button !== 2) return; var o = symAt(e); if (!o) return; var txt = posTxt(o.ra, o.dec);
      clip(g.win, txt, function (ok) {
        g.hint.textContent = ok ? 'Copied ' + txt : 'Copy failed: select the coordinates in the status line';
        clearTimeout(g._hT); g._hT = setTimeout(function () { g.hint.textContent = g._hint0; }, 2200);
      });
    });
    g.cv.addEventListener('mousedown', function (e) { if (e.button === 1) e.preventDefault(); });   // no autoscroll / primary-selection paste
    g.cv.addEventListener('auxclick', function (e) { if (e.button === 1) e.preventDefault(); });
    g.cv.addEventListener('mouseup', function (e) { if (e.button === 1) self._lassoUp(g, e); });     // mouseup, not pointerup: Firefox allows the clipboard write here
    g.cv.addEventListener('pointerup', up); g.cv.addEventListener('pointercancel', up);
    g.cv.addEventListener('wheel', function (e) {
      e.preventDefault(); (g.win || root).cancelAnimationFrame(g._raf); setR(g.st.R * Math.exp(-e.deltaY * 0.0015));
    }, { passive: false });
    g.cv.addEventListener('dblclick', function () { if (Date.now() - (g._dtap || 0) > 600) self._globeGoTo(g, true); });   // not twice for a touch double-tap
    return (this._gd = g);
  };
  // Sky shading, sampled per screen pixel (3 px blocks) and composed bottom to top:
  //  ecliptic band   zodiacal light at the solar elongation Euclid observes at (~90 deg). The excess over the pole follows 1 / (1 + (beta / 22 deg)^2) in ecliptic latitude;
  //                  for visibility the drawn opacity is that profile to the power ECL_P = 1.5 (brighter centre, fainter wings: half opacity at ~17 deg instead of 22 deg), peak 0.19, bluish
  //                  (a fit to Leinert et al. 1998, A&AS 127, 1, Table 17, row 90 deg: 0.96, 0.83, 0.67, 0.53, 0.44, 0.36, 0.22, 0.13, 0.10 at beta = 5, 10, 15, 20, 25, 30, 45, 60, 75 deg)
  //  Milky Way       the galactic brightness raster of scripts/make_tiling.py
  //  Magellanic Clouds   LMC disc + bar, SMC: elliptical Gaussians
  var ECL_ALPHA = 0.19, ECL_B0 = 22, ECL_P = 1.5, CE = 0.9174820621, SE = 0.3977771559;
  var CLOUDS = [   // ra, dec, [sigma_major, sigma_minor (deg), position angle (deg, N through E), peak alpha] ...
    { ra: 80.894, dec: -69.756, c: [[2.9, 2.4, 170, 0.34], [1.5, 0.55, 120, 0.30]] },          // LMC: disc (extent ~ 10.8 x 9.2 deg) and bar
    { ra: 13.187, dec: -72.829, c: [[1.2, 0.7, 45, 0.42]] }                                    // SMC (extent ~ 5.3 x 3.2 deg)
  ];
  CLOUDS.forEach(function (m) { var a = m.ra * D2R, d = m.dec * D2R; m.sa = Math.sin(a); m.ca = Math.cos(a); m.sd = Math.sin(d); m.cd = Math.cos(d); m.v = [m.cd * m.ca, m.cd * m.sa, m.sd]; });
  P._globeMW = function (g, ctx, w, h, cx, cy, R) {
    var m = g.mwImg, E = g.ebvImg, useEcl = g.layers.ecl, useMc = g.layers.mc, useEbv = g.layers.ebv && E; if (!m && !useEcl && !useMc && !useEbv) return;
    var st = 3, sw = Math.ceil(w / st), sh = Math.ceil(h / st), s = g.st, sp = Math.sin(s.phi), cp = Math.cos(s.phi);
    var cv = g.mwCv || (g.mwCv = document.createElement('canvas'));
    if (cv.width !== sw || cv.height !== sh) { cv.width = sw; cv.height = sh; g.mwId = cv.getContext('2d').createImageData(sw, sh); }
    var id = g.mwId, d = id.data, W = m ? m.w : 0, H = m ? m.h : 0, bmax = m ? m.bmax * D2R : 0;
    var br = 0, bg = 0, bb = 0, ba = 0;
    function lay(r, gg, b, a) { if (a <= 0.002) return; var na = a + ba * (1 - a); br = (r * a + br * ba * (1 - a)) / na; bg = (gg * a + bg * ba * (1 - a)) / na; bb = (b * a + bb * ba * (1 - a)) / na; ba = na; }
    for (var j = 0; j < sh; j++) for (var i = 0; i < sw; i++) {
      var xs = (cx - (i + 0.5) * st) / R, ys = (cy - (j + 0.5) * st) / R, rho2 = xs * xs + ys * ys, o = (j * sw + i) * 4, v = 0;
      br = bg = bb = ba = 0;
      if (rho2 < 1) {
        var rho = Math.sqrt(rho2) || 1e-9, c = Math.asin(Math.min(1, rho)), sc = Math.sin(c), cc = Math.cos(c);
        var dec = Math.asin(Math.max(-1, Math.min(1, cc * sp + ys * sc * cp / rho)));
        var ra = s.lam + Math.atan2(xs * sc, rho * cp * cc - ys * sp * sc);
        var cd = Math.cos(dec), x = cd * Math.cos(ra), y = cd * Math.sin(ra), z = Math.sin(dec);
        if (useEbv || m) { var gz = -0.8676661490 * x - 0.1980763734 * y + 0.4559837762 * z, b = Math.asin(Math.max(-1, Math.min(1, gz)));
          var l = Math.atan2(0.4941094279 * x - 0.4448296300 * y + 0.7469822445 * z, -0.0548755604 * x - 0.8734370902 * y - 0.4838350155 * z); if (l < 0) l += 6.283185307; }
        if (useEbv) {                                                                                  // Planck E(B-V): log-coded galactic raster -> colour ramp, bilinear in the code
          var eu = l / 6.283185307 * E.w - 0.5, ev = (1.5707963 - b) / 3.1415927 * E.h - 0.5, eu0 = Math.floor(eu), ev0 = Math.floor(ev), efu = eu - eu0, efv = ev - ev0;
          var eu1 = (eu0 + 1 + E.w) % E.w; eu0 = (eu0 + E.w) % E.w; var ev1 = Math.min(E.h - 1, Math.max(0, ev0 + 1)); ev0 = Math.max(0, Math.min(E.h - 1, ev0));
          var ec = (E.a[ev0 * E.w + eu0] * (1 - efu) + E.a[ev0 * E.w + eu1] * efu) * (1 - efv) + (E.a[ev1 * E.w + eu0] * (1 - efu) + E.a[ev1 * E.w + eu1] * efu) * efv, ei = Math.max(0, Math.min(255, Math.round(ec))) * 4;
          lay(E.lut[ei], E.lut[ei + 1], E.lut[ei + 2], E.lut[ei + 3] / 255);
        }
        if (useEcl) { var be = Math.asin(Math.max(-1, Math.min(1, z * CE - y * SE))) * R2D / ECL_B0; lay(128, 165, 230, ECL_ALPHA * Math.pow(1 + be * be, -ECL_P)); }
        if (m) {
          if (b > -bmax && b < bmax) {
            var u = l / 6.283185307 * W - 0.5, vv = (bmax - b) / (2 * bmax) * H - 0.5;
            var u0 = Math.floor(u), v0 = Math.floor(vv), fu = u - u0, fv = vv - v0, u1 = (u0 + 1 + W) % W; u0 = (u0 + W) % W;
            var v1 = Math.min(H - 1, v0 + 1); v0 = Math.max(0, v0);
            v = (m.a[v0 * W + u0] * (1 - fu) + m.a[v0 * W + u1] * fu) * (1 - fv) + (m.a[v1 * W + u0] * (1 - fu) + m.a[v1 * W + u1] * fu) * fv;
          }
          lay(165, 175, 190, v / 510);
        }
        if (useMc) for (var q = 0; q < 2; q++) {
          var M = CLOUDS[q]; if (x * M.v[0] + y * M.v[1] + z * M.v[2] < 0.9848) continue;               // within 10 degrees
          var dr = ra - M.ra * D2R, den = M.sd * Math.sin(dec) + M.cd * cd * Math.cos(dr);
          var xi = cd * Math.sin(dr) / den * R2D, et = (M.cd * Math.sin(dec) - M.sd * cd * Math.cos(dr)) / den * R2D, a = 0;
          for (var k = 0; k < M.c.length; k++) {
            var C = M.c[k], pa = C[2] * D2R, uu = xi * Math.sin(pa) + et * Math.cos(pa), vq = xi * Math.cos(pa) - et * Math.sin(pa);
            a += C[3] * Math.exp(-0.5 * (uu * uu / (C[0] * C[0]) + vq * vq / (C[1] * C[1])));
          }
          lay(216, 216, 232, Math.min(0.6, a));
        }
      }
      d[o] = br; d[o + 1] = bg; d[o + 2] = bb; d[o + 3] = Math.round(ba * 255);
    }
    cv.getContext('2d').putImageData(id, 0, 0);
    ctx.imageSmoothingEnabled = true; ctx.drawImage(cv, 0, 0, sw * st, sh * st);
  };
  // later data releases (skyextra.json "releases", scripts/filter_releases.py): EWS tiles of DR2 / DR3 as extra tile layers g.sky.tiles.DR2 / DR3 (centres only, drawn as default squares)
  var REL = { DR2: ['#3cbeaf', 'rgba(60,190,175'], DR3: ['#c86edc', 'rgba(200,110,220'] };               // name -> [checkbox colour, canvas colour]
  P._globeReleases = function (g, R) {
    g.rel = { order: [], added: {} }; g.relHave = true;
    (R.order || []).forEach(function (name) {
      var bin = atob(R[name].b), n = R[name].n, v = new DataView(new ArrayBuffer(bin.length)), out = [];
      for (var k = 0; k < bin.length; k++) v.setUint8(k, bin.charCodeAt(k));
      for (var i = 0; i < n; i++) out.push([v.getUint32(i * 8, true), v.getUint16(i * 8 + 4, true) / 100, v.getUint16(i * 8 + 6, true) / 100 - 90]);
      g.rel.order.push(name); g.rel.added[name] = out;
    });
    this._globeRelSync(g); this._globeDraw();
  };
  // a release shows its tiles that no lower layer shows: DR1 surveys that are on, then DR2, then DR3 (each release contains the earlier ones); off, it holds all its tiles
  P._globeRelSync = function (g) {
    if (!g.rel) return;
    var seen = {}, cum = [];
    Object.keys(g.sky.tiles).forEach(function (k) { if (REL[k] || g.off[k]) return; g.sky.tiles[k].forEach(function (t) { seen[t[0]] = 1; }); });
    g.rel.order.forEach(function (name) {
      cum = cum.concat(g.rel.added[name]);
      g.sky.tiles[name] = g.off[name] ? cum : cum.filter(function (t) { return !seen[t[0]]; });
      if (!g.off[name]) cum.forEach(function (t) { seen[t[0]] = 1; });
    });
  };
  P._globeNoRel = function (g, n, cb) {
    g.off[n] = true; cb.checked = false;
    g.hint.textContent = 'No ' + n + ' tile list in this build (scripts/filter_releases.py, then make_tiling.py)';
    clearTimeout(g._hT); g._hT = setTimeout(function () { g.hint.textContent = g._hint0; }, 5000); this._globeDraw();
  };
  // Planck E(B-V) raster (scripts/make_ebv.py): 8-bit PNG, code = 255 (log10 E - lo) / (hi - lo), galactic l to the right, b = +90 at the top -> g.ebvImg with a colour look-up table
  P._globeEbv = function (g, e) {
    var self = this, im = new Image(); g.ebvHave = true;
    im.onload = function () {
      var c = document.createElement('canvas'); c.width = e.w; c.height = e.h; var x = c.getContext('2d'); x.drawImage(im, 0, 0);
      var px = x.getImageData(0, 0, e.w, e.h).data, a = new Uint8Array(e.w * e.h), k;
      for (k = 0; k < a.length; k++) a[k] = px[k * 4];
      var stops = [[-1.7, 90, 50, 150], [-1.0, 200, 70, 110], [-0.4, 235, 120, 50], [0.5, 255, 215, 120]], lut = new Uint8Array(1024);      // E(B-V) 0.02 / 0.1 / 0.4 / 3 mag
      for (k = 0; k < 256; k++) {
        var le = e.lo + k / 255 * (e.hi - e.lo), s = 0; while (s < stops.length - 2 && le > stops[s + 1][0]) s++;
        var f = Math.max(0, Math.min(1, (le - stops[s][0]) / (stops[s + 1][0] - stops[s][0])));
        for (var q = 0; q < 3; q++) lut[k * 4 + q] = Math.round(stops[s][q + 1] + (stops[s + 1][q + 1] - stops[s][q + 1]) * f);
        lut[k * 4 + 3] = Math.round(255 * 0.8 * Math.max(0, Math.min(1, (le + 2) / 2.3)));                                                   // transparent below 0.01 mag, 0.8 at 2 mag
      }
      g.ebvImg = { a: a, w: e.w, h: e.h, lo: e.lo, hi: e.hi, lut: lut }; self._globeDraw();
    };
    im.src = 'data:image/png;base64,' + e.png;
  };
  P._globeNoEbv = function (g) {                                                              // the data file was built without scripts/make_ebv.py's raster
    g.layers.ebv = false; var lb = g.togLb && g.togLb.ebv; if (lb) lb.querySelector('input').checked = false;
    g.hint.textContent = 'No E(B-V) map in this build (scripts/make_ebv.py, then make_tiling.py --dso-extra)';
    clearTimeout(g._hT); g._hT = setTimeout(function () { g.hint.textContent = g._hint0; }, 5000); this._globeDraw();
  };
  // packed star blob (RA uint16 | Dec uint16 | HIP uint32 | mag uint8, sorted by magnitude) -> typed arrays with precomputed trig
  P._globeStars = function (b) {
    var bin = atob(b.b64), n = b.n, u = new Uint8Array(bin.length), i; for (i = 0; i < bin.length; i++) u[i] = bin.charCodeAt(i);
    var ra = new Uint16Array(u.buffer.slice(0, 2 * n)), de = new Uint16Array(u.buffer.slice(2 * n, 4 * n)), S = { n: n, hip: new Uint32Array(u.buffer.slice(4 * n, 8 * n)), ra: new Float32Array(n), sd: new Float32Array(n), cd: new Float32Array(n), mag: new Float32Array(n) };
    for (i = 0; i < n; i++) {
      var d = (de[i] / 65535 * 180 - 90) * D2R; S.ra[i] = ra[i] / 65535 * 2 * Math.PI; S.sd[i] = Math.sin(d); S.cd[i] = Math.cos(d); S.mag[i] = u[8 * n + i] / 25 - 2;
    }
    return S;
  };
  P._globeParents = function (g) {
    var self = this, names = Object.keys(g.sky.tiles).filter(function (k) { return !REL[k]; }).sort(function (a, b) { return g.sky.tiles[b].length - g.sky.tiles[a].length; }).concat(Object.keys(REL));   // later releases last
    Object.keys(REL).forEach(function (k) { if (g.off[k] === undefined) g.off[k] = true; });
    g.par.textContent = ''; if (g.off['F-014'] === undefined) g.off['F-014'] = true;   // F-014 (identical tiles to SELFCAL) is always hidden and not offered
    var boxes = [];
    names.forEach(function (n) {
      if (n === 'F-014') return;
      var lab = el('label', 'euz-gp', g.par), cb = el('input', 'euz-cb', lab); cb.type = 'checkbox'; cb.checked = !g.off[n]; cb.dataset.parent = n;
      cb.style.setProperty('--c', REL[n] ? REL[n][0] : '#b9a64a'); el('span', '', lab, n); boxes.push([n, cb]);
      if (REL[n]) lab.title = 'EWS tiles of the ' + n + ' footprint; with other layers on, only the tiles they do not show';
      cb.addEventListener('change', function () {
        if (cb.checked) delete g.off[n]; else { g.off[n] = true; if (g.hl === n) g.hl = null; }
        self._globeRelSync(g); self._globeDraw();
        if (REL[n] && cb.checked && !g.relHave) self._globeExtra(g).then(function () { if (!g.relHave) self._globeNoRel(g, n, cb); });             // the tile lists come with skyextra.json
      });
      lab.addEventListener('mouseenter', function () { g.hl = n; self._globeDraw(); });   // highlight this survey's tiles in the current view (no rotation)
      lab.addEventListener('mouseleave', function () { g.hl = null; self._globeDraw(); });
      lab.addEventListener('dblclick', function () { var v = n === 'EWS' || n === 'OTHER' || REL[n] ? null : self._surveyView(g, n); if (v) { g.searched = true; self._globeGoTo(g, true, v); } });   // slew to the survey (not the all-sky EWS / OTHER)
    });
    var all = el('button', 'euz-gdesel', g.par, 'Deselect all'); all.type = 'button'; all.title = 'Hide the tiles of every survey (click again to show them)';
    all.addEventListener('click', function () {
      var some = boxes.some(function (b) { return b[1].checked; });                      // any survey on: switch all off; none on: switch all on
      boxes.forEach(function (b) { if (!some && REL[b[0]]) return; b[1].checked = !some; if (some) { g.off[b[0]] = true; } else delete g.off[b[0]]; });   // 'select all' leaves the later releases off
      g.hl = null; self._globeRelSync(g); all.textContent = some ? 'Select all' : 'Deselect all'; self._globeDraw();
    });
    g.par.addEventListener('change', function () { all.textContent = boxes.some(function (b) { return b[1].checked; }) ? 'Deselect all' : 'Select all'; });
  };
  // centre and size of a survey's tiles -> { ra, dec, fov } for _globeGoTo: mean direction of the tile centres, field of view = twice the largest distance from it (+ half a tile), 1.15 margin
  P._surveyView = function (g, n) {
    var T = g.sky.tiles[n]; if (!T || !T.length) return null;
    var vx = 0, vy = 0, vz = 0, u = T.map(function (t) { var a = t[1] * D2R, d = t[2] * D2R; return [Math.cos(d) * Math.cos(a), Math.cos(d) * Math.sin(a), Math.sin(d)]; });
    u.forEach(function (v) { vx += v[0]; vy += v[1]; vz += v[2]; });
    var r = Math.sqrt(vx * vx + vy * vy + vz * vz); if (r < 1e-9) return null; vx /= r; vy /= r; vz /= r;
    var c = 1; u.forEach(function (v) { c = Math.min(c, v[0] * vx + v[1] * vy + v[2] * vz); });
    var ext = Math.acos(Math.max(-1, Math.min(1, c))) * R2D + (g.sky.tileSize || 0.5333) / 2;
    return { ra: (Math.atan2(vy, vx) * R2D + 360) % 360, dec: Math.asin(Math.max(-1, Math.min(1, vz))) * R2D, fov: Math.min(150, Math.max(2, 2 * ext * 1.15)) };
  };
  // screen corners of a catalogue tile: t = [id, ra, dec, c] with c = 8 offsets (1e-3 deg) from the centre; square fallback without c
  P._tileCorners = function (g, t) {
    var c = t[3], pr = g.proj, h = (g.sky.tileSize || 0.5333) / 2, k = Math.max(0.05, Math.cos(t[2] * D2R)), o = [];
    for (var i = 0; i < 4; i++) {
      var dr = c ? c[2 * i] / 1000 : (i === 0 || i === 3 ? -h : h) / k, dd = c ? c[2 * i + 1] / 1000 : (i < 2 ? -h : h);
      o.push(pr(t[1] + dr, t[2] + dd));
    }
    return o;
  };
  // tile under the pointer: this tile (footprint polygon) first, then the nearest catalogue tile centre -> {here:true} | {t, k} | null
  var NOMAG = { cl: 1, sz: 1, hcg: 1, arp: 1 };                                                    // groups without a useful magnitude: drawn whatever the zoom (clusters: below 60 deg)
  var DSO_LABEL = { gal: 'galaxy', gc: 'globular cluster', pn: 'planetary nebula', cl: 'galaxy cluster (ACO)', nb: 'galactic nebula', hcg: 'Hickson compact group', arp: 'Arp galaxy', sz: 'SZ / X-ray cluster' };
  // links to the object's pages: SIMBAD always, NED where NED has the kind of object (galaxies, galaxy clusters; not Galactic objects) or where the resolver found it there
  function nedHref(n) { return 'https://ned.ipac.caltech.edu/byname?objname=' + encodeURIComponent(String(n).replace(/^ACO\s*S\s*(\d)/i, 'Abell S$1').replace(/^ACO\s*/i, 'Abell ')) + '&hconst=67.8&omegam=0.308&omegav=0.692&wmap=4&corr_z=1'; }
  function addLinks(parent, name, ned) {
    var a = el('a', '', parent, 'SIMBAD \u2197'); a.href = 'https://simbad.cds.unistra.fr/simbad/sim-id?Ident=' + encodeURIComponent(name); a.target = '_blank'; a.rel = 'noopener noreferrer';
    if (ned) { parent.appendChild(document.createTextNode(' \u00b7 ')); var b = el('a', '', parent, 'NED \u2197'); b.href = nedHref(ned === true ? name : ned); b.target = '_blank'; b.rel = 'noopener noreferrer'; }
  }
  var FILT = { cl: 1, sz: 1, hcg: 1, arp: 1 };                                                   // groups the redshift / mass / catalogue filter applies to
  function passF(f, o) {                                                                                   // unknown values fail a bound that is set
    var z = o[10], M = o[11], c = o[12];
    if (f.zmin !== null && !(typeof z === 'number' && z >= f.zmin)) return false;
    if (f.zmax !== null && !(typeof z === 'number' && z <= f.zmax)) return false;
    if (f.mmin !== null && !(typeof M === 'number' && M >= f.mmin)) return false;
    if (f.mmax !== null && !(typeof M === 'number' && M <= f.mmax)) return false;
    return !f.cat || !!((c | 0) & f.cat);
  }
  function propsTxt(g, o) {                                                                                // ' · z 0.52 · M500 6.0e14 Msun · SPT-SZ, PSZ2'
    var p = [];
    if (typeof o.z === 'number') p.push('z ' + o.z);
    if (typeof o.M === 'number') p.push('M500 ' + o.M.toFixed(o.M < 10 ? 2 : 1) + '\u00d710\u00b9\u2074 M\u2609');
    if (o.cats && g && g.cats) { var n = g.cats.filter(function (c, i) { return (o.cats >> i) & 1; }); if (n.length) p.push(n.join(', ')); }
    return p.length ? ' \u00b7 ' + p.join(' \u00b7 ') : '';
  }
  function deg5(v) { return String(+v.toFixed(5)); }                                                   // decimal degrees: the digits the catalogue has, at most 5 (0.04 arcsec)
  function posTxt(ra, dec) { return deg5(ra) + ', ' + (dec >= 0 ? '+' : '') + deg5(dec); }                  // ASCII minus
  // copy text to the clipboard (async API, else a hidden textarea); callback(ok)
  function clip(win, txt, done) {
    var d = (win || root).document;
    function old() {
      var ta = d.createElement('textarea'), ok = false; ta.value = txt; ta.style.cssText = 'position:fixed;left:-999px;top:0'; d.body.appendChild(ta); ta.select();
      try { ok = d.execCommand('copy'); } catch (e) { ok = false; } ta.remove(); done(ok);
    }
    try { if ((win || root).navigator.clipboard) return (win || root).navigator.clipboard.writeText(txt).then(function () { done(true); }, old); } catch (e) { /* fall through */ }
    old();
  }
  function copyIcon(parent) {
    var NS = 'http://www.w3.org/2000/svg', s = parent.ownerDocument.createElementNS(NS, 'svg'); s.setAttribute('viewBox', '0 0 12 12'); s.setAttribute('width', '12'); s.setAttribute('height', '12');
    [[4, 1, 7, 8], [1, 3.5, 7, 7.5]].forEach(function (r) { var e = parent.ownerDocument.createElementNS(NS, 'rect'); e.setAttribute('x', r[0]); e.setAttribute('y', r[1]); e.setAttribute('width', r[2]); e.setAttribute('height', r[3]); e.setAttribute('rx', 1); e.setAttribute('fill', '#0e141b'); e.setAttribute('stroke', 'currentColor'); parent.appendChild(s); s.appendChild(e); });
    return s;
  }
  function hasNed(grp) { return grp === 'gal' || grp === 'cl' || grp === 'sz' || grp === 'hcg' || grp === 'arp'; }
  // nearest drawn star / deep-sky object within 7 px -> { name, kind, ra, dec, mag }
  P._globeObj = function (g, x, y) {
    var best = 49, hit = null, S = g.stars;
    (g.objs || []).forEach(function (o) { var d = (o[0] - x) * (o[0] - x) + (o[1] - y) * (o[1] - y); if (d < best) { best = d; hit = o; } });
    if (!hit) return null;
    if (hit[2] === 0) return { name: 'HIP ' + S.hip[hit[3]], kind: 'star', ra: S.ra[hit[3]] * R2D, dec: Math.asin(S.sd[hit[3]]) * R2D, mag: S.mag[hit[3]] };
    return { name: hit[3][0], kind: DSO_LABEL[hit[4]], grp: hit[4], ra: hit[3][1], dec: hit[3][2], mag: hit[3][3], z: hit[3][10], M: hit[3][11], cats: hit[3][12] };
  };
  // popup at the selected object's symbol: name, coordinates (selectable), links to SIMBAD / NED. Closes when the selection goes (a click elsewhere).
  P._globeObjPopup = function (g) {
    var o = g.selObj, pp = g.pp; if (!o) return; pp.textContent = '';
    if (!o.coords) el('b', '', pp, o.name);
    if (o.kind && o.kind !== 'target' && !o.coords) el('div', '', pp, o.kind + (o.mag === null || o.mag === undefined ? '' : ' \u00b7 mag ' + (+o.mag).toFixed(1)));
    var pr = propsTxt(g, o); if (pr && !o.coords) el('div', '', pp, pr.slice(3));
    el('span', 'euz-gpc', pp, posTxt(o.ra, o.dec));
    if (!o.noLinks && !o.coords) addLinks(el('div', '', pp), o.name, o.ned !== undefined ? o.ned : hasNed(o.grp));
    g.ppObj = o;
  };
  P._globePopPlace = function (g) {
    var pp = g.pp; if (!pp) return;
    if (!g.selObj || g.ppObj !== g.selObj || !g.selPos || !g.selPos[2]) { pp.style.display = 'none'; return; }
    pp.style.display = 'block'; var W = g.body.clientWidth, H = g.body.clientHeight, w = pp.offsetWidth, h = pp.offsetHeight, x = g.selPos[0] + 14, y = g.selPos[1] - h / 2;
    if (x + w > W - 4) x = g.selPos[0] - 14 - w;
    pp.style.left = Math.max(2, x) + 'px'; pp.style.top = Math.max(2, Math.min(H - h - 2, y)) + 'px';
  };
  P._globeObjText = function (o) { return o.name + ' \u00b7 ' + o.kind + (o.mag === null || o.mag === undefined ? '' : ' \u00b7 mag ' + (+o.mag).toFixed(1)) + propsTxt(this._gd, o); };
  // ---- lasso (middle button): drag = freehand closed line, clicks = polygon (close by clicking the first vertex, or double-click). The tiles whose centres lie inside
  // are highlighted, listed in the status line and copied blank-separated. Vertices are kept in sky coordinates, so the lasso follows the globe when it is rotated.
  function vec(ra, dec) { var a = ra * D2R, d = dec * D2R, c = Math.cos(d); return [c * Math.cos(a), c * Math.sin(a), Math.sin(d)]; }
  P._globeUnproj = function (g, x, y) {                  // screen -> [ra, dec] on the visible hemisphere, else null
    var s = g.st, R = s.R, xs = (g.view.w / 2 - x) / R, ys = (g.view.h / 2 - y) / R, rho = Math.hypot(xs, ys); if (rho >= 1) return null;
    if (rho < 1e-9) return [(s.lam * R2D + 360) % 360, s.phi * R2D];
    var c = Math.asin(rho), sc = Math.sin(c), cc = Math.cos(c), sp = Math.sin(s.phi), cp = Math.cos(s.phi);
    var dec = Math.asin(Math.max(-1, Math.min(1, cc * sp + ys * sc * cp / rho))), ra = s.lam + Math.atan2(xs * sc, rho * cp * cc - ys * sp * sc);
    return [((ra * R2D) % 360 + 360) % 360, dec * R2D];
  };
  P._lassoXY = function (g, e) { var r = g.cv.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
  P._lassoDown = function (g, e) {
    var p = this._lassoXY(g, e); if (!g.ls) g.ls = { pts: [], mode: null, done: false };
    try { g.cv.setPointerCapture(e.pointerId); } catch (x) { /* inactive pointer */ }
    g.ls.down = { x: p[0], y: p[1], moved: false, id: e.pointerId }; g.tip.style.display = 'none';
  };
  P._lassoMove = function (g, e) {
    var ls = g.ls, p = this._lassoXY(g, e), d = ls.down;
    if (d && !d.moved && Math.hypot(p[0] - d.x, p[1] - d.y) > 4) {                   // dragging: freehand, from the press position
      d.moved = true; ls.mode = 'free'; ls.done = false; ls.pts = []; ls.tiles = null; ls.last = null;
      var q0 = this._globeUnproj(g, d.x, d.y); if (q0) { ls.pts.push(q0); ls.last = [d.x, d.y]; }
    }
    if (d && d.moved) { if (!ls.last || Math.hypot(p[0] - ls.last[0], p[1] - ls.last[1]) >= 3) { var q = this._globeUnproj(g, p[0], p[1]); if (q) { ls.pts.push(q); ls.last = p; } } }
    else ls.cur = this._globeUnproj(g, p[0], p[1]);                                    // rubber band of the polygon
    this._globeDraw();
  };
  P._lassoUp = function (g, e) {
    var ls = g.ls; if (!ls || !ls.down) return; var d = ls.down, p = this._lassoXY(g, e); ls.down = null;
    try { g.cv.releasePointerCapture(d.id); } catch (x) { /* not captured */ }
    if (d.moved) { if (ls.pts.length >= 3) return this._lassoFinish(g); g.ls = null; return this._globeDraw(); }
    var q = this._globeUnproj(g, p[0], p[1]); if (!q) return;
    if (ls.done || ls.mode !== 'poly') { ls.pts = []; ls.tiles = null; ls.done = false; ls.mode = 'poly'; }
    if (ls.pts.length >= 3) {                                                        // closing: click on the first vertex, or double-click on the last one
      var f = g.proj(ls.pts[0][0], ls.pts[0][1]), l = g.proj(ls.pts[ls.pts.length - 1][0], ls.pts[ls.pts.length - 1][1]);
      if ((f[2] && Math.hypot(p[0] - f[0], p[1] - f[1]) < 10) || (l[2] && Math.hypot(p[0] - l[0], p[1] - l[1]) < 5)) return this._lassoFinish(g);
    }
    ls.pts.push(q); ls.cur = q; g.selTxt.textContent = 'Lasso: ' + ls.pts.length + ' vertices · click the first vertex (or double-click) to close'; this._globeDraw();
  };
  P._lassoTiles = function (g, pts) {                    // tiles (all enabled surveys) whose centre is inside the spherical polygon, via a gnomonic projection about its centre
    var sky = g.sky, V = pts.map(function (q) { return vec(q[0], q[1]); }), m = [0, 0, 0];
    V.forEach(function (v) { m[0] += v[0]; m[1] += v[1]; m[2] += v[2]; }); var n = Math.hypot(m[0], m[1], m[2]); if (!sky || n < 1e-6) return [];
    m = m.map(function (c) { return c / n; });
    var ex = [-m[1], m[0], 0], ne = Math.hypot(ex[0], ex[1]); ex = ne < 1e-9 ? [1, 0, 0] : [ex[0] / ne, ex[1] / ne, 0];
    var ey = [m[1] * ex[2] - m[2] * ex[1], m[2] * ex[0] - m[0] * ex[2], m[0] * ex[1] - m[1] * ex[0]];
    function gn(v) { var c = v[0] * m[0] + v[1] * m[1] + v[2] * m[2]; return c > 1e-6 ? [(v[0] * ex[0] + v[1] * ex[1] + v[2] * ex[2]) / c, (v[0] * ey[0] + v[1] * ey[1] + v[2] * ey[2]) / c] : null; }
    var poly = V.map(gn); if (poly.some(function (q) { return !q; })) return [];
    var seen = {}, out = [];
    Object.keys(sky.tiles).forEach(function (k) {
      if (g.off[k]) return;
      sky.tiles[k].forEach(function (t) {
        var q = gn(vec(t[1], t[2])); if (!q) return;
        var ins = false;
        for (var i = 0, j = poly.length - 1; i < poly.length; j = i++) if ((poly[i][1] > q[1]) !== (poly[j][1] > q[1]) && q[0] < (poly[j][0] - poly[i][0]) * (q[1] - poly[i][1]) / (poly[j][1] - poly[i][1]) + poly[i][0]) ins = !ins;
        if (ins && !seen[t[0]]) { seen[t[0]] = 1; out.push({ id: String(t[0]), t: t, k: k }); }
      });
    });
    out.sort(function (a, b) { return (+a.id - +b.id) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0); });
    return out;
  };
  P._lassoFinish = function (g) {
    var ls = g.ls; ls.done = true; ls.cur = null; ls.tiles = this._lassoTiles(g, ls.pts); ls.ids = ls.tiles.map(function (r) { return r.id; });
    var txt = ls.ids.join(' ');
    g.selTxt.textContent = ''; g.sel = null; g.selObj = null;
    var n = ls.ids.length, short = ls.ids.slice(0, 3).join(' ') + (n > 3 ? ' [...]' : '');
    function show(state) {                                                                      // state: '' while copying, 'ok' or 'failed'
      g.selTxt.textContent = '';
      g.selTxt.appendChild(document.createTextNode('Lasso: ' + n + ' tile' + (n === 1 ? '' : 's') + (state === 'ok' ? ', copied to clipboard' : state === 'failed' ? ' (copy failed)' : '') + (n ? ': ' : '')));
      if (n) { var sp = el('span', 'euz-gtp', g.selTxt, short); sp.title = n > 3 ? 'the first three of ' + n + ' tile numbers; all of them are on the clipboard' : 'selectable list of tile numbers'; }
    }
    show('');
    this._globeDraw();
    if (!n) return;
    clip(g.win, txt, function (ok) { show(ok ? 'ok' : 'failed'); });
  };
  P._lassoDraw = function (g, ctx, edge, w, h) {
    var ls = g.ls; if (!ls || !ls.pts.length) return; var self = this;
    if (ls.done && ls.tiles && ls.tiles.length) {
      ctx.beginPath();
      ls.tiles.forEach(function (r) {
        var q = g.proj(r.t[1], r.t[2]); if (!q[2] || q[0] < -90 || q[0] > w + 90 || q[1] < -90 || q[1] > h + 90) return;
        if (edge < 3) { ctx.moveTo(q[0] + 3.5, q[1]); ctx.arc(q[0], q[1], 3.5, 0, 6.2832); return; }
        var f = self._tileCorners(g, r.t);
        ctx.moveTo(f[0][0], f[0][1]); ctx.lineTo(f[1][0], f[1][1]); ctx.lineTo(f[2][0], f[2][1]); ctx.lineTo(f[3][0], f[3][1]); ctx.closePath();
      });
      ctx.fillStyle = 'rgba(182,255,74,.32)'; ctx.strokeStyle = '#b6ff4a'; ctx.lineWidth = 1.5; ctx.fill(); ctx.stroke();
    }
    var pts = ls.pts.slice(); if (!ls.done && ls.mode === 'poly' && ls.cur) pts.push(ls.cur);
    ctx.beginPath(); var pen = false, closed = ls.done || ls.mode === 'free';
    for (var i = 0; i < pts.length + (closed ? 1 : 0); i++) {                           // great-circle edges, so that the outline is the polygon that is tested
      var a = pts[i % pts.length], b = i ? pts[(i - 1) % pts.length] : null, qa = g.proj(a[0], a[1]);
      if (!b) { if (qa[2]) ctx.moveTo(qa[0], qa[1]); pen = qa[2]; continue; }
      var va = vec(a[0], a[1]), vb = vec(b[0], b[1]), ang = Math.acos(Math.max(-1, Math.min(1, va[0] * vb[0] + va[1] * vb[1] + va[2] * vb[2]))), nn = Math.max(1, Math.min(60, Math.ceil(ang * R2D / 2)));
      for (var j = 1; j <= nn; j++) {
        var t = j / nn, sa = ang < 1e-9 ? 1 : Math.sin((1 - t) * ang) / Math.sin(ang), sb = ang < 1e-9 ? 0 : Math.sin(t * ang) / Math.sin(ang);
        var v = [sb * va[0] + sa * vb[0], sb * va[1] + sa * vb[1], sb * va[2] + sa * vb[2]], dd = Math.asin(Math.max(-1, Math.min(1, v[2]))) * R2D, rr = Math.atan2(v[1], v[0]) * R2D;
        var q = g.proj(rr, dd); if (q[2]) { if (pen) ctx.lineTo(q[0], q[1]); else ctx.moveTo(q[0], q[1]); pen = true; } else pen = false;
      }
    }
    ctx.strokeStyle = '#b6ff4a'; ctx.lineWidth = 2; ctx.setLineDash(ls.done ? [] : [6, 4]); ctx.stroke(); ctx.setLineDash([]);
    if (ls.mode === 'poly' && !ls.done) ls.pts.forEach(function (p, i) { var q = g.proj(p[0], p[1]); if (!q[2]) return; ctx.beginPath(); ctx.arc(q[0], q[1], i ? 3 : 5, 0, 6.2832); ctx.fillStyle = i ? '#b6ff4a' : '#05070a'; ctx.fill(); ctx.stroke(); });
  };
  P._globeHit = function (g, e) {
    var sky = g.sky; if (!sky || !g.proj) return null;
    var r = g.cv.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top, id = this._tileId();
    var ob = this._globeObj(g, x, y); if (ob) return { obj: ob, x: x, y: y, r: r };     // stars and deep-sky objects first
    if (g.fp && g.fp.every(function (p) { return p[2]; })) {
      var ins = false, f = g.fp;
      for (var i = 0, j = f.length - 1; i < f.length; j = i++) if ((f[i][1] > y) !== (f[j][1] > y) && x < (f[j][0] - f[i][0]) * (y - f[i][1]) / (f[j][1] - f[i][1]) + f[i][0]) ins = !ins;
      if (ins) return { here: true, id: id, x: x, y: y, r: r };
    }
    var self = this, tol = Math.max(g.edge / 2, 3), best = 1e9, hit = null, hv = null;
    function inside(f) {
      var ins = false;
      for (var i = 0, j = f.length - 1; i < f.length; j = i++) if ((f[i][1] > y) !== (f[j][1] > y) && x < (f[j][0] - f[i][0]) * (y - f[i][1]) / (f[j][1] - f[i][1]) + f[i][0]) ins = !ins;
      return ins;
    }
    Object.keys(sky.tiles).forEach(function (k) {
      if (g.off[k]) return;
      sky.tiles[k].forEach(function (t) {
        if (t === g.skip || t[0] === id) return;
        var q = g.proj(t[1], t[2]); if (!q[2]) return;
        var dx = q[0] - x, dy = q[1] - y;
        if (Math.abs(dx) > g.edge + tol || Math.abs(dy) > g.edge + tol) return;
        var f = self._tileCorners(g, t);
        if (!f.every(function (p) { return p[2]; })) return;
        // overlapping tiles: the one whose centre is closest wins
        if ((g.edge >= 3 ? inside(f) : (Math.abs(dx) <= tol && Math.abs(dy) <= tol)) && dx * dx + dy * dy < best) { best = dx * dx + dy * dy; hit = t; hv = k; }
      });
    });
    return hit ? { t: hit, k: hv, x: x, y: y, r: r } : null;
  };
  P._globeHover = function (g, e) {
    var h = this._globeHit(g, e); if (!h) { g.tip.style.display = 'none'; return; }
    g.tip.textContent = h.obj ? this._globeObjText(h.obj) : h.here ? (h.id != null ? 'Tile ' + h.id + ' (this tile)' : 'This tile') : 'Tile ' + h.t[0] + ' \u00b7 ' + h.k;
    g.tip.style.display = 'block';
    g.tip.style.left = Math.min(h.x + 12, h.r.width - g.tip.offsetWidth - 4) + 'px'; g.tip.style.top = Math.min(h.y + 14, h.r.height - g.tip.offsetHeight - 4) + 'px';
  };
  // cursor readout at the bottom: RA / Dec (sexagesimal and decimal, like the image viewer) and the value of each switched-on map under the cursor
  var NGP_X = -0.8676661490, NGP_Y = -0.1980763734, NGP_Z = 0.4559837762;                                    // galactic pole (J2000) and the l = 0 axes of the draw code
  P._ebvAt = function (g, ra, dec) {                                                                         // E(B-V) [mag] from the raster, bilinear in its log code; null: no data / below the range
    var E = g.ebvImg; if (!E) return null;
    var a = ra * D2R, d = dec * D2R, cd = Math.cos(d), x = cd * Math.cos(a), y = cd * Math.sin(a), z = Math.sin(d);
    var b = Math.asin(Math.max(-1, Math.min(1, NGP_X * x + NGP_Y * y + NGP_Z * z)));
    var l = Math.atan2(0.4941094279 * x - 0.4448296300 * y + 0.7469822445 * z, -0.0548755604 * x - 0.8734370902 * y - 0.4838350155 * z); if (l < 0) l += 6.283185307;
    var u = l / 6.283185307 * E.w - 0.5, v = (1.5707963 - b) / 3.1415927 * E.h - 0.5, u0 = Math.floor(u), v0 = Math.floor(v), fu = u - u0, fv = v - v0;
    var u1 = (u0 + 1 + E.w) % E.w; u0 = (u0 + E.w) % E.w; var v1 = Math.min(E.h - 1, Math.max(0, v0 + 1)); v0 = Math.max(0, Math.min(E.h - 1, v0));
    var c = (E.a[v0 * E.w + u0] * (1 - fu) + E.a[v0 * E.w + u1] * fu) * (1 - fv) + (E.a[v1 * E.w + u0] * (1 - fu) + E.a[v1 * E.w + u1] * fu) * fv;
    return c < 0.5 ? null : Math.pow(10, E.lo + c / 255 * (E.hi - E.lo));
  };
  P._globeReadout = function (g) {
    if (!g.rd || !g.view) return;
    var p = g.ptr && this._globeUnproj(g, g.ptr[0], g.ptr[1]), parts = [], maps = [];
    if (!p) { g.rd1.textContent = 'RA: \u2013   |   Dec: \u2013'; g.rd2.textContent = ''; return; }
    parts.push('RA: ' + fmtRA(p[0], 2) + ' ' + p[0].toFixed(5), 'Dec: ' + fmtDec(p[1], 1) + ' ' + (p[1] >= 0 ? '+' : '\u2212') + Math.abs(p[1]).toFixed(5));
    if (g.layers.ebv && g.ebvImg) {
      var e = this._ebvAt(g, p[0], p[1]);
      maps.push('E(B-V)=' + (e === null ? '<' + Math.pow(10, g.ebvImg.lo).toFixed(3) : e < 0.1 ? e.toFixed(4) : e < 10 ? e.toFixed(3) : e.toFixed(1)));
    }
    if (g.layers.ecl) {                                                                                      // ecliptic latitude and the zodiacal excess relative to the ecliptic (the band's profile)
      var a = p[0] * D2R, d = p[1] * D2R, be = Math.asin(Math.max(-1, Math.min(1, Math.sin(d) * CE - Math.cos(d) * Math.sin(a) * SE))) * R2D;
      maps.push('Zodi=' + Math.round(100 / (1 + (be / ECL_B0) * (be / ECL_B0))) + '% of ecliptic (\u03b2=' + (be >= 0 ? '+' : '\u2212') + Math.abs(be).toFixed(1) + '\u00b0)');
    }
    g.rd1.textContent = parts.join('   |   '); g.rd2.textContent = maps.join('   |   ');
  };
  P._globeSize = function (g) { return Math.min(g.cv.clientWidth, g.cv.clientHeight) || 400; };
  P._globeOpen = function () {
    var self = this, g = this._globeDlg(); if (g.win && !g.win.closed) g.win.focus(); else g.show();
    var wd = this.imgToWorld(this.W / 2, this.H / 2); if (!wd) return;
    g.here = { ra: wd[0], dec: wd[1] };
    var c = [[0, 0], [this.W, 0], [this.W, this.H], [0, this.H]].map(function (p) { return self.imgToWorld(p[0], p[1]); });
    g.footprint = c;
    g.st.lam = wd[0] * D2R; g.st.phi = wd[1] * D2R; g.st.R = this._globeSize(g) * 0.42;     // whole sphere first ...
    if (g.sky) { this._globeDraw(); this._globeGoTo(g, true); return; }
    g.info.textContent = 'Loading sky map …'; this._globeDraw();
    var url = this.opts.skymap || SKYMAP_URL;
    fetch(url).then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); }).then(function (j) {
      g.sky = j; g.info.textContent = ''; self._globeIndex(j.dso); self._globeParents(g); g.stars = j.stars ? self._globeStars(j.stars) : null;
      if (j.mw && j.mw.png) {
        var im = new Image(); im.onload = function () {
          var c = document.createElement('canvas'); c.width = j.mw.w; c.height = j.mw.h; var x = c.getContext('2d'); x.drawImage(im, 0, 0);
          var px = x.getImageData(0, 0, c.width, c.height).data, a = new Float32Array(c.width * c.height);
          for (var k = 0; k < a.length; k++) a[k] = px[k * 4];
          g.mwImg = { a: a, w: c.width, h: c.height, bmax: j.mw.bmax, px: 360 / c.width }; self._globeDraw();
        };
        im.src = 'data:image/png;base64,' + j.mw.png;
      } self._globeDraw(); setTimeout(function () { if (!g.searched) self._globeGoTo(g, true); }, 250);       // not over a search made in the meantime
    }).catch(function (e) { g.info.textContent = 'Sky map data not available (' + url + '): ' + e.message; });
  };
  // ... then zoom in to a 15 x 15 degree field centred on the tile
  P._globeGoTo = function (g, animate, to) {                // to = { ra, dec, fov } (degrees); default: this tile, 15 degrees wide
    var self = this, s = g.st, sz = this._globeSize(g), t0 = performance.now(), dur = animate ? 1500 : 0;
    to = to || { ra: g.here.ra, dec: g.here.dec, fov: 15 };
    var R1 = Math.min(sz / (2 * Math.sin(0.25 * D2R)), sz / (2 * Math.sin(to.fov / 2 * D2R)));
    var l0 = s.lam, p0 = s.phi, R0 = s.R, l1 = to.ra * D2R, p1 = to.dec * D2R;
    var dl = ((l1 - l0 + 3 * Math.PI) % (2 * Math.PI)) - Math.PI;
    (g.win || root).cancelAnimationFrame(g._raf);
    (function step(now) {
      var u = dur ? Math.min(1, (now - t0) / dur) : 1, e = 1 - Math.pow(1 - u, 3);
      s.lam = l0 + dl * e; s.phi = p0 + (p1 - p0) * e; s.R = R0 * Math.pow(R1 / R0, e); self._globeDraw();
      if (u < 1) g._raf = (g.win || root).requestAnimationFrame(step);
    })(t0);
  };

  // ---- search: names and coordinates -> position -> covering tile
  // trig of every deep-sky object is stored once (o[4] = ra [rad], o[5] = cos dec, o[6] = sin dec, o[7..9] = unit vector for the quick visibility test): drawing 100,000 objects stays cheap
  // the filter row appears when the data have redshifts; mass and catalogue boxes when they have masses / several catalogues
  P._globeFilterUI = function (g, hasAttr, hasM, present) {
    if (!hasAttr || !g.cf) return;
    g.cf.style.display = ''; g.fmWrap.style.display = hasM ? '' : 'none';
    var cats = (g.cats || []).map(function (c, i) { return [c, i]; }).filter(function (x) { return (present >> x[1]) & 1; });
    g.fcat.textContent = ''; var o0 = el('option', '', g.fcat, 'All catalogues'); o0.value = '0';
    cats.forEach(function (x) { var o = el('option', '', g.fcat, x[0]); o.value = String(1 << x[1]); });
    g.fcat.style.display = cats.length > 1 ? '' : 'none';
  };
  P._globeIndex = function (dso) {
    for (var k in dso) dso[k].forEach(function (o) { var d = o[2] * D2R; o[4] = o[1] * D2R; o[5] = Math.cos(d); o[6] = Math.sin(d); o[7] = o[5] * Math.cos(o[4]); o[8] = o[5] * Math.sin(o[4]); o[9] = o[6]; });
  };
  function skyExtraUrl(self) { return self.opts.skyextra || (self.opts.skymap || SKYMAP_URL).replace(/[^\/]*$/, '') + 'skyextra.json'; }
  // NGC/IC/Messier, PGC galaxies, Abell/ACO clusters and the alias names: one optional file (skyextra.json), fetched when first needed
  P._globeExtra = function (g) {
    if (g.extraP) return g.extraP;
    var self = this;
    return (g.extraP = fetch(skyExtraUrl(this)).then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); }).then(function (j) {
      self._globeMerge(g, j); g.extraOk = true; self._globeDraw();
    }).catch(function () { g.extraOk = false; g.names = []; }));       // missing file: the d3-celestial objects of skymap.json still work
  };
  // skyextra.json -> the globe: objects per group, the optional PGC blob, alias names, and per-object attributes (redshift, M500 [1e14 Msun], catalogue mask) at o[10..12]
  P._globeMerge = function (g, j) {
    var D = g.sky.dso, add = {}, k;
    for (k in j.dso) add[k] = j.dso[k].slice();
    if (j.pgc) {                                           // RA u16 | Dec u16 | PGC u32 | mag u8 (x10, 255 = unknown), 9 bytes each
      var bin = atob(j.pgc.b), n = j.pgc.n, u = new Uint8Array(bin.length), a = add.gal || (add.gal = []);
      for (var i = 0; i < bin.length; i++) u[i] = bin.charCodeAt(i);
      var dv = new DataView(u.buffer);
      for (i = 0; i < n; i++) { var q = i * 9, mg = dv.getUint8(q + 8); a.push(['PGC ' + dv.getUint32(q + 4, true), dv.getUint16(q, true) / 65535 * 360, dv.getUint16(q + 2, true) / 65535 * 180 - 90, mg === 255 ? null : mg / 10]); }
    }
    for (k in add) { this._globeIndex({ x: add[k] }); D[k] = (D[k] || []).concat(add[k]); D[k].sort(function (p, q) { return (p[3] === null ? 99 : p[3]) - (q[3] === null ? 99 : q[3]); }); }
    g.cats = j.cats || g.cats || []; var present = 0, hasM = false, hasAttr = false;
    for (var ag in (j.attr || {})) {
      var am = j.attr[ag]; hasAttr = true;
      (D[ag] || []).forEach(function (o) { var at = am[o[0]]; if (at) { o[10] = at[0]; o[11] = at[1]; o[12] = at[2]; present |= at[2] | 0; if (at[1] !== null) hasM = true; } });
    }
    g.names = (g.names || []).concat(j.names || []); g.nameIdx = null;
    if (j.releases) this._globeReleases(g, j.releases);
    if (j.ebv && j.ebv.png) this._globeEbv(g, j.ebv);;
    ['sz'].forEach(function (k2) { if (g.togLb && g.togLb[k2] && D[k2] && D[k2].length) g.togLb[k2].style.display = ''; });
    if (g.twSel) [].forEach.call(g.twSel.options, function (op) { op.hidden = !(D[op.value] && D[op.value].length); });
    this._globeFilterUI(g, hasAttr, hasM, present);
  };
  var CONST_LATIN = 'And Andromeda;Ant Antlia;Aps Apus;Aqr Aquarius;Aql Aquila;Ara Ara;Ari Aries;Aur Auriga;Boo Bootes;Cae Caelum;Cam Camelopardalis;Cnc Cancer;CVn Canes Venatici;CMa Canis Major;CMi Canis Minor;Cap Capricornus;Car Carina;Cas Cassiopeia;Cen Centaurus;Cep Cepheus;Cet Cetus;Cha Chamaeleon;Cir Circinus;Col Columba;Com Coma Berenices;CrA Corona Australis;CrB Corona Borealis;Crv Corvus;Crt Crater;Cru Crux;Cyg Cygnus;Del Delphinus;Dor Dorado;Dra Draco;Equ Equuleus;Eri Eridanus;For Fornax;Gem Gemini;Gru Grus;Her Hercules;Hor Horologium;Hya Hydra;Hyi Hydrus;Ind Indus;Lac Lacerta;Leo Leo;LMi Leo Minor;Lep Lepus;Lib Libra;Lup Lupus;Lyn Lynx;Lyr Lyra;Men Mensa;Mic Microscopium;Mon Monoceros;Mus Musca;Nor Norma;Oct Octans;Oph Ophiuchus;Ori Orion;Pav Pavo;Peg Pegasus;Per Perseus;Phe Phoenix;Pic Pictor;Psc Pisces;PsA Piscis Austrinus;Pup Puppis;Pyx Pyxis;Ret Reticulum;Sge Sagitta;Sgr Sagittarius;Sco Scorpius;Scl Sculptor;Sct Scutum;Ser Serpens;Sex Sextans;Tau Taurus;Tel Telescopium;Tri Triangulum;TrA Triangulum Australe;Tuc Tucana;UMa Ursa Major;UMi Ursa Minor;Vel Vela;Vir Virgo;Vol Volans;Vul Vulpecula';
  // normalised designation: 'ngc 0224', 'NGC224' -> 'NGC224'; 'Abell 2744' -> 'ACO2744'; 'Messier 51' -> 'M51'
  function nkey(t) { return t.toUpperCase().replace(/[\s_]+/g, '').replace(/^ABELL/, 'ACO').replace(/^MESSIER/, 'M').replace(/^([A-Z]+)0+(?=\d)/, '$1'); }
  // '187.5 12.3', '12 34 56.7 +12 34 56', '12h34m56s -12d34m56s', '12:34:56 +12:34:56' -> { ra, dec } in degrees, else null
  function parseCoord(t) {
    t = t.trim();
    var m = t.match(/^([+-]?\d+(?:\.\d+)?)[\s,;]+([+-]?\d+(?:\.\d+)?)$/);
    if (m) { var r = +m[1], d = +m[2]; return r >= 0 && r <= 360 && Math.abs(d) <= 90 ? { ra: r % 360, dec: d } : null; }
    var p = t.replace(/[hdms°'"′″:,;]/gi, ' ').trim().split(/\s+/);
    if (p.length < 4 || p.length > 6 || !p.every(function (x) { return /^[+-]?\d+(\.\d+)?$/.test(x); })) return null;
    var k = -1; for (var i = 1; i < p.length; i++) if (/^[+-]/.test(p[i])) { k = i; break; }
    if (k < 1 || k > 3) return null;
    function sx(a) { var v = 0, f = 1; a.forEach(function (x, j) { v += Math.abs(+x) / f; f *= 60; }); return v; }
    var ra = sx(p.slice(0, k)) * 15, dec = (p[k][0] === '-' ? -1 : 1) * sx(p.slice(k));
    return ra < 360 && Math.abs(dec) <= 90 ? { ra: ra, dec: dec } : null;
  }
  // local index: every drawn deep-sky object + the aliases (Messier numbers, common names, NGC/IC duplicates) + constellations + HIP numbers
  P._globeLookup = function (g, text) {
    var sky = g.sky, key = nkey(text), hip = key.match(/^HIP(\d+)$/);
    if (hip && g.stars) { var S = g.stars; for (var i = 0; i < S.n; i++) if (S.hip[i] === +hip[1]) return { ra: S.ra[i] * R2D, dec: Math.asin(S.sd[i]) * R2D, name: 'HIP ' + hip[1], fov: 3 }; }
    if (!g.nameIdx) {
      var ix = g.nameIdx = new Map();
      function put(n, ra, dec, fov, grp, ref) { var k = nkey(n); if (k && !ix.has(k)) ix.set(k, { ra: ra, dec: dec, name: n, fov: fov, grp: grp, ref: ref }); }
      (g.names || []).forEach(function (a) { put(a[0], a[1], a[2], 3, a[3]); });
      for (var gr in sky.dso) sky.dso[gr].forEach(function (o) { put(o[0], o[1], o[2], gr === 'cl' || gr === 'sz' ? 4 : 3, gr, o); });
      (sky.names || []).forEach(function (n) { put(n[1].replace(/\s/g, ' '), n[2], n[3], 40); });            // English names (d3-celestial) ...
      var pos = {}; (sky.names || []).forEach(function (n) { pos[n[0]] = n; });
      CONST_LATIN.split(';').forEach(function (e) { var n = pos[e.slice(0, e.indexOf(' '))]; if (n) put(e.slice(e.indexOf(' ') + 1), n[2], n[3], 40); });   // ... Latin names ('Fornax', 'Ursa Major') ...
      (sky.names || []).forEach(function (n) { put(n[0], n[2], n[3], 40); });                                  // ... and IAU abbreviations ('For'), last: designations win
    }
    var hit = g.nameIdx.get(key); if (hit) return hit;
    if (key.length >= 4 && !/\d$/.test(key)) { var best = null; g.nameIdx.forEach(function (v, k) { if (k.indexOf(key) === 0 && !/\d$/.test(k) && (!best || k.length < best[0].length)) best = [k, v]; }); if (best) return best[1]; }   // 'whirlpool' -> Whirlpool Galaxy
    return null;
  };
  // anything else: CDS Sesame (SIMBAD, NED, VizieR); where the browser may not reach it, NED's name resolver (also available through the proxy)
  P._globeOnline = function (text) {
    var self = this;
    return fetch('https://cds.unistra.fr/cgi-bin/nph-sesame/-oI/SNV?' + encodeURIComponent(text)).then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.text(); }).then(function (t) {
      var m = t.match(/^%J\s+([\d.]+)\s+([+-]?[\d.]+)/m);
      if (!m) { var e = new Error("'" + text + "' is not known to SIMBAD, NED or VizieR"); e.notFound = true; throw e; }
      var parts = t.split(/^#=([SNV])=.*$/m), ned = false;           // [preamble, 'S', body, 'N', body, ...]
      for (var q = 1; q < parts.length; q += 2) if (parts[q] === 'N' && /^%J\s/m.test(parts[q + 1])) { var nm = parts[q + 1].match(/^%I\.0\s+(.+)$/m); ned = nm ? nm[1].trim() : true; }
      return { ra: +m[1], dec: +m[2], name: text, fov: 3, online: true, ned: ned };
    }).catch(function (e) {
      if (e.notFound) throw e;
      return self._nedLookup(text).then(function (d) {
        var p = d.Preferred && d.Preferred.Position; if (!p) throw new Error("NED has no position for '" + text + "'");
        return { ra: +p.RA, dec: +p.Dec, name: text, fov: 3, online: true, ned: (d.Preferred && d.Preferred.Name) || true };
      }, function (e2) { throw new Error(/does not know/.test(e2.message) ? "'" + text + "' not found (local list, Sesame unreachable, " + e2.message + ')' : "Cannot resolve '" + text + "' online: " + e2.message); });
    });
  };
  // the tile that covers a position: a deep tile (17') if there is one, else a wide tile (32'); parents switched off only as a last resort
  P._tileAt = function (g, ra, dec) {
    var sky = g.sky, hs = (sky.tileSize || 0.5333) / 2, cand = [];
    Object.keys(sky.tiles).forEach(function (k) {
      sky.tiles[k].forEach(function (t) {
        var dd = dec - t[2]; if (Math.abs(dd) > 0.4) return;
        var kc = Math.max(0.05, Math.cos(t[2] * D2R)), dr = ((ra - t[1] + 540) % 360) - 180; if (Math.abs(dr) * kc > 0.4) return;
        var c = t[3], poly = [], ext = 0, lo = 1e9, hi = -1e9;
        for (var i = 0; i < 4; i++) {
          var px = c ? c[2 * i] / 1000 : (i === 0 || i === 3 ? -hs : hs) / kc, py = c ? c[2 * i + 1] / 1000 : (i < 2 ? -hs : hs);
          poly.push([px, py]); lo = Math.min(lo, py); hi = Math.max(hi, py);
        }
        var ins = false, j;
        for (i = 0, j = 3; i < 4; j = i++) if ((poly[i][1] > dd) !== (poly[j][1] > dd) && dr < (poly[j][0] - poly[i][0]) * (dd - poly[i][1]) / (poly[j][1] - poly[i][1]) + poly[i][0]) ins = !ins;
        if (ins) cand.push({ t: t, k: k, deep: !!(c && hi - lo < 0.4), off: !!g.off[k], d: Math.hypot(dr * kc, dd) });
      });
    });
    cand.sort(function (a, b) { return (a.off - b.off) || (b.deep - a.deep) || (a.d - b.d); });
    return { best: cand[0] || null, n: cand.length };
  };
  // ---- tiles that contain objects of one class
  var TW_CLASSES = [['pn', 'Planetary nebulae', 'planetary nebula'], ['cl', 'Galaxy clusters (Abell/ACO)', 'galaxy cluster'], ['gc', 'Globular clusters', 'globular cluster'], ['nb', 'Galactic nebulae', 'galactic nebula'], ['gal', 'Galaxies (to mag 14)', 'galaxy'], ['hcg', 'Hickson compact groups', 'Hickson compact group'], ['arp', 'Arp galaxies', 'Arp galaxy'], ['sz', 'SZ / X-ray clusters', 'SZ / X-ray cluster']];
  // -> [{ id, parents: [survey, ...], n, names: [first objects], ra, dec, t, k }] sorted by the number of objects (then tile number); the footprint polygons are tested, with a declination-band index
  P._tilesWith = function (g, grp, maglim) {
    var sky = g.sky, hs = (sky.tileSize || 0.5333) / 2, bands = {}, recs = [];
    Object.keys(sky.tiles).forEach(function (k) {
      sky.tiles[k].forEach(function (t) {
        var c = t[3], kc = Math.max(0.05, Math.cos(t[2] * D2R)), poly = [], ylo = 1e9, yhi = -1e9, xlo = 1e9, xhi = -1e9;
        for (var i = 0; i < 4; i++) {
          var px = c ? c[2 * i] / 1000 : (i === 0 || i === 3 ? -hs : hs) / kc, py = c ? c[2 * i + 1] / 1000 : (i < 2 ? -hs : hs);
          poly.push([px, py]); ylo = Math.min(ylo, py); yhi = Math.max(yhi, py); xlo = Math.min(xlo, px); xhi = Math.max(xhi, px);
        }
        var r = { t: t, k: k, poly: poly, ylo: ylo, yhi: yhi, xlo: xlo, xhi: xhi, n: 0, names: [], objs: [] }; recs.push(r);
        for (var b = Math.floor((t[2] + ylo) / 2); b <= Math.floor((t[2] + yhi) / 2); b++) (bands[b] || (bands[b] = [])).push(r);
      });
    });
    (sky.dso[grp] || []).forEach(function (o) {
      if (grp === 'gal' && (o[3] === null || o[3] > maglim)) return;
      if (g.flt && FILT[grp] && !passF(g.flt, o)) return;
      var list = bands[Math.floor(o[2] / 2)]; if (!list) return;
      for (var q = 0; q < list.length; q++) {
        var r = list[q], dd = o[2] - r.t[2]; if (dd < r.ylo || dd > r.yhi) continue;
        var dr = ((o[1] - r.t[1] + 540) % 360) - 180; if (dr < r.xlo || dr > r.xhi) continue;
        var P4 = r.poly, ins = false, j = 3;
        for (var i = 0; i < 4; j = i++) if ((P4[i][1] > dd) !== (P4[j][1] > dd) && dr < (P4[j][0] - P4[i][0]) * (dd - P4[i][1]) / (P4[j][1] - P4[i][1]) + P4[i][0]) ins = !ins;
        if (ins) { r.n++; r.objs.push([o[0], o[1], o[2], typeof o[10] === 'number' ? o[10] : null, typeof o[11] === 'number' ? o[11] : null]); if (r.names.length < 3) r.names.push(o[0]); }
      }
    });
    var by = new Map();                                                                  // one row per tile number (the same tile is listed under several surveys)
    recs.forEach(function (r) {
      if (!r.n) return; var id = String(r.t[0]), e = by.get(id);
      if (!e) by.set(id, { id: id, parents: [r.k], n: r.n, names: r.names, objs: r.objs, ra: r.t[1], dec: r.t[2], t: r.t, k: r.k });
      else if (e.parents.indexOf(r.k) < 0) e.parents.push(r.k);
    });
    return Array.from(by.values()).sort(function (a, b) { return (b.n - a.n) || (a.id < b.id ? -1 : 1); });
  };
  // for scripts: tiles that contain objects of a class ('pn', 'cl', 'gc', 'nb', 'gal'; galaxies to maglim, default 14) -> Promise of [{ id, parents, n, names, objs: [[name, ra, dec, z|null, M500|null], ...], ra, dec }], most objects first. Opens the sky map data if needed.
  P.tilesWith = function (grp, maglim) {
    var self = this;
    if (!TW_CLASSES.some(function (c) { return c[0] === grp; })) return Promise.reject(new Error("Unknown class '" + grp + "' (" + TW_CLASSES.map(function (c) { return c[0]; }).join(', ') + ')'));
    return new Promise(function (resolve, reject) {
      if (!self._gd) self._globeOpen();
      var t0 = Date.now();
      (function wait() {
        var g = self._gd;
        if (g && g.sky) return self._globeExtra(g).then(function () {
          resolve(self._tilesWith(g, grp, maglim === undefined ? 14 : maglim).map(function (r) { return { id: r.id, parents: r.parents, n: r.n, names: r.names, objs: r.objs, ra: r.ra, dec: r.dec }; }));
        });
        if (Date.now() - t0 > 15000) return reject(new Error('Sky map data not available'));
        setTimeout(wait, 100);
      })();
    });
  };
  P._globeTilesCsv = function (g, sep) {
    var q = function (v) { v = String(v); return sep === ',' && /[",\n]/.test(v) ? '"' + v.replace(/"/g, '""') + '"' : v; };
    var rows = [];
    g.twRes.forEach(function (r) { r.objs.forEach(function (o) { rows.push([r.id, r.parents.join('/'), o[0], deg5(o[1]), deg5(o[2]), o[3] === null ? '' : o[3], o[4] === null ? '' : o[4]].map(q).join(sep)); }); });
    return ['tile', 'surveys', 'object', 'ra_deg', 'dec_deg', 'z', 'm500_1e14msun'].join(sep) + '\n' + rows.join('\n') + '\n';        // one line per object
  };
  P._globeTilesClear = function (g) {
    g.twRes = null; g.twSet = null; g.twMark = null; g.twList.style.display = 'none'; g.twList.textContent = ''; g.twMsg.textContent = '';
    [g.twCopy, g.twCsv, g.twClr].forEach(function (b) { b.style.display = 'none'; }); this._globeDraw();
  };
  P._globeTilesList = function (g, grp) {
    var self = this, label = (TW_CLASSES.filter(function (c) { return c[0] === grp; })[0] || [0, grp, grp])[2];
    if (!g.sky) { g.twMsg.textContent = 'The sky map data are still loading.'; return; }
    g.twMsg.textContent = 'Counting \u2026';
    return this._globeExtra(g).then(function () {
      var res = self._tilesWith(g, grp, 14); res.cls = grp; g.twRes = res;
      g.twSet = res.map(function (r) { return { t: r.t, k: r.k }; });
      g.twList.textContent = '';
      var tb = el('table', 'euz-gtt', g.twList), hr = el('tr', 'euz-gth', el('thead', '', tb));
      var hasZ = res.some(function (r) { return r.objs.some(function (o) { return o[3] !== null || o[4] !== null; }); });
      ['Tile', 'Survey', 'Target', 'RA, Dec (deg)'].concat(hasZ ? ['z \u00b7 M500'] : [], ['']).forEach(function (h) { el('th', '', hr, h); });
      tb = el('tbody', '', tb);
      res.forEach(function (r) {
        var row = el('tr', 'euz-gtr', tb), shown = r.objs.slice(0, 3);
        el('td', 'euz-gtid', row, r.id); el('td', '', row, r.parents.join('/'));
        var tn = el('td', 'euz-gtn', row), tc = el('td', 'euz-gtp', row), tz = hasZ ? el('td', 'euz-gtz', row) : null, tk = el('td', 'euz-gtk', row);       // targets | coordinates (selectable text) | copy icons, one line per target
        shown.forEach(function (o) {
          el('div', '', tn, o[0]); var txt = posTxt(o[1], o[2]); el('div', '', tc, txt);
          if (tz) el('div', '', tz, [o[3] === null ? '' : o[3], o[4] === null ? '' : o[4]].join(' \u00b7 ').replace(/^ \u00b7 $/, ''));
          var cb = el('button', 'euz-gcp', el('div', '', tk)); cb.type = 'button'; cb.title = 'Copy ' + txt; cb.setAttribute('aria-label', 'Copy coordinates of ' + o[0]); copyIcon(cb);
          cb.addEventListener('click', function (e) {
            e.stopPropagation(); clip(g.win, txt, function (ok) { cb.classList.add(ok ? 'euz-gok' : 'euz-gno'); setTimeout(function () { cb.classList.remove('euz-gok', 'euz-gno'); }, 1200); g.twMsg.textContent = ok ? 'Copied ' + txt : 'Copy failed: select the coordinates and copy by hand.'; });
          });
        });
        if (r.objs.length > shown.length) { el('div', '', tn, '\u2026'); el('div', '', tc); if (tz) el('div', '', tz); el('div', '', tk); }
        row.addEventListener('click', function () {
          var sl = (g.win || root).getSelection && (g.win || root).getSelection(); if (sl && String(sl).length) return;       // selecting coordinates must not fly away
          g.sel = { t: r.t, k: r.k }; g.selObj = null; g.twMark = { objs: r.objs, grp: grp }; g.searched = true; g.selTxt.textContent = 'Selected: tile ' + r.id + ' \u00b7 ' + r.parents.join('/'); self._globeGoTo(g, true, { ra: r.ra, dec: r.dec, fov: 2.5 });
        });
      });
      g.twList.style.display = res.length ? 'block' : 'none';
      g.twMsg.textContent = res.length + ' tile' + (res.length === 1 ? '' : 's') + ' with a ' + label + (grp === 'gal' ? ' (mag \u2264 14)' : '') + (res.length ? '' : ': none') + (g.extraOk === false ? ' (skyextra.json not loaded: partial list)' : '');
      [g.twCopy, g.twCsv, g.twClr].forEach(function (b) { b.style.display = res.length ? '' : 'none'; }); g.twClr.style.display = '';
      self._globeDraw();
    });
  };
  // a tile by its number: the entry that is shown (a survey that is switched on, a deep tile before a wide one), the other surveys that list it, and its centre
  P._tileById = function (g, id) {
    var sky = g.sky, hits = [];
    Object.keys(sky.tiles).forEach(function (k) { sky.tiles[k].forEach(function (t) { if (String(t[0]) === String(id)) hits.push({ t: t, k: k }); }); });
    if (!hits.length) throw new Error('Tile ' + id + ' is not in the DR1 tiling.');
    function deep(h) { var c = h.t[3]; return c ? (Math.max(c[1], c[3], c[5], c[7]) - Math.min(c[1], c[3], c[5], c[7])) / 1000 < 0.4 : false; }
    hits.sort(function (a, b) { return (!!g.off[a.k] - !!g.off[b.k]) || (deep(b) - deep(a)) || (sky.tiles[b.k].length - sky.tiles[a.k].length); });
    var h = hits[0], c = h.t[3], dr = 0, dd = 0;
    if (c) for (var i = 0; i < 4; i++) { dr += c[2 * i] / 4000; dd += c[2 * i + 1] / 4000; }       // centre of the footprint (the table's RA/Dec is the mean of the detected objects)
    return { ra: ((h.t[1] + dr) % 360 + 360) % 360, dec: h.t[2] + dd, name: 'Tile ' + id, fov: 2.5, tile: { t: h.t, k: h.k, others: hits.slice(1).map(function (o) { return o.k; }) } };
  };
  P._globeSearch = function (g, text) {
    var self = this; text = (text || '').trim(); if (!text) return;
    function say(msg) { g.selTxt.textContent = ''; g.selTxt.appendChild(document.createTextNode(msg)); }
    if (!g.sky) { say('The sky map data are still loading.'); return; }
    say('Searching …');
    var rq = ++g.rq;
    this._globeExtra(g).then(function () {
      var tm = text.match(/^(?:tile[\s_-]*)?(\d{9})$/i);                              // nine digits = a Euclid tile number ('102140334', 'TILE102140334')
      if (tm) return self._tileById(g, tm[1]);
      var c = parseCoord(text), r = c ? Object.assign(c, { name: c.ra.toFixed(4) + ', ' + (c.dec >= 0 ? '+' : '') + c.dec.toFixed(4), fov: 3, coords: true }) : self._globeLookup(g, text);
      return r || self._globeOnline(text);
    }).then(function (r) {
      if (rq !== g.rq) return;
      if (g.twRes) self._globeTilesClear(g);                                         // a new search closes the tile list and its outlines
      if (r.tile) {                                                                   // a tile number: rotate to it and highlight it, nothing else to resolve
        g.selObj = null; g.sel = { t: r.tile.t, k: r.tile.k }; g.selTxt.textContent = '';
        g.selTxt.appendChild(document.createTextNode('Tile ' + r.tile.t[0] + ' \u00b7 ' + r.tile.k + (r.tile.others.length ? ' (also ' + r.tile.others.join(', ') + ')' : '') + ' \u00b7 ' + r.ra.toFixed(3) + ', ' + (r.dec >= 0 ? '+' : '') + r.dec.toFixed(3)));
        g.searched = true; self._globeGoTo(g, true, { ra: r.ra, dec: r.dec, fov: r.fov }); return;
      }
      var tl = self._tileAt(g, r.ra, r.dec), b = tl.best, pos = r.ra.toFixed(3) + ', ' + (r.dec >= 0 ? '+' : '') + r.dec.toFixed(3);
      g.selObj = { name: r.name, kind: 'target', ra: r.ra, dec: r.dec, z: r.ref && r.ref[10], M: r.ref && r.ref[11], cats: r.ref && r.ref[12], grp: r.grp, coords: !!r.coords, noLinks: !!r.coords || r.fov >= 40, ned: r.ned !== undefined ? r.ned : hasNed(r.grp) }; g.sel = b ? { t: b.t, k: b.k } : null;
      g.selTxt.textContent = '';
      g.selTxt.appendChild(document.createTextNode((r.coords ? pos : r.name + ' (' + pos + ')') + propsTxt(g, g.selObj) + ' · ' + (b ? (b.deep ? 'deep' : 'wide') + ' tile ' + b.t[0] + ' · ' + b.k + (tl.n > 1 ? ' (+' + (tl.n - 1) + ' more)' : '') : 'no DR1 tile here') + (r.coords ? '' : ' · ')));
      if (!r.coords && r.fov < 40) addLinks(g.selTxt, r.name, r.ned !== undefined ? r.ned : hasNed(r.grp));         // not for constellations
      g.searched = true;
      self._globeGoTo(g, true, { ra: r.ra, dec: r.dec, fov: b ? Math.min(r.fov, 2.5) : r.fov });
    }, function (e) { if (rq === g.rq) say(e.message); });
  };
  P._globePop = function (g) {
    var self = this; if (g.win && !g.win.closed) { g.win.focus(); return; }
    var w = root.open('', 'euzoom-skymap', 'popup=yes,location=no,toolbar=no,menubar=no,status=no,scrollbars=no,resizable=yes,width=' + Math.max(440, g.root.offsetWidth) + ',height=' + (g.root.offsetHeight + 30));
    if (!w) { g.info.textContent = 'Pop-up blocked: allow pop-ups for this site to use a separate window'; return; }
    var d = w.document; d.title = 'EuZoom sky map'; d.body.style.cssText = 'margin:0;background:#05070a';
    var st = d.createElement('style'); st.textContent = CSS + '.euz-pop{position:fixed;left:0;top:0;right:0;bottom:0;border-radius:0}.euz-pop .euz-dlg{resize:none;border:0;border-radius:0;max-width:none;max-height:none}.euz-pop .euz-dh{cursor:default}'; d.head.appendChild(st);
    var wrap = d.createElement('div'); wrap.className = 'euz euz-pop'; d.body.appendChild(wrap);
    g.saved = g.root.style.cssText; g.home = g.root.parentNode; wrap.appendChild(g.root);
    g.root.style.cssText = 'position:static;display:flex;width:100%;height:100%';
    g.win = w; g.popBtn.textContent = '\u2199'; g.popBtn.title = 'Dock back into the page';
    var redraw = function () { self._globeDraw(); };
    w.addEventListener('resize', redraw); if (w.ResizeObserver) { g.ro2 = new w.ResizeObserver(redraw); g.ro2.observe(g.body); }
    w.addEventListener('pagehide', function () { self._globeDock(g, true); });
    this._globeDraw();
  };
  P._globeDock = function (g, closed) {
    var w = g.win; if (!w) return; g.win = null;
    if (g.ro2) { g.ro2.disconnect(); g.ro2 = null; }
    g.home.appendChild(g.root); g.root.style.cssText = g.saved; g.popBtn.textContent = '\u2197'; g.popBtn.title = 'Open in a separate window';
    if (!closed) try { w.close(); } catch (e) {}
    this._globeDraw();
  };
  P._globeDraw = function () {
    var g = this._gd; if (!g || !g.visible()) return;
    var cv = g.cv, dpr = (g.win || root).devicePixelRatio || 1, w = cv.clientWidth, h = cv.clientHeight; if (!w || !h) return;
    if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) { cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr); }
    var ctx = g.ctx, s = g.st, cx = w / 2, cy = h / 2, R = s.R, sp = Math.sin(s.phi), cp = Math.cos(s.phi), sky = g.sky;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.fillStyle = '#05070a'; ctx.fillRect(0, 0, w, h);
    function proj(ra, dec) {                                    // -> [x, y, visible]
      var l = ra * D2R, p = dec * D2R, dl = l - s.lam, cd = Math.cos(p), sd = Math.sin(p), cl = Math.cos(dl);
      var c = sp * sd + cp * cd * cl;
      return [cx - R * cd * Math.sin(dl), cy - R * (cp * sd - sp * cd * cl), c > 0];
    }
    g.proj = proj; g.view = { w: w, h: h };
    var fov = (2 * Math.asin(Math.min(1, (Math.min(w, h) / 2) / R))) * R2D;                // degrees across the shorter side
    // sphere limb + graticule
    if (R * 1.0 < Math.max(w, h)) { ctx.beginPath(); ctx.arc(cx, cy, R, 0, 6.2832); ctx.fillStyle = '#0a0f15'; ctx.fill(); ctx.strokeStyle = '#ffffff30'; ctx.lineWidth = 1; ctx.stroke(); }
    var step = !g.layers.grid ? 0 : fov > 120 ? 30 : fov > 50 ? 15 : fov > 20 ? 5 : fov > 6 ? 1 : 0.5;
    ctx.strokeStyle = '#ffffff1c'; ctx.lineWidth = 1; ctx.beginPath();
    if (!step) step = 1e9;
    function path(pts) { var on = false; pts.forEach(function (q) { if (q[2]) { if (on) ctx.lineTo(q[0], q[1]); else ctx.moveTo(q[0], q[1]); on = true; } else on = false; }); }
    var d, r2, pts;
    if (g.layers.grid) for (d = -90 + step; d < 90; d += step) { pts = []; for (r2 = 0; r2 <= 360; r2 += Math.max(0.25, step / 4)) pts.push(proj(r2, d)); path(pts); }
    if (g.layers.grid) for (r2 = 0; r2 < 360; r2 += step) { pts = []; for (d = -90; d <= 90; d += Math.max(0.25, step / 4)) pts.push(proj(r2, d)); path(pts); }
    ctx.stroke();
    if (!sky) return;
    // Milky Way: galactic brightness raster (see scripts/make_tiling.py), sampled per screen pixel
    this._globeMW(g, ctx, w, h, cx, cy, R);
    g.objs = [];                                               // what is drawn (screen x, y, kind, ref): for hover and click
    // stars (brightest first; the magnitude limit follows the field of view)
    if (g.layers.stars && g.stars) {
      var S = g.stars, lim = fov > 140 ? 4 : fov > 80 ? 5 : fov > 40 ? 6 : fov > 20 ? 7 : 8.4, lo = 0, hi = S.n;
      while (lo < hi) { var mid = (lo + hi) >> 1; if (S.mag[mid] <= lim) lo = mid + 1; else hi = mid; }
      ctx.fillStyle = 'rgba(232,232,222,.85)';
      for (var i = 0; i < lo; i++) {
        var dl = S.ra[i] - s.lam, cl = Math.cos(dl), c = sp * S.sd[i] + cp * S.cd[i] * cl; if (c <= 0) continue;
        var x = cx - R * S.cd[i] * Math.sin(dl), y = cy - R * (cp * S.sd[i] - sp * S.cd[i] * cl); if (x < -3 || x > w + 3 || y < -3 || y > h + 3) continue;
        g.objs.push([x, y, 0, i]);
        var rr = Math.max(0.55, 0.42 * (8.8 - S.mag[i])) * (fov < 20 ? 1.25 : 1);
        if (rr < 1) ctx.fillRect(x - rr, y - rr, 2 * rr, 2 * rr); else { ctx.beginPath(); ctx.arc(x, y, rr, 0, 6.2832); ctx.fill(); }
      }
    }
    // deep-sky objects: galaxies, globular clusters, planetary nebulae, galaxy clusters (ACO), galactic nebulae
    if (sky.dso) {
      var mlim = fov > 100 ? 9 : fov > 50 ? 11 : fov > 25 ? 12.5 : 99, lab = fov < 10;
      var v0 = cp * Math.cos(s.lam), v1 = cp * Math.sin(s.lam), v2 = sp, vmin = Math.cos(Math.asin(Math.min(1, Math.hypot(w, h) / 2 / R))) - 0.002;     // view centre; cosine of the angular radius of the canvas
      ctx.font = '10px sans-serif'; ctx.textAlign = 'left'; ctx.lineWidth = 1;
      [['gal', '#d08fd0', function (x, y) { ctx.moveTo(x + 4.5, y); ctx.ellipse(x, y, 4.5, 2.4, 0, 0, 6.2832); }],
       ['gc', '#3d8bff', function (x, y) { ctx.moveTo(x + 3.6, y); ctx.arc(x, y, 3.6, 0, 6.2832); ctx.moveTo(x - 3.6, y); ctx.lineTo(x + 3.6, y); ctx.moveTo(x, y - 3.6); ctx.lineTo(x, y + 3.6); }],
       ['pn', '#5fd0b0', function (x, y) { ctx.moveTo(x + 2.6, y); ctx.arc(x, y, 2.6, 0, 6.2832); ctx.moveTo(x - 6, y); ctx.lineTo(x - 3.4, y); ctx.moveTo(x + 3.4, y); ctx.lineTo(x + 6, y); ctx.moveTo(x, y - 6); ctx.lineTo(x, y - 3.4); ctx.moveTo(x, y + 3.4); ctx.lineTo(x, y + 6); }],
       ['cl', '#ff4040', function (x, y) { ctx.moveTo(x, y - 5); ctx.lineTo(x + 5, y); ctx.lineTo(x, y + 5); ctx.lineTo(x - 5, y); ctx.closePath(); }],
       ['nb', '#ffb347', function (x, y) { ctx.rect(x - 3.5, y - 3.5, 7, 7); }],
       ['hcg', '#ff8fb8', function (x, y) { [[-3, -3], [3, -3], [-3, 3], [3, 3]].forEach(function (d) { ctx.moveTo(x + d[0] + 1.7, y + d[1]); ctx.arc(x + d[0], y + d[1], 1.7, 0, 6.2832); }); }],
       ['arp', '#7bd88f', function (x, y) { ctx.moveTo(x - 0.5, y); ctx.ellipse(x - 2.5, y, 3, 2, 0.5, 0, 6.2832); ctx.moveTo(x + 5.5, y); ctx.ellipse(x + 2.5, y, 3, 2, -0.5, 0, 6.2832); }],
       ['sz', '#ff7a2e', function (x, y) { ctx.moveTo(x + 5, y); ctx.arc(x, y, 5, 0, 6.2832); ctx.moveTo(x + 2, y); ctx.arc(x, y, 2, 0, 6.2832); }]].forEach(function (G) {
        if (!g.layers[G[0]] || !sky.dso[G[0]]) return;
        var nomag = !!NOMAG[G[0]], flt = g.flt && FILT[G[0]] ? g.flt : null;
        if ((G[0] === 'cl' || G[0] === 'sz') && fov >= 60) return;                                       // thousands of clusters: only when zoomed in
        ctx.strokeStyle = G[1]; ctx.fillStyle = G[1]; ctx.beginPath(); var names = [], arr = sky.dso[G[0]];
        for (var k = 0, nk = arr.length; k < nk; k++) {                      // sorted by magnitude (unknown last): stop at the limit
          var o = arr[k], m = o[3];
          if (!nomag && ((m !== null && m > mlim) || (m === null && mlim < 13))) break;
          if (flt && !passF(flt, o)) continue;
          if (o[7] * v0 + o[8] * v1 + o[9] * v2 < vmin) continue;                                         // outside the field of view (no trig needed)
          var dl = o[4] - s.lam, cl = Math.cos(dl), c = sp * o[6] + cp * o[5] * cl; if (c <= 0) continue;
          var x = cx - R * o[5] * Math.sin(dl), y = cy - R * (cp * o[6] - sp * o[5] * cl); if (x < -8 || x > w + 8 || y < -8 || y > h + 8) continue;
          G[2](x, y); g.objs.push([x, y, 1, o, G[0]]); if (lab) names.push([o[0], x, y]);
        }
        ctx.stroke(); ctx.globalAlpha = 0.8; names.forEach(function (n) { ctx.fillText(n[0], n[1] + 7, n[2] + 3); }); ctx.globalAlpha = 1;
      });
    }
    // constellations
    if (g.layers.con) {
      ctx.strokeStyle = '#5b7da3'; ctx.lineWidth = 1; ctx.beginPath();
      sky.lines.forEach(function (seg) { path(seg.map(function (p) { return proj(p[0], p[1]); })); });
      ctx.stroke();
      ctx.fillStyle = '#7f98b5'; ctx.font = '11px sans-serif'; ctx.textAlign = 'center';
      sky.names.forEach(function (n) { var q = proj(n[2], n[3]); if (q[2] && q[0] > 0 && q[0] < w && q[1] > 0 && q[1] < h) ctx.fillText(n[0], q[0], q[1]); });
    }
    // DR1 tiles: exact footprints from the ESA tile table (muted yellow); overlaps show as doubled outlines
    var id = this._tileId(), skip = null, best = 0.35, self = this, mos = this._mosaic(g), mid = mos ? mos.ids : {};
    if (id == null && !mos) { var hh = g.here; Object.keys(sky.tiles).forEach(function (k) { if (g.off[k]) return; sky.tiles[k].forEach(function (t) { var dd = Math.hypot((t[1] - hh.ra) * Math.cos(hh.dec * D2R), t[2] - hh.dec); if (dd < best) { best = dd; skip = t; } }); }); }
    var edge = g.edge = (sky.tileSize || 0.5333) * D2R * R, big = edge > 5; g.skip = skip;
    ctx.fillStyle = big ? 'rgba(190,170,80,.22)' : 'rgba(190,170,80,.6)'; ctx.strokeStyle = 'rgba(205,185,95,.8)'; ctx.lineWidth = 1; ctx.beginPath();
    Object.keys(sky.tiles).forEach(function (k) {
      if (g.off[k] || REL[k]) return;
      sky.tiles[k].forEach(function (t) {
        if (t === skip || t[0] === id || mid[t[0]]) return;
        var q = proj(t[1], t[2]); if (!q[2] || q[0] < -90 || q[0] > w + 90 || q[1] < -90 || q[1] > h + 90) return;
        if (!big && edge < 2) { ctx.rect(q[0] - 1, q[1] - 1, 2, 2); return; }
        var f = self._tileCorners(g, t);
        ctx.moveTo(f[0][0], f[0][1]); ctx.lineTo(f[1][0], f[1][1]); ctx.lineTo(f[2][0], f[2][1]); ctx.lineTo(f[3][0], f[3][1]); ctx.closePath();
      });
    });
    ctx.fill(); if (big) ctx.stroke();
    Object.keys(REL).forEach(function (k) {                                          // later releases: their own colour, only what the layers below do not show
      if (g.off[k] || !sky.tiles[k] || !sky.tiles[k].length) return;
      ctx.beginPath();
      sky.tiles[k].forEach(function (t) {
        if (t === skip || t[0] === id || mid[t[0]]) return;
        var q = proj(t[1], t[2]); if (!q[2] || q[0] < -90 || q[0] > w + 90 || q[1] < -90 || q[1] > h + 90) return;
        if (!big && edge < 2) { ctx.rect(q[0] - 1, q[1] - 1, 2, 2); return; }
        var f = self._tileCorners(g, t);
        ctx.moveTo(f[0][0], f[0][1]); ctx.lineTo(f[1][0], f[1][1]); ctx.lineTo(f[2][0], f[2][1]); ctx.lineTo(f[3][0], f[3][1]); ctx.closePath();
      });
      ctx.fillStyle = REL[k][1] + (big ? ',.22)' : ',.6)'); ctx.strokeStyle = REL[k][1] + ',.85)'; ctx.fill(); if (big) ctx.stroke();
    });
    if (g.hl && sky.tiles[g.hl] && !g.off[g.hl]) {
      ctx.beginPath();
      sky.tiles[g.hl].forEach(function (t) {
        var q = proj(t[1], t[2]); if (!q[2] || q[0] < -90 || q[0] > w + 90 || q[1] < -90 || q[1] > h + 90) return;
        if (!big && edge < 2) { ctx.rect(q[0] - 1, q[1] - 1, 2, 2); return; }
        var f = self._tileCorners(g, t);
        ctx.moveTo(f[0][0], f[0][1]); ctx.lineTo(f[1][0], f[1][1]); ctx.lineTo(f[2][0], f[2][1]); ctx.lineTo(f[3][0], f[3][1]); ctx.closePath();
      });
      ctx.fillStyle = 'rgba(40,220,255,.35)'; ctx.strokeStyle = '#28dcff'; ctx.lineWidth = 1; ctx.fill(); if (big) ctx.stroke(); else { ctx.fillStyle = '#28dcff'; ctx.fill(); }
    }
    if (g.twSet && g.twSet.length) {                                                // tiles of the class listed under 'Tiles with'
      ctx.beginPath();
      g.twSet.forEach(function (r) {
        if (g.off[r.k]) return;
        var q = proj(r.t[1], r.t[2]); if (!q[2] || q[0] < -90 || q[0] > w + 90 || q[1] < -90 || q[1] > h + 90) return;
        if (edge < 3) { ctx.moveTo(q[0] + 3.5, q[1]); ctx.arc(q[0], q[1], 3.5, 0, 6.2832); return; }
        var f = self._tileCorners(g, r.t);
        ctx.moveTo(f[0][0], f[0][1]); ctx.lineTo(f[1][0], f[1][1]); ctx.lineTo(f[2][0], f[2][1]); ctx.lineTo(f[3][0], f[3][1]); ctx.closePath();
      });
      ctx.fillStyle = 'rgba(255,122,217,.30)'; ctx.strokeStyle = '#ff7ad9'; ctx.lineWidth = 1.5; ctx.fill(); ctx.stroke();
    }
    if (g.sel) {
      var sf = this._tileCorners(g, g.sel.t);
      ctx.beginPath(); ctx.moveTo(sf[0][0], sf[0][1]); ctx.lineTo(sf[1][0], sf[1][1]); ctx.lineTo(sf[2][0], sf[2][1]); ctx.lineTo(sf[3][0], sf[3][1]); ctx.closePath();
      ctx.fillStyle = 'rgba(40,220,255,.4)'; ctx.strokeStyle = '#28dcff'; ctx.lineWidth = 1.5; ctx.fill(); ctx.stroke();
      if (edge < 4) { ctx.beginPath(); ctx.arc((sf[0][0] + sf[2][0]) / 2, (sf[0][1] + sf[2][1]) / 2, 6, 0, 6.2832); ctx.stroke(); }
    }
    if (g.twMark) {                                                                 // the targets of the tile that was clicked in the list: ringed and named, whatever layers are on; hover and click work on them
      ctx.strokeStyle = '#ff7ad9'; ctx.fillStyle = '#ff7ad9'; ctx.lineWidth = 1.5; ctx.font = '11px sans-serif'; ctx.textAlign = 'left';
      g.twMark.objs.forEach(function (o) {
        var q = proj(o[1], o[2]); if (!q[2] || q[0] < -20 || q[0] > w + 20 || q[1] < -20 || q[1] > h + 20) return;
        ctx.beginPath(); ctx.arc(q[0], q[1], 7, 0, 6.2832); ctx.stroke(); ctx.fillText(o[0], q[0] + 10, q[1] + 4); g.objs.push([q[0], q[1], 1, [o[0], o[1], o[2], null], g.twMark.grp]);
      });
    }
    this._lassoDraw(g, ctx, edge, w, h);
    if (g.selObj) {
      var so = proj(g.selObj.ra, g.selObj.dec); g.selPos = so;
      if (so[2]) { ctx.beginPath(); ctx.arc(so[0], so[1], 9, 0, 6.2832); ctx.strokeStyle = '#28dcff'; ctx.lineWidth = 1.5; ctx.stroke(); }
    } else g.selPos = null;
    this._globePopPlace(g);
    // this tile (exact footprint from the image WCS) in orange; dark and dashed while it is on the far side of the globe
    g.fp = null;
    if (mos) {                                                                                      // a mosaic: each of its tiles in orange (hovering still names the tile), dark and dashed on the far side
      mos.found.forEach(function (t) {
        var q = proj(t[1], t[2]); if (q[0] < -90 || q[0] > w + 90 || q[1] < -90 || q[1] > h + 90) return;
        var bk = !q[2];
        ctx.fillStyle = bk ? 'rgba(110,55,10,.35)' : 'rgba(255,140,20,.55)'; ctx.strokeStyle = bk ? '#8a5a2a' : '#ff8c14'; ctx.lineWidth = 1.5; ctx.setLineDash(bk ? [4, 3] : []);
        ctx.beginPath();
        if (edge < 3) { if (!bk) ctx.rect(q[0] - 2, q[1] - 2, 4, 4); }
        else { var f = self._tileCorners(g, t); if (!f.every(function (p) { return p[2]; })) { ctx.setLineDash([]); return; } f.forEach(function (p, i) { if (i) ctx.lineTo(p[0], p[1]); else ctx.moveTo(p[0], p[1]); }); ctx.closePath(); }
        ctx.fill(); if (edge >= 3) ctx.stroke(); ctx.setLineDash([]);
      });
    } else if (g.footprint) {
      var f = g.fp = g.footprint.map(function (p) { return proj(p[0], p[1]); });
      ctx.beginPath(); f.forEach(function (p, i) { if (i) ctx.lineTo(p[0], p[1]); else ctx.moveTo(p[0], p[1]); }); ctx.closePath();
      var back = !proj(g.here.ra, g.here.dec)[2];                                   // centre on the far side: dark and dashed, so it reads as "hidden behind the globe"
      ctx.fillStyle = back ? 'rgba(110,55,10,.35)' : 'rgba(255,140,20,.55)'; ctx.strokeStyle = back ? '#8a5a2a' : '#ff8c14'; ctx.lineWidth = 1.5;
      if (back) ctx.setLineDash([4, 3]);
      ctx.fill(); ctx.stroke(); ctx.setLineDash([]);
      if (edge * 1 < 3) { var hq = proj(g.here.ra, g.here.dec); ctx.beginPath(); ctx.arc(hq[0], hq[1], 5, 0, 6.2832); ctx.stroke(); }
    }
    var ra0 = (s.lam * R2D + 360) % 360, de0 = s.phi * R2D;
    this._globeReadout(g);
    g.info.textContent = fov.toFixed(fov < 10 ? 1 : 0) + '° wide · centre ' + ra0.toFixed(2) + ', ' + (de0 >= 0 ? '+' : '−') + Math.abs(de0).toFixed(2);
  };

  P._openTable = function () {
    var td = this._tableDlg(); td.show();
    var any = Object.keys(this.cats).filter(function (n) { return this.cats[n].on; }, this)[0]; if (any) td.active = any;
    this._tableUpdate(); this._selectTab(td.active);
  };
  P._selectTab = function (name) {
    var td = this._td; if (!td) return; td.active = name;
    Object.keys(td.pages).forEach(function (n) { var p = td.pages[n]; p.tab.classList.toggle('euz-act', n === name); p.wrap.style.display = n === name ? '' : 'none'; });
    this._syncSelection();
  };
  P._tableUpdate = function (name) {
    var td = this._td; if (!td) return;
    var names = name ? [name] : Object.keys(td.pages); names.forEach(function (n) { this._renderPage(td.pages[n]); }, this);
    this._selectTab(td.active);
  };
  P._refreshTexts = function () { this._tableUpdate(); if (this._dd && this._dd.visible() && this._dd._o) { var d = this._dd, o = d._o, s = d._svc; this._showDetails(o, s); } };
  P._renderPage = function (page) {
    var c = this.cats[page.name], svc = c.svc, note = '', vis = this._tblInView ? this._visibleRows(c) : c.rows.slice(), n = vis.length;
    page.tab.textContent = svc.label + (!c.on ? '' : c.state === 'error' ? ' (failed)' : (c.state === 'ready' || n) ? ' (' + n.toLocaleString() + ')' : c.state === 'zoom' ? ' (zoom in)' : ' (querying …)');
    if (!c.on) note = 'Tick ' + svc.label + ' (top right) to query it.';
    else if (c.state === 'error') note = svc.label + ' query failed: ' + c.err;
    else if (c.state === 'zoom') note = n ? '' : c.msg;
    else if (c.state !== 'ready') note = n ? '' : 'waiting for ' + svc.label + ' …';
    else if (!n) note = this._tblInView ? 'No objects found in this field of view.' : 'No objects found.';
    page.note.textContent = note; page.note.style.display = note ? '' : 'none'; page.table.style.display = note ? 'none' : '';
    page.tbody.textContent = ''; page.shown = 0; page.list = [];
    if (note) return;
    page.list = vis; var s = page.sort;
    page.ths.forEach(function (th, i) { th.textContent = page.cols[i] + (i === s.col ? (s.dir > 0 ? ' ▲' : ' ▼') : ''); });
    if (s.col >= 0) {
      var self = this, key = function (o) {
        if (s.col === 0) return (o.name || '').toLowerCase();
        if (s.col === 1) return (self._typeLabel(page.name, o.type) || o.type || '').toLowerCase();
        if (s.col === 2) return o.ra; if (s.col === 3) return o.dec;
        if (s.col === 4) { var z = parseFloat(o.z); return isFinite(z) ? z : null; }
        if (s.col >= COLS.length) { var x = svc.xcols[s.col - COLS.length]; return x.num ? x.num(o) : x.get(o); }
        var r = svc.ref && svc.ref(o); return r ? r[0].toLowerCase() : null;
      };
      page.list.sort(function (a, b) { var x = key(a), y = key(b); if (x === null || x === '') return y === null || y === '' ? 0 : 1; if (y === null || y === '') return -1; return (x < y ? -1 : x > y ? 1 : 0) * s.dir; });
    }
    this._moreRows(page, 400); this._syncSelection();
  };
  P._sortPage = function (page, col) { var s = page.sort; if (s.col === col) s.dir = -s.dir; else { s.col = col; s.dir = 1; } this._renderPage(page); };
  P._moreRows = function (page, n) {
    var svc = SERVICES[page.name], end = Math.min(page.list.length, page.shown + n);
    for (; page.shown < end; page.shown++) {
      var o = page.list[page.shown], tr = el('tr', '', page.tbody), ct = this._coordText(o), ty = this._typeLabel(page.name, o.type) || o.type || '';
      tr._o = o; if (o === this.pinned) tr.className = 'euz-sel';
      el('td', '', tr, o.name); var tt = el('td', '', tr, ty); if (svc.plain) tt.style.display = 'none';
      var ra = el('td', 'euz-num', tr, ct[0]); ra.title = ct[2]; var de = el('td', 'euz-num', tr, ct[1]); de.title = ct[3];
      var zt = el('td', 'euz-num', tr, (o.z || '').trim()); if (svc.plain) zt.style.display = 'none';
      var rc = el('td', '', tr); if (!svc.ref) rc.style.display = 'none';
      var ref = svc.ref && svc.ref(o);
      (svc.xcols || []).forEach(function (x) { el('td', 'euz-num', tr, x.get(o)); });
      if (ref) { var a = el('a', '', rc, ref[0]); a.href = adsUrl(ref[0]); a.target = '_blank'; a.rel = 'noopener noreferrer'; a.dataset.bib = ref[0]; a.title = ref[1].charAt(0).toUpperCase() + ref[1].slice(1) + ' reference – click to open the ADS abstract, right-click to copy'; }
    }
  };
  P._syncSelection = function () {
    var td = this._td; if (!td) return;
    var p = td.pages[td.active]; if (!p) return;
    Array.prototype.forEach.call(p.tbody.querySelectorAll('tr.euz-sel'), function (t) { t.classList.remove('euz-sel'); });
    if (!this.pinned || this.pinnedSvc !== p.name) return;
    var i = p.list.indexOf(this.pinned); if (i < 0) return;
    if (i >= p.shown) this._moreRows(p, i - p.shown + 1);
    var tr = p.tbody.children[i]; if (tr) { tr.classList.add('euz-sel'); if (tr.scrollIntoView) tr.scrollIntoView({ block: 'nearest' }); }
  };
  // marker / row selection: ring on the image, highlighted table row, optional centring and details dialog
  P.selectObject = function (o, svcName, opts) {
    opts = opts || {}; this.pinned = o; this.pinnedSvc = svcName;
    if (opts.centre) { this.view.cx = o.ix; this.view.cy = o.iy; this._clamp(); this._queueCatalogs(); }
    if (opts.details) this._showDetails(o, svcName);
    if (this._td && this._td.visible() && this._td.active !== svcName) this._selectTab(svcName);
    this._syncSelection(); this._draw();
  };

  /* --- scale bar --- */
  P._drawScale = function () {
    if (!this.wcs) { this.scaleEl.style.display = 'none'; return; }
    this.scaleEl.style.display = 'flex';
    var arcsecPerScreen = this.wcs.pixelScaleArcsec / this.view.s, target = arcsecPerScreen * 55;
    var steps = [0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 30, 60, 120, 300, 600, 1200, 1800, 3600, 7200, 18000, 36000, 72000, 180000, 360000], best = steps[0];
    for (var i = 0; i < steps.length; i++) if (steps[i] <= target) best = steps[i];
    this.scaleBar.style.width = (best / arcsecPerScreen) + 'px';
    this.scaleTxt.textContent = best < 60 ? best + '″' : best < 3600 ? best / 60 + '′' : best / 3600 + '°';
  };

  /* --- cursor readout: sexagesimal AND decimal, pixel, FOV, magnification, arcsec per display pixel --- */
  function fmtScale(as) { return as >= 120 ? (as / 60).toFixed(2) + '′' : (as >= 10 ? as.toFixed(1) : as >= 1 ? as.toFixed(2) : as.toFixed(3)) + '″'; }
  P._readout = function () {
    if (!this.info) return;
    this._drawMag();
    var cur = this.cursor, v = this.view, parts = [], ra = '', dec = '', xy = '', wd = null;
    if (cur) {
      if (this.wcs) {
        wd = this.imgToWorld(cur[0], cur[1]); var dra = wd[0].toFixed(6), ddec = (wd[1] >= 0 ? '+' : '') + wd[1].toFixed(6);
        this.cursorText = { deg: dra + ', ' + ddec };
        ra = fmtRA(wd[0], 2) + ' ' + dra; dec = fmtDec(wd[1], 1) + ' ' + ddec.replace('-', '\u2212');   // display: true minus; clipboard text stays ASCII
      }
      xy = (Math.floor(cur[0]) + 1) + ', ' + (this.H - Math.floor(cur[1]));
    }
    // v.s = display (CSS) pixels per image pixel
    if (this.wcs) parts.push('RA: ' + ra, 'Dec: ' + dec);
    else parts.push('No WCS \u2013 pixel coordinates only');
    parts.push('x,y: ' + xy);
    if (cur && this.wcs && this.ov) {                                              // value of each switched-on overlay map under the cursor
      var ovp = this._ovReadout(wd); if (ovp) parts.push(ovp);
    }
    parts.push('Zoom \u00d7' + (v.s >= 10 ? v.s.toFixed(1) : v.s >= 1 ? v.s.toFixed(2) : v.s.toFixed(3)));
    if (this.wcs) {
      var sc = this.wcs.pixelScaleArcsec / 3600;
      parts.push(fmtScale(this.wcs.pixelScaleArcsec / v.s) + '/px');
      parts.push('FOV ' + fmtFov(this.w / v.s * sc) + ' \u00d7 ' + fmtFov(this.h / v.s * sc));
    }
    this.readout.textContent = parts.join('   |   ');
  };

  /* --- navigator: outline of the image + the visible rectangle (like euniverse' full-screen navigator) --- */
  P._navShown = function () {
    var m = this.opts.navigator;
    return this._navForce || m === 'always' || m === 'fade' || (m === 'fullscreen' && this.box.classList.contains('euz-fs'));
  };
  P._navUpdate = function () {
    var nav = this.nav, mode = this.opts.navigator;
    if (!this._navShown()) { nav.style.display = 'none'; return; }
    nav.style.display = 'block';
    var L = 75, k = L / Math.max(this.W, this.H), nw = Math.round(this.W * k), nh = Math.round(this.H * k);
    nav.style.width = nw + 'px'; nav.style.height = nh + 'px';
    var a = this.toImg(0, 0), b = this.toImg(this.w, this.h);
    var x0 = Math.max(0, a[0]) / this.W, y0 = Math.max(0, a[1]) / this.H, x1 = Math.min(this.W, b[0]) / this.W, y1 = Math.min(this.H, b[1]) / this.H;
    var st = this.navView.style;
    st.left = (x0 * 100) + '%'; st.top = (y0 * 100) + '%'; st.width = Math.max(0, x1 - x0) * 100 + '%'; st.height = Math.max(0, y1 - y0) * 100 + '%';
    if (mode === 'always') nav.classList.add('euz-on');
  };
  P._navPoke = function () {            // appears 0.3 s after the mouse starts moving, fades out 1.2 s after it stops
    if (this.opts.navigator === 'always' || this.opts.navigator === 'off' || !this._navShown()) return;
    var self = this, nav = this.nav; clearTimeout(this._navT);
    if (this._navHover) return;
    if (nav.classList.contains('euz-on')) { if (!this._navDrag) this._navT = setTimeout(function () { nav.classList.remove('euz-on'); }, 1200); return; }
    if (!this._navS) this._navS = setTimeout(function () { self._navS = null; nav.classList.add('euz-on'); }, 300);
    this._navT = setTimeout(function () { clearTimeout(self._navS); self._navS = null; nav.classList.remove('euz-on'); }, 1200);
  };
  P._navBind = function () {
    var self = this, nav = this.nav;
    function at(e) {    // image position under the pointer in the navigator
      var r = nav.getBoundingClientRect();
      return [Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)) * self.W, Math.min(1, Math.max(0, (e.clientY - r.top) / r.height)) * self.H];
    }
    function show(e) { self.cursor = at(e); self._readout(); }     // the status bar shows the (approximate) position the pointer marks
    function go(e) {
      var p = at(e); self.view.cx = p[0]; self.view.cy = p[1];
      self._clamp(); self._draw(); self._queueCatalogs(); show(e);
    }
    nav.addEventListener('pointerenter', function (e) {      // the navigator takes over: stays visible, readout keeps its last values
      self._navHover = true; clearTimeout(self._navT); clearTimeout(self._navS); self._navS = null; nav.classList.add('euz-on');
      self.tip.style.display = 'none'; self.box.focus({ preventScroll: true }); show(e);
    });
    nav.addEventListener('pointerleave', function (e) {
      self._navHover = false;
      if (!(e.relatedTarget === self.canvas) && !self._navDrag) { self.cursor = null; self._readout(); }   // left towards something else than the image
      self._navPoke();
    });
    nav.addEventListener('pointerdown', function (e) { e.stopPropagation(); nav.setPointerCapture(e.pointerId); self._navDrag = true; clearTimeout(self._navT); go(e); });
    nav.addEventListener('pointermove', function (e) { e.stopPropagation(); if (self._navDrag) go(e); else show(e); });
    nav.addEventListener('pointerup', function (e) { self._navDrag = false; self._navPoke(); });
    nav.addEventListener('wheel', function (e) { e.stopPropagation(); }, { passive: true });
  };

  /* --- interaction --- */
  P._bind = function () {
    var self = this, cv = this.canvas, box = this.box, ptrs = new Map(), drag = null, pinch = null, moved = 0, tapT = 0, tapP = null;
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
      if (wasClick && e.type === 'pointerup') {
        self._click(pos(e));
        if (e.pointerType === 'touch') {                                    // double-tap zooms in (iOS sends no dblclick for a canvas)
          var now = Date.now(), p = pos(e);
          if (tapP && now - tapT < 350 && Math.hypot(p[0] - tapP[0], p[1] - tapP[1]) < 30) { tapT = 0; self._dtap = now; self.zoomStep(1, p[0], p[1]); } else { tapT = now; tapP = p; }
        }
      }
    }
    cv.addEventListener('pointerup', up); cv.addEventListener('pointercancel', up);
    cv.addEventListener('pointerleave', function (e) {
      self.tip.style.display = 'none';
      if (e.relatedTarget && self.nav.contains(e.relatedTarget)) return;      // moving onto the navigator: readout stays as it is
      self.cursor = null; self._readout();
    });
    // wheel / trackpad: continuous zoom (about 10 % per mouse-wheel notch, proportional to the scroll distance), eased towards a target
    // scale around the cursor; the +/- buttons, keys and double click still go from stop to stop (powers of two)
    var wTarget = null, wId = 0, wAnchor = null, wScr = null;
    cv.addEventListener('wheel', function (e) {
      e.preventDefault(); var p = pos(e), dy = e.deltaMode === 1 ? e.deltaY * 33 : e.deltaMode === 2 ? e.deltaY * 400 : e.deltaY;
      self.cursor = self.toImg(p[0], p[1]); self._readout();
      if (!dy) return;
      var wasMine = wTarget !== null && wId === self._zid;
      var id = self._zid = (self._zid || 0) + 1; self._zt = null;                  // stops any button-zoom animation; any other zoom action stops this one
      var cur = wasMine ? wTarget : self.view.s;                                    // an earlier wheel target counts only if nothing else zoomed in between
      wTarget = Math.min(self.opts.maxZoom, Math.max(self.fitScale(), cur * Math.exp(-Math.max(-300, Math.min(300, dy)) * 0.001)));
      wAnchor = self.toImg(p[0], p[1]); wScr = p; wId = id;
      if (wTarget === cur && wTarget === self.view.s) return;
      var tPrev = performance.now();
      (function tick(now) {
        if (id !== self._zid) return;
        now = now || performance.now(); var dt = Math.min(64, now - tPrev); tPrev = now;                                               // a newer wheel event or another zoom took over
        var v = self.view, r = wTarget / v.s, done = Math.abs(Math.log(r)) < 0.002;
        v.s = done ? wTarget : v.s * Math.pow(r, 1 - Math.exp(-dt / 140));        // time-based easing (time constant 140 ms): smooth at any frame rate
        v.cx = wAnchor[0] - (wScr[0] - self.w / 2) / v.s; v.cy = wAnchor[1] - (wScr[1] - self.h / 2) / v.s;
        self._clamp(); self._render();
        if (!done) requestAnimationFrame(tick); else { wTarget = null; self._queueCatalogs(); }
      })(tPrev);
    }, { passive: false });
    // right-click: copy the decimal coordinates (ASCII minus) of that pixel. The copy runs on mouseup of the right button, not in the
    // contextmenu event: Firefox only lets clipboard writes happen inside click/mouseup/key handlers (contextmenu fires on mousedown on Linux).
    cv.addEventListener('contextmenu', function (e) { e.preventDefault(); });
    cv.addEventListener('mouseup', function (e) {
      if (e.button !== 2 || !self.wcs) return;
      var p = pos(e), ip = self.toImg(p[0], p[1]);
      if (ip[0] < 0 || ip[1] < 0 || ip[0] >= self.W || ip[1] >= self.H) return;
      var wd = self.imgToWorld(ip[0], ip[1]), txt = wd[0].toFixed(6) + ', ' + (wd[1] >= 0 ? '+' : '') + wd[1].toFixed(6);
      self.copied = txt;
      var say = function (m) { self._status(m); clearTimeout(self._cpT); self._cpT = setTimeout(function () { self._catStatus(); }, 2200); };
      // select the text in a hidden textarea and use execCommand: it fills the clipboard (ctrl-v) and, on Linux, the primary selection (middle click)
      var ta = self._cpTa || (self._cpTa = el('textarea', 'euz-cp', self.box)), ok = false;
      ta.value = txt; ta.readOnly = true; ta.focus({ preventScroll: true }); ta.select(); ta.setSelectionRange(0, txt.length);
      try { ok = document.execCommand('copy'); } catch (err) { ok = false; }
      // the textarea keeps focus and its selection on purpose: on Linux the primary selection (middle click) lives only while the text stays selected
      if (ok) say('Copied ' + txt);
      else if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(txt).then(function () { say('Copied ' + txt); }, function () { say('Copy blocked by the browser: ' + txt); });
      else say('Copy not possible here: ' + txt);
    });
    cv.addEventListener('dblclick', function (e) { if (Date.now() - (self._dtap || 0) < 600) return; var p = pos(e); self.zoomStep(e.shiftKey ? -1 : 1, p[0], p[1]); });
    box.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') { var dd = self._dd, td = self._td; if (dd && dd.visible()) dd.close(); else if (td && td.visible()) td.close(); else self._unpin(); return; }
      if (e.target.closest && e.target.closest('.euz-dlg')) return;            // typing/arrows inside a dialog do not move the image
      var s = 80, m = { ArrowLeft: [s, 0], ArrowRight: [-s, 0], ArrowUp: [0, s], ArrowDown: [0, -s] }[e.key];
      if (m && !e.shiftKey && !e.ctrlKey && !e.altKey && !e.metaKey) {                          // a tap steps; holding the key glides (auto-repeat events are ignored)
        e.preventDefault(); if (e.repeat) return;
        self.panBy(m[0], m[1]); self._glideKey(e.key, [Math.sign(m[0]), Math.sign(m[1])]); return;
      }
      if (m && e.shiftKey) { var fx = Math.max(0, self.w - 50), fy = Math.max(0, self.h - 50); m = [m[0] && Math.sign(m[0]) * fx, m[1] && Math.sign(m[1]) * fy]; }   // Shift+arrow: one screenful minus 50 px
      if (m) { self.panBy(m[0], m[1]); e.preventDefault(); }
      else if (e.key === 'PageUp' || e.key === 'PageDown') { self.panBy(0, (e.key === 'PageUp' ? 1 : -1) * Math.max(0, self.h - 50)); e.preventDefault(); }   // one screenful minus 50 px
      else if (e.key === '+' || e.key === '=') self.zoomStep(1); else if (e.key === '-') self.zoomStep(-1);
      else if (e.key === '0' || e.key === 'Home') self.fit();
    });
    box.addEventListener('keyup', function (e) { self._glideKey(e.key, null); });
    box.addEventListener('focusout', function () { self._glideStop(); });
    document.addEventListener('fullscreenchange', function () { box.classList.toggle('euz-fs', document.fullscreenElement === box); setTimeout(function () { self._resize(); self._navUpdate(); if (document.fullscreenElement === box) self._navPoke(); }, 50); });
    
  };

  P._hit = function (p) {
    var best = null, bd = 1e9; (this.hits || []).forEach(function (h) { var d = Math.hypot(h.x - p[0], h.y - p[1]); if (d <= h.r + 3 && d < bd) { bd = d; best = h; } }); return best;
  };
  P._hoverAt = function (p) {
    var h = this._hit(p), t = this.tip;
    if (!h) { t.style.display = 'none'; this.canvas.style.cursor = ''; return; }
    var o = h.o, lab = this._typeLabel(h.name, o.type) || o.type || '', z = (o.z || '').trim();
    t.textContent = ''; el('b', '', t, o.name);
    if (lab) { t.appendChild(document.createTextNode('  ')); el('i', '', t, lab); }
    if (z) t.appendChild(document.createTextNode('  ' + (o.zlabel || 'z') + ' = ' + z));
    el('small', '', t, '  (' + h.svc.label + ')');
    t.style.display = 'block'; this.canvas.style.cursor = 'pointer'; this._place(t, p[0], p[1]);
  };
  P._click = function (p) {
    var h = this._hit(p); if (!h) { this._unpin(); return; }
    this.tip.style.display = 'none'; this.selectObject(h.o, h.name, { details: true });
  };
  P._unpin = function () { this.pinned = null; this.pinnedSvc = null; this._syncSelection(); this._draw(); };

  /* --------------------------------------------------------------- public */
  var CSS = '.euz{position:relative;overflow:hidden;background:#05070a;color:#e8eef5;font:13px/1.35 system-ui,sans-serif;border-radius:4px;outline:none;user-select:none;-webkit-user-select:none}' +
    '.euz-canvas{display:block;width:100%;height:100%;cursor:default}.euz-grab .euz-canvas{cursor:grabbing}' +
    '.euz-toolbar{position:absolute;left:8px;top:8px;display:flex;flex-direction:column;gap:4px}' +
    '.euz-btn{width:30px;height:30px;border:1px solid #ffffff30;background:#0b1118cc;color:#e8eef5;border-radius:4px;font-size:16px;line-height:1;cursor:pointer;padding:0}.euz-btn:hover{background:#1b2735}' +
    '.euz-globe .euz-db{padding:0;overflow:hidden;position:relative;background:#05070a}.euz-gcv{display:block;width:100%;height:100%;cursor:default;touch-action:none}.euz-gcv.euz-gdrag{cursor:grabbing}.euz-ginfo{position:absolute;left:8px;top:6px;color:#9fb0c3;font-size:11px;pointer-events:none}' +
    '.euz-gsr{display:flex;gap:6px;padding:5px 8px;border-bottom:1px solid #ffffff20}.euz-gq,.euz-gtws,.euz-gfc{flex:1;min-width:0;background:#0b1118;border:1px solid #ffffff30;border-radius:4px;color:#e8eef5;font:12px sans-serif;padding:4px 7px}.euz-gq:focus,.euz-gfc:focus{outline:none;border-color:#28dcff}.euz-gqb{background:#16222e;border:1px solid #ffffff30;border-radius:4px;color:#e8eef5;font:12px sans-serif;padding:3px 10px;cursor:pointer}.euz-gqb:hover{border-color:#28dcff}' +
    '.euz-gtw,.euz-gcf{display:flex;flex-wrap:wrap;gap:6px;align-items:center;padding:5px 8px;border-bottom:1px solid #ffffff20;color:#b9c0c9}.euz-gtws,.euz-gfc{flex:0 1 auto;min-width:0}.euz-gtwm{flex:1 1 120px;color:#ff7ad9}.euz-gtl{max-height:120px;overflow:auto;border-bottom:1px solid #ffffff20;font:11px/1.5 ui-monospace,Menlo,Consolas,monospace;color:#b9c0c9}.euz-gtt{border-collapse:collapse;width:100%}.euz-gtt th{position:sticky;top:0;background:#0e141b;text-align:left;font-weight:600;color:#8fa3b8;padding:1px 10px}.euz-gtt td{vertical-align:top;padding:1px 10px;white-space:nowrap}.euz-gtt td div{height:18px;line-height:18px}.euz-gtr{cursor:pointer}.euz-gtr:hover{background:#ffffff14}.euz-gtid{color:#ff7ad9}.euz-gcf input.euz-gfi{width:52px;margin:0 2px;background:#0b1118;border:1px solid #ffffff30;border-radius:4px;color:#e8eef5;font:12px sans-serif;padding:3px 5px}.euz-gcf input.euz-gfi:focus{outline:none;border-color:#28dcff}.euz-gtz{color:#8fa3b8}.euz-gtp{user-select:text;-webkit-user-select:text;cursor:text}.euz-gtk{width:1%}.euz-gcp{background:none;border:1px solid #ffffff30;border-radius:3px;color:#b9c0c9;cursor:pointer;padding:0 3px;height:16px;line-height:0;vertical-align:middle}.euz-gcp:hover{border-color:#28dcff;color:#28dcff}.euz-gcp.euz-gok{color:#4ade80;border-color:#4ade80}.euz-gcp.euz-gno{color:#ff6b6b;border-color:#ff6b6b}'+
    '.euz-gpop{position:absolute;display:none;background:#0b1118f5;border:1px solid #28dcff;border-radius:5px;padding:5px 9px;font-size:12px;line-height:1.5;color:#e8eef5;z-index:5;max-width:260px;user-select:text;-webkit-user-select:text}.euz-gpop b{display:block;color:#28dcff}.euz-gpop a{color:#28dcff;text-decoration:underline;cursor:pointer}.euz-gpop .euz-gpc{display:block;cursor:text}' +
    '.euz-gsel{color:#28dcff}.euz-gsel a{color:#28dcff;text-decoration:underline;cursor:pointer}.euz-gtip{position:absolute;background:#0b1118f2;border:1px solid #ffffff40;border-radius:4px;padding:3px 7px;font-size:12px;color:#e8eef5;pointer-events:none;white-space:nowrap}' +
    '.euz-gpar{display:flex;flex-wrap:wrap;gap:3px 12px;padding:5px 10px;border-top:1px solid #ffffff20;color:#b9c0c9;font-size:11px}.euz-gp{display:flex;align-items:center;gap:4px;cursor:pointer}.euz-gdesel{background:none;border:1px solid #ffffff30;border-radius:3px;color:#b9c0c9;font-size:11px;padding:0 6px;cursor:pointer}.euz-gdesel:hover{border-color:#ffffff70;color:#fff}.euz-gp .euz-cb{width:11px;height:11px}' +
    '.euz-grd{padding:4px 10px;border-top:1px solid #ffffff20;color:#b9c0c9;font-size:11px;font-variant-numeric:tabular-nums;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.euz-grd div{height:1.35em}.euz-gmh{font-weight:600;color:#8fa3b8}.euz-gleg{flex-wrap:wrap;display:flex;gap:4px 14px;align-items:center;padding:5px 10px;border-top:1px solid #ffffff20;color:#b9c0c9;font-size:11px}.euz-gsw{display:inline-block;width:10px;height:10px;vertical-align:-1px;margin-right:2px}.euz-gy{background:#b9a64a}.euz-go{background:#ff8c14}.euz-ghint{margin-left:auto;opacity:.6}.euz-gleg span,.euz-gleg label{white-space:nowrap}' +
    '.euz-cp{position:absolute;left:-9999px;top:0;width:1px;height:1px;opacity:0}' +
    '.euz-ov{position:absolute;left:46px;top:8px;width:290px;max-height:calc(100% - 16px);box-sizing:border-box;display:flex;flex-direction:column;gap:6px;color:#d5dbe3;font:12px/1.35 system-ui,sans-serif;z-index:6;pointer-events:none}.euz-ov>*,.euz-ovfloat{pointer-events:auto}.euz-ovfloat{position:absolute;z-index:6;width:290px;max-height:60%;color:#d5dbe3;font:12px/1.35 system-ui,sans-serif;box-shadow:0 2px 10px #000a}' +
    '.euz-ovh,.euz-ovp{cursor:move}.euz-ovl{cursor:default}.euz-ovl label{cursor:pointer}.euz-ovsl,.euz-ovtg{cursor:pointer}.euz-ovgr{color:#7d8793;letter-spacing:-2px;user-select:none}' +
    '.euz-btn.euz-act{background:#22364d;border-color:#6fa8dc}.euz-ovclr{background:none;border:1px solid #ffffff30;color:#b9c0c9;border-radius:3px;font-size:11px;padding:0 6px;cursor:pointer;margin-left:auto;margin-right:8px}.euz-ovlv{flex:1 1 100%;margin-left:19px;background:#05070a;color:#d5dbe3;border:1px solid #ffffff30;border-radius:3px;font:11px system-ui,sans-serif;padding:1px 4px;box-sizing:border-box;width:calc(100% - 19px)}.euz-ovauto{color:#98a2ae}' +
    '.euz-ovh,.euz-ovp{background:#0b1118ee;border:1px solid #ffffff30;border-radius:4px;padding:6px 8px;box-sizing:border-box}.euz-ovh{flex:0 0 auto}.euz-ovp{display:flex;flex-direction:column;min-height:0;flex:0 1 auto}' +
    '.euz-ovt1{display:flex;justify-content:space-between;align-items:center;font-weight:600}.euz-ovm{color:#98a2ae;margin-top:2px}' +
    '.euz-ovg{display:flex;align-items:center;gap:8px;flex:0 0 auto;margin-bottom:3px}.euz-ovtg{background:none;border:0;padding:0;font:inherit;font-weight:600;cursor:pointer;white-space:nowrap}.euz-ovsl{flex:1;min-width:50px;margin:0}' +
    '.euz-ovl{overflow:auto;min-height:0}.euz-ovr{display:flex;flex-wrap:wrap;align-items:center;gap:2px 6px;margin:1px 0}.euz-ovr label{display:flex;align-items:center;gap:6px;flex:1 1 100%}.euz-ovid{color:#7d8793;font-size:10px;word-break:break-all}' +
    '.euz-ovs{background:#05070a;color:#d5dbe3;border:1px solid #ffffff30;border-radius:3px;font-size:11px;margin-left:19px}.euz-ovt{color:#98a2ae;font-size:11px}' +
    '.euz-side{position:absolute;right:8px;top:8px;display:flex;flex-direction:column;gap:6px;min-width:112px}.euz-mag{width:0;min-width:100%;aspect-ratio:1/1;box-sizing:border-box;border:1px solid #ffffff30;border-radius:4px;overflow:hidden;background:#05070a}.euz-mag canvas{display:block;width:100%;height:100%}.euz-mag{position:relative}.euz-mag:before,.euz-mag:after{content:\'\';position:absolute;left:50%;top:50%;background:#ff3030;pointer-events:none;z-index:1}.euz-mag:before{width:13px;height:1px;margin:-.5px 0 0 -6.5px}.euz-mag:after{width:1px;height:13px;margin:-6.5px 0 0 -.5px}' +
    '.euz-cats{display:flex;flex-direction:column;gap:2px;background:#0b1118cc;border:1px solid #ffffff30;border-radius:4px;padding:5px 8px;color:#b9c0c9}.euz-cb{appearance:none;-webkit-appearance:none;width:13px;height:13px;margin:0;border:1.5px solid var(--c);border-radius:3px;background:transparent;cursor:pointer}.euz-cb:checked{background:var(--c)}' +
    '.euz-cat{display:flex;align-items:center;gap:6px;cursor:pointer}.euz-cat input{margin:0}' +
        '.euz-title{position:absolute;left:48px;top:10px;font-weight:600;text-shadow:0 1px 3px #000;pointer-events:none}' +
    '.euz-status{position:absolute;right:8px;top:80px;max-width:60%;white-space:pre-line;background:#0b1118cc;padding:2px 8px;border-radius:4px;display:none;font-size:12px}' +
    '.euz-readout{position:absolute;left:0;right:0;bottom:0;padding:4px 120px 4px 10px;box-sizing:border-box;background:#0b1118d9;font:12px/1.45 ui-monospace,Menlo,Consolas,monospace;cursor:pointer;white-space:pre;overflow:hidden;text-overflow:ellipsis}' +
    '.euz-scale{position:absolute;right:10px;bottom:0;height:25px;display:none;flex-direction:row-reverse;align-items:center;gap:6px;font:12px/1 ui-monospace,Menlo,Consolas,monospace;pointer-events:none}.euz-scalebar{border-bottom:2px solid #fff;border-left:2px solid #fff;border-right:2px solid #fff;box-sizing:border-box;height:7px}' +
    '.euz-nav{position:absolute;right:24px;bottom:58px;display:none;box-sizing:content-box;border:1px solid #8c8c8c80;background:#00000020;opacity:0;transition:opacity .8s,border-color .25s;pointer-events:none;cursor:default;z-index:2}.euz-nav:hover,.euz-nav.euz-on:hover{border-color:#d0d0d0d0}.euz-nav.euz-on{opacity:1;transition-duration:.45s;pointer-events:auto}' +
    '.euz-navc{position:absolute;left:0;top:0;width:100%;height:100%;pointer-events:none}' +
    '.euz-navv{position:absolute;box-sizing:border-box;border:1px solid #9f9f9fa0;background:#ffffff12;pointer-events:none}' +
    '.euz-tip{position:absolute;background:#0b1118f2;border:1px solid #ffffff40;border-radius:4px;padding:4px 8px;pointer-events:none;z-index:3;max-width:360px}' +
    '.euz-dlg{position:absolute;display:none;flex-direction:column;background:#0e141bf5;border:1px solid #ffffff40;border-radius:6px;box-shadow:0 6px 24px #000a;overflow:hidden;resize:both;min-width:300px;min-height:160px;max-width:100%;user-select:text;-webkit-user-select:text;font-size:12.5px}' +
    '.euz-dh{display:flex;justify-content:space-between;align-items:center;gap:8px;padding:6px 8px 6px 12px;background:#1b2735;font-weight:600;cursor:move;user-select:none;-webkit-user-select:none;touch-action:none}.euz-dt{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}' +
    '@media (pointer:coarse){.euz{max-height:80vh;max-height:80svh}.euz.euz-fs{max-height:none}.euz-btn{width:40px;height:40px;font-size:18px}.euz-dx{min-width:38px;min-height:38px;font-size:20px!important}.euz-dbtn,.euz-dlg a.euz-dbtn{padding:9px 16px}.euz-cat input{width:20px;height:20px}.euz-cat{padding:3px 0}.euz-gq,.euz-gtws,.euz-gfc,.euz-gqb,.euz-gcf input.euz-gfi{font-size:16px;min-height:38px}}' +
    '.euz-dbtns{display:flex;align-items:center;gap:10px}.euz-dpop{font-size:21px!important;font-weight:700;line-height:1;padding:0 6px!important}' +
    '.euz-dx{border:0;background:none;color:#cfd8e3;font-size:14px;cursor:pointer;padding:0 4px}.euz-dx:hover{color:#fff}' +
    '.euz-db{flex:1;overflow:auto;padding:8px 12px;min-height:0}.euz-dname{font-weight:700;font-size:14px;margin-bottom:6px}' +
    '.euz-props{width:100%;border-collapse:collapse}.euz-props th{text-align:left;font-weight:600;color:#9fb0c3;padding:3px 10px 3px 0;vertical-align:top;white-space:nowrap;width:1%}.euz-props td{padding:3px 0;word-break:break-word}.euz-props tr+tr{border-top:1px solid #ffffff14}' +
    '.euz-dsub{font-weight:700;margin:12px 0 4px}.euz-alias{margin:0;white-space:pre-wrap;max-height:160px;overflow:auto;background:#05070a;border:1px solid #ffffff20;border-radius:3px;padding:6px 8px;font:12px/1.4 ui-monospace,Menlo,Consolas,monospace}' +
    '.euz-dfoot{display:flex;justify-content:flex-end;gap:8px;padding:8px 12px;border-top:1px solid #ffffff20}' +
    '.euz-dbtn,.euz-dlg a.euz-dbtn{background:#1b2735;color:#e8eef5;border:1px solid #ffffff30;border-radius:4px;padding:4px 12px;font:inherit;cursor:pointer;text-decoration:none}.euz-dbtn:hover{background:#26364a}.euz-dlg a{color:#6cc4ff}' +
    '.euz-table .euz-db{display:flex;flex-direction:column;overflow:hidden;padding:6px 8px}' +
    '.euz-ttop{display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:6px;color:#9fb0c3}.euz-fmt{white-space:nowrap}.euz-fmt label{margin-left:10px;color:#e8eef5;cursor:pointer}.euz-fmt input{margin:0 4px 0 0;vertical-align:middle}' +
    '.euz-tabs{display:flex;gap:2px;border-bottom:1px solid #ffffff30}.euz-tab{background:#121a23;color:#9fb0c3;border:1px solid #ffffff20;border-bottom:0;border-radius:4px 4px 0 0;padding:4px 12px;font:inherit;cursor:pointer}.euz-tab.euz-act{background:#1f2c3b;color:#fff}' +
    '.euz-twrap{flex:1;min-height:0;overflow:auto}.euz-note{padding:24px 12px;text-align:center;color:#9fb0c3}' +
    '.euz-ot{width:100%;border-collapse:collapse}.euz-ot th{position:sticky;top:0;background:#1b2735;text-align:left;padding:4px 8px;cursor:pointer;white-space:nowrap;border-bottom:1px solid #ffffff30}.euz-ot td{padding:3px 8px;white-space:nowrap;max-width:260px;overflow:hidden;text-overflow:ellipsis}.euz-ot tbody tr{cursor:pointer}.euz-ot tbody tr:nth-child(even){background:#ffffff08}.euz-ot tbody tr:hover{background:#ffffff18}.euz-ot tbody tr.euz-sel{background:#2b5d8f}.euz-num{font-variant-numeric:tabular-nums}' +
    '.euz-menu{position:absolute;display:none;background:#1b2735;border:1px solid #ffffff40;border-radius:4px;padding:3px 0;box-shadow:0 4px 14px #000a;min-width:140px}.euz-mi{padding:4px 14px;cursor:pointer}.euz-mi:hover{background:#2b5d8f}' +
    '.euz-loading:after{content:"Loading\\2026";position:absolute;inset:0;display:flex;align-items:center;justify-content:center;color:#8a97a6}';
  function ensureCSS() { if (!document.getElementById(CSS_ID)) { var s = document.createElement('style'); s.id = CSS_ID; s.textContent = CSS; document.head.appendChild(s); } }

  function create(elm, opts) { ensureCSS(); return new Viewer(elm, opts); }
  function autoInit() {
    Array.prototype.forEach.call(document.querySelectorAll('[data-euzoom]'), function (e) {
      if (e._euz) return; var d = e.dataset;
      e._euz = create(e, { src: d.src, height: d.height || '600px', catalogs: d.catalogs != null ? d.catalogs : 'simbad,ned', catalogProxy: d.proxy || undefined, proxyFirst: d.proxyFirst === '1', infoKey: d.info || undefined, navigator: d.navigator || undefined, title: d.title === 'none' ? false : d.title, maxRows: d.maxRows ? +d.maxRows : undefined, euclidTable: d.euclidTable || undefined, skymap: d.skymap || undefined, overlays: d.overlays === 'false' ? false : undefined, overlaysPrefetch: d.overlaysPrefetch === 'true' ? true : undefined, overlaysMinRes: d.overlaysMinRes !== undefined ? +d.overlaysMinRes : undefined, cdsMoc: d.cdsMoc || undefined, cdsHips2fits: d.cdsHips2fits || undefined });
    });
  }
  if (document.readyState !== 'loading') autoInit(); else document.addEventListener('DOMContentLoaded', autoInit);
  root.EuZoom = { create: create, init: autoInit, WCS: WCS, parseCSV: parseCSV, version: '0.1.0' };
})(typeof window !== 'undefined' ? window : globalThis);
