# diary（自動でたまる日記）

その日の commit と、終わったタスク（tasks.md で `[x]` になった行）から、1日の記録を自動で作る。夕方に Discord へ1通送り、ページで見返す。記録にないこと（ジム・外出など）は、ページから一言足せる。AI は使わない（ルールだけ）。

- **ページにはログインがない**。LAN の中だけで使い、インターネットには出さない。
- 夕方は 19:00 までの内容で送り、それより後の作業は 23:55 と翌朝の集め直しで、その日の記録に足す（通知は送らない）。

## データの正の置き場
| データ | 正の置き場 | 書くもの | 見るもの |
|---|---|---|---|
| 自動の記録 | `data/auto/<日付>.json` | `collect`・`evening`（毎回作り直す。手で直さない） | ページ・夕方の通知 |
| 自動の記録（人が読む写し） | `data/auto/<日付>.md` | 同上 | ファイルで見るとき |
| 自分の一言 | `data/notes/<日付>.md` | ページの入力欄だけ（`collect` は触らない） | ページ |
| テーマの分け方・リンク先・夕方の件数 | `config.yaml` | 人が直す | `diary.py` |
| Webhook・iCal の入り切り | `.env`（Git に入れない） | 人が直す | `diary.py` |

- `data/` は Git に入れない。集める元（`REPO_DIR` の Git リポジトリ）は読み取り専用。書き込むのは `data/` だけ。

## 画面の一覧（すべて `diary.py`。上のタブで「今日・カレンダー・一覧」を切り替える）
| URL | 中身 | 関数 |
|---|---|---|
| `/` | 今日：日付 → 足したこと（一言の入力欄）→ 今日の記録 → 今月のカレンダー | `view_day` |
| `/day/<日付>` | その日（同じ形）。前の日・次の日 | `view_day` |
| `/month`、`/month/<年-月>` | カレンダー：月のカレンダーとその月の記録の一覧 | `view_month`・`calendar_html` |
| `/list` | 一覧：日付の新しい順（件数・終わったタスクの数・一言の有無・テーマのタグ）。テーマで絞るボタン | `view_list` |
| `/theme/<テーマ>` | そのテーマがあった日だけの一覧 | `view_theme` |
| `POST /day/<日付>/note` | 一言の保存（空で保存すると消える） | `Handler.do_POST`・`save_note` |

見た目は自作の CSS（`static/diary.css`）。外部の CDN・フォントは使わない。スマホで見やすいように、文字は16px以上、押せる所は44px以上。

## 使い方
```bash
cp .env.example .env           # DISCORD_WEBHOOK_URL を書く
./run.sh build                 # 最初と Dockerfile を変えたとき
mkdir -p data/auto data/notes     # 先に作る（compose が root で作るのを防ぐ）
./run.sh web                   # ページ（http://localhost:8100、常時起動。data/ の持ち主と同じユーザーで動かす）
./run.sh collect 2026-11-26    # その日の記録を作る（既定は今日。何回作り直してもよい）
./run.sh evening --dry         # 今日の記録を作り、夕方の通知を表示だけ
./run.sh evening               # 同じく、Discord に送る
./run.sh test                  # 試験
```
最初は、このリポジトリの `git log` と `examples/tasks.md` を読む。自分の Git に向けるときは `REPO_DIR=$HOME/notes ./run.sh collect` とし、`config.yaml` の `repos`・`themes`・`tasks` を変える。

## cron
```
0 19 * * *  /path/to/discord-daily-notify/diary/run.sh evening >> /path/to/discord-daily-notify/diary/data/cron.log 2>&1
55 23 * * * /path/to/discord-daily-notify/diary/run.sh collect >> /path/to/discord-daily-notify/diary/data/cron.log 2>&1
0 8 * * *   /path/to/discord-daily-notify/diary/run.sh collect "$(date -d yesterday +\%F)" >> /path/to/discord-daily-notify/diary/data/cron.log 2>&1
```
- 19:00：その日の19時までで記録を作り、夕方の通知を送る。
- 23:55：その日の記録を作り直す（19時より後の作業も入る。通知は送らない）。
- 翌朝：前の日の記録をもう一度作り直す（23:55〜24:00 の commit も入る。通知は送らない）。

## 変えたいとき
- テーマの分け方（どのフォルダを何と呼ぶか）→ `config.yaml` の `themes`。上から順に当てはめる。
- 数えない commit（自動の整理など）→ `config.yaml` の `skip_commits`
- 1日の md の形 → `diary.py` の `to_markdown`、夕方の通知の文 → `evening_text`、commit の1行の縮め方 → `short`
- 画面 → `view_day` ほか、見た目 → `static/diary.css`

## 止め方
cron の行を消すか、先頭に `#` を付ける。ページは `docker compose down`。記録（`data/`）は残る。
