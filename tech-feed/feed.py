"""技術記事の新着まとめ（tech-feed）。毎朝1回、新しい記事を10件選んで Discord に送る。AI は使わない。

  python feed.py daily [--dry]    記事を集めて選び、Discord に送る（--dry は表示だけ。送った扱いにもしない）

変えたいところ：
  - 情報源・分野ごとの件数・絞りの語 → sources.yaml
  - 好みの語 → sources.yaml の want、選ぶ順 → priority
  - Discord の文面 → format_message
"""
import datetime as dt
import email.utils
import html
import json
import os
import re
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
SENT = HERE / "data" / "sent.json"      # {url: 送った日}。60日で消す
JST = dt.timezone(dt.timedelta(hours=9))
UA = "tech-feed/0.1 (personal RSS reader; once a day)"
MAX_AGE_DAYS = 3                        # これより古い記事は出さない（初回に山ほど出ないように）
ATOM = "{http://www.w3.org/2005/Atom}"
DC = "{http://purl.org/dc/elements/1.1/}"
RSS1 = "{http://purl.org/rss/1.0/}"
HB = "{http://www.hatena.ne.jp/info/xmlns#}"
POINTS_RE = re.compile(r"Points:\s*(\d+)")      # Hacker News の説明文にある点数


def now():
    return dt.datetime.now(JST)


TIMEOUT = 30          # 1回の取得の待ち時間（秒）
RETRY_WAIT = 10       # 失敗したら、この秒数おいて1回だけやり直す


def http_get(url):
    """取得。タイムアウト・502 などで失敗したら、1回だけやり直す（11/27：hnrss.org が毎朝のように落ちていた）。"""
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as res:
            return res.read()
    except Exception:
        time.sleep(RETRY_WAIT)
        with urllib.request.urlopen(req, timeout=TIMEOUT) as res:
            return res.read()


def parse_hn_api(raw):
    """Hacker News の公式の検索 API（Algolia）の JSON から、parse_feed と同じ形で返す。
    URL の無い投稿（Ask HN など）は HN の議論のページにする。hot は点数。"""
    out = []
    for h in json.loads(raw).get("hits", []):
        link = h.get("url") or f"https://news.ycombinator.com/item?id={h.get('objectID')}"
        if link.startswith("https://"):
            out.append({"title": clean(h.get("title")), "link": link, "summary": f"Points: {h.get('points', 0)}",
                        "date": parse_date(h.get("created_at")), "hot": int(h.get("points") or 0)})
    return out


def clean(text):
    text = re.sub(r"(?s)<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def parse_date(text):
    text = (text or "").strip()
    if not text:
        return None
    try:
        d = email.utils.parsedate_to_datetime(text)
    except (TypeError, ValueError):
        try:
            d = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)


def parse_feed(raw):
    """RSS 2.0 / RSS 1.0（はてブ）/ Atom（GitHub）から {title, link, summary, date} を返す。"""
    root = ET.fromstring(raw)
    items = []
    for it in root.iter("item"):                       # RSS 2.0
        items.append((it.findtext("title"), it.findtext("link"), it.findtext("description"), it.findtext("pubDate"), None))
    for it in root.iter(RSS1 + "item"):                # RSS 1.0
        items.append((it.findtext(RSS1 + "title"), it.findtext(RSS1 + "link"),
                      it.findtext(RSS1 + "description"), it.findtext(DC + "date"),
                      it.findtext(HB + "bookmarkcount")))
    for it in root.iter(ATOM + "entry"):               # Atom
        link = it.find(ATOM + "link")
        items.append((it.findtext(ATOM + "title"), link.get("href") if link is not None else "",
                      it.findtext(ATOM + "content"), it.findtext(ATOM + "updated"), None))
    out = []
    for title, link, summary, date, count in items:
        link = (link or "").strip()
        if link.startswith("https://"):
            m = POINTS_RE.search(clean(summary))
            hot = int(count) if count and count.isdigit() else int(m.group(1)) if m else 0   # はてブ数 / HNの点数
            out.append({"title": clean(title), "link": link, "summary": clean(summary)[:200],
                        "date": parse_date(date), "hot": hot})
    return out


def collect(sources):
    """各情報源から記事を集める。1つの情報源が落ちても、ほかは続ける。
    戻り値は (記事, 件数)。件数は情報源ごとに {取得, 使う, 古い, 語なし, 上限超え, エラー}。
    照合：取得 ＝ 使う＋古い＋語なし＋上限超え（合わなければ format_check が知らせる）。"""
    items, stats = [], []
    cutoff = now() - dt.timedelta(days=MAX_AGE_DAYS)
    for src in sources:
        st = {"name": src["name"], "got": 0, "used": 0, "old": 0, "no_kw": 0, "over": 0, "error": ""}
        stats.append(st)
        try:
            raw = http_get(src.get("hn_api") or src["rss"])
            feed = parse_hn_api(raw) if src.get("hn_api") else parse_feed(raw)
        except Exception as err:
            st["error"] = str(err)[:80]
            print(f"[{src['name']}] 読めなかった（やり直しも失敗）: {err}", file=sys.stderr)
            continue
        st["got"] = len(feed)
        fresh = [i for i in feed if i["date"] is None or i["date"] >= cutoff]
        st["old"] = len(feed) - len(fresh)
        kws = [k.lower() for k in src.get("keywords") or []]
        matched = [i for i in fresh if any(k in (i["title"] + i["summary"]).lower() for k in kws)] if kws else fresh
        st["no_kw"] = len(fresh) - len(matched)
        matched.sort(key=lambda i: i["date"] or now(), reverse=True)
        keep = matched[: src.get("max_items", 10)]
        st["over"] = len(matched) - len(keep)
        st["used"] = len(keep)
        for i in keep:
            items.append({**i, "source": src["name"], "category": src["category"]})
    return items, stats


