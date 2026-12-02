#!/bin/sh
# Run after you add or reorder books in the Studio's structure.ts:
#   sh tools/update-catalogs.sh path/to/structure.ts
# Updates BOTH catalogs (review site + PDF importer), then commit and push.
set -e
S="${1:-structure.ts}"
node tools/make_granth_catalog.mjs "$S"          # needs the `typescript` package (run it where the Studio's node_modules are, or: npm i typescript)
python3 pdf-import/tools/make_catalog.py "$S"
echo "Done. Now: git add -A && git commit -m 'update book catalog' && git push"
