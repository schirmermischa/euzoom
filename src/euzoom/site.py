"""euzoom-site: TIFF in, finished web pages out (stand-alone and WordPress).

    euzoom-site /data/102140334/TILE102140334.tif         -> everything in /data/web/ (shared by all tiles),
                                                             plus a link /data/102140334/web -> ../web
    euzoom-site /data/102140334                           -> the same (directory holding 102140334.tif or TILE102140334.tif)
    euzoom-site TILE102140334.tif -o /var/www/x --serve   -> everything in /var/www/x
    euzoom-site 101793111 101793119 NGC6543/NGC6543.tif   -> one page per input, all in the shared web/ folder
                                                             (a bare number N is the directory ./N/ holding N.tif or TILEN.tif)

Output (default folder: web/ beside the TIFF's directory, shared by all tiles; -o changes it):

    <name>.html              stand-alone page (open it, or `euzoom-site --serve`; any static host)
    <name>.zip         the tile folder for WordPress (unpack into wp-content/uploads/euzoom/; without the stand-alone page files)
    <name>/                  tile pyramid (+ euzoom.js, skymap.json, and a self-contained index.html); also the WordPress dataset
    euzoom-wp.zip            the WordPress plugin (Plugins > Add New > Upload)
    <name>_wordpress.html    ready-to-paste WordPress page content (the [euzoom] shortcode)
    <name>_INSTALL.txt       the three WordPress steps, with this dataset's names filled in
"""
import argparse
import concurrent.futures
import csv
import html
import io
import json
import os
import re
import sys
import urllib.parse
import urllib.request
import zipfile

from . import __version__

TAP = "https://eas.esac.esa.int/tap-server/tap/sync"
MER_TABLES = ("dr1.mer_catalogue_wide_survey", "dr1.mer_catalogue_wide_mode", "dr1.mer_catalogue_deep_survey",
              "dr1.mer_catalogue_deep_mode", "dr1.mer_catalogue_deep_visits")


def default_title(stem):
    m = re.search(r"TILE[_-]?(\d{9})", stem, re.I)
    return f"Euclid TILE {m.group(1)}" if m else stem


def _static():
    from . import viewer_js_path
    return viewer_js_path().parent


def build_plugin_zip(path):
    """Write the WordPress plugin zip (euzoom/euzoom.php, readme.txt, assets/...) from the files bundled in the package."""
    st = _static()
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(str(st / "wp" / "euzoom.php"), "euzoom/euzoom.php")
        z.write(str(st / "wp" / "tapguard.php"), "euzoom/tapguard.php")
        z.write(str(st / "wp" / "uninstall.php"), "euzoom/uninstall.php")
        z.write(str(st / "wp" / "readme.txt"), "euzoom/readme.txt")
        z.write(str(st / "wp" / "block.js"), "euzoom/assets/block.js")
        z.write(str(st / "euzoom.js"), "euzoom/assets/euzoom.js")
        if (st / "skymap.json").exists():
            z.write(str(st / "skymap.json"), "euzoom/assets/skymap.json")
        if (st / "skyextra.json").exists():
            z.write(str(st / "skyextra.json"), "euzoom/assets/skyextra.json")


def _tap(query, timeout=30):
    """One synchronous ESA TAP query -> list of CSV rows (dicts)."""
    data = urllib.parse.urlencode({"REQUEST": "doQuery", "LANG": "ADQL", "FORMAT": "csv", "QUERY": query}).encode()
    with urllib.request.urlopen(urllib.request.Request(TAP, data=data), timeout=timeout) as r:
        return list(csv.DictReader(io.StringIO(r.read().decode("utf-8", "replace"))))


def probe_table(table, ra, dec, radius=0.05, tap=_tap):
    """Number of sources of one MER catalogue table within `radius` deg of (ra, dec) (0 = none, raises on a failed query)."""
    have = {r["column_name"].lower(): r["column_name"] for r in tap("SELECT TOP 2000 column_name FROM TAP_SCHEMA.columns WHERE table_name = '%s'" % table)}
    R = next((have[c] for c in ("right_ascension", "ra") if c in have), "right_ascension")
    D = next((have[c] for c in ("declination", "dec") if c in have), "declination")
    rows = tap("SELECT TOP 1 %s FROM %s WHERE 1=CONTAINS(POINT('ICRS', %s, %s), CIRCLE('ICRS', %.6f, %.6f, %.4f))" % (R, table, R, D, ra, dec, radius))
    return len(rows)


