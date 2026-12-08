#!/bin/bash
# diary（自動でたまる日記）の入口。Python は Docker の中で動かす。
#   ./run.sh build                 イメージを作る（最初と Dockerfile を変えたとき）
#   ./run.sh collect [YYYY-MM-DD]  その日（既定は今日）の記録を data/auto/ に作る（作り直してよい）
#   ./run.sh evening [--dry]       今日の記録を作り、夕方の通知を Discord に送る（--dry は表示だけ）
#   ./run.sh test                  試験
#   ./run.sh web                   ページを起動（http://localhost:8100、常時起動。今のユーザーで動かす）
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
# 読ませる Git リポジトリ（既定はこのリポジトリ。自分のものにするときは REPO_DIR を指定）と、任意のカレンダー（iCal）の URL を書いたファイル
REPO_DIR="${REPO_DIR:-$(cd .. && pwd)}"
ICAL_URL_FILE="${ICAL_URL_FILE:-$HOME/.config/discord-daily-notify/ical_url}"
IMG=diary:local
mkdir -p data/auto data/notes
extra=()
if grep -q '^DIARY_CALENDAR=1' .env 2>/dev/null; then
  extra+=(-v "$ICAL_URL_FILE:/secrets/ical_url:ro")
fi
run() {
  docker run --rm --user "$(id -u):$(id -g)" -e TZ=Asia/Tokyo -e HOME=/tmp --env-file .env \
    -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0='*' -e PYTHONDONTWRITEBYTECODE=1 \
    -v "$PWD":/app:ro -v "$PWD/data":/data -w /app \
    -v "$REPO_DIR":/repo:ro \
    "${extra[@]}" "$IMG" "$@"
}
case "${1:-}" in
  build) docker build -t "$IMG" . ;;
  collect|evening) run python diary.py "$@" ;;
  test) run python -m unittest test_diary ;;
  web) DIARY_UID_GID="$(id -u):$(id -g)" docker compose up -d ;;
  *) sed -n '2,8p' "$0"; exit 1 ;;
esac
