# Rebuilding the EuZoom data (and what to do for DR2 or a new catalogue)

The viewer is static JavaScript plus a few generated data files. Nothing here needs a server once the files exist, but the files are
built from outside sources, and those sources are **not** kept in the repository. This page says where each comes from and how to
rebuild, so the work can be repeated for a new Euclid release or a new catalogue.

## 1. What is generated, and from what

```
ESA archive  DR1_<PARENT>_MER_public.fits ─┐
ESA TAP      vis_tiles.csv ────────────────┼─ make_tiling.py ─► data/DR1_tiling.fits          (tile centres + 4 corners, per survey)
d3-celestial data/ (git clone) ────────────┤                  ─► static/skymap.json          (tiles, constellations, stars, Milky Way, d3 objects)
dso/ (fetch_dso.py, fetch_clusters.py, make_ebv.py) ┤
data/releases.csv (filter_releases.py: DR2, DR3 tiles) ┘                ─► static/skyextra.json        (OpenNGC, PGC, ACO, clusters, aliases, Planck E(B-V))
ESA TAP  dr1.mer_catalogue_* tile lists ──── map_mer_tables.py ─► static/mer_tables.json      (tile -> Euclid catalogue table)
                                              build_wp.sh ─► wordpress/euzoom/assets/*, dist/euzoom-wp.zip
```

| Input | Where it comes from | Needed for | In the repo? |
|---|---|---|---|
| `DR1_<PARENT>_MER_public.fits` (one per survey: EWS, EDF-N, EDF-S, EDF-F, COSMOS, AEGIS, CDFS, F-014, SELFCAL, ILS, SSO, HSC3, HSC4 ...) | ESA Euclid archive, MER tile-metadata tables | a from-scratch tiling | no |
| `vis_tiles.csv` | ESA TAP, query below | tile centres and footprint corners | no (the result is in `data/DR1_tiling.fits`) |
| `d3-celestial/data` | `git clone https://github.com/ofrohn/d3-celestial` (BSD-3, Olaf Frohn) | constellations, stars (`stars.8.json`), deep-sky list (`dsos.14.json`), Milky Way (`mw.json`) | no |
| `dso/openngc.csv`, `stellarium.txt`, `pgc.csv`, `aco.csv` | `scripts/fetch_dso.py` (GitHub; SIMBAD TAP) | `skyextra.json` | yes |
| `dso/clusters.csv` | `scripts/fetch_clusters.py` (VizieR) | SZ / X-ray cluster layer | yes |
| `data/releases.csv` | `python scripts/filter_releases.py` (reads `field_all_sky_overview.fits`, `DR2_healpix.fits`, `DR3_healpix.fits` from the current directory; memory-mapped, so the large DR3 map is fine) | which EWS tiles lie in DR2 / DR3: only the covered tiles, with `tileId, RA, Dec` and 0/1 columns `DR2`, `DR3` (a few MB; `--full` writes every tile and column, a `.gz` name compresses). `make_tiling.py` reads it (`--releases`, default `data/releases.csv`) and stores the tiles that are new in each release in `skyextra.json` (about 0.6 MB) | yes |
| `dso/ebv.json` | `python scripts/make_ebv.py HFI_CompMap_ThermalDustModel_2048_R1.20.fits dso/ebv.json` (the Planck dust map, about 1 GB, from the Planck Legacy Archive / IRSA; column `EBV`; `pip install astropy-healpix`) | Planck E(B-V) layer of the globe (optional; 0.5 deg raster, about 0.2 MB) | yes (the FITS is not) |

