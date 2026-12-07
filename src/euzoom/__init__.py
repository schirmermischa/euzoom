"""EuZoom: tile gigapixel astronomical TIFFs (with embedded WCS) for the EuZoom web viewer."""
from importlib import resources

__version__ = "0.1.0"


def viewer_js_path():
    """Path of the bundled single-file viewer (static/euzoom.js)."""
    return resources.files(__package__).joinpath("static", "euzoom.js")
