# EuZoom

A light-weight, dependency-free web viewer for **gigapixel astronomical images**, a tiling tool, and a WordPress plugin.
Pan and zoom smoothly, read **RA/Dec under the cursor** from the WCS embedded in the TIFF, and overlay
**SIMBAD** and **NED** objects.

Made for the 16-bit RGB TIFFs written by [eummy](https://pypi.org/project/eummy) (the files
[euniverse](https://pypi.org/project/euniverse) displays): uncompressed TIFF, WCS as a JSON object in the
`ImageDescription` tag.

    TIFF --euzoom tile--> folder with tiles, info.json, index.html --> any static host / WordPress

## Quick start

    pip install euzoom                       # numpy, tifffile, pillow
    euzoom tile TILE101831023.tif tiles/TILE101831023 --title "Euclid TILE 101831023"
    euzoom serve tiles/TILE101831023         # http://127.0.0.1:8000/  (or just double-click index.html)

The output folder is self-contained: `index.html`, `euzoom.js`, `info.json`/`info.js` and the tiles
(`z/x_y.jpg`, `z=0` = full resolution). Upload it anywhere that serves static files.
Options: `--format jpg|webp|png`, `--quality`, `--tile-size`, `--tmpdir`, `--no-viewer`, `--force`.
Compressed or tiled TIFFs: `pip install "euzoom[compressed]"`.

Memory stays bounded by one row of tiles; uncompressed TIFFs are memory-mapped. A 192 MP test image took 5 s.
The 16 to 8 bit conversion is linear: stretch in eummy, not here.

## In your own page

    <div data-euzoom data-src="tiles/TILE101831023/" data-height="80vh" data-catalogs="simbad,ned"></div>
    <script src="euzoom.js"></script>

Attributes: `data-src`, `data-height`, `data-catalogs` (`simbad`, `ned`, or empty), `data-title` (`none` hides it),
`data-navigator` (`fullscreen` default, `always`, `off`), `data-max-rows`, `data-proxy` (same-origin TAP proxy URL),
`data-info` (key of a preloaded `info.js`, needed only for `file://` pages).

JS API: `const v = EuZoom.create(el, opts)`, then `v.centerOn(ra, dec, fovDeg)`, `v.fit()`, `v.zoomStep(+1|-1)`,
`v.imgToWorld(x, y)`, `v.worldToImg(ra, dec)`.

## Viewer

- Pan: drag, arrow keys. Zoom: wheel steps through fixed magnifications (powers of two, i.e. 1:4, 1:2, 1:1, 2:1, ... image pixels per display pixel, plus fit-to-window); `+`/`-`, double-click and the buttons use the same stops; pinch zooms freely. `0` fits.
- Status bar: sexagesimal **and** decimal RA/Dec, pixel x,y (FITS convention), zoom factor, arcsec per display pixel, field of view. Click copies the decimal coordinates. A scale bar is drawn too.
- Fullscreen with a fading navigator (lower right), as in euniverse.
- SIMBAD (circles, sized by `galdim_majaxis`) and NED (squares) overlays; hover for name/type, click for a popup linking to the object's page. Queries re-run only when the view leaves the last queried cone; capped at 5000 rows.

## WordPress

    ./scripts/build_wp.sh                     # -> dist/euzoom-wp.zip

Upload the zip (Plugins > Add New > Upload). Copy the tile folder to `wp-content/uploads/euzoom/<name>/`
(SFTP/rsync, not the Media Library) and use `[euzoom name="<name>" height="650px" catalogs="simbad,ned" title="..."]`
or the *EuZoom image* block. `src="https://.../tiles/"` points at tiles hosted elsewhere (needs CORS for `info.json`).
Settings > EuZoom lists the datasets found. By default SIMBAD/NED are queried through a cached REST route on your
site (`/wp-json/euzoom/v1/tap`) which fixes the upstream hosts and only accepts a single `SELECT`.
Scripts load only on pages containing the shortcode or block.

## Data format (`info.json`)

    {"version": 1, "title": "...", "width": 10200, "height": 10200, "tileSize": 512, "format": "jpg", "maxLevel": 5,
     "levels": [{"z": 0, "width": 10200, "height": 10200}, ...],          # each level halves the previous, ceil
     "wcs": {"CTYPE1": "RA---TAN", "CRVAL1": ..., "CRPIX1": ..., "CD1_1": ..., ...} | null}

Tile `z/x_y.ext` covers pixels `[x*T, (x+1)*T) x [y*T, (y+1)*T)` of level `z`, origin top-left.

## Limits

- WCS: TAN, SIN and ARC with a linear CD matrix or CDELT + PC/CROTA2. No SIP/TPV distortion, no frame conversion
  (coordinates are shown in the file's frame; SIMBAD is queried as ICRS, NED as J2000).
- Pixel centres sit at FITS integer coordinates (centre of the first pixel = 1,1). euniverse passes scene coordinates to
  astropy with origin 0, which differs by half a pixel (about 0.05 arcsec for Euclid VIS).
- Direct browser access to SIMBAD/NED depends on their CORS headers, which I could not test from the build sandbox;
  use the WordPress proxy or `data-proxy` if a browser blocks it. The `galdim_majaxis` column is dropped automatically on HTTP 400.
- The WordPress plugin passes `php -l` but has not been run inside a live WordPress.
- A gigapixel image is 10^4 to 10^5 small files.

## Development

    pip install -e ".[test]" && playwright install chromium
    pytest                                    # tiler, JS WCS vs astropy, browser tests (skipped without playwright)

The viewer exists once, in `src/euzoom/static/euzoom.js`; the PyPI package ships it, `examples/` loads it from there,
and `scripts/build_wp.sh` copies it into the plugin zip. Bump the version in `src/euzoom/__init__.py`, the header of
`euzoom.js` and `wordpress/euzoom/euzoom.php` together (a test checks they agree). Tag `vX.Y.Z` to publish
(`.github/workflows/release.yml`, PyPI trusted publishing).

MIT license.
