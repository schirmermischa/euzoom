"""The `euzoom serve` TAP proxy: input validation and forwarding (upstream mocked, no network)."""
import functools
import http.client
import io
import threading
import urllib.error
import urllib.request
import urllib.parse

import pytest

from euzoom import cli


@pytest.fixture()
def server(tmp_path):
    (tmp_path / "hello.txt").write_text("hi")
    srv = cli.http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(cli.Handler, directory=str(tmp_path)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def post(base, service, query, **extra):
    """Client uses http.client so that patching urllib's urlopen (the proxy's upstream call) cannot affect it."""
    host = base.split("//")[1]
    c = http.client.HTTPConnection(host, timeout=10)
    c.request("POST", f"/euzoom-tap?service={service}", urllib.parse.urlencode({"QUERY": query, **extra}),
              {"Content-Type": "application/x-www-form-urlencoded"})
    r = c.getresponse()
    return r.status, r.read().decode()


def test_static_files_still_served(server):
    c = http.client.HTTPConnection(server.split("//")[1]); c.request("GET", "/hello.txt"); assert c.getresponse().read() == b"hi"


@pytest.mark.parametrize("service,query", [
    ("evil", "SELECT 1"), ("simbad", "DROP TABLE x"), ("ned", "SELECT 1; SELECT 2"),
    ("ned", "SELECT 1 -- x"), ("simbad", "SELECT " + "x" * 2100),
    ("simbad", "SELECT main_id FROM basic"), ("ned", "SELECT prefname FROM objdir WHERE CONTAINS(POINT('J2000', ra, dec), CIRCLE('J2000', 1, 2, 80)) = 1")])
def test_rejects_bad_requests(server, service, query):
    assert post(server, service, query)[0] == 400


def test_forwards_select(server, monkeypatch):
    seen = {}

    class R(io.BytesIO):
        __enter__ = lambda s: s
        __exit__ = lambda s, *a: None

    def fake(req, timeout=None):
        seen["url"], seen["body"] = req.full_url, urllib.parse.parse_qs(req.data.decode())
        return R(b"main_id,ra,dec\nM 31,10.68,41.27\n")
    monkeypatch.setattr(cli.urllib.request, "urlopen", fake)
    code, text = post(server, "simbad", "SELECT main_id FROM basic WHERE CONTAINS(POINT('ICRS', ra, dec), CIRCLE('ICRS', 1, 2, 0.1)) = 1", MAXREC="99999")
    assert code == 200 and text.startswith("main_id,ra,dec")
    assert seen["url"] == cli.TAP_ENDPOINTS["simbad"] and seen["body"]["MAXREC"] == ["20000"]


def test_upstream_failure_is_502(server, monkeypatch):
    def boom(req, timeout=None):
        raise OSError("down")
    monkeypatch.setattr(cli.urllib.request, "urlopen", boom)
    assert post(server, "ned", "SELECT prefname FROM objdir WHERE CONTAINS(POINT('ICRS', ra, dec), CIRCLE('ICRS', 1, 2, 0.1)) = 1")[0] == 502


def test_upstream_400_text_is_passed_through(server, monkeypatch):
    def bad(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, io.BytesIO(b"Unknown column n_crosref"))
    monkeypatch.setattr(cli.urllib.request, "urlopen", bad)
    code, text = post(server, "ned", "SELECT prefname FROM objdir WHERE CONTAINS(POINT('ICRS', ra, dec), CIRCLE('ICRS', 1, 2, 0.1)) = 1")
    assert code == 400 and "Unknown column" in text


def post_lookup(base, js):
    c = http.client.HTTPConnection(base.split("//")[1], timeout=10)
    c.request("POST", "/euzoom-tap?service=nedlookup", urllib.parse.urlencode({"json": js}),
              {"Content-Type": "application/x-www-form-urlencoded"})
    r = c.getresponse()
    return r.status, r.read().decode()


@pytest.mark.parametrize("js", ["", "nope", "[]", '{"name":{}}', '{"name":{"v":5}}', '{"name":{"v":""}}',
                                '{"name":{"v":"' + "x" * 250 + '"}}'])
def test_nedlookup_rejects_bad_json(server, js):
    assert post_lookup(server, js)[0] == 400


def test_nedlookup_forwards(server, monkeypatch):
    seen = {}

    class R(io.BytesIO):
        __enter__ = lambda s: s
        __exit__ = lambda s, *a: None

    def fake(req, timeout=None):
        seen["url"], seen["body"] = req.full_url, req.data.decode()
        return R(b'{"ResultCode":3}')

    monkeypatch.setattr(cli.urllib.request, "urlopen", fake)
    code, body = post_lookup(server, '{"name":{"v":"M 31"},"aliases":{"v":true}}')
    assert code == 200 and body == '{"ResultCode":3}'
    assert seen["url"] == cli.NED_LOOKUP and urllib.parse.parse_qs(seen["body"])["json"][0].startswith('{"name"')


def test_euclid_service_forwarded_to_esa(server, monkeypatch):
    seen = {}

    class R(io.BytesIO):
        __enter__ = lambda s: s
        __exit__ = lambda s, *a: None

    def fake(req, timeout=None):
        seen["url"] = req.full_url
        return R(b"object_id\n1\n")

    monkeypatch.setattr(cli.urllib.request, "urlopen", fake)
    code, body = post(server, "euclid", "SELECT TOP 5 object_id FROM dr1.mer_catalogue_wide_survey WHERE 1=CONTAINS(POINT('ICRS', right_ascension, declination), CIRCLE('ICRS', 1, 2, 0.1))")
    assert code == 200 and body == "object_id\n1\n" and seen["url"] == "https://eas.esac.esa.int/tap-server/tap/sync"


def test_port_in_use_gives_hint(tmp_path):
    import argparse, socket
    s = socket.socket(); s.bind(("127.0.0.1", 0)); s.listen(1)
    try:
        with pytest.raises(SystemExit) as e:
            cli._serve(argparse.Namespace(directory=str(tmp_path), host="127.0.0.1", port=s.getsockname()[1], allow_host=[]))
        assert "earlier `euzoom serve`" in str(e.value) and "--port" in str(e.value)
    finally:
        s.close()


def raw(base, method, path, headers=None, body=None):
    c = http.client.HTTPConnection(base.split("//")[1], timeout=10)
    c.request(method, path, body, headers or {})
    r = c.getresponse()
    return r.status, r.read().decode(), r


def test_foreign_host_header_refused(server):                          # DNS rebinding: the browser sends the attacker's name as Host
    assert raw(server, "GET", "/hello.txt", {"Host": "evil.example:8000"})[0] == 403
    assert raw(server, "POST", "/euzoom-tap?service=simbad", {"Host": "evil.example"}, "QUERY=x")[0] == 403
    assert raw(server, "GET", "/hello.txt", {"Host": "localhost:8000"})[0] == 200


def test_cross_site_post_refused(server):
    host = server.split("//")[1]
    h = {"Content-Type": "application/x-www-form-urlencoded", "Origin": "https://evil.example"}
    assert raw(server, "POST", "/euzoom-tap?service=simbad", h, "QUERY=x")[0] == 403
    h["Origin"] = "http://" + host                                          # same origin: reaches validation (400: not a valid query)
    assert raw(server, "POST", "/euzoom-tap?service=simbad", h, "QUERY=x")[0] == 400


def test_no_directory_listing(server, tmp_path):
    (tmp_path / "sub").mkdir()
    assert raw(server, "GET", "/sub/")[0] == 404 and raw(server, "GET", "/")[0] == 404


def test_bad_content_length_does_not_hang(server):
    for v in ("-5", "abc"):
        assert raw(server, "POST", "/euzoom-tap?service=simbad", {"Content-Length": v})[0] in (400,)


def test_nosniff_on_proxy_answers(server, monkeypatch):
    class R(io.BytesIO):
        __enter__ = lambda s: s
        __exit__ = lambda s, *a: None
    monkeypatch.setattr(cli.urllib.request, "urlopen", lambda req, timeout=None: R(b"a\n1\n"))
    q = "SELECT prefname FROM objdir WHERE CONTAINS(POINT('J2000', ra, dec), CIRCLE('J2000', 1, 2, 0.1)) = 1"
    st, _, r = raw(server, "POST", "/euzoom-tap?service=ned", {"Content-Type": "application/x-www-form-urlencoded"}, urllib.parse.urlencode({"QUERY": q}))
    assert st == 200 and r.getheader("X-Content-Type-Options") == "nosniff"


def test_refusal_names_the_reason(server):
    code, text = post(server, "euclid", "SELECT TOP 1000002 object_id FROM dr1.mer_catalogue_wide_survey WHERE 1=CONTAINS(POINT('ICRS', ra, dec), CIRCLE('ICRS', 1, 2, 0.1))")
    assert code == 400 and "query not allowed: TOP too large" in text
