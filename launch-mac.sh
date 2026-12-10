#!/bin/bash
# Starts ImageTwins on macOS with the first Python 3 that has Pillow + numpy.
cd "$(dirname "$0")"
for p in python3 /Library/Frameworks/Python.framework/Versions/Current/bin/python3 \
         /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
  if command -v "$p" >/dev/null 2>&1 && "$p" -c 'import PIL, numpy' >/dev/null 2>&1; then
    nohup "$p" imagetwins.py >/dev/null 2>&1 &
    exit 0
  fi
done
echo "MISSING"
exit 1
