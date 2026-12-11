#!/bin/sh
# Copy the single-source viewer into the WordPress plugin and zip it: dist/euzoom-wp.zip
set -e
cd "$(dirname "$0")/.."
cp src/euzoom/static/euzoom.js wordpress/euzoom/assets/euzoom.js
cp src/euzoom/static/skymap.json wordpress/euzoom/assets/skymap.json
cp src/euzoom/static/skyextra.json wordpress/euzoom/assets/skyextra.json
cp wordpress/euzoom/euzoom.php wordpress/euzoom/tapguard.php wordpress/euzoom/uninstall.php wordpress/euzoom/readme.txt src/euzoom/static/wp/
cp wordpress/euzoom/assets/block.js src/euzoom/static/wp/
mkdir -p dist
rm -f dist/euzoom-wp.zip
(cd wordpress && zip -qr ../dist/euzoom-wp.zip euzoom)
echo "built dist/euzoom-wp.zip"
