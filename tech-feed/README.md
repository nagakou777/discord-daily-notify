# tech-feed（技術記事の新着まとめ）

技術記事の新着を10件選んで Discord に送る。AI は使わない。cron で毎朝1回。

- 分野と枠（合計10件）：AI 3、サーバー 2、開発 2、ガジェット 1、話題 2（`sources.yaml` の `quota`）。情報源は Zenn・Qiita・はてブ・Hacker News・GitHub Releases の RSS／API。
- 選ぶ順：分野の枠の中で、好みの語（`want`）を含む数が多い順 → はてブ数・HN 点数が多い順 → 新しい順。情報源は順番に回して偏りを防ぐ。
- 取得は30秒まで。失敗（タイムアウト・502 など）したら10秒おいて1回だけやり直す。Hacker News は公式の検索 API（Algolia、JSON）から取る。
- **件数の照合**：毎回、情報源ごとの件数を1行ログに出す（`[件数] Zenn Docker 20＝使う10＋古い4＋上限超え6 / …`。取得＝使う＋古い＋語なし＋上限超え）。やり直しても取れなかった情報源があるとき、照合が合わないときだけ、送る文の末尾に小さく1行足す。
- 新着が無ければ送らない。送った記事は `data/sent.json` に残し、60日は再送しない。3日より古い記事は出さない。

## 使い方
```bash
cp .env.example .env    # DISCORD_WEBHOOK_URL を書く
./run.sh build          # 最初だけ
./run.sh daily --dry    # 表示だけ（送らない・送った扱いにしない）
./run.sh daily          # Discord に送る
```

## 変えたいとき
- 情報源・分野の枠・好みの語・絞りの語 → `sources.yaml`（`feed.py` は触らない）
- 選ぶ順 → `feed.py` の `priority`、文面 → `format_message`、件数の行 → `format_counts`、末尾の注意 → `format_check`、待ち時間・やり直し → `TIMEOUT`・`RETRY_WAIT`

## データ
`data/`（`sent.json`・`cron.log`）。Git に入れない。
