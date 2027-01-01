#!/bin/sh
# Runs every pixel check, a few at a time. usage: run.sh [python]. On ARM, set PILLOW_REFERENCE first (see reference.py).
# Each check exits with an error if anything differs.
cd "$(dirname "$0")/.."; P=${1:-python3}; OUT=$(mktemp -d)
if [ "$(uname -m)" = x86_64 ]; then PLAIN="plain compare.py 3 40
plain resizes.py 2 8000"; fi
printf '%s\n' "- compare.py 1 40" "- compare.py 2 40" "- compare.py 4 40" "- resizes.py 1 8000" "- filters.py" "- gifs.py 1" "- webp.py 1 300" "- damaged.py 1 8000" "- limits.py" "- small.py 1 1500" "- files.py" "- arrays.py 1 1500" "- chops.py 1 1500" "- ops.py 1 2000" "- drawing.py 1 40000" "- tiff.py 1 4000" "- verify.py 1 4000" "- empty.py" "- defaults.py 1 20000" "- changed.py" ${PLAIN:+"$PLAIN"} |
    xargs -P "$(nproc)" -L 1 sh -c 'k=$1; shift; [ $k = plain ] && export BLOODPILL_NO_AVX512=1; n=$(echo "$k $*" | tr " " _); if '"$P"' tests/"$@" > '"$OUT"'/$n 2>&1; then r=ok; else r=FAILED; touch '"$OUT"'/failed; fi; { echo "$r: $*"; tail -n 12 '"$OUT"'/$n | sed "s/^/    /"; }' x
[ ! -e "$OUT/failed" ]
