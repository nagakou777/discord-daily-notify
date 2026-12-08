"""自動でたまる日記（diary）。その日の commit と、終わったタスクから、1日の記録を作る。AI は使わない（ルールだけ）。

  python diary.py collect [YYYY-MM-DD]   その日（既定は今日）の記録を /data/auto/<日付>.json と .md に作る（作り直してよい）
  python diary.py evening [--dry]        今日の記録を作り、夕方の通知を Discord に送る（--dry は表示だけ）
  python diary.py web                    見返すページ（:8000。compose で 8100 に出す）

データの正の置き場（README の表と同じ）：
  自動の記録 → /data/auto/<日付>.json（.md は人が読む用の写し。どちらも collect が毎回作り直す。手で直さない）
  自分の一言 → /data/notes/<日付>.md（ページの入力欄だけが書く。collect は触らない）

変えたいときに見る関数：
  - テーマの分け方            → config.yaml の themes（ルールの当て方は theme_of）
  - commit の1行の縮め方      → short
  - 終わったタスクの拾い方     → done_tasks
  - 1日の md の形             → to_markdown
  - 夕方の通知の文            → evening_text
  - ページの見た目             → page・calendar_html・static/diary.css（各画面は view_day・view_month・view_list・view_theme）
"""
import datetime as dt
import html
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from collections import Counter, OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
DATA = Path(os.environ.get("DIARY_DATA", "/data"))
JST = dt.timezone(dt.timedelta(hours=9))
WEEK = "月火水木金土日"
UA = "diary/0.1 (personal; LAN only)"
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def load_config():
    return yaml.safe_load((HERE / "config.yaml").read_text(encoding="utf-8"))


def today():
    return dt.datetime.now(JST).date()


def label(day):
    return f"{day.month}/{day.day}（{WEEK[day.weekday()]}）"


# ---------------------------------------------------------------------------
# 集める：commit
# ---------------------------------------------------------------------------
def theme_of(cfg, repo, path):
    """変えたファイル1つのテーマ。~/claude はフォルダ名（サービス名）で分ける。"""
    rules = cfg["themes"].get(repo)
    if isinstance(rules, str):
        return f"{rules}：{path.split('/')[0]}" if "/" in path else rules   # 直下のファイル（memo.md など）はまとめる
    return next((r["theme"] for r in rules or [] if path.startswith(r["prefix"])), "その他")


def short(msg):
    """commit の1行を縮める：「blog: 要旨と…（11/26 自分）。…」→「要旨と…」（括弧の補足と2文目以降を外す）。"""
    body = msg
    while True:
        new = re.sub(r"（[^（）]*）|\([^()]*\)", "", body)
        if new == body:
            break
        body = new
    if re.match(r"^[^:：]{1,20}[:：]", body):            # 「blog: 」「タスク整理（11/26 自分）：」の頭を外す
        body = re.split(r"[:：]", body, 1)[1]
    body = body.split("。")[0].strip()
    return body[:40] + ("…" if len(body) > 40 else "")


def prefix_of(msg):
    """commit の頭の語（「blog: …」の blog）。無ければ空。"""
    mt = re.match(r"^([^:：（(]{1,20})[:：]", msg)
    return mt.group(1).strip() if mt else ""


def git_commits(cfg, repo, day):
    """その日の commit：[(時刻, 1行, 変えたファイル)]（古い順）。"""
    nxt = day + dt.timedelta(days=1)
    out = subprocess.run(
        ["git", "-C", repo["path"], "-c", "core.quotepath=false", "log", "--reverse", f"--since={day} 00:00",
         f"--until={nxt} 00:00", "--name-only", "--format=@@%ad\t%s", "--date=format:%H:%M"],
        capture_output=True, text=True, timeout=60, check=True).stdout
    commits = []
    for chunk in out.split("@@")[1:]:
        head, *files = chunk.strip("\n").split("\n")
        hm, msg = head.split("\t", 1)
        if any(word in msg for word in cfg.get("skip_commits", [])):
            continue
        commits.append((hm, msg, [f for f in files if f]))
    return commits


