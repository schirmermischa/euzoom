#!/usr/bin/env python3
"""Stand-alone launcher: python scripts/euzoom_site.py TILE.tif  (same as `euzoom-site`, no installation needed)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from euzoom.site import main  # noqa: E402

main()
