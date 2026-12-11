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

== Security ==
The plugin has a public REST route (`/wp-json/euzoom/v1/tap`) that relays catalogue queries to SIMBAD, NED and the ESA Euclid archive for the
viewer. It forwards only the query shapes the viewer sends (cone searches on a few known tables (at most 0.5 degrees radius), and a few metadata look-ups),
caps the answer at 20,000 rows, and allows 90 requests per minute per visitor (600 for the whole site; filters `euzoom_rate_limit`,
`euzoom_rate_limit_site`; behind a reverse proxy set the visitor address with the filter `euzoom_client_ip`). Euclid tables must be called `dr1.<name>`.
`[euzoom src="..."]` accepts this site and the hosts listed under Settings > EuZoom only. Deleting the plugin removes its options and cached answers.

== Installation ==
Upload the plugin zip (Plugins > Add New > Upload), activate, copy your tile folder, add the shortcode or the block.

== Changelog ==
= 0.1.0 =
Initial release.
