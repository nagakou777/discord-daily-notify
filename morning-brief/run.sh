#!/bin/bash
# morning-brief の入口。Python は Docker の中で動かす。
#   ./run.sh build           イメージを作る（最初と Dockerfile を変えたとき）
#   ./run.sh daily [--dry]   今日のブリーフィングを作り、Discord に送る（--dry は表示だけ）
#   ./run.sh check           タスクの一覧の書き方を点検する（書き換えない）
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
# 読ませる Git リポジトリ（既定はこのリポジトリ。自分のものにするときは REPO_DIR を指定）と、任意のカレンダー（iCal）の URL を書いたファイル
REPO_DIR="${REPO_DIR:-$(cd .. && pwd)}"
ICAL_URL_FILE="${ICAL_URL_FILE:-$HOME/.config/discord-daily-notify/ical_url}"
# tech-feed のログの場所（REPO_DIR を変えても「今日の1本」が取れるよう、別につなぐ）
FEED_DIR="${FEED_DIR:-$(cd ../tech-feed && pwd)/data}"
IMG=morning-brief:local
case "${1:-}" in
  build) docker build -t "$IMG" . ;;
  daily|check) cmd=$1; shift
    # 読むもの（すべて読み取り専用）：タスクのファイルと Git リポジトリ（REPO_DIR）、tech-feed のログ
    extra=()
    if grep -q '^BRIEF_CALENDAR=1' .env 2>/dev/null; then
      extra+=(-v "$ICAL_URL_FILE:/secrets/ical_url:ro")
    fi
    docker run --rm --user "$(id -u):$(id -g)" -e TZ=Asia/Tokyo -e HOME=/tmp --env-file .env \
      -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0='*' \
      -v "$PWD":/app:ro -w /app \
      -v "$REPO_DIR":/repo:ro \
      -v "$FEED_DIR":/feed:ro \
      "${extra[@]}" "$IMG" python brief.py "$cmd" "$@" ;;
  *) sed -n '2,5p' "$0"; exit 1 ;;
esac
