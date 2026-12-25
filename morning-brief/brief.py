"""毎朝の「今日のブリーフィング」（morning-brief）。Discord に1通送る。AI は使わない（ルールだけで作る）。

  python brief.py daily [--dry]    作って送る（--dry は表示だけ）
  python brief.py check            タスクの一覧の書き方を点検する（拾えない・あいまいな日付、形の崩れ。書き換えない）

中身と、変えたいときに見る関数：
  - 締め切りと予定             → find_dates（【…】＝締め切り、【予定 …】＝予定。日付の読み方は parse_dates）
  - 今日やると良いこと3つ      → suggest_today
  - 昨日の commit の要約        → yesterday_commits
  - tech-feed から1本           → pick_article
  - 天気                         → weather
  - 今日の予定（任意・既定は切） → calendar_today
  - Discord の文面               → format_message
どれかが失敗しても、その節だけ「取れなかった」と書いて残りは送る。
"""
import calendar as cal
import datetime as dt
import json
import os
import random
import re
import subprocess
import sys
import urllib.request
from collections import Counter
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
JST = dt.timezone(dt.timedelta(hours=9))
UA = "morning-brief/0.1 (personal; once a day)"
WEEK = "月火水木金土日"


def today():
    return dt.datetime.now(JST).date()


def http_get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=20) as res:
        return res.read()


# ---------------------------------------------------------------------------
# 締め切りと予定（書き方のルールは README の「タスクの書き方」）
#   拾う行：完了していない「- [ ]」の行の【…】の中の日付だけ（太字・メモの行の日付は拾わない＝記録として扱う）。
#   【予定 11/30（月）】は「その日にあること」（会議・発表）で、締め切りとは別の枠に出す。
#   完了した親（- [x]）の下の行は拾わない。
# ---------------------------------------------------------------------------
MARKED = re.compile(r"【([^】]*)】")
EVENT = re.compile(r"^\s*予定\s*")
ITEM = re.compile(r"^(\s*)- (\[( |x)\] )?(.*)$")


def _end_of_month(y, m):
    return dt.date(y, m, cal.monthrange(y, m)[1])


def _guess_year(m, d, base):
    """年の無い日付：今年の日付が1か月より前なら来年とみる（11月に「2/1」と書いたら来年の2/1）。"""
    try:
        day = dt.date(base.year, m, d)
    except ValueError:
        return None
    if day < base - dt.timedelta(days=30):
        day = day.replace(year=base.year + 1)
    return day


MONTH_PART = {"上旬": 10, "中旬": 20}   # これ以外（下旬・中・末・ごろ・〜）は、その月の末


def _month_day(y, m, part):
    """月までの日付（「11月末」「12月上旬」）の締め切りの日。"""
    last = _end_of_month(y, m)
    return last.replace(day=MONTH_PART[part]) if part in MONTH_PART else last


def parse_dates(text, base):
    """文字列の中の日付を (日付, 月だけか) のリストで返す。読める形：
    日まで：2026-12-24、2027/2/1、2027年2月1日、12/24（年が無いときは _guess_year）
    月まで（あいまい＝「あと約○日」）：2027年2月、〜3月、12月中、11月末、12月ごろ、12月上旬（10日）・中旬（20日）・下旬"""
    found = []
    exact = r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})|(\d{4})年(\d{1,2})月(\d{1,2})日"
    for mt in re.finditer(exact, text):
        y, m, d = [int(x) for x in (mt.groups()[:3] if mt.group(1) else mt.groups()[3:])]
        try:
            found.append((dt.date(y, m, d), False))
        except ValueError:
            pass
    rest = re.sub(exact, " ", text)
    for m, d in re.findall(r"(?<![\d/])(\d{1,2})/(\d{1,2})(?![\d/])", rest):
        day = _guess_year(int(m), int(d), base) if 1 <= int(m) <= 12 else None
        if day:
            found.append((day, False))
    month = r"(?:(\d{4})年)?([〜~])?(\d{1,2})月(上旬|中旬|下旬|中|末|ごろ|頃)?(?!\d)"
    for y, tilde, m, part in re.findall(month, rest):
        if not (y or tilde or part) or not 1 <= int(m) <= 12:
            continue                      # 「11月から」のような、ただの月は日付にしない
        day = _month_day(int(y) if y else base.year, int(m), part)
        if not y and day < base - dt.timedelta(days=30):
            day = _month_day(base.year + 1, int(m), part)   # 年が無いときの考え方は _guess_year と同じ（その月の締め切りの日で見る）
        found.append((day, True))
    return found