`vis_tiles.csv` query, run at the ESA TAP service (https://eas.esac.esa.int, ADQL, CSV output):

```sql
SELECT tile_index,ra,dec,release_name,stc_s FROM dr1.mosaic_product WHERE filter_name='VIS'
```

The shipped `skymap.json` was checked against a fresh clone of d3-celestial at commit `7e720a3` (2022-07-05): tiles, constellation
lines, names, Milky Way and stars came out identical. Note the commit you use if you want the same result later.

## 2. Rebuild recipes

Set up once: `python -m venv ~/venvs/euzoom-dev && . ~/venvs/euzoom-dev/bin/activate && pip install -e ".[test]" && playwright install chromium`
(`scipy` is needed by `make_tiling.py` for the sky matching; `node` and `php` are needed for the WCS and WordPress tests).

**Only the catalogues changed (the usual case).** Start from the shipped tiling table, no ESA files needed:

```bash
git clone --depth 1 https://github.com/ofrohn/d3-celestial d3-celestial                     # in the repo root (git-ignored); make_tiling.py reads d3-celestial/data by default
python scripts/fetch_clusters.py dso/ --mirror http://vizieridia.saao.ac.za                 # or without --mirror; --list shows the VizieR tables
python scripts/make_tiling.py --tiling data/DR1_tiling.fits                                  # also reads dso/ by default (--no-dso-extra to skip it)
bash scripts/build_wp.sh                                                                    # copies to wordpress/, builds dist/euzoom-wp.zip
```

**From scratch (new tile set).**

```bash
python scripts/make_tiling.py /path/to/DR1_tile_metadata/ --vis-tiles /path/to/vis_tiles.csv
python scripts/map_mer_tables.py        # tile -> Euclid catalogue table, ~minutes, async ESA queries
bash scripts/build_wp.sh
```

`make_tiling.py` merges the metadata tables (RA/DEC there are `RA_AVERAGE`/`DEC_AVERAGE`, the mean object position and *not* the tile
centre), replaces them with the archive's nominal centres and corners from `vis_tiles.csv`, and puts VIS tiles that are in none of the
metadata tables under `PARENT=OTHER`. The survey names in the viewer are simply the keys of `tiles` in `skymap.json`; there is no list to edit.

`scripts/probe_mer_tables.py` is a sanity check for `map_mer_tables.py` (which table holds the sources of three tiles per survey).
`scripts/fetch_dso.py dso/ --only stellarium|openngc|pgc|aco` redoes one part; `--force` re-downloads.

After any rebuild: `python -m pytest -n 4 --dist loadfile -rs` (about 1.5 min; `python scripts/qt.py` runs only what the changed files affect),
then commit the regenerated `data/`, `src/euzoom/static/*.json` and `wordpress/` files, and upload `dist/euzoom-wp.zip` to WordPress.

## 3. Moving to DR2 (or another release or catalogue)

I do not know the DR2 schema name, table names or metadata file names, so none of this is verified. These are the places that say "DR1"
and must be checked against the new TAP schema (`SELECT table_name FROM tap_schema.tables`, `SELECT * FROM tap_schema.columns WHERE table_name='...'`):

| Where | What is hard-coded |
|---|---|
| `scripts/make_tiling.py` | file pattern `DR1_*_MER_public.fits` (and the `DR1_` prefix removed to get the survey name), the `OTHER` bucket, the header comments, the credit string; `--vis-tiles` documents `dr1.mosaic_product` |
| `src/euzoom/tapguard.py`, `wordpress/euzoom/tapguard.php`, `src/euzoom/static/wp/tapguard.php` | the allow-list regex `dr1\.[a-z0-9_]+` for the Euclid service: queries to any other schema are refused (400 "query not allowed: ..."), so `dr2.` tables fail until this is widened. Keep the three copies and `tests/tap_vectors.json` in step |
| `src/euzoom/site.py` | `MER_TABLES` (the five `dr1.mer_catalogue_*` tables) and the tile -> table map `static/mer_tables.json` |
| `src/euzoom/static/euzoom.js` | the table names and the photo-z / spectro-z companions of each MER table (around line 172), and the default `dr1.mer_catalogue_wide_survey,dr1.mer_catalogue_deep_survey` |
| `scripts/map_mer_tables.py`, `scripts/probe_mer_tables.py` | the `dr1.mer_catalogue_*` table list |
| `data/DR1_tiling.fits`, `--fits`, `--json` defaults | file names (a second release could get its own `DR2_tiling.fits`) |
| `tests/` | `test_site.py`, `test_e2e.py`, `test_cli_proxy.py`, `tap_vectors.json` use `dr1.` table names |

A sensible order: (1) get the new metadata tables and the `vis_tiles` equivalent; (2) run `make_tiling.py` from scratch into a scratch
`--fits/--json` and look at the counts per survey; (3) widen the guard regex and table names; (4) rerun `map_mer_tables.py`; (5) update the
tests, run the full suite, rebuild the WordPress zip. If two releases overlap, `vis_footprints()` collapses duplicate `tile_index` rows
across `release_name`; decide whether the newer release should win before mixing them.

New object catalogues (clusters, groups, galaxies) follow the same pattern: add a spec to `SPECS` in `scripts/fetch_clusters.py`
(VizieR id and column names; `--list` shows what VizieR has), fetch, then `make_tiling.py --tiling ... --dso-extra dso/`. A VizieR mirror
helps where the main service is blocked: `--mirror http://vizieridia.saao.ac.za` worked from the author's network.

## 4. Pitfalls met so far

- `make_tiling.py` with a wrong or missing metadata folder used to die in `vstack`; it now says no `DR1_*_MER_public.fits` was found.
- The viewer sends `TOP max+1` rows to learn whether a result was truncated; the guard limit must be one above the viewer's maximum (1000001).
- `pytest` must come from the venv (`python -m pytest`), otherwise the global one without `scipy`/`playwright` is used.
- `test_e2e.py` shares one browser page and its state, so run it as a whole (`--dist loadfile` with xdist), not test by test.
- Credits: constellations/stars/deep-sky list: d3-celestial (BSD-3); OpenNGC: Mattia Verga (CC-BY-SA-4.0); Stellarium deep-sky catalogue; PGC and ACO via SIMBAD; clusters via VizieR (cite the original papers listed in `fetch_clusters.py`).
