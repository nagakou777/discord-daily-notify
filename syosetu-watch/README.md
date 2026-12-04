# syosetu-watch（小説家になろうの更新通知）

見ている作品の話数が増えたら、Discord に「タイトル・話数・URL」を送る。AI は使わない（なろう小説 API の話数と前回の記録を比べるだけ）。tech-feed などと同じ形の、いちばん小さい例。

- 作品：`watch.py` の `NOVELS` に ncode（作品ページの URL の `ncode.syosetu.com/` のあと）を書く。初期値は例。
- 動かし方：cron で週1回など。手で動かすなら `./run.sh check`（`--dry` は通知せず、状態も書かない）。
- 初回（その作品の記録が無いとき）は記録するだけで通知しない。話数が減った場合も通知せず記録を更新する。
- 通知先：同じフォルダの `.env` の `DISCORD_WEBHOOK_URL`（`.env.example` をコピー）。
- 状態：`data/state.json`（前回の話数）。Git に入れない。
- 実行：Docker（`python:3.12-alpine`、標準ライブラリだけ。ビルド不要）。
- API：https://api.syosetu.com/novelapi/api/ 。取得に失敗したときは終了コード1で、ログに残るだけ（Discord には送らない）。
- 通知のテスト：`./run.sh check --test-notify`（テスト文面を1通だけ送る）。
