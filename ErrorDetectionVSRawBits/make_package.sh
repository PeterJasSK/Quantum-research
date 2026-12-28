#!/usr/bin/env bash
# Pack this folder (code, paper, all raw data, new runs) for a co-author: dist/<name>.zip
# Takes files from the working folder, so runs that are not committed yet are included.
# Simulated dry runs, *.bits files, caches and older packages are left out.
set -euo pipefail
cd "$(dirname "$0")"
name="ErrorDetectionVSRawBits_$(date +%Y%m%d)"
mkdir -p dist
rm -f "dist/$name.zip"
cd ..
zip -qr "ErrorDetectionVSRawBits/dist/$name.zip" ErrorDetectionVSRawBits \
    -x '*/__pycache__/*' '*/dist/*' '*/repeat/dry_*' '*/followup/dry_*' '*.bits' '*.tmp'
echo "ErrorDetectionVSRawBits/dist/$name.zip"
