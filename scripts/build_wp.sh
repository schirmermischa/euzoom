#!/bin/sh
# Copy the single-source viewer into the WordPress plugin and zip it: dist/euzoom-wp.zip
set -e
cd "$(dirname "$0")/.."
cp src/euzoom/static/euzoom.js wordpress/euzoom/assets/euzoom.js
mkdir -p dist
rm -f dist/euzoom-wp.zip
(cd wordpress && zip -qr ../dist/euzoom-wp.zip euzoom)
echo "built dist/euzoom-wp.zip"
