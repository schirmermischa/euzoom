"""Command line: `euzoom tile IN.tif OUTDIR`, `euzoom serve DIR`. `euzoom-tiler` is a shortcut for `tile`."""
import argparse
import functools
import http.server
import os

from . import __version__


def _add_tile_args(p):
    p.add_argument("input", help="input TIFF (eummy output)")
    p.add_argument("output", help="output directory for the tile pyramid (its name becomes the dataset name)")
    p.add_argument("--tile-size", type=int, default=512)
    p.add_argument("--format", choices=["jpg", "webp", "png"], default="jpg")
    p.add_argument("--quality", type=int, default=88)
    p.add_argument("--title", help="title shown in the viewer (default: input file name)")
    p.add_argument("--jobs", type=int, default=None, help="encoder threads (default: all cores)")
    p.add_argument("--tmpdir", default=None, help="scratch dir for intermediate levels (~1/3 of the 8-bit image)")
    p.add_argument("--force", action="store_true", help="overwrite an existing output directory")
    p.add_argument("--no-viewer", action="store_true", help="do not write index.html and euzoom.js into the output")


def _tile(a):
    from .tiler import tile
    tile(a.input, a.output, tile_size=a.tile_size, fmt=a.format, quality=a.quality, title=a.title, jobs=a.jobs,
         tmpdir=a.tmpdir, force=a.force, viewer=not a.no_viewer)


def _serve(a):
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=os.path.abspath(a.directory))
    with http.server.ThreadingHTTPServer((a.host, a.port), handler) as srv:
        print(f"serving {a.directory} at http://{a.host}:{a.port}/  (Ctrl-C to stop)")
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass


def main(argv=None):
    p = argparse.ArgumentParser(prog="euzoom", description="Tools for the EuZoom gigapixel image viewer.")
    p.add_argument("--version", action="version", version=f"euzoom {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("tile", help="make a tile pyramid (+ viewer page) from a TIFF with embedded WCS")
    _add_tile_args(t)
    t.set_defaults(func=_tile)
    s = sub.add_parser("serve", help="serve a directory over http for local testing")
    s.add_argument("directory", nargs="?", default=".")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.set_defaults(func=_serve)
    a = p.parse_args(argv)
    a.func(a)


def tile_main(argv=None):
    p = argparse.ArgumentParser(prog="euzoom-tiler", description="Make a EuZoom tile pyramid from a TIFF.")
    _add_tile_args(p)
    _tile(p.parse_args(argv))


if __name__ == "__main__":
    main()
