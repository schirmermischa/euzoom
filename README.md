# EuZoom

A small, dependency-free web viewer for **gigapixel astronomical images**, a tiling tool, and a WordPress plugin.
Pan and zoom smoothly, read **RA/Dec under the cursor** from the WCS embedded in the TIFF, and overlay
**SIMBAD** and **NED** objects, without the weight of Aladin or ESASky.

Made for the 16-bit RGB TIFFs written by [eummy](https://pypi.org/project/eummy) (the files
[euniverse](https://pypi.org/project/euniverse) displays): uncompressed TIFF, WCS as a JSON object in the
`ImageDescription` tag.

    TIFF --euzoom tile--> folder with tiles, info.json, index.html --> any static host / WordPress

## One command: TIFF to finished pages

    euzoom-site /data/102140334/TILE102140334.tif            # or just the directory: euzoom-site /data/102140334   # or: python scripts/euzoom_site.py ... / euzoom site ...
    # written to /data/web/, one folder shared by all tiles (euzoom serve /data/web), plus a soft link /data/102140334/web -> ../web:
    #   TILE102140334.html            stand-alone page          TILE102140334/   tiles (+ euzoom.js, skymap.json; also the WordPress dataset)
    #   euzoom-wp.zip                 WordPress plugin          TILE102140334_wordpress.html  page content (shortcode)
    #   TILE102140334.zip             tile folder for WordPress (unpack into wp-content/uploads/euzoom/)
    #   TILE102140334_INSTALL.txt     the three WordPress steps

Several inputs can be given, as tile numbers, tile directories or TIFF files, and are built one after the other into the same `web/` folder:

    euzoom-site 101793111 101793119 101773111 NGC6543/NGC6543.tif

A bare number N is the directory `./N/` of the present working directory (holding `N.tif` or `TILEN.tif`, the eummy layout). All inputs are checked
before anything is built; a build that fails is reported and the others still run (exit status 1). `euzoom-wp.zip` is written once per output folder;
`--name` and `--title` need a single input.

It takes the MER catalogue table(s) of a tile from the shipped map `static/mer_tables.json` (made by `scripts/map_mer_tables.py`); without an entry it asks the ESA archive which table(s) hold sources at the tile centre (DR1 has five: wide/deep × survey/mode, plus deep_visits) and bakes the result into the page as `data-euclid-table` (and `euclid_table="…"` in the WordPress shortcode), so the viewer queries only those tables. `--euclid-table T1,T2` sets them by hand, `--no-probe` skips the lookup (the viewer then uses its default wide_survey + deep_survey). `-o DIR` writes to another folder, `--serve` opens the page locally with the catalogue proxy, `--no-wordpress` skips the plugin files;
tiling options (`--format`, `--quality`, `--tile-size`, `--tmpdir`, `--jobs`, `--force`) as for `euzoom tile`.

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


## Sky map (DR1 tiling)

The globe button (🌐, last button of the menu) opens a sky map with the constellations and all Euclid DR1 MER tiles
(muted yellow); it starts with the whole sphere and zooms to a 15° × 15° field centred on the displayed tile (orange, its exact
footprint from the image WCS). Drag rotates, the wheel zooms, a double click returns to the tile. Disable with `data-skymap="none"`.

A mosaic (for example from `merge_tiles`) is not one big orange tile: every DR1 tile it is made of is outlined in orange, and hovering
still names the tile under the pointer. The tile numbers are read, not measured, from the TIFF metadata: `merge_tiles.py` already writes them (its `MERGED_FROM` entry, the input
file names `TILE<number>.tif`); otherwise the `ImageDescription` JSON can get a
`"TILES"` entry (a list of the 9-digit tile numbers or one string of them; FITS-style cards `TILES`, `TILE1`, `TILE2`, ... work too, every key
starting with `TILE`). `euzoom tile` copies them to `info.json` as `"tiles"`. Without the entry, or if none of its tiles is in the sky map,
the image footprint is drawn as before. A one-tile list also names the displayed tile (instead of looking for nine digits in the title).

The data are in `skymap.json` next to `euzoom.js` (`euzoom tile` and `scripts/build_wp.sh` copy it; override the URL with
`data-skymap="…"`). It is built by `scripts/make_tiling.py` from the DR1 tile-metadata tables, which also writes
`data/DR1_tiling.fits` (`TILE_INDEX`, `RA`, `DEC`, corners `RA1..4`/`DEC1..4`, `PARENT`; one row per tile and parent: EWS, EDF-N, EDF-S, EDF-F,
COSMOS, AEGIS, CDFS, F-014, SELFCAL, ILS, SSO, HSC3, HSC4, plus `OTHER` for archive VIS tiles that are in none of those tables). Centres and the four-corner
footprints (32′ wide-survey tiles, 17′ deep-field tiles, 1′ overlap) come from the ESA archive table `dr1.mosaic_product` (filter VIS, `stc_s`);
pass them with `--vis-tiles vis_tiles.csv` (`SELECT tile_index,ra,dec,release_name,stc_s FROM dr1.mosaic_product WHERE filter_name='VIS'`).
Without that file the script falls back to the metadata's `RA_AVERAGE`/`DEC_AVERAGE` (mean object positions, not tile centres) and 0.5° squares. The grey band is the Milky Way (a galactic brightness raster made from the same source's outlines), a guide to where Euclid does not observe. Hovering a tile shows its number, clicking highlights it in cyan; F-014 (same tiles as SELFCAL) starts hidden. Layers that can be switched on and off: constellations, grid, stars (d3-celestial, V ≲ 8, brightest first and thinned out when zoomed out), and galaxies, globular clusters, planetary nebulae and galaxy clusters (ACO) from d3-celestial's `dsos.14.json` (to about mag 14; off by default). Further layers: the Magellanic Clouds and a bluish ecliptic band (the zodiacal light Euclid avoids; the physical excess is 1/(1 + (β/22°)²) in ecliptic latitude β, a fit to Leinert et al. 1998, Table 17, which is what a pointing at ~90° solar elongation sees; the band is drawn with that profile to the power 1.5, a steeper, brighter-centred look chosen for visibility), both on by default, and galactic nebulae (HII regions, reflection nebulae, supernova remnants). Hovering a star or deep-sky object shows its name (HIP number, M/NGC/IC/PGC/ACO designation), type and magnitude; clicking selects it and gives a SIMBAD link, and a NED link for galaxies and galaxy clusters. The cursor is an arrow, a fist while dragging. The ↗ button in the title bar moves the sky map into a separate browser window (allow pop-ups for the page); ↙ or closing that window docks it back. 

**Search:** the field above the map takes a designation (`M 51`, `NGC 1300`, `PGC 2557`, `Abell 2744`, `HIP 32349`), a common name (`Whirlpool`), a constellation (`Fornax`, `UMa`) coordinates (`187.5 12.3`, `12 34 56 +12 34 56`, `12h34m56s -12d34m56s`) or a **tile number** (nine digits, `102140334` or `TILE102140334`: the globe rotates to that tile and highlights it). The globe flies to the position, rings it, and turns the DR1 tile that covers it cyan: the deep-field tile (17′) if there is one, else the wide-survey tile (32′); the status row names the tile and its survey, and links the object's SIMBAD page and, where NED has it (galaxies, galaxy clusters; for names resolved online: where Sesame found it in NED), its NED page. Names are resolved from the shipped list first (`skymap.json`/`skyextra.json`), otherwise through CDS Sesame (SIMBAD, NED, VizieR) and NED's name resolver.

**Planck dust.** The map "E(B-V) Planck" (row "Maps", below the layers) shades the sky by Galactic reddening (purple 0.02 mag, orange 0.4, yellow 3). Its data are not shipped: download the Planck dust map (`HFI_CompMap_ThermalDustModel_2048_R1.20.fits`, Planck Legacy Archive or IRSA, about 1 GB), run `python scripts/make_ebv.py HFI_CompMap_ThermalDustModel_2048_R1.20.fits dso/ebv.json` (needs `astropy-healpix`) and rebuild with `scripts/make_tiling.py ... --dso-extra dso/`.

**DR2 / DR3 tiles.** The survey list ends with "DR2" and "DR3" (teal and magenta, off by default): the EWS tiles inside the DR2 / DR3 footprint, drawn as standard tiles at their centres. Each release contains the earlier ones, so a release shows only the tiles that no lower layer shows: with DR1 (EWS) on, DR2 adds just the new tiles, DR3 on top just its own; with DR1 off, DR2 shows all of its tiles. Data: `python scripts/filter_releases.py` (reads `field_all_sky_overview.fits`, `DR2_healpix.fits`, `DR3_healpix.fits`; a tile counts as covered where the map is > 0, or listed in a MOC), then `scripts/make_tiling.py` (default `--releases data/releases.csv`).

**Clusters and groups.** Layers for Hickson compact groups (about 90, from Stellarium's catalogue), Arp galaxies (about 330) and, once their data are built (below), SZ / X-ray clusters. A **Filter** row (it appears with the first deep-sky layer you switch on) restricts clusters and groups by redshift, by M500 (in 10^14 solar masses) and by catalogue; objects whose value is unknown are hidden while a bound on that value is set. The filter drives the globe, the hover text and popups (z, M500, catalogues), and the "Tiles with" list (with z and M500 columns, and in the CSV). "Tiles with" has classes for all of these.

*SZ and X-ray cluster catalogues* are not shipped: run `python scripts/fetch_clusters.py dso/` (needs internet; VizieR) for SPT-SZ, SPT-ECS, Planck PSZ2, ACT DR5, MCXC (and the MACS clusters in it), MACS, and eROSITA eRASS1, then rebuild with `scripts/make_tiling.py ... --dso-extra dso/`. A cluster in several catalogues becomes one object (positions within 2 arcmin; name, redshift and mass from the first of SPT, ACT, Planck, MCXC, eRASS1 that has them; the other names stay searchable). Abell redshifts come from `fetch_dso.py --only aco` (SIMBAD). `fetch_clusters.py --list` shows what VizieR has for each catalogue and which table and columns are used.

**Tiles with:** the row below the search field lists the DR1 tiles that contain at least one object of a class: planetary nebula, galaxy cluster (Abell/ACO), globular cluster, galactic nebula, galaxy (to mag 14). The footprint polygons are tested, not the tile centres. The tiles are outlined in pink on the globe, listed with their survey and the first targets with their decimal-degree coordinates (selectable, or copy with the icon at the end of the line; click a row to fly there), and the whole list can be copied (tab-separated, one line per object) or downloaded as CSV. A search for a single object closes the list. Clicking a star or object symbol, or the marker of a searched target, opens a popup with its coordinates and SIMBAD/NED links (it closes when you click elsewhere); right-click on a symbol copies its coordinates. In scripts: `await viewer.tilesWith('pn')`.

**Lasso:** with the middle mouse button, drag a freehand closed line on the globe, or click a polygon (close it by clicking the first vertex or double-clicking). The tiles whose centres are inside (all surveys that are switched on) are highlighted, counted in the status line and copied as blank-separated tile numbers; a left click clears the lasso.

**Deep-sky data.** `skyextra.json` (next to `skymap.json`, loaded when the search or one of the deep-sky layers is first used; the viewer works without it) adds OpenNGC (NGC/IC/Messier with Messier numbers and common names; CC-BY-SA-4.0, Mattia Verga) and Stellarium's deep-sky catalogue (compiled from SIMBAD, NED and VizieR; GitHub `Stellarium/stellarium`, `nebulae/default/catalog.txt`) to d3-celestial's list: about 2,500 planetary nebulae, 5,100 Abell/ACO clusters (shown below 60° field of view) and 2,300 galactic nebulae in total, plus the Sharpless, RCW, LBN, vdB, PK and PN G designations as search names. The file shipped with the package was built this way. To add PGC galaxies (SIMBAD), or to rebuild everything, run once (needs internet):

    python scripts/fetch_dso.py dso/                       # OpenNGC and Stellarium from GitHub; PGC (B or V < 15) and ACO from SIMBAD TAP
    python scripts/fetch_dso.py dso/ --only stellarium     # just the GitHub parts (--only openngc | stellarium | pgc | aco)
    python scripts/make_tiling.py DR1_tile_metadata/ --vis-tiles vis_tiles.csv
    # without the ESA metadata tables: start from the shipped data/DR1_tiling.fits (git clone https://github.com/ofrohn/d3-celestial first)
    python scripts/make_tiling.py --tiling data/DR1_tiling.fits
    sh scripts/build_wp.sh

The full rebuild recipe (inputs and where they come from, from-scratch and quick rebuilds, a checklist for DR2) is in [`scripts/README.md`](scripts/README.md).

`--pgc-maglim` on either script sets the PGC limit (the file grows by about 9 bytes per galaxy before compression; 15 mag is roughly 1 MB). ACO clusters appear when the field is below 60°.

Constellation lines and names: [d3-celestial](https://github.com/ofrohn/d3-celestial) (BSD-3-Clause, © 2015 Olaf Frohn).

## Overlays: X-ray, sub-mm and radio maps

The overlay button (◎, in the menu; it stays pressed while the menus are open) lists the maps that cover the field you are looking at and draws the ones you tick on top of the image, as contours or in colour. The overlays stay on the image when the menus are closed (button again, or ✕), so the whole field is visible; "Clear" switches them all off. X-ray, sub-mm and radio are three stacked menus, folded at the start (click a title to unfold); each has its own opacity slider that stays visible while its list scrolls (default 100 % for contours; a colour map starts at 40 % until you move the slider). A menu can be dragged by any part of its card that is not a control or the list (the ⋮⋮ mark at the title is a hint) and stays where it is put.

The list comes from the CDS HiPS registry (MocServer) for the current position and size of the view: X-ray (eROSITA DR1, ROSAT, XMM, Chandra, Swift, ...), sub-mm and far-IR (Planck, ACT/SPT, SCUBA-2, ...) and radio (NVSS, FIRST, VLASS, RACS, LOFAR, ...), grouped by instrument and sorted by energy band (maps with the same title show their identifier). The list is made for the whole image once (not again when you pan or zoom). Maps that cover much of the sky (40 % or more: eROSITA, ROSAT, Planck, NVSS, ...) are listed as they are; for the others (pointed observations and small surveys, whose registry coverage is only rough) the viewer checks in the background, at most three requests at a time, with one 32 × 32 pixel cutout of the whole image per map (a few kB) and lists the map only if it holds data there; the answers are kept for the browser session, and the menu says "Checking N more maps …" meanwhile. So this also answers "did XMM or Chandra observe here?". Exposure maps are left out. The HiPS pixel scale is not the resolution of the instrument (eROSITA: 6″ pixels, about 26″ PSF).

A ticked map is fetched as a FITS cutout from the CDS `hips2fits` service (north up, the size of the view) and placed through the image WCS; it is refreshed after panning and zooming. Colour composites (for example RGB composites) have no data values and come as PNG; a map whose FITS cutout fails is tried as a colour image. Only maps that cover (nearly) the whole sky are listed without a check; all others are checked with a small cutout of the image and dropped when it holds no data (a failed check drops the map too). The registry only knows the rough coverage of a map, so on ticking a map the viewer first fetches a small cutout of the whole image: the map's line then says how much of the field has data ("covers 12% of the field", or "no data in this field"; nothing more is fetched then), and the covered part is shown for two seconds in the navigator at the bottom right (click the text to show it again). Inside the view, "data in 40% of the view" or "no signal in this view" tells why a map looks empty.

**Contour levels** are in the units of the map and fixed for the whole field: four automatic levels (from the stretch of the whole-field cutout), the same at every zoom. They are shown in a box under the map's name; type your own (up to eight, comma separated) and press Enter, empty the box for the automatic ones again. The value of each switched-on map under the cursor is shown in the status bar next to the coordinates.

The radio list is limited to the extragalactic surveys (VLASS, LoTSS, RACS, FIRST, NVSS, TGSS, WENSS, SUMSS; the pattern `OV_RADIO` in `euzoom.js`). Herschel (PACS, SPIRE, colour composite), Swift/BAT and MAXI are not listed (20′ and 1.5° resolution). In the other groups, maps coarser than about 5 arcmin are left out (the registry has no beam size, so the resolution is estimated as 2.5 HiPS pixels); `data-overlays-min-res="10"` changes the limit in arcmin, `0` lists everything. By default nothing is requested before the menus are first opened. `data-overlays-prefetch="true"` asks the registry (four small requests) and starts the checks in the background about 1.5 s after loading, so the menus are complete when they are opened; this sends the position of the field and the visitor's address to the CDS for every page view, also for visitors who never open the menus. Options: `data-overlays="false"` removes the button; `data-cds-moc` and `data-cds-hips2fits` replace the two service URLs (for a relay or mirror). Needs access to alasky.cds.unistra.fr from the visitor's browser (cross-origin reads of the cutouts must be allowed by the CDS).

## In your own page

    <div data-euzoom data-src="tiles/TILE101831023/" data-height="80vh" data-catalogs="simbad,ned"></div>
    <script src="euzoom.js"></script>

Attributes: `data-src`, `data-height`, `data-catalogs` (`simbad`, `ned`, `euclid`, or empty), `data-euclid-table` (comma-separated tables; default `dr1.mer_catalogue_wide_survey,dr1.mer_catalogue_deep_survey`), `data-title` (text shown next to the zoom buttons; off by default),
`data-navigator` (`fade` default: shown in the page and in fullscreen, fades out when the mouse rests; `always`, `fullscreen`, `off`), `data-max-rows`, `data-proxy` (same-origin TAP proxy URL),
`data-info` (key of a preloaded `info.js`, needed only for `file://` pages).

JS API: `const v = EuZoom.create(el, opts)`, then `v.centerOn(ra, dec, fovDeg)`, `v.fit()`, `v.zoomStep(+1|-1)`,
`v.imgToWorld(x, y)`, `v.worldToImg(ra, dec)`.

## Viewer

- Pan: drag, arrow keys (a tap steps 80 px, holding the key glides smoothly); Page Up/Down and Shift+arrow keys move one screenful minus 50 px. Zoom: the wheel and trackpad zoom continuously around the cursor (about 10 % per wheel notch, eased); `+`/`-`, double-click and the buttons step through fixed magnifications (powers of two, i.e. 1:4, 1:2, 1:1, 2:1, ... image pixels per display pixel, plus fit-to-window); pinch zooms freely. `0` fits.
- Touch: one finger pans, two fingers pinch-zoom, double-tap zooms in a step (the sky map: double-tap resets, `+`/`−` in its header). On a phone the viewer is at most 80 % of the screen height: it takes every swipe, so the rest of the page stays reachable above and below it.
- Status bar: sexagesimal **and** decimal RA/Dec, pixel x,y (FITS convention), zoom factor, arcsec per display pixel, field of view. Click copies the decimal coordinates. A scale bar is drawn too.
- Fullscreen and in-page fading navigator (lower right), as in euniverse.
- SIMBAD (circles, sized by `galdim_majaxis`) and NED (squares) overlays; hover for name/type, click for a popup linking to the object's page. Queries re-run only when the view leaves the last queried cone; capped at 5000 rows.

## WordPress
Security notes for a public site: the plugin adds one public REST route (`/wp-json/euzoom/v1/tap`) that relays catalogue queries. It forwards only the query shapes the viewer sends (same rules as `euzoom serve`; Euclid tables must be named `dr1.<name>`), caps answers at 20,000 rows (answers over 1 MB are not cached), and limits each visitor to 90 requests per minute and the site to 600 (filters `euzoom_rate_limit`, `euzoom_rate_limit_site`; behind a reverse proxy or CDN set the visitor address with the filter `euzoom_client_ip`, otherwise every visitor looks like one address). `[euzoom src="..."]` only accepts this site and the hosts listed under Settings > EuZoom, because anyone who can edit posts can write the shortcode. Deleting the plugin removes its options and cached answers. The route can be turned off for visitors by unticking the proxy setting; the browsers then query SIMBAD/NED directly, which depends on those services' CORS headers (untested).


    ./scripts/build_wp.sh                     # -> dist/euzoom-wp.zip

Upload the zip (Plugins > Add New > Upload). Copy the tile folder to `wp-content/uploads/euzoom/<name>/`
(SFTP/rsync, not the Media Library) and use `[euzoom name="<name>" height="650px" catalogs="simbad,ned" title="..."]`
or the *EuZoom image* block. `src="https://.../tiles/"` points at tiles hosted elsewhere (needs CORS for `info.json`).
Settings > EuZoom lists the datasets found. By default SIMBAD/NED are queried through a cached REST route on your
site (`/wp-json/euzoom/v1/tap`) which fixes the upstream hosts and only accepts a single `SELECT`.
Scripts load only on pages containing the shortcode or block.

## SIMBAD / NED from the browser

The overlays query the CDS and IPAC TAP services. A browser may only do that directly if the service sends CORS
headers, and a page opened by double-click (`file://`) cannot use a proxy at all. If you see "server unreachable (CORS or
network)", open the page through the bundled server instead, which forwards the queries (fixed hosts, single `SELECT` only):

    euzoom serve /data/web    # a folder with one or more builds: http://127.0.0.1:8000/TILE<id>.html
    euzoom serve tiles/MYTILE # a tile folder written by `euzoom tile`: http://127.0.0.1:8000/

The relay forwards only the query shapes the viewer sends (cone searches of at most 0.5° radius (the viewer clips to that; Euclid is queried only below 5′ field of view) on SIMBAD `basic`, NED `objdir` and Euclid `dr1.*` tables, a few metadata look-ups; at most 20,000 rows). It answers only to the Host names `localhost`, `127.0.0.1` and `[::1]` (plus `--host` and `--allow-host NAME`, so a web page you visit cannot reach it through DNS rebinding), refuses cross-site POSTs and shows no directory listings. Do not use `--host 0.0.0.0` on an untrusted network: the relay has no login.

Pages set `data-proxy="/euzoom-tap"` for this. On WordPress the plugin provides the proxy, and for any other static host
you need to provide an equivalent endpoint and put its URL in `data-proxy`. The proxy also serves `?service=nedlookup`
(NED name look-up used for the alternative names in the details dialog).

## Object dialogs
Click a marker for the full record (properties, alternative names, ADS reference links). The table button (☷) in the
toolbar lists all objects in the field per service (SIMBAD / NED tabs); click a row to centre, double-click for details.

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
- Direct browser access to SIMBAD/NED depends on their CORS headers (untested from the build sandbox); use `euzoom serve`,
  the WordPress proxy or `data-proxy` if a browser blocks it. The `galdim_majaxis` column is dropped automatically on HTTP 400.
- The WordPress plugin passes `php -l` but has not been run inside a live WordPress.
- A gigapixel image is 10^4 to 10^5 small files.

## Development

    pip install -e ".[test]" && playwright install chromium
    pytest                                    # tiler, JS WCS vs astropy, browser tests (skipped without playwright)
    python scripts/qt.py                      # only the tests that the changed files can affect (git); --full = everything, -k EXPR to narrow

The viewer exists once, in `src/euzoom/static/euzoom.js`; the PyPI package ships it, and `scripts/build_wp.sh` copies it into the plugin zip. Bump the version in `src/euzoom/__init__.py`, the header of
`euzoom.js` and `wordpress/euzoom/euzoom.php` together (a test checks they agree). Tag `vX.Y.Z` to publish
(`.github/workflows/release.yml`, PyPI trusted publishing).

MIT license.

## Acknowledgements

EuZoom was developed in collaboration with Claude Sonnet 5.5 (Anthropic), working through Claude Code: the viewer, tiler, sky map, WordPress plugin, tooling and tests were written and iterated in dialogue with the project's author, who specified the behaviour, supplied the Euclid data and archive knowledge, and tested the results.

## Euclid catalogue overlay
`data-catalogs="simbad,ned,euclid"` adds a live overlay of the Euclid MER catalogue from the ESA Euclid Science Archive
(public TAP at `eas.esac.esa.int`, anonymous: no account needed). Nothing is downloaded or stored with the tiles. MER is dense
(hundreds of thousands of objects per square degree), so it is queried only when the smaller side of the field of view is below 5 arcmin
(zoom in). Objects accumulate while you pan (the overlay is not cleared when the field is too large), and the Euclid checkbox only
shows or hides them. All objects in the queried cone are loaded (no magnitude cut; `MAXREC` is raised to 10⁶, brightest first in case the archive truncates anyway). The viewer keeps up to 300 000 objects in memory and forgets those farthest from the view beyond that. The query is a plain
ADQL cone search, one per table: by default the DR1 wide-survey and deep-survey MER object tables, merged and de-duplicated by
`object_id`. Other tables (`dr1.mer_catalogue_wide_mode`, `..._deep_mode`, `..._deep_visits`) can be chosen with `data-euclid-table`;
what "mode" and "visits" contain is not documented in the archive's table descriptions. `dr1.mer_final_catalogue` is a table of
data products, not of sources. Column names (id, RA, Dec, point-like probability, flux) are looked up once per table in
`TAP_SCHEMA.columns`. If the archive rejects the optional columns it retries with ID, RA and Dec only, and a failing query lists
the archive's `mer…catalogue` tables.

The Euclid tab shows VIS, Y, J, H AB magnitudes (`flux_*_2fwhm_aper`, converted from µJy with m = 23.9 − 2.5 log10 f), a photometric
redshift (`phz_mode_1`, the highest peak of the PHZ redshift PDF). Spectroscopic redshifts (`spe_z` of the best-ranked
`spectro_z_spe_galaxy_candidates_*` row) are implemented but switched off (`EUCLID_SPECTRO = false` in `euzoom.js`). The redshift tables are joined to the MER table on `object_id` inside the same cone
(`wide_survey`: `phz_photo_z_wide`; `wide_mode`: `phz_photo_z_deep_mode`; `deep_survey`: `phz_photo_z_deep_survey`; `deep_mode`:
`phz_photo_z_deep_mode`; `deep_visits`: `phz_photo_z_deep_visits`; the spectro-z tables follow the same pattern). Star and QSO candidates are not used. If a redshift query fails, the objects are still shown and the
status line says which redshift is unavailable.