def is_range(text):
    """「11/20〜11/25」のような期間か（期間なら、締め切りは終わりの日）。"""
    return bool(re.search(r"\d\s*[〜~～]\s*\d", text))


def _title(text):
    text = re.sub(r"`[^`]*`|https?://\S+", "", text.replace("**", ""))
    text = re.sub(r"【([^】]*)】", lambda mt: "" if parse_dates(mt.group(1), today()) else mt.group(1), text)  # 日付の【】は外す
    while True:                                                   # 括弧の補足は外す（入れ子も）
        new = re.sub(r"(?<=\d)(?:（[^（）]*）|\([^()]*\))(?=\d)", " ", text)   # 「12/17（木）11:00」の数字どうしは空白で離す
        new = re.sub(r"（[^（）]*）|\([^()]*\)", "", new)
        if new == text:
            break
        text = new
    text = text.split("。")[0]
    head = text.split("：")[0]
    text = (head if len(head) >= 8 else text).strip(" 　-・")     # 「輪講：論文5の発表」のように前が短いときは残す
    return text[:40] + ("…" if len(text) > 40 else "")


def read_items(path):
    """タスクの一覧を読み、(深さ, 完了か, 本文, 親のタイトル, 親が完了か, 子のタスクの一覧) を返す。"""
    items, stack = [], []        # stack: (深さ, item)
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        mt = ITEM.match(line)
        if not mt:
            continue
        depth, is_task, done, body = len(mt.group(1)), bool(mt.group(2)), mt.group(3) == "x", mt.group(4)
        while stack and stack[-1][0] >= depth:
            stack.pop()
        parent = next((it for _, it in reversed(stack) if it["task"]), None)
        item = {"depth": depth, "task": is_task, "done": done, "body": body, "parent": parent,
                "closed": done or bool(parent and parent["closed"]), "children": []}
        if parent and is_task:
            parent["children"].append(item)
        items.append(item)
        stack.append((depth, item))
    return items


def find_dates(cfg, base):
    """(締め切り, 予定) の2つの一覧（どちらも近い順）。1つのタスクにつき、それぞれいちばん近い日付だけ。"""
    c = cfg["countdown"]
    found = {"deadline": {}, "event": {}}
    for source in cfg["tasks"]:
        for it in read_items(source["path"]):
            if it["closed"] or not it["task"]:
                continue
            for inside in MARKED.findall(it["body"]):
                kind = "event" if EVENT.match(inside) else "deadline"
                limit = c["days_ahead"] if kind == "deadline" else c.get("event_days_ahead", 14)
                got = parse_dates(inside, base)
                if is_range(inside) and len(got) >= 2:
                    got = [max(got)]                 # 期間は終わりの日を締め切りにする
                for day, rough in got:
                    if not -c["overdue_days"] <= (day - base).days <= limit:
                        continue
                    if kind == "event" and day < base:
                        continue                     # 過ぎた予定は出さない
                    keep, key = found[kind], id(it)
                    if key not in keep or day < keep[key]["day"]:
                        name = _title(it["body"])
                        keep[key] = {"day": day, "rough": rough, "label": source["label"], "item": it,
                                     "owner": name, "name": name}
    by_day = lambda x: x["day"]
    return (sorted(found["deadline"].values(), key=by_day)[: c["max_items"]],
            sorted(found["event"].values(), key=by_day)[: c.get("event_max_items", 5)])


def countdown_text(d, base):
    left = (d["day"] - base).days
    when = f"{d['day'].month}月中" if d["rough"] else f"{d['day'].month}/{d['day'].day}（{WEEK[d['day'].weekday()]}）"
    if left < 0:
        head = f"⚠️ {-left}日過ぎ"
    elif left == 0:
        head = "🔥 今日"
    elif left <= 3:
        head = f"🔥 あと{left}日"
    else:
        head = f"あと{'約' if d['rough'] else ''}{left}日"
    return f"{head}｜{when} {d['name']}"


# ---------------------------------------------------------------------------
# 今日やると良いこと3つ
#   1. 締め切りが近い（7日以内か過ぎた）ものから、まだの子タスクの先頭（無ければそのもの）
#   2. 次に近い締め切りのもの
#   3. 締め切りの無いタスクから、日付で決まる1つ（毎日変わる。「小さく進める」枠）
# ---------------------------------------------------------------------------
def _next_step(item):
    todo = [ch for ch in item["children"] if not ch["closed"]]
    return _title(todo[0]["body"]) if todo else _title(item["body"])


