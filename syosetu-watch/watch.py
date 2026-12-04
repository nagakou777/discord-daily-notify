"""小説家になろうの作品の更新通知。決まった処理だけ（AIは使わない）。

見る作品を足したいとき：下の NOVELS に ncode を足す。
状態（前回の話数）は data/state.json。初回は記録するだけで、通知しない。
Discord の Webhook は同じフォルダの .env（DISCORD_WEBHOOK_URL）。
使い方：python watch.py [--dry|--test-notify]
  --dry：通知せず、状態も書かない／--test-notify：テスト文面を1通だけ送って終わる
"""
import json, sys, urllib.parse, urllib.request
from pathlib import Path

NOVELS = ["n9669bk"]   # 例。見たい作品の ncode（作品ページの URL の ncode.syosetu.com/ のあと）に変える

HERE = Path(__file__).resolve().parent
STATE = HERE / "data" / "state.json"
WEBHOOK_ENV = HERE / ".env"
API = "https://api.syosetu.com/novelapi/api/"
UA = "syosetu-watch/1.0"   # 個人情報は入れない


def fetch(ncode):
    q = urllib.parse.urlencode({"ncode": ncode, "of": "t-ga-nu", "out": "json"})
    req = urllib.request.Request(f"{API}?{q}", headers={"User-Agent": UA})
    data = json.load(urllib.request.urlopen(req, timeout=30))
    if len(data) < 2:
        raise RuntimeError(f"{ncode}: 作品が見つからない")
    d = data[1]
    return {"title": d["title"], "count": d["general_all_no"], "updated": d["novelupdated_at"]}


def notify(text):
    env = dict(l.split("=", 1) for l in WEBHOOK_ENV.read_text().splitlines() if "=" in l and not l.startswith("#"))
    url = env["DISCORD_WEBHOOK_URL"].strip().strip("\"'")
    body = json.dumps({"content": text}).encode()
    req = urllib.request.Request(url, body, {"Content-Type": "application/json", "User-Agent": UA})
    urllib.request.urlopen(req, timeout=20)


def main():
    dry = "--dry" in sys.argv
    if "--test-notify" in sys.argv:
        notify("【テスト】syosetu-watch の通知テストです。作品の更新ではありません。")
        return
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    failed = False
    for ncode in NOVELS:
        try:
            now = fetch(ncode)
        except Exception as e:
            print(f"{ncode}: 取得に失敗: {e}", file=sys.stderr); failed = True; continue
        prev = state.get(ncode)
        print(f"{ncode} {now['title']}: {now['count']}話（前回 {prev['count'] if prev else 'なし'}）最終更新 {now['updated']}")
        if prev and now["count"] > prev["count"]:
            msg = (f"📖 なろう更新：{now['title']}\n{prev['count']}話 → {now['count']}話（{now['updated']}）\n"
                   f"https://ncode.syosetu.com/{ncode}/{now['count']}/")
            if dry: print(msg)
            else: notify(msg)
        state[ncode] = {"count": now["count"], "updated": now["updated"]}
    if not dry:
        STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1))
    sys.exit(1 if failed else 0)


main()