def detect_tables(ra, dec, tap=_tap):
    """Which MER catalogue tables hold sources at the tile centre -> (tables, errors). Run once at build time, so the viewer
    does not have to cycle through all five tables."""
    found, errors = [], []
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(MER_TABLES)) as ex:
        futs = {t: ex.submit(probe_table, t, ra, dec, 0.05, tap) for t in MER_TABLES}
        for t, f in futs.items():
            try:
                if f.result():
                    found.append(t)
            except Exception as e:                                    # offline, table missing, ...
                errors.append(f"{t}: {e}")
    return found, errors


def tables_from_map(tile_id, path=None):
    """Tables of a tile from the shipped map (static/mer_tables.json, made by scripts/map_mer_tables.py), or None."""
    path = path or str(_static() / "mer_tables.json")
    if tile_id is None or not os.path.exists(path):
        return None
    m = json.load(open(path))
    for mask, ids in m["masks"].items():
        if int(tile_id) in set(ids):
            return ["dr1.mer_catalogue_" + t for i, t in enumerate(m["tables"]) if int(mask) >> i & 1]
    return None


def set_euclid_table(path, tables):
    """Add data-euclid-table to the viewer <div> of an html file."""
    txt = open(path, encoding="utf-8").read()
    txt = re.sub(r' data-euclid-table="[^"]*"', "", txt).replace(
        'data-proxy="/euzoom-tap"', 'data-proxy="/euzoom-tap" data-euclid-table="%s"' % ",".join(tables), 1)
    open(path, "w", encoding="utf-8").write(txt)


