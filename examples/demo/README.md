# Demo

`index.html` displays the Euclid MER tile 101831023 (10200 x 10200 px). Put its pyramid in `tiles/101831023/`:

    euzoom tile TILE101831023.tif examples/demo/tiles/101831023 --title TILE101831023 --force

(or copy an existing pyramid folder there). Then double-click `index.html`, or from the repository root:

    euzoom serve .        # open http://127.0.0.1:8000/examples/demo/

The page loads the viewer straight from `src/euzoom/static/euzoom.js`, so there is only one copy of it.
The tiles are ~25 MB; commit them once rather than re-tiling repeatedly (or keep them out of git and
document how to regenerate them).
