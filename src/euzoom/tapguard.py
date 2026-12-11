"""Which ADQL queries the catalogue relays (`euzoom serve` and the WordPress proxy) forward to SIMBAD / NED / the ESA archive.

The viewer only ever sends cone searches on a few known tables, a few metadata look-ups and a join of two Euclid tables inside
the same cone. Anything else is refused, so the relay cannot be used as a general query service. The same rules are implemented
in wordpress/euzoom/tapguard.php; tests/tap_vectors.json holds the cases both must agree on."""
import re

MAX_LEN = 2000
MAX_RADIUS_DEG = {"simbad": 0.5, "ned": 0.5, "euclid": 0.5}     # degrees; the viewer clips all its cones to 0.5 (Euclid is queried only below 5 arcmin field of view)
MAX_REC = 20000
MAX_TOP = 1000001                                                # the viewer asks for TOP max + 1 (one more than it shows, to detect truncation), max = 1000000 for the uncapped services

# service -> (pattern, kind) for every table that may follow FROM / JOIN
TABLES = {
    "simbad": [(r"basic", "data"), (r"ident", "ident"), (r"otypedef", "meta")],
    "ned": [(r"objdir", "data")],
    "euclid": [(r"dr1\.[a-z0-9_]+", "data"), (r"tap_schema\.(?:columns|tables)", "schema")],
}
_CIRCLE = re.compile(r"CIRCLE\s*\(\s*'[A-Za-z0-9]+'\s*,\s*[-+0-9.eE]+\s*,\s*[-+0-9.eE]+\s*,\s*([0-9.eE+]+)\s*\)", re.I)


def check(service, query):
    """None if the query may be forwarded, else a short reason (for logs; do not show it to the client)."""
    if service not in TABLES:
        return "unknown service"
    if len(query) > MAX_LEN or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", query):
        return "length or control characters"
    if re.search(r";|--|/\*|\*/|\\", query):
        return "comment, separator or escape"
    if not re.match(r"\s*SELECT\s", query, re.I) or len(re.findall(r"\bSELECT\b", query, re.I)) != 1:
        return "not a single SELECT"
    if re.search(r"\b(UNION|INTERSECT|EXCEPT)\b", query, re.I):
        return "set operation"
    m = re.search(r"\bTOP\s+(\d+)\b", query, re.I)
    if m and int(m.group(1)) > MAX_TOP:
        return "TOP too large"
    clause = re.search(r"\bFROM\b(.*?)(?:\bWHERE\b|\bORDER\b|\bGROUP\b|\bHAVING\b|$)", query, re.I | re.S)
    if not clause or "," in clause.group(1):
        return "no FROM clause or implicit join"
    names = re.findall(r"\b(?:FROM|JOIN)\s+\"?([A-Za-z0-9_.]+)\"?", query, re.I)
    if not names:
        return "no table"
    kinds = set()
    for n in names:
        for pat, kind in TABLES[service]:
            if re.fullmatch(pat, n, re.I):
                kinds.add(kind)
                break
        else:
            return "table not allowed"
    if "data" in kinds:
        radii = _CIRCLE.findall(query)
        if not re.search(r"\bCONTAINS\s*\(", query, re.I) or not radii:
            return "data tables need a cone search"
        if any(float(r) > MAX_RADIUS_DEG[service] for r in radii):
            return "cone too large"
    if "ident" in kinds and not re.search(r"\bWHERE\s+oidref\s*=\s*\d+\s*$", query, re.I):
        return "ident needs oidref = number"
    if "schema" in kinds and (not m or int(m.group(1)) > 2000):
        return "schema query needs TOP <= 2000"
    return None


def max_rec(value):
    """MAXREC to forward: what was asked, never more than MAX_REC, and MAX_REC when nothing (valid) was asked."""
    return min(MAX_REC, int(value)) if value is not None and str(value).isdigit() and int(value) > 0 else MAX_REC