def write_page(out, name, title):
    """<name>.html next to the tile folder: the stand-alone page, loading everything from <name>/."""
    tpl = _static().joinpath("viewer.html").read_text(encoding="utf-8")
    page = (tpl.replace("{{TITLE}}", html.escape(title)).replace("{{KEY}}", html.escape(name, quote=True))
            .replace('data-src="./"', f'data-src="{html.escape(name, quote=True)}/"')
            .replace('src="info.js"', f'src="{html.escape(name, quote=True)}/info.js"')
            .replace('src="euzoom.js"', f'src="{html.escape(name, quote=True)}/euzoom.js"'))
    path = os.path.join(out, name + ".html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(page)
    return path


STANDALONE_ONLY = {"index.html", "info.js", "euzoom.js", "skymap.json", "skyextra.json"}     # in the tile folder, not needed by WordPress


def zip_tiles(tiles, path):
    """<name>.zip for WordPress: the folder <name>/ with its level folders and info.json (what [euzoom name=...] reads);
    the stand-alone page files are left out because the plugin carries the viewer and the sky-map data. Stored, not deflated (the tiles are JPEGs)."""
    name = os.path.basename(os.path.normpath(tiles))
    tmp = path + ".part"
    n = 0
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as z:
        for root, _, files in os.walk(tiles):
            for f in sorted(files):
                if root == os.path.normpath(tiles) and f in STANDALONE_ONLY:
                    continue
                z.write(os.path.join(root, f), os.path.join(name, os.path.relpath(os.path.join(root, f), tiles)))
                n += 1
    os.replace(tmp, path)
    return n


def write_wordpress(out, name, title, height="700px", tables=None, tiles_zip=True, plugin=True):
    if plugin:
        build_plugin_zip(os.path.join(out, "euzoom-wp.zip"))
    if tiles_zip:
        zip_tiles(os.path.join(out, name), os.path.join(out, name + ".zip"))
    code = f'[euzoom name="{name}" height="{height}" catalogs="simbad,ned,euclid" title="{html.escape(title, quote=True)}"{' euclid_table="' + ",".join(tables) + '"' if tables else ""}]'
    with open(os.path.join(out, name + "_wordpress.html"), "w", encoding="utf-8") as f:
        f.write(f"<!-- wp:shortcode -->\n{code}\n<!-- /wp:shortcode -->\n")
    with open(os.path.join(out, name + "_INSTALL.txt"), "w", encoding="utf-8") as f:
        f.write(f"""EuZoom on WordPress: {title}

1. Plugin   WordPress admin > Plugins > Add New > Upload Plugin > euzoom-wp.zip > Activate.
            (Only needed once per site. Re-upload it after updating euzoom to get the new viewer.)

2. Tiles    Upload  {name}.zip  (next to this file; it holds the folder {name}/ without the stand-alone page files)
            to the server and unpack it inside wp-content/uploads/euzoom/ (create that folder once):
                mkdir -p wp-content/uploads/euzoom && unzip {name}.zip -d wp-content/uploads/euzoom/
            (or use the host's file manager: Extract). Not the Media Library: it is 10^4 to 10^5 small files.
            Alternative without a zip, with SFTP/rsync:
                rsync -a --info=progress2 {name}/ user@host:/path/to/wp-content/uploads/euzoom/{name}/
            The result must be  wp-content/uploads/euzoom/{name}/info.json  and the level folders 0/, 1/, ...

3. Page     Add a page or post and paste the shortcode ({name}_wordpress.html has it, as a block-editor shortcode block):
                {code}
            SIMBAD / NED / Euclid queries go through the plugin's cached REST route (/wp-json/euzoom/v1/tap).
            Settings > EuZoom lists the datasets found in uploads/euzoom.

Tiles hosted elsewhere:  [euzoom src="https://example.org/path/{name}/"]  (the host must send CORS headers for info.json).
""")


def link_web(tifdir, out):
    """Soft link <tifdir>/web -> the shared web folder (relative, so it survives moving /data); never touches a real folder."""
    link = os.path.join(tifdir, "web")
    if os.path.islink(link):
        if os.path.realpath(link) == os.path.realpath(out):
            return
        os.remove(link)
    elif os.path.exists(link):
        print(f"note: {link} already exists and is not a link, left alone (move it away to get web -> {os.path.relpath(out, tifdir)})", file=sys.stderr)
        return
    os.symlink(os.path.relpath(out, tifdir), link)
    print(f"link             : {link} -> {os.path.relpath(out, tifdir)}")


def resolve_input(path):
    """A TIFF path, or a tile directory: <id>/<id>.tif (also <id>/TILE<id>.tif, or the only .tif in it)."""
    path = os.path.normpath(path)
    if not os.path.isdir(path):
        return path
    base = os.path.basename(os.path.abspath(path))
    for cand in (base, "TILE" + base, base.removeprefix("TILE")):
        for ext in (".tif", ".tiff", ".TIF", ".TIFF"):
            f = os.path.join(path, cand + ext)
            if os.path.isfile(f):
                return f
    tifs = sorted(f for f in os.listdir(path) if f.lower().endswith((".tif", ".tiff")))
    if len(tifs) == 1:
        return os.path.join(path, tifs[0])
    sys.exit(f"euzoom-site: {path} is a directory with " + (f"{len(tifs)} TIFFs ({', '.join(tifs)}); give the file" if tifs else f"no {base}.tif") )


def make_parser():
    p = argparse.ArgumentParser(prog="euzoom-site", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("tiff", nargs="+", metavar="TIFF|DIR|TILE",
                   help="input TIFF (eummy output, WCS in ImageDescription), a tile directory <id>/ holding <id>.tif, or a bare tile number "
                        "(= that directory in the present working directory); several may be given and are built one after the other")
    p.add_argument("-o", "--output", help="output folder (default: web/ next to the TIFF's directory, e.g. /data/web for /data/<id>/x.tif; a soft link web -> ../web is made in the TIFF's directory)")
    p.add_argument("--name", help="dataset name = tile folder name (default: TIFF file name without extension; one input only)")
    p.add_argument("--title", help="title shown in the viewer (default: 'Euclid TILE <id>' or the file name; one input only)")
    p.add_argument("--height", default="700px", help="viewer height in the WordPress page (default 700px)")
    p.add_argument("--tile-size", type=int, default=512)
    p.add_argument("--format", choices=["jpg", "webp", "png"], default="jpg")
    p.add_argument("--quality", type=int, default=88)
    p.add_argument("--jobs", type=int, default=None, help="encoder threads (default: all cores)")
    p.add_argument("--tmpdir", default=None, help="scratch dir for intermediate levels (~1/3 of the 8-bit image)")
    p.add_argument("--euclid-table", help="Euclid MER catalogue table(s), comma-separated (default: detected at build time)")
    p.add_argument("--no-probe", action="store_true", help="do not ask the ESA archive which catalogue table holds this tile")
    p.add_argument("--force", action="store_true", help="overwrite an existing output folder")
    p.add_argument("--no-wordpress", action="store_true", help="only build the stand-alone page")
    p.add_argument("--no-tiles-zip", action="store_true", help="do not write <name>.zip (the tile folder for WordPress, 10^4 to 10^5 files in one archive)")
    p.add_argument("--serve", action="store_true", help="afterwards serve the page locally (with the catalogue proxy; the last input's output folder)")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--version", action="version", version=f"euzoom {__version__}")
    return p


def plan_inputs(a):
    """One job per input, all checked before anything is built (a typo in the last input must not cost an hour of tiling)."""
    if len(a.tiff) > 1 and (a.name or a.title):
        sys.exit("euzoom-site: --name and --title need a single input")
    jobs, names = [], {}
    for item in a.tiff:
        tiff = resolve_input(item)
        if not os.path.isfile(tiff):
            sys.exit(f"euzoom-site: no such file: {tiff}" + (f" (from {item})" if tiff != os.path.normpath(item) else ""))
        stem = os.path.splitext(os.path.basename(tiff))[0]
        name = re.sub(r"[^A-Za-z0-9._-]", "_", a.name or stem)
        tifdir = os.path.dirname(os.path.abspath(tiff))
        out = os.path.abspath(a.output or os.path.join(os.path.dirname(tifdir), "web"))
        if (out, name) in names:
            sys.exit(f"euzoom-site: {tiff} and {names[(out, name)]} would both become {os.path.join(out, name)}")
        names[(out, name)] = tiff
        if os.path.exists(os.path.join(out, name)) and not a.force:
            sys.exit(f"euzoom-site: {os.path.join(out, name)} exists (use --force to rebuild)")
        jobs.append(dict(tiff=tiff, stem=stem, name=name, title=a.title or default_title(stem), tifdir=tifdir, out=out, tiles=os.path.join(out, name)))
    for out in {j["out"] for j in jobs}:
        os.makedirs(out, exist_ok=True)
        if not os.access(out, os.W_OK):
            sys.exit(f"euzoom-site: cannot write to {out}; choose another folder with -o")
    return jobs


def build_site(a, j, plugin=True):
    """Tiles, stand-alone page and WordPress files for one input (plugin=False: euzoom-wp.zip was already written to this folder)."""
    tiff, stem, name, title, out, tiles = j["tiff"], j["stem"], j["name"], j["title"], j["out"], j["tiles"]
    from .tiler import tile
    tile(tiff, tiles, tile_size=a.tile_size, fmt=a.format, quality=a.quality, title=title, jobs=a.jobs,
         tmpdir=a.tmpdir, force=a.force, viewer=True)
    tabs = [t.strip() for t in a.euclid_table.split(",") if t.strip()] if a.euclid_table else None
    mid = re.search(r"\d{9}", stem)
    if tabs is None:
        tabs = tables_from_map(mid.group(0) if mid else None)
        if tabs:
            print("catalogue table(s) from the shipped tile map:", ", ".join(tabs))
    if tabs is None and not a.no_probe:
        w = json.load(open(os.path.join(tiles, "info.json"))).get("wcs") or {}
        ra, dec = w.get("CRVAL1", w.get("RA")), w.get("CRVAL2", w.get("DEC"))
        if ra is None or dec is None:
            print("note: no WCS centre, Euclid catalogue table not probed", file=sys.stderr)
        else:
            print(f"probing the ESA archive for MER catalogues at {ra:.4f} {dec:+.4f} ...")
            found, errs = detect_tables(float(ra), float(dec))
            for e in errs:
                print("  probe failed:", e, file=sys.stderr)
            if found and not errs:
                tabs = found
                print("  catalogue table(s):", ", ".join(found))
            elif found:                                                # partial failure: keep what we found, plus the viewer default
                tabs = found
                print("  catalogue table(s) found:", ", ".join(found), "(some probes failed, see above)")
            elif errs:
                print("  archive not reachable: the viewer will use its default tables (wide_survey, deep_survey)", file=sys.stderr)
            else:
                print("  no MER catalogue source at the tile centre in any table; viewer default kept", file=sys.stderr)
    page = write_page(out, name, title)
    if tabs:
        set_euclid_table(page, tabs)
        set_euclid_table(os.path.join(tiles, "index.html"), tabs)
    print(f"stand-alone page : {page}")
    if not a.no_wordpress:
        write_wordpress(out, name, title, a.height, tabs, tiles_zip=not a.no_tiles_zip, plugin=plugin)
        print(f"WordPress        : {out}/euzoom-wp.zip (plugin, once), {name}.zip (unpack into wp-content/uploads/euzoom/), {name}_wordpress.html (page), {name}_INSTALL.txt")
    if not a.output:
        link_web(j["tifdir"], out)


def main(argv=None):
    a = make_parser().parse_args(argv)
    jobs = plan_inputs(a)
    failed, plugin_done = [], set()
    for n, j in enumerate(jobs, 1):
        if len(jobs) > 1:
            print(f"\n=== {n}/{len(jobs)}: {j['tiff']} -> {j['tiles']}")
        try:
            build_site(a, j, plugin=j["out"] not in plugin_done)
            plugin_done.add(j["out"])
        except (Exception, SystemExit) as e:                           # one bad input must not stop the others
            if len(jobs) == 1:
                raise
            failed.append(j["tiff"])
            print(f"euzoom-site: {j['tiff']} failed: {e}", file=sys.stderr)
    if len(jobs) > 1:
        print(f"\n{len(jobs) - len(failed)} of {len(jobs)} built" + (f"; failed: {', '.join(failed)}" if failed else ""))
    if a.serve and len(failed) < len(jobs):
        from .cli import main as cli_main
        last = [j for j in jobs if j["tiff"] not in failed][-1]
        print(f"serving http://127.0.0.1:{a.port}/{last['name']}.html  (Ctrl-C to stop)")
        cli_main(["serve", last["out"], "--port", str(a.port)])
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