def group_commits(cfg, day):
    """テーマごとにまとめる：{テーマ: {count, first, last, parts: [{name, count, items}]}}（件数の多い順）。"""
    themes = OrderedDict()
    for repo in cfg["repos"]:
        for hm, msg, files in git_commits(cfg, repo, day):
            votes = Counter(theme_of(cfg, repo["name"], f) for f in files) or Counter({"その他": 1})
            th = votes.most_common(1)[0][0]
            t = themes.setdefault(th, {"count": 0, "first": hm, "last": hm, "parts": OrderedDict()})
            t["count"] += 1
            t["last"] = hm
            part = t["parts"].setdefault(prefix_of(msg), {"count": 0, "items": []})
            part["count"] += 1
            line = short(msg)
            if line and line not in part["items"]:
                part["items"].append(line)
    result = {}
    for th, t in sorted(themes.items(), key=lambda kv: -kv[1]["count"]):
        parts = [{"name": name, "count": p["count"], "items": p["items"]}
                 for name, p in sorted(t["parts"].items(), key=lambda kv: -kv[1]["count"])]
        result[th] = {"count": t["count"], "first": t["first"], "last": t["last"], "parts": parts}
    return result


# ---------------------------------------------------------------------------
# 集める：その日に [x] になったタスク
# ---------------------------------------------------------------------------
def _rev_before(path, when):
    out = subprocess.run(["git", "-C", path, "rev-list", "-1", f"--before={when}", "HEAD"],
                         capture_output=True, text=True, timeout=30, check=True).stdout.strip()
    return out


def _task_title(line):
    text = re.sub(r"^\s*-\s*\[x\]\s*", "", line).replace("**", "")
    text = re.sub(r"【[^】]*】|`[^`]*`|https?://\S+", "", text)
    while True:
        new = re.sub(r"（[^（）]*）|\([^()]*\)", "", text)
        if new == text:
            break
        text = new
    text = text.split("。")[0].strip(" 　")
    return text[:50] + ("…" if len(text) > 50 else "")


def done_tasks(cfg, day):
    """その日の差分で、新しく「- [x]」になった行（前の日の終わりと、その日の終わりの比べ）。"""
    paths = {r["name"]: r["path"] for r in cfg["repos"]}
    found = []
    for t in cfg.get("tasks", []):
        repo = paths[t["repo"]]
        a, b = _rev_before(repo, f"{day} 00:00"), _rev_before(repo, f"{day + dt.timedelta(days=1)} 00:00")
        if not a or not b or a == b:
            continue
        diff = subprocess.run(["git", "-C", repo, "diff", a, b, "--", t["path"]],
                              capture_output=True, text=True, timeout=30, check=True).stdout
        for line in diff.splitlines():
            if line.startswith("+") and re.match(r"^\+\s*- \[x\] ", line):
                title = _task_title(line[1:])
                if title and title not in found:
                    found.append(title)
    return found


# ---------------------------------------------------------------------------
# 集める：Googleカレンダー（任意。.env の DIARY_CALENDAR=1 のときだけ。名前と時刻だけ）
# ---------------------------------------------------------------------------
def ical_start(block):
    """VEVENT の DTSTART を日本時間の (日付, "HH:MM" か None＝終日) にする。
    末尾が Z（UTC）なら9時間足す。TZID 付き・Z 無しは、その時刻のまま（日本時間とみる）。"""
    mt = re.search(r"^DTSTART[^:]*:(\d{8})(?:T(\d{2})(\d{2})\d{0,2}(Z?))?", block, re.M)
    if not mt:
        return None
    day = dt.datetime.strptime(mt.group(1), "%Y%m%d")
    if mt.group(2) is None:
        return day.date(), None
    when = day.replace(hour=int(mt.group(2)), minute=int(mt.group(3)))
    if mt.group(4):
        when += dt.timedelta(hours=9)
    return when.date(), when.strftime("%H:%M")


