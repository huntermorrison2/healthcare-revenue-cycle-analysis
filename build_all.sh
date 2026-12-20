#!/usr/bin/env bash
# Rebuilds every output from scratch: synthetic data -> cleaning -> SQL -> Excel -> dashboard screenshot -> report.
set -euo pipefail
cd "$(dirname "$0")"
CHROME="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

echo "== cleaning previous outputs"
rm -rf build data/raw data/clean data/cleaning_log.md data/data_dictionary.md sql/results \
       docs/data.js excel/*.xlsx report/findings_and_recommendations.* images/dashboard.png
mkdir -p build data/raw data/clean sql/results excel report images

echo "== 1/6 generate synthetic data";  python3 scripts/01_generate_data.py
echo "== 2/6 clean";                     python3 scripts/02_clean_data.py
echo "== 3/6 SQL analysis";              python3 scripts/03_run_analysis.py
echo "== 4/6 Excel workbook";            python3 scripts/04_build_excel.py

echo "== 5/6 dashboard check + screenshot"
URL="file://$PWD/docs/index.html"
if "$CHROME" --headless=new --disable-gpu --enable-logging=stderr --v=0 --dump-dom "$URL" 2>build/chrome.log >build/dom.html \
   && grep -E "Uncaught|SyntaxError|ReferenceError|TypeError" build/chrome.log; then
  echo "JavaScript error in dashboard (see build/chrome.log)"; exit 1
fi
"$CHROME" --headless=new --disable-gpu --hide-scrollbars --window-size=1280,2960 \
  --screenshot="$PWD/images/dashboard.png" "$URL" 2>/dev/null

echo "== 6/6 report";                    python3 scripts/05_build_report.py
echo "== done"
