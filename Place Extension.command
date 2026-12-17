#!/bin/sh
# Mac: double-click this file. It puts the Visaly extension folder ready,
# copies its path, and opens Chrome at the right page. You make 3 clicks.
cd "$(dirname "$0")" || exit 1
python3 scripts/place_extension.py
echo
echo "Press Enter to close."
read -r _
