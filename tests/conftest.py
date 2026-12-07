import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import pytest

pytest.importorskip("astropy")


@pytest.fixture(scope="session")
def tiles(tmp_path_factory):
    """(tile dir, marks, info) built through the public API from a synthetic TIFF."""
    from helpers import make_tiff
    from euzoom.tiler import tile
    d = tmp_path_factory.mktemp("data")
    _, marks = make_tiff(str(d / "t.tif"))
    info = tile(str(d / "t.tif"), str(d / "field"), title="Test field", progress=False)
    return d / "field", marks, info
