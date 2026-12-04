#!/bin/bash
# syosetu-watch の入口。Python は Docker の中で動かす（標準ライブラリだけ。ビルド不要）。
#   ./run.sh check [--dry]   更新を確かめ、増えていれば Discord に送る
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
mkdir -p data
case "${1:-}" in
  check) shift
    docker run --rm -v "$PWD":/app -w /app --user "$(id -u):$(id -g)" python:3.12-alpine python watch.py "$@" ;;
  *) sed -n '2,3p' "$0"; exit 1 ;;
esac
