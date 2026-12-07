=== EuZoom ===
Tags: astronomy, image viewer, zoom, gigapixel, WCS
Requires at least: 5.8
Tested up to: 6.7
Requires PHP: 7.4
Stable tag: 0.1.0
License: MIT

Zoomable viewer for gigapixel astronomical images with WCS coordinates and SIMBAD / NED overlays.

== Description ==
Displays tile pyramids made with `euzoom tile` (PyPI package "euzoom"). Shows RA/Dec under the cursor, the
magnification and arcsec per display pixel, and overlays SIMBAD and NED objects.

Shortcode: `[euzoom name="TILE101831023" height="650px" catalogs="simbad,ned" title="My field"]`
Tiles go to `wp-content/uploads/euzoom/<name>/` (SFTP/rsync). Or use `src="https://.../tiles/"`.

== Installation ==
Upload the plugin zip (Plugins > Add New > Upload), activate, copy your tile folder, add the shortcode or the block.

== Changelog ==
= 0.1.0 =
Initial release.
