#!/bin/bash
# tech-feed の入口。Python は Docker の中で動かす。
#   ./run.sh build           イメージを作る（最初と Dockerfile を変えたとき）
#   ./run.sh daily [--dry]   記事を集めて10件選び、Discord に送る（--dry は表示だけ）
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
IMG=tech-feed:local
mkdir -p data
case "${1:-}" in
  build) docker build -t "$IMG" . ;;
  daily) shift
    docker run --rm -v "$PWD":/app -w /app --user "$(id -u):$(id -g)" -e TZ=Asia/Tokyo --env-file .env "$IMG" python feed.py daily "$@" ;;
  *) sed -n '2,4p' "$0"; exit 1 ;;
esac
