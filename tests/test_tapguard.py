"""The query filter of the catalogue relays: Python implementation and the shared vectors (the PHP port is tested against the same file)."""
import json
import pathlib

import pytest

from euzoom import tapguard

VEC = json.load(open(pathlib.Path(__file__).parent / "tap_vectors.json"))


@pytest.mark.parametrize("v", VEC, ids=[f"{i}-{x['why'] or 'ok'}" for i, x in enumerate(VEC)])
def test_vectors(v):
    assert (tapguard.check(v["service"], v["query"]) is None) == v["ok"], tapguard.check(v["service"], v["query"])


def test_max_rec():
    assert tapguard.max_rec(None) == 20000 and tapguard.max_rec("") == 20000 and tapguard.max_rec("abc") == 20000
    assert tapguard.max_rec("0") == 20000 and tapguard.max_rec("500") == 500 and tapguard.max_rec("10000000") == 20000