def _has_date(body, base):
    """【】に締め切りか予定の日付があるか（近いか遠いかは見ない）。"""
    return any(parse_dates(inside, base) for inside in MARKED.findall(body))


def suggest_today(cfg, deadlines, base):
    picks, used = [], set()
    for d in deadlines:
        if len(picks) >= 2:
            break
        step = _next_step(d["item"])
        if step in used:
            continue
        used.add(step)
        urgent = (d["day"] - base).days <= 7
        picks.append(("🔥 " if urgent else "📌 ") + step + ("" if step == d["owner"] else f"（{d['owner']}）"))
    free = []
    for source in cfg["tasks"]:
        for it in read_items(source["path"]):
            if it["task"] and not it["closed"] and it["depth"] == 0 and not _has_date(it["body"], base) and not it["children"]:
                free.append(_title(it["body"]))
    rng = random.Random(base.toordinal())
    while len(picks) < 3 and free:
        name = free.pop(rng.randrange(len(free)))
        if name and name not in used:
            used.add(name)
            picks.append("🌱 " + name + "（少しだけ進める）")
    return picks


# ---------------------------------------------------------------------------
# 昨日の commit の要約：リポジトリごとに件数と、テーマ（commit の「○○:」の前）ごとの件数
# ---------------------------------------------------------------------------
def yesterday_commits(cfg, base):
    since, until = base - dt.timedelta(days=1), base
    out = []
    for repo in cfg["repos"]:
        log = subprocess.run(
            ["git", "-C", repo["path"], "log", f"--since={since} 00:00", f"--until={until} 00:00", "--format=%s"],
            capture_output=True, text=True, timeout=30, check=True).stdout.splitlines()
        if not log:
            continue
        themes = Counter(s.split(":", 1)[0].split("：", 1)[0].strip()[:20] if (":" in s or "：" in s) else "その他" for s in log)
        top = "、".join(f"{t} {n}" for t, n in themes.most_common(4))
        out.append(f"{repo['label']}：**{len(log)}件**（{top}）")
    return out


# ---------------------------------------------------------------------------
# tech-feed から1本：最後に送った回のうち、日付で決まる1本（AI の枠を優先）
# ---------------------------------------------------------------------------
def pick_article(cfg, base):
    lines = Path(cfg["tech_feed_log"]).read_text(encoding="utf-8").splitlines()
    starts = [i for i, s in enumerate(lines) if s.startswith("📰")]
    if not starts:
        return None
    block = lines[starts[-1]:]
    arts, category = [], ""
    for i, s in enumerate(block):
        if s.startswith("**") and s.endswith("**"):
            category = s.strip("*")
        elif s.startswith("・") and i + 1 < len(block) and block[i + 1].strip().startswith("<"):
            arts.append((category, s[1:], block[i + 1].strip()))
    if not arts:
        return None
    ai = [a for a in arts if "AI" in a[0]] or arts
    cat, title, link = ai[base.toordinal() % len(ai)]
    return f"{title}\n  {link}"


# ---------------------------------------------------------------------------
# 天気（Open-Meteo）
# ---------------------------------------------------------------------------
WMO = {0: "☀️ 快晴", 1: "🌤 晴れ", 2: "⛅ 晴れ時々くもり", 3: "☁️ くもり", 45: "🌫 霧", 48: "🌫 霧",
       51: "🌦 霧雨", 53: "🌦 霧雨", 55: "🌦 霧雨", 61: "🌧 小雨", 63: "🌧 雨", 65: "🌧 強い雨",
       71: "🌨 小雪", 73: "🌨 雪", 75: "🌨 大雪", 80: "🌦 にわか雨", 81: "🌧 にわか雨", 82: "⛈ 激しいにわか雨",
       95: "⛈ 雷雨", 96: "⛈ 雷雨", 99: "⛈ 雷雨"}


def weather(cfg):
    w = cfg["weather"]
    url = ("https://api.open-meteo.com/v1/forecast?latitude={latitude}&longitude={longitude}"
           "&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"
           "&timezone=Asia%2FTokyo&forecast_days=1").format(**w)
    d = json.loads(http_get(url))["daily"]
    code, hi, lo, pop = d["weather_code"][0], d["temperature_2m_max"][0], d["temperature_2m_min"][0], d["precipitation_probability_max"][0]
    text = f"{w['place']}：{WMO.get(code, '？')}　{round(hi)}℃ / {round(lo)}℃　降水 {pop}%"
    if pop is not None and pop >= 50:
        text += "　☂️ 傘を持って行こう"
    elif lo is not None and lo <= 5:
        text += "　🧣 朝は冷えます"
    return text