def calendar_events(cfg, day):
    if os.environ.get("DIARY_CALENDAR") != "1":
        return []
    url = Path(cfg["calendar"]["url_file"]).read_text().strip()
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    raw = urllib.request.urlopen(req, timeout=20).read().decode("utf-8", "replace").replace("\r\n ", "")
    events = []
    for block in raw.split("BEGIN:VEVENT")[1:]:
        start = ical_start(block)
        summary = re.search(r"^SUMMARY:(.*)$", block, re.M)
        if start and start[0] == day:       # 日本時間に直してから、その日かを見る
            when = f"{start[1]} " if start[1] else ""
            events.append(when + (summary.group(1).strip() if summary else ""))
    return sorted(events)


# ---------------------------------------------------------------------------
# 1日の記録を作る・読む
# ---------------------------------------------------------------------------
def collect(cfg, day):
    record = {"date": day.isoformat(), "made_at": dt.datetime.now(JST).isoformat(timespec="minutes"),
              "themes": group_commits(cfg, day), "done": done_tasks(cfg, day)}
    try:
        record["calendar"] = calendar_events(cfg, day)
    except Exception as err:          # カレンダーが読めなくても記録は作る
        print(f"カレンダーを読めなかった: {err!r}", file=sys.stderr)
        record["calendar"] = []
    (DATA / "auto").mkdir(parents=True, exist_ok=True)
    (DATA / "auto" / f"{day}.json").write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    (DATA / "auto" / f"{day}.md").write_text(to_markdown(record), encoding="utf-8")
    return record


def load_record(day):
    p = DATA / "auto" / f"{day}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def load_note(day):
    p = DATA / "notes" / f"{day}.md"
    return p.read_text(encoding="utf-8") if p.exists() else ""


def save_note(day, text):
    (DATA / "notes").mkdir(parents=True, exist_ok=True)
    p = DATA / "notes" / f"{day}.md"
    text = text.replace("\r\n", "\n").strip()
    if text:
        p.write_text(text + "\n", encoding="utf-8")
    elif p.exists():
        p.unlink()                    # 空で保存したら一言を消す


def part_label(part, parts):
    """テーマの中の分け方の名前（commit の頭の語）。分け方が1つだけのテーマでは出さない。頭の語が無い commit は「ほか」。"""
    if len(parts) <= 1:
        return ""
    return part["name"] or "ほか"


def to_markdown(record):
    day = dt.date.fromisoformat(record["date"])
    total = sum(t["count"] for t in record["themes"].values())
    lines = [f"# {day.year}/{label(day)}の記録", "",
             f"> 自動の記録（commit {total}件と、終わったタスクから。{record['made_at'][11:16]} に作成）。自分の一言は notes/{day}.md", ""]
    for th, t in record["themes"].items():
        lines.append(f"## {th}（{t['count']}件、{t['first']}〜{t['last']}）")
        for p in t["parts"]:
            name = part_label(p, t['parts'])
            head = f"{name}（{p['count']}件）：" if name else ""
            rest = "、ほか" if len(p["items"]) > 1 else ""
            lines.append(f"- {head}{p['items'][0] if p['items'] else ''}{rest}")
        lines.append("")
    if record["done"]:
        lines += ["## 終わったタスク"] + [f"- {x}" for x in record["done"]] + [""]
    if record.get("calendar"):
        lines += ["## 予定（カレンダー）"] + [f"- {x}" for x in record["calendar"]] + [""]
    if not record["themes"] and not record["done"]:
        lines += ["（記録なし）", ""]
    return "\n".join(lines)


def theme_summary(theme, t):
    """「ブログ 44件（blog 39・draft 5）」の形。"""
    parts = [f"{part_label(p, t['parts'])} {p['count']}" for p in t["parts"][:3]]
    return f"{theme} {t['count']}件" + (f"（{'・'.join(parts)}）" if len(t["parts"]) > 1 else "")


