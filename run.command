#!/bin/sh
# macOS: double-click. Linux: ./run.command
cd "$(dirname "$0")" || exit 1
exec python3 run.py "$@"
