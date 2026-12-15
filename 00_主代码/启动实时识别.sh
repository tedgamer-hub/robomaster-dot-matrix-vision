#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
if ! command -v python3 >/dev/null 2>&1; then
    echo "找不到 python3，请先安装 Python 3。" >&2
    exit 1
fi
exec python3 -B live.py "$@"
