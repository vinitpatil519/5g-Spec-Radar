#!/bin/sh
# Draw the Mermaid sources in docs/diagrams as pictures. GitHub can draw Mermaid itself, but on a
# page with many diagrams it often shows an error instead. Going through PDF turns letters into
# outlines, so every reader sees the same picture.
# Needs Node, Poppler and Chrome. Usage: CHROME=/path/to/chrome scripts/draw_diagrams.sh
set -eu
cd "$(dirname "$0")/../docs/diagrams"
work=$(mktemp -d)
export PUPPETEER_SKIP_DOWNLOAD=1 PUPPETEER_EXECUTABLE_PATH="${CHROME:-$(command -v google-chrome)}"
for source in *.mmd; do
  name=${source%.mmd}
  npx --yes @mermaid-js/mermaid-cli@11 --quiet --pdfFit --input "$source" --output "$work/$name.pdf"
  pdftocairo -svg "$work/$name.pdf" "$work/$name.svg"
  # its own background, because a dark page would hide the lines
  sed '2s|$|<rect width="100%" height="100%" rx="10" fill="#f1f4fd"/>|' "$work/$name.svg" > "$name.svg"
  echo "$name"
done