def format_counts(stats):
    """ログに出す件数の1行（情報源ごと）。例：Zenn Docker 20＝使う10＋古い8＋上限超え2"""
    parts = []
    for st in stats:
        if st["error"]:
            parts.append(f"{st['name']} エラー（{st['error']}）")
            continue
        rest = "".join(f"＋{label}{st[k]}" for k, label in (("old", "古い"), ("no_kw", "語なし"), ("over", "上限超え")) if st[k])
        parts.append(f"{st['name']} {st['got']}＝使う{st['used']}{rest}")
    return "[件数] " + " / ".join(parts)


def format_check(stats):
    """送る文の末尾に足す1行。取れなかった情報源と、照合が合わない情報源があるときだけ（ふだんは何も足さない）。"""
    failed = [st["name"] for st in stats if st["error"]]
    mismatch = [st["name"] for st in stats if not st["error"] and st["got"] != st["used"] + st["old"] + st["no_kw"] + st["over"]]
    notes = []
    if failed:
        notes.append("取れなかった：" + "、".join(failed))
    if mismatch:
        notes.append("件数が合わない：" + "、".join(mismatch))
    return f"\n-# ⚠️ {'／'.join(notes)}（詳しくは data/cron.log）" if notes else ""


def priority(item, want):
    """選ぶ順（大きいほど先）。好みの語を含む数 → はてブ数・HN点数 → 新しさ。変えたいときはここ。"""
    text = (item["title"] + " " + item["summary"]).lower()
    hits = sum(1 for w in want if w.lower() in text)
    return (hits, item["hot"], item["date"] or now())


def select_items(items, quota, sent, want):
    """分野ごとの枠の中で、送っていない記事を priority の高い順に選ぶ。情報源を順番に回して偏りを防ぐ。
    同じ記事は1回だけ。余った枠は使わない。"""
    chosen, used = [], set(sent)
    for category, n in quota.items():
        by_source = {}
        for i in sorted((i for i in items if i["category"] == category), key=lambda i: priority(i, want), reverse=True):
            by_source.setdefault(i["source"], []).append(i)
        picked = 0
        while picked < n and any(by_source.values()):
            for queue in by_source.values():
                while queue and queue[0]["link"] in used:
                    queue.pop(0)
                if queue and picked < n:
                    i = queue.pop(0)
                    chosen.append(i)
                    used.add(i["link"])
                    picked += 1
    return chosen


def format_message(chosen):
    lines = [f"📰 技術記事の新着（{now().month}/{now().day}）"]
    category = None
    for i in chosen:
        if i["category"] != category:
            category = i["category"]
            lines.append(f"\n**{category}**")
        lines.append(f"・{i['title'][:80]}（{i['source']}）\n  <{i['link']}>")   # <> でプレビューを出さない
    return "\n".join(lines)


def split_message(text, limit=1900):
    """Discord は1通2000字まで。行の切れ目で limit 字ごとに分ける（URL や行の途中で切らない）。
    1行だけで limit を超えるときだけ、その行を途中で切る。"""
    parts, cur = [], ""
    for line in text.splitlines(keepends=True):
        while len(line) > limit:
            if cur:
                parts.append(cur)
                cur = ""
            parts.append(line[:limit])
            line = line[limit:]
        if len(cur) + len(line) > limit:
            parts.append(cur)
            cur = ""
        cur += line
    if cur.strip():
        parts.append(cur)
    return [p.rstrip("\n") for p in parts if p.strip()]


def send_discord(text):
    url = os.environ["DISCORD_WEBHOOK_URL"].strip().strip("\"'")
    for part in split_message(text):
        body = json.dumps({"content": part}).encode()
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json", "User-Agent": UA})
        urllib.request.urlopen(req, timeout=20).read()


def cmd_daily(dry):
    cfg = yaml.safe_load((HERE / "sources.yaml").read_text(encoding="utf-8"))
    try:
        sent = json.loads(SENT.read_text(encoding="utf-8"))
    except FileNotFoundError:
        sent = {}
    items, stats = collect(cfg["sources"])
    print(format_counts(stats), file=sys.stderr)
    chosen = select_items(items, cfg["quota"], sent, cfg.get("want") or [])
    if not chosen:
        print("新着なし（送らない）")
        return
    text = format_message(chosen) + format_check(stats)
    print(text)
    if dry:
        return
    send_discord(text)
    today = now().date().isoformat()
    keep = (now().date() - dt.timedelta(days=60)).isoformat()
    sent = {u: d for u, d in sent.items() if d >= keep} | {i["link"]: today for i in chosen}
    SENT.parent.mkdir(exist_ok=True)
    SENT.write_text(json.dumps(sent, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"送った（{len(chosen)}件）")


if __name__ == "__main__":
    if sys.argv[1:2] == ["daily"]:
        cmd_daily("--dry" in sys.argv)
    else:
        sys.exit(__doc__)
