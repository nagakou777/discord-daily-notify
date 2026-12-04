# discord-daily-notify

自宅サーバー（や、つけっぱなしの PC）で、**AI を使わずに**毎日の通知を Discord に送る小さなツール集です。Python（標準ライブラリ＋PyYAML）を Docker の中で動かし、cron で時刻を決めます。使用量・API キーはいりません（Webhook の URL だけ）。

| ツール | 送るもの | 時刻の例 |
|---|---|---|
| [tech-feed](tech-feed/) | 技術記事の新着 10件（Zenn・Qiita・はてブ・Hacker News など。分野ごとの枠と好みの語で選ぶ） | 毎朝 8:00 |
| [morning-brief](morning-brief/) | 今日のブリーフィング（天気・締め切りのカウントダウン・今日やること・昨日の commit・記事1本） | 毎朝 8:05 |
| [diary](diary/) | その日の commit と終わったタスクから作る日記（夕方に通知、見返すページ付き） | 夕方 19:00 |
| [syosetu-watch](syosetu-watch/) | 小説家になろうの更新通知（おまけ。いちばん小さい例） | 週1 |

## 共通のしくみ
- 送るのは Discord の Webhook（`{"content": 文}` を POST するだけ。1通は2000字までなので1900字で分けます）。
- 設定は各フォルダの YAML（`sources.yaml`・`config.yaml`）。コードは触らなくてよい作りです。秘密（Webhook の URL）は `.env`（`.env.example` をコピー。Git に入れません）。
- どれも `./run.sh <命令>` で動かします。`--dry` は表示だけで、送りません。
- 失敗しても止まらないように、取れなかった部分だけ「取れなかった」と書いて残りを送ります。

## 試す（5分）
前提：Docker、Git、Discord の Webhook URL（チャンネルの設定 → 連携サービス → ウェブフック → 新しいウェブフック）。
```bash
git clone <このリポジトリ> && cd discord-daily-notify
cd tech-feed
cp .env.example .env            # DISCORD_WEBHOOK_URL を書く
./run.sh build
./run.sh daily --dry            # まず表示だけ
./run.sh daily                  # Discord に送る
```
morning-brief・diary も同じ流れです（`cp .env.example .env` → `./run.sh build` → `./run.sh daily --dry`／`./run.sh evening --dry`）。最初は、このリポジトリ自身の Git の記録と `examples/tasks.md` を読みます。

## cron の例
`/path/to/discord-daily-notify` は置いた場所に変えます。ログはそれぞれのフォルダに出します。
```
0 8 * * *  /path/to/discord-daily-notify/tech-feed/run.sh daily     >> /path/to/discord-daily-notify/tech-feed/data/cron.log 2>&1
5 8 * * *  /path/to/discord-daily-notify/morning-brief/run.sh daily >> /path/to/discord-daily-notify/morning-brief/cron.log 2>&1
0 19 * * * /path/to/discord-daily-notify/diary/run.sh evening       >> /path/to/discord-daily-notify/diary/data/cron.log 2>&1
55 23 * * * /path/to/discord-daily-notify/diary/run.sh collect      >> /path/to/discord-daily-notify/diary/data/cron.log 2>&1
0 8 * * 1  /path/to/discord-daily-notify/syosetu-watch/run.sh check >> /path/to/discord-daily-notify/syosetu-watch/data/cron.log 2>&1
```
tech-feed は morning-brief より前（8:00）に動かします（morning-brief が tech-feed の記録から1本選ぶため）。

## 自分のデータにつなぐ
morning-brief と diary は、`REPO_DIR` で指した Git リポジトリ（既定はこのリポジトリ）の中の `tasks.md` と `git log` を読み取り専用で読みます。
```bash
REPO_DIR=$HOME/notes ./run.sh daily --dry     # $HOME/notes の Git リポジトリを読む
```
読むタスクのファイルと Git リポジトリは `config.yaml`（`tasks`・`repos`）に書きます。cron に入れるときは、行の頭に `REPO_DIR=… ` を付けます。リポジトリを増やしたいときは、`run.sh` の `-v "$REPO_DIR":/repo:ro` の行に同じ形で足します。

## 注意
- **diary のページにはログインがありません**。LAN の中だけで使い、インターネットには出さないでください（commit の題名やタスクの文が見えます）。
- `.env`・`data/`・ログは Git に入りません（`.gitignore`）。Webhook の URL は、持っている人は誰でもそのチャンネルに投稿できる秘密です。
- 取得先（Zenn・Qiita・はてブ・Hacker News・Open-Meteo・なろう小説 API）には、1日1回程度の少ないアクセスにとどめてください。
- 動作は Linux＋Docker で確認しています。

## ライセンス・Issue・PR
MIT（[LICENSE](LICENSE)）。Issue（不具合・要望）は歓迎です。PR はそのままマージせず、中身を読んで手元で取り込みます。