# ---------------------------------------------------------------------------
# 夕方の通知
# ---------------------------------------------------------------------------
def evening_text(cfg, record):
    day = dt.date.fromisoformat(record["date"])
    lines = [f"📔 **{label(day)}は、こんな日でした**（自動の記録、{record['made_at'][11:16]}まで）"]
    themes = list(record["themes"].items())[: cfg["evening"]["max_themes"]]
    lines += [f"・{theme_summary(th, t)}" for th, t in themes] or ["・commit はなし"]
    rest = len(record["themes"]) - len(themes)
    if rest > 0:
        lines.append(f"・ほか {rest}テーマ")
    if record["done"]:
        lines.append(f"✅ 終わったタスク {len(record['done'])}件：" + "／".join(record["done"][:3]) + ("…" if len(record["done"]) > 3 else ""))
    lines.append(f"足したいこと（ジム・バイト・外出など）はページから → {cfg['page_url']}/day/{day}")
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


# ---------------------------------------------------------------------------
# ページ（見返す）。画面：
#   /                 今日（その日の記録・一言の入力欄・その月のカレンダー）
#   /day/<日付>       その日（同じ形）
#   /month/<年-月>    月のカレンダーを大きく（前の月・次の月へ）
#   /list             日付の新しい順の一覧と、テーマで絞るボタン
#   /theme/<テーマ>   そのテーマがあった日
#   POST /day/<日付>/note   一言の保存
# 画面の上のタブ（今日・カレンダー・一覧）は page、カレンダーのマスは calendar_html。
# ---------------------------------------------------------------------------
e = html.escape
TABS = [("today", "今日", "/"), ("month", "カレンダー", "/month"), ("list", "一覧", "/list")]


def all_days():
    days = {p.stem for p in (DATA / "auto").glob("*.json")} | {p.stem for p in (DATA / "notes").glob("*.md")}
    return sorted((d for d in days if DATE_RE.match(d)), reverse=True)


def short_theme(th):
    return th.split("：", 1)[-1]