# ---------------------------------------------------------------------------
# 今日の予定（任意。.env の BRIEF_CALENDAR=1 のときだけ。予定の名前と時刻だけを出す）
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


def calendar_today(cfg, base):
    if os.environ.get("BRIEF_CALENDAR") != "1":
        return None
    url = Path(cfg["calendar"]["url_file"]).read_text().strip()
    raw = http_get(url).decode("utf-8", "replace").replace("\r\n ", "").replace("\n ", "")
    events = []
    for block in raw.split("BEGIN:VEVENT")[1:]:
        start = ical_start(block)
        summary = re.search(r"^SUMMARY:(.*)$", block, re.M)
        if not start or start[0] != base:
            continue    # 日本時間に直してから今日かを見る。繰り返しの予定（RRULE）は読まない
        t = start[1] or "終日"
        events.append(f"{t} {summary.group(1).strip() if summary else '（名前なし）'}")
    return sorted(events) or ["予定なし"]


# ---------------------------------------------------------------------------
# 文面
# ---------------------------------------------------------------------------
def _safe(name, fn, *args):
    try:
        return fn(*args)
    except Exception as err:   # 1つの節の失敗で全体を止めない
        print(f"{name} を取れなかった: {err!r}", file=sys.stderr)
        return f"（{name}を取れなかった）"


def format_message(base, parts):
    lines = [f"☀️ **おはよう！ {base.month}/{base.day}（{WEEK[base.weekday()]}）の朝のブリーフィング**", ""]
    lines.append(f"🌤 {parts['weather']}")
    if parts.get("calendar"):
        lines += ["", "📅 **今日の予定**"] + [f"・{e}" for e in parts["calendar"]] if isinstance(parts["calendar"], list) else ["", f"📅 {parts['calendar']}"]
    lines += ["", "⏳ **締め切り**"]
    dl = parts["deadlines"]
    lines += [f"・{countdown_text(d, base)}" for d in dl] if isinstance(dl, list) and dl else [f"・{dl if isinstance(dl, str) else '近い締め切りなし'}"]
    if parts.get("events"):
        lines += ["", "📅 **予定**"]
        lines += [f"・{countdown_text(d, base).replace('🔥 ', '')}" for d in parts["events"]]
    lines += ["", "✅ **今日やると良いこと**"]
    todo = parts["today"]
    lines += [f"{i}. {t}" for i, t in enumerate(todo, 1)] if isinstance(todo, list) else [todo]
    lines += ["", "🛠 **昨日の進み**"]
    cm = parts["commits"]
    lines += [f"・{c}" for c in cm] if isinstance(cm, list) and cm else [f"・{cm if isinstance(cm, str) else 'commit なし（休めた日？）'}"]
    if parts.get("article"):
        lines += ["", f"📰 **今日の1本**\n{parts['article']}"]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# --check：タスクの一覧の書き方の点検（拾えない・あいまいな日付、形の崩れた行）。何も書き換えない。
#   点検の種類を変えたいときは check_line。書き方のルールは README の「タスクの書き方」。
# ---------------------------------------------------------------------------
DATE_LIKE = re.compile(r"\d{1,2}/\d{1,2}|\d{1,2}月|\d{4}-\d{1,2}-\d{1,2}")
BAD_BOX = re.compile(r"^\s*(?:[*+] \[[ xX]?\]|-\[[ xX]?\]|- \[\]|- \[X\]|- \[[ x]\](?! ))")


DEADLINE_WORDS = re.compile(r"締切|締め切り|期限|まで|提出|末")


