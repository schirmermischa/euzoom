"""Command line: `euzoom tile IN.tif OUTDIR`, `euzoom serve DIR`. `euzoom-tiler` is a shortcut for `tile`."""
import argparse
import functools
import http.server
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

from . import __version__, tapguard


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


TAP_ENDPOINTS = {
    "simbad": "https://simbad.cds.unistra.fr/simbad/sim-tap/sync",
    "ned": "https://ned.ipac.caltech.edu/tap/sync",
    "euclid": "https://eas.esac.esa.int/tap-server/tap/sync",
}
NED_LOOKUP = "https://ned.ipac.caltech.edu/srs/ObjectLookup"
PROXY_PATH = "/euzoom-tap"


def valid_lookup(text):
    """NED ObjectLookup request: JSON object whose name.v is a short string (aliases/references for one object)."""
    try:
        d = json.loads(text)
        return len(text) <= 1000 and isinstance(d, dict) and isinstance(d["name"]["v"], str) and 0 < len(d["name"]["v"]) <= 200
    except (ValueError, KeyError, TypeError):
        return False


class Handler(http.server.SimpleHTTPRequestHandler):
    """Static files plus a same-origin SIMBAD/NED TAP proxy at /euzoom-tap?service=simbad|ned|euclid|nedlookup.

    Browsers can only query these services directly if the service sends CORS headers; going through the
    local server avoids that. The upstream hosts are fixed and only a single SELECT is forwarded."""

    allowed_hosts = {"localhost", "127.0.0.1", "[::1]"}       # Host names this server answers to (see _serve); blocks DNS rebinding

    def _host_ok(self):
        """Refuse requests whose Host is not one of ours (DNS rebinding) and cross-site POSTs (Origin must match Host)."""
        hv = self.headers.get("Host") or ""
        host = hv if hv.endswith("]") else hv.rsplit(":", 1)[0]                  # strip the port ('[::1]:8000' keeps its brackets)
        if "*" not in self.allowed_hosts and host.lower() not in self.allowed_hosts:
            return False
        origin = self.headers.get("Origin")
        return not origin or urllib.parse.urlparse(origin).netloc == hv

    def do_GET(self):
        if not self._host_ok():
            return self.send_error(403, "forbidden host")
        super().do_GET()

    def do_HEAD(self):
        if not self._host_ok():
            return self.send_error(403, "forbidden host")
        super().do_HEAD()

    def list_directory(self, path):                           # no directory listings
        self.send_error(404, "not found")

    def do_POST(self):
        if not self._host_ok():
            return self.send_error(403, "forbidden host")
        u = urllib.parse.urlparse(self.path)
        if u.path != PROXY_PATH:
            return self.send_error(404)
        service = urllib.parse.parse_qs(u.query).get("service", [""])[0]
        try:
            n = max(0, min(int(self.headers.get("Content-Length") or 0), 20000))
        except ValueError:
            return self.send_error(400, "bad request")
        form = urllib.parse.parse_qs(self.rfile.read(n).decode("utf-8", "replace"))
        if service == "nedlookup":
            js = form.get("json", [""])[0]
            if not valid_lookup(js):
                return self.send_error(400, "bad request")
            return self._forward(NED_LOOKUP, urllib.parse.urlencode({"json": js}).encode(), "application/json", "application/json; charset=utf-8")
        query = form.get("QUERY", [""])[0]
        why = "unknown service" if service not in TAP_ENDPOINTS else tapguard.check(service, query)
        if why:                                                                    # the reason goes to the console and to the viewer's error line (this is a local tool)
            self.log_message("refused %s query (%s): %s", service, why, query[:300])
            return self.send_error(400, "query not allowed: " + why)
        body = {"REQUEST": "doQuery", "LANG": "ADQL", "FORMAT": "csv", "QUERY": query,
                "MAXREC": str(tapguard.max_rec(form.get("MAXREC", [None])[0]))}
        self._forward(TAP_ENDPOINTS[service], urllib.parse.urlencode(body).encode(), "text/csv", "text/csv; charset=utf-8")

    def _forward(self, url, data_in, accept, ctype):
        req = urllib.request.Request(url, data=data_in, headers={"Accept": accept})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                data = r.read()
        except urllib.error.HTTPError as e:   # pass the service's own explanation on to the viewer (plain text)
            data = (e.read() or b"")[:2000]
            self._reply(400 if e.code == 400 else 502, data or f"upstream HTTP {e.code}".encode(), "text/plain; charset=utf-8")   # the service's own explanation: the viewer shows it
            return
        except Exception as e:  # network down, timeout, ...
            return self._reply(502, f"upstream unreachable: {e}".encode(), "text/plain; charset=utf-8")
        self._reply(200, data, ctype)

    def _reply(self, code, data, ctype):
        try:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):   # the viewer aborted the request (panned on); harmless
            pass


def _serve(a):
    Handler.allowed_hosts = {"localhost", "127.0.0.1", "[::1]", a.host.lower()} | {h.lower() for h in a.allow_host}
    if a.host in ("0.0.0.0", "::"):
        if not a.allow_host:
            Handler.allowed_hosts.add("*")                                    # every interface: accept any Host unless names are given
        print("warning: listening on all interfaces; the catalogue relay has no login. Use --allow-host NAME to restrict the Host names.")
    handler = functools.partial(Handler, directory=os.path.abspath(a.directory))
    try:
        srv = http.server.ThreadingHTTPServer((a.host, a.port), handler)
    except OSError as e:
        raise SystemExit(f"cannot listen on {a.host}:{a.port}: {e.strerror}. Is an earlier `euzoom serve` still running "
                         f"(it would keep serving the old code)? Stop it (Ctrl-C in its terminal, or `pkill -f 'euzoom serve'`), "
                         f"or choose another port with --port.")
    with srv:
        print(f"serving {a.directory} at http://{a.host}:{a.port}/  (Ctrl-C to stop); SIMBAD/NED/Euclid proxy at {PROXY_PATH}")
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
    s = sub.add_parser("serve", help="serve a directory over http for local testing (includes the SIMBAD/NED proxy)")
    s.add_argument("directory", nargs="?", default=".")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--allow-host", action="append", default=[], metavar="NAME", help="extra Host name to answer to (when serving other machines; repeatable)")
    s.set_defaults(func=_serve)
    st = sub.add_parser("site", help="TIFF -> finished stand-alone page + WordPress plugin/page (see euzoom-site -h)", add_help=False)
    st.set_defaults(func=None)
    a, rest = p.parse_known_args(argv)
    if a.cmd == "site":
        from .site import main as site_main
        return site_main(rest)
    if rest:
        p.error("unrecognized arguments: " + " ".join(rest))
    a.func(a)


def tile_main(argv=None):
    p = argparse.ArgumentParser(prog="euzoom-tiler", description="Make a EuZoom tile pyramid from a TIFF.")
    _add_tile_args(p)
    _tile(p.parse_args(argv))


if __name__ == "__main__":
    main()