def page(title, body, active="", crumbs=()):
    tabs = "".join(
        f'<a class="tab{" tab--active" if key == active else ""}" href="{href}"'
        f'{" aria-current=\"page\"" if key == active else ""}>{name}</a>' for key, name, href in TABS)
    nav = "".join(f'<li><a href="{e(href)}">{e(text)}</a></li>' for text, href in crumbs)
    crumb = f'<nav aria-label="パンくずリスト"><ol class="breadcrumbs">{nav}</ol></nav>' if nav else ""
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)}｜日記</title><link rel="stylesheet" href="/static/diary.css"></head>
<body><header class="site-header"><div class="header-inner"><a class="site-name" href="/">日記</a>
<nav class="tabs" aria-label="画面の切り替え">{tabs}</nav></div></header>
<main class="container">{crumb}{body}</main></body></html>"""


def chips(themes, active=""):
    return "".join(
        f'<a class="chip{" chip--active" if th == active else ""}" href="/theme/{urllib.parse.quote(th)}">{e(short_theme(th))}</a>'
        for th in themes)


def day_info(d):
    """カレンダーのマス1つ分：(件数, 一言があるか)。"""
    rec = load_record(d)
    total = sum(t["count"] for t in rec["themes"].values()) + len(rec["done"]) if rec else 0
    return total, (DATA / "notes" / f"{d}.md").exists()


def level(total):
    """件数の多さ → 色の濃さ（0〜3）。強すぎない3段階。"""
    return 0 if total == 0 else 1 if total < 10 else 2 if total < 40 else 3


def calendar_html(month, selected=None, big=False):
    """月のカレンダー（日曜始まり、7列）。記録がある日は濃さと「●」、一言がある日は「✎」。日を押すとその日へ。"""
    first = month.replace(day=1)
    prev_m = (first - dt.timedelta(days=1)).replace(day=1)
    next_m = (first + dt.timedelta(days=32)).replace(day=1)
    start = first - dt.timedelta(days=(first.weekday() + 1) % 7)
    cells = []
    for i in range(42):
        day = start + dt.timedelta(days=i)
        if i % 7 == 0 and day.month != first.month and day > first:
            break
        d = day.isoformat()
        if day.month != first.month:
            cells.append('<span class="cal-cell cal-cell--out" aria-hidden="true"></span>')
            continue
        total, note = day_info(d)
        cls = ["cal-cell", f"lv{level(total)}"]
        if day == today():
            cls.append("cal-cell--today")
        if selected and day == selected:
            cls.append("cal-cell--selected")
        if day.weekday() == 6:
            cls.append("cal-sun")
        elif day.weekday() == 5:
            cls.append("cal-sat")
        marks = ("<span class=\"cal-mark\">●</span>" if total else "") + ("<span class=\"cal-mark\">✎</span>" if note else "")
        label_txt = f"{day.month}月{day.day}日（{WEEK[day.weekday()]}）" + (f"、記録{total}件" if total else "、記録なし") + ("、一言あり" if note else "")
        current = ' aria-current="date"' if selected and day == selected else ""
        cells.append(f'<a class="{" ".join(cls)}" href="/day/{d}" aria-label="{label_txt}"{current}>'
                     f'<span class="cal-num">{day.day}</span><span class="cal-marks">{marks}</span></a>')
    head = "".join(f'<span class="cal-wd{" cal-sun" if w == "日" else " cal-sat" if w == "土" else ""}">{w}</span>' for w in "日月火水木金土")
    title = f"{first.year}年{first.month}月"
    nxt = (f'<a class="cal-nav" href="/month/{next_m:%Y-%m}" aria-label="次の月">次の月 →</a>'
           if next_m <= today().replace(day=1) else '<span class="cal-nav cal-nav--off">次の月 →</span>')
    return (f'<section class="calendar{" calendar--big" if big else ""}" aria-label="{title}のカレンダー">'
            f'<div class="cal-head"><a class="cal-nav" href="/month/{prev_m:%Y-%m}" aria-label="前の月">← 前の月</a>'
            f'<h2 class="cal-title"><a href="/month/{first:%Y-%m}">{title}</a></h2>{nxt}</div>'
            f'<div class="cal-grid">{head}{"".join(cells)}</div>'
            '<p class="cal-legend"><span class="cal-mark">●</span> 記録あり（色が濃いほど件数が多い）　'
            '<span class="cal-mark">✎</span> 一言あり</p></section>')


def record_html(rec):
    """その日の自動の記録（テーマごと）。"""
    parts = []
    for th, t in rec["themes"].items():
        items = "".join(
            f'<li>{(e(part_label(p, t["parts"])) + "（" + str(p["count"]) + "件）：") if part_label(p, t["parts"]) else ""}'
            f'{e(p["items"][0] if p["items"] else "")}</li>' for p in t["parts"])
        detail = "".join(f"<li>{e(x)}</li>" for p in t["parts"] for x in p["items"])
        parts.append(f'<section class="theme"><h3>{e(th)} <span class="count">{t["count"]}件・{e(t["first"])}〜{e(t["last"])}</span></h3>'
                     f'<ul class="summary">{items}</ul>'
                     f'<details class="accordion"><summary>細かい記録を見る</summary><ul>{detail}</ul></details></section>')
    if rec["done"]:
        parts.append('<section class="theme"><h3>終わったタスク</h3><ul class="summary">'
                     + "".join(f"<li>{e(x)}</li>" for x in rec["done"]) + "</ul></section>")
    if rec.get("calendar"):
        parts.append('<section class="theme"><h3>予定（カレンダー）</h3><ul class="summary">'
                     + "".join(f"<li>{e(x)}</li>" for x in rec["calendar"]) + "</ul></section>")
    return "".join(parts)


def view_day(d, saved=False, is_today=False):
    """1日の画面。スマホは「日付 → 一言 → その日の記録 → カレンダー」の順、PCは右にカレンダー。"""
    day = dt.date.fromisoformat(d)
    rec = load_record(d)
    note = load_note(d)
    empty = not rec or (not rec["themes"] and not rec["done"] and not rec.get("calendar"))
    if empty:
        records = ('<p class="empty">まだ記録がありません。' + ("作業をして commit すると、夕方までにここに出ます。" if is_today else "") + "</p>")
    else:
        records = record_html(rec)
    made = (f'<p class="note-small">自動の記録：{e(rec["made_at"][5:16].replace("T", " "))} に作成</p>' if rec else "")
    done = '<p class="notice" role="status">保存しました。</p>' if saved else ""
    form = (f'<section class="note-box"><h2>足したこと</h2>{done}'
            f'<form method="post" action="/day/{d}/note"><label class="label" for="note">記録にないこと（ジム、バイト、外出など）</label>'
            f'<textarea id="note" name="note" rows="3" placeholder="例：ジムに行った">{e(note)}</textarea>'
            '<p class="note-small">自動の記録とは別に保存します。空にして保存すると消えます。</p>'
            '<button class="button" type="submit">保存する</button></form></section>')
    prev_, next_ = day - dt.timedelta(days=1), day + dt.timedelta(days=1)
    pager = (f'<nav class="pager" aria-label="前後の日"><a href="/day/{prev_}">← {e(label(prev_))}</a>'
             + (f'<a href="/day/{next_}">{e(label(next_))} →</a>' if next_ <= today() else "<span></span>") + "</nav>")
    heading = (f'<p class="eyebrow">{"今日" if day == today() else "この日"}</p>'
               f'<h1 class="day-title">{day.year}年{day.month}月{day.day}日<span class="wd">（{WEEK[day.weekday()]}）</span></h1>')
    body = (f'<div class="day-layout"><div class="day-main">{heading}{form}'
            f'<section class="records"><h2>この日の記録</h2>{made}{records}</section>{pager}</div>'
            f'<aside class="day-side">{calendar_html(day, selected=day)}</aside></div>')
    return page("今日" if is_today else label(day), body, active="today" if is_today else "")


def view_month(ym=None):
    month = dt.date.fromisoformat(f"{ym}-01") if ym else today().replace(day=1)
    rows = []
    for d in all_days():
        if d.startswith(f"{month:%Y-%m}"):
            rec = load_record(d) or {"themes": {}, "done": []}
            day = dt.date.fromisoformat(d)
            tags = "".join(f'<span class="tag">{e(short_theme(th))}</span>' for th in list(rec["themes"])[:5])
            rows.append(f'<li class="day-row"><a href="/day/{d}"><span class="day-date">{e(label(day))}</span>'
                        f'<span class="day-meta">{sum(t["count"] for t in rec["themes"].values())}件</span><span class="tags">{tags}</span></a></li>')
    body = (f'<h1>カレンダー</h1>{calendar_html(month, big=True)}'
            f'<section><h2>{month.month}月の記録</h2><ul class="day-list">{"".join(rows) or "<li class=empty>この月の記録はありません</li>"}</ul></section>')
    return page(f"{month.year}年{month.month}月", body, active="month")


def view_list():
    seen = Counter()
    rows = []
    for d in all_days():
        rec = load_record(d) or {"themes": {}, "done": []}
        seen.update(rec["themes"].keys())
        day = dt.date.fromisoformat(d)
        note = "・一言あり" if load_note(d) else ""
        tags = "".join(f'<span class="tag">{e(short_theme(th))}</span>' for th in list(rec["themes"])[:5])
        total = sum(t["count"] for t in rec["themes"].values())
        rows.append(f'<li class="day-row"><a href="/day/{d}"><span class="day-date">{e(label(day))}</span>'
                    f'<span class="day-meta">{total}件・タスク{len(rec["done"])}{note}</span><span class="tags">{tags}</span></a></li>')
    body = ('<h1>一覧</h1>'
            f'<section><h2>テーマで絞る</h2><div class="chips">{chips([t for t, _ in seen.most_common()])}</div></section>'
            f'<section><h2>日付の新しい順</h2><ul class="day-list">{"".join(rows) or "<li>まだ記録がありません</li>"}</ul></section>')
    return page("一覧", body, active="list")


def view_theme(th):
    rows = []
    for d in all_days():
        rec = load_record(d)
        if rec and th in rec["themes"]:
            t = rec["themes"][th]
            day = dt.date.fromisoformat(d)
            first = next((p["items"][0] for p in t["parts"] if p["items"]), "")
            rows.append(f'<li class="day-row"><a href="/day/{d}"><span class="day-date">{e(label(day))}</span>'
                        f'<span class="day-meta">{t["count"]}件</span><span class="day-first">{e(first)}</span></a></li>')
    body = f'<h1>{e(th)}の日</h1><ul class="day-list">{"".join(rows) or "<li>このテーマの日はありません</li>"}</ul>'
    return page(th, body, active="list", crumbs=[("一覧", "/list"), (short_theme(th), f"/theme/{urllib.parse.quote(th)}")])


def _valid_date(s):
    """URL の日付が本当にある日か（/day/2026-02-30 や /month/2026-13 は 404 にする）。"""
    try:
        dt.date.fromisoformat(s)
        return True
    except ValueError:
        return False


class Handler(BaseHTTPRequestHandler):
    def _send(self, status, body, ctype="text/html; charset=utf-8"):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(url.path)
        saved = "saved=1" in url.query
        if path == "/":
            return self._send(200, view_day(today().isoformat(), saved=saved, is_today=True))
        if path == "/static/diary.css":
            return self._send(200, (HERE / "static" / "diary.css").read_bytes(), "text/css; charset=utf-8")
        if path == "/list":
            return self._send(200, view_list())
        if path == "/month":
            return self._send(200, view_month())
        mt = re.match(r"^/month/(\d{4}-\d{2})$", path)
        if mt and _valid_date(mt.group(1) + "-01"):
            return self._send(200, view_month(mt.group(1)))
        mt = re.match(r"^/day/(\d{4}-\d{2}-\d{2})$", path)
        if mt and _valid_date(mt.group(1)):
            return self._send(200, view_day(mt.group(1), saved=saved, is_today=mt.group(1) == today().isoformat()))
        mt = re.match(r"^/theme/(.+)$", path)
        if mt:
            return self._send(200, view_theme(mt.group(1)))
        return self._send(404, page("見つかりません", "<h1>見つかりません</h1>"))

    def do_POST(self):
        mt = re.match(r"^/day/(\d{4}-\d{2}-\d{2})/note$", self.path)
        length = int(self.headers.get("Content-Length") or 0)
        if not mt or not _valid_date(mt.group(1)) or length > 20000:
            return self._send(400, "bad request", "text/plain; charset=utf-8")
        form = urllib.parse.parse_qs(self.rfile.read(length).decode("utf-8"))
        save_note(mt.group(1), form.get("note", [""])[0])
        self.send_response(303)
        self.send_header("Location", f"/day/{mt.group(1)}?saved=1")
        self.end_headers()

    def log_message(self, fmt, *args):     # 一言の中身をログに出さない
        sys.stderr.write(f"{self.command} {self.path.split('?')[0]} {args[1] if len(args) > 1 else ''}\n")


def main(argv):
    cfg = load_config()
    if argv[:1] == ["collect"]:
        day = dt.date.fromisoformat(argv[1]) if len(argv) > 1 else today()
        print(to_markdown(collect(cfg, day)))
    elif argv[:1] == ["evening"]:
        text = evening_text(cfg, collect(cfg, today()))
        print(text)
        if "--dry" not in argv:
            send_discord(text)
            print("送った")
    elif argv[:1] == ["web"]:
        ThreadingHTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