def check_line(line, base, parent_undated):
    """1行を点検し、(種類, 説明) のリストを返す。parent_undated＝この行が、【日付】の無い未完了のタスクの下にあるか。"""
    found = []
    if BAD_BOX.match(line):
        found.append(("形", "チェックボックスの形が崩れている（`- [ ] ` / `- [x] ` にする。task-board が読めない）"))
    if "\t" in line[: len(line) - len(line.lstrip())]:
        found.append(("形", "字下げにタブがある（空白2つにする）"))
    mt = ITEM.match(line)
    if not mt:
        return found
    depth, is_task, done, body = len(mt.group(1)), bool(mt.group(2)), mt.group(3) == "x", mt.group(4)
    if depth % 2:
        found.append(("形", "字下げが奇数（2の倍数にする）"))
    if is_task and not body.strip():
        found.append(("形", "チェックボックスだけで中身が無い"))
    if not is_task or done:
        bolds = [b for b in re.findall(r"\*\*(.+?)\*\*", body) if DATE_LIKE.search(b) and DEADLINE_WORDS.search(b)]
        if not is_task and parent_undated and body.startswith("メモ") and bolds:
            found.append(("メモの日付", "メモに期日らしい日付がある（メモは拾わない。締め切りなら、タスクの行の末尾に【】で書く）"))
        return found
    marked = MARKED.findall(body)
    dated = [x for x in marked if parse_dates(x, base)]
    outside = re.sub(r"【[^】]*】|`[^`]*`|https?://\S+", "", body)
    for x in marked:
        if DATE_LIKE.search(x) and not parse_dates(x, base) and "未定" not in x:
            found.append(("読めない", f"【{x}】の日付を読めない"))
        elif parse_dates(x, base) and all(rough for _, rough in parse_dates(x, base)):
            found.append(("あいまい", f"【{x}】は月までなので「あと約○日」になる（日が決まったら日まで書く）"))
    if not dated and "未定" not in body:
        bold = [b for b in re.findall(r"\*\*(.+?)\*\*", outside) if parse_dates(b, base)]
        if bold:
            found.append(("拾えない", "日付が太字だけで【】に無い（ブリーフィングに出ない）"))
        elif parse_dates(outside, base) and re.match(r"^\s*\d{1,2}/\d{1,2}|.*(まで|締切|締め切り|提出|期限)", outside):
            found.append(("拾えない", "締め切りらしい日付が【】の外にある（ブリーフィングに出ない）"))
    for x in dated:
        if EVENT.match(x):
            continue
        days = [d for d, _ in parse_dates(x, base)]
        if max(days) < base - dt.timedelta(days=14):
            found.append(("過ぎた", f"【{x}】から14日以上過ぎたのに未完了（完了なら [x]、延びたなら日付を直す）"))
    if len(re.sub(r"【[^】]*】|\*\*", "", body.split("（")[0])) > 60:
        found.append(("長い", "見出しが60字を超える（補足はメモの行へ）"))
    return found


def cmd_check(cfg):
    base = today()
    total = Counter()
    for source in cfg["tasks"]:
        print(f"== {source['label']}（{source['path']}）")
        task = None                                   # 直前のタスクの行：(深さ, 未完了で【日付】が無いか)
        for no, line in enumerate(Path(source["path"]).read_text(encoding="utf-8").splitlines(), 1):
            mt = ITEM.match(line)
            if mt and mt.group(2):
                undated = mt.group(3) != "x" and not any(parse_dates(x, base) for x in MARKED.findall(mt.group(4)))
                task = (len(mt.group(1)), undated)
            under = bool(task and mt and len(mt.group(1)) > task[0] and task[1])
            for kind, why in check_line(line, base, under):
                total[kind] += 1
                print(f"  {no}行 [{kind}] {why}\n      {line.strip()[:70]}")
    print("\n合計：" + ("、".join(f"{k} {n}件" for k, n in total.most_common()) or "引っかかるもの無し"))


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
    cfg = yaml.safe_load((HERE / "config.yaml").read_text(encoding="utf-8"))
    base = today()
    found = _safe("締め切り", find_dates, cfg, base)
    deadlines, events = found if isinstance(found, tuple) else (found, [])
    commits = _safe("昨日のcommit", yesterday_commits, cfg, base)
    parts = {
        "weather": _safe("天気", weather, cfg),
        "calendar": _safe("予定", calendar_today, cfg, base),
        "deadlines": deadlines,
        "events": events,
        "today": _safe("今日やること", suggest_today, cfg, deadlines, base) if isinstance(deadlines, list) else "（締め切りを読めなかった）",
        "commits": commits,
        "article": _safe("tech-feed", pick_article, cfg, base),
    }
    text = format_message(base, parts)
    print(text)
    if not dry:
        send_discord(text)
        print("送った")


if __name__ == "__main__":
    if sys.argv[1:2] == ["daily"]:
        cmd_daily("--dry" in sys.argv)
    elif sys.argv[1:2] == ["check"]:
        cmd_check(yaml.safe_load((HERE / "config.yaml").read_text(encoding="utf-8")))
    else:
        sys.exit(__doc__)
