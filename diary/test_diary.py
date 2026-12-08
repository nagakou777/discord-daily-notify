"""diary の試験：テーマの分け方、commit の縮め方、その日に [x] になったタスク、md・通知の文、ページと一言の保存。
  ./run.sh test"""
import datetime as dt
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import diary

CFG = {
    "themes": {"ws": [{"prefix": "blog/", "theme": "ブログ"}, {"prefix": "tasks.md", "theme": "タスク整理"},
                      {"prefix": "home/", "theme": "家"}],
               "homelab": "自宅サーバー"},
    "skip_commits": ["auto:"],
    "tasks": [{"repo": "ws", "path": "tasks.md"}],
    "evening": {"max_themes": 6}, "page_url": "http://example.invalid:8100", "calendar": {"url_file": "/nope"},
}


def git(repo, *args, when="2026-11-26T10:00:00+09:00"):
    env = {**os.environ, "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when, "GIT_AUTHOR_NAME": "t",
           "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True, env=env).stdout


class RulesTest(unittest.TestCase):
    def test_theme_of(self):
        self.assertEqual("ブログ", diary.theme_of(CFG, "ws", "blog/post/main.md"))
        self.assertEqual("自宅サーバー：diary", diary.theme_of(CFG, "homelab", "diary/diary.py"))
        self.assertEqual("その他", diary.theme_of(CFG, "ws", "README.md"))
        self.assertEqual("自宅サーバー", diary.theme_of(CFG, "homelab", "memo.md"))

    def test_short_and_prefix(self):
        msg = "blog: 導入（181語）と結論の最後を一般論→具体例の順に（11/26 自分）。英日対応も"
        self.assertEqual("blog", diary.prefix_of(msg))
        self.assertEqual("導入と結論の最後を一般論→具体例の順に", diary.short(msg))
        self.assertEqual("", diary.prefix_of("タスク整理（11/26 自分）：blog"))   # 括弧の中の「：」は頭の語にしない
        self.assertEqual("blogを直した", diary.short("タスク整理（11/26 自分）：blogを直した"))

    def test_part_label_only_when_several(self):
        one = [{"name": "ブログ", "count": 3, "items": ["a"]}]
        two = one + [{"name": "", "count": 1, "items": ["b"]}]
        self.assertEqual("", diary.part_label(one[0], one))
        self.assertEqual("ブログ", diary.part_label(two[0], two))
        self.assertEqual("ほか", diary.part_label(two[1], two))


class CollectTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = os.path.join(self.tmp.name, "ws")
        os.makedirs(self.repo)
        git(self.repo, "init", "-q")
        Path(self.repo, "tasks.md").write_text("- [ ] 原稿を出す\n- [ ] 図を描く\n", encoding="utf-8")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-q", "-m", "前の日", when="2026-11-25T10:00:00+09:00")
        os.makedirs(self.repo + "/blog")
        Path(self.repo, "blog/a.md").write_text("1", encoding="utf-8")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-q", "-m", "blog: 図3を直した（11/26 自分）", when="2026-11-26T09:00:00+09:00")
        Path(self.repo, "tasks.md").write_text("- [x] 原稿を出す 【11/30（月）】\n- [ ] 図を描く\n", encoding="utf-8")
        git(self.repo, "commit", "-q", "-am", "タスク整理：原稿を出した", when="2026-11-26T21:00:00+09:00")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "auto:：チェック", when="2026-11-26T22:00:00+09:00")
        self.cfg = {**CFG, "repos": [{"name": "ws", "path": self.repo}]}
        diary.DATA = Path(self.tmp.name, "data")

    def test_collect(self):
        rec = diary.collect(self.cfg, dt.date(2026, 11, 26))
        self.assertEqual(["ブログ", "タスク整理"], list(rec["themes"]))   # auto: の commit は数えない
        self.assertEqual(1, rec["themes"]["ブログ"]["count"])
        self.assertEqual("09:00", rec["themes"]["ブログ"]["first"])
        self.assertEqual(["原稿を出す"], rec["done"])
        md = Path(diary.DATA, "auto", "2026-11-26.md").read_text(encoding="utf-8")
        self.assertIn("## ブログ（1件、09:00〜09:00）", md)
        self.assertIn("- 図3を直した", md)
        self.assertIn("## 終わったタスク\n- 原稿を出す", md)

    def test_other_day_is_empty(self):
        rec = diary.collect(self.cfg, dt.date(2026, 11, 27))
        self.assertEqual(({}, []), (rec["themes"], rec["done"]))
        self.assertIn("（記録なし）", diary.to_markdown(rec))

    def test_evening_text(self):
        text = diary.evening_text(self.cfg, diary.collect(self.cfg, dt.date(2026, 11, 26)))
        self.assertIn("11/26（木）は、こんな日でした", text)
        self.assertIn("・ブログ 1件", text)
        self.assertIn("✅ 終わったタスク 1件：原稿を出す", text)
        self.assertIn("http://example.invalid:8100/day/2026-11-26", text)


class PageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        diary.DATA = Path(self.tmp.name)
        (diary.DATA / "auto").mkdir()
        rec = {"date": "2026-11-26", "made_at": "2026-11-26T23:55", "done": ["<b>タスク</b>"], "calendar": [],
               "themes": {"ブログ": {"count": 2, "first": "08:20", "last": "22:07",
                                      "parts": [{"name": "blog", "count": 2, "items": ["下書きを18枚に"]}]}}}
        (diary.DATA / "auto" / "2026-11-26.json").write_text(diary.json.dumps(rec, ensure_ascii=False), encoding="utf-8")

    def test_pages(self):
        self.assertIn('href="/day/2026-11-26"', diary.view_list())
        day = diary.view_day("2026-11-26")
        self.assertIn("ブログ", day)
        self.assertIn("&lt;b&gt;タスク&lt;/b&gt;", day)          # 文字はエスケープする
        self.assertIn('<textarea id="note" name="note"', day)
        self.assertIn("下書きを18枚に", diary.view_theme("ブログ"))

    def test_note_is_saved_separately_and_cleared(self):
        diary.save_note("2026-11-26", "ジムに行った\r\n")
        self.assertEqual("ジムに行った\n", (diary.DATA / "notes" / "2026-11-26.md").read_text(encoding="utf-8"))
        self.assertIn("ジムに行った", diary.view_day("2026-11-26"))
        self.assertTrue((diary.DATA / "auto" / "2026-11-26.json").exists())   # 自動の分は触らない
        diary.save_note("2026-11-26", "  ")
        self.assertFalse((diary.DATA / "notes" / "2026-11-26.md").exists())

    def test_calendar_cells(self):
        diary.save_note("2026-11-20", "バイト")
        cal = diary.calendar_html(dt.date(2026, 11, 26), selected=dt.date(2026, 11, 26))
        self.assertIn('href="/day/2026-11-26" aria-label="11月26日（木）、記録3件" aria-current="date"', cal)   # 色だけに頼らず文字でも
        self.assertIn('aria-label="11月20日（金）、記録なし、一言あり"', cal)
        self.assertIn('class="cal-cell lv1', cal)                 # 件数で濃さ
        self.assertIn('href="/month/2026-10"', cal)                # 前の月
        self.assertEqual(30, cal.count('class="cal-cell lv'))       # 11月は30日

    def test_today_without_record(self):
        html_ = diary.view_day(diary.today().isoformat(), is_today=True)
        self.assertIn("まだ記録がありません", html_)
        self.assertIn('class="calendar', html_)                    # カレンダーは見せる
        self.assertIn('aria-current="page">今日', html_)

    def test_month_page(self):
        m = diary.view_month("2026-11")
        self.assertIn("2026年11月", m)
        self.assertIn('href="/day/2026-11-26"', m)

    def test_note_only_day_is_listed(self):
        diary.save_note("2026-11-20", "バイト")
        self.assertIn('href="/day/2026-11-20"', diary.view_list())


if __name__ == "__main__":
    unittest.main()


class FixesDec8Test(unittest.TestCase):
    """12/8 に直した不具合の試験（NOTES.md）。"""
    def test_ical_utc_is_japan_time(self):
        self.assertEqual((dt.date(2026, 12, 8), "08:00"),
                         diary.ical_start("BEGIN:VEVENT\nDTSTART:20261207T230000Z\nEND:VEVENT"))

    def test_long_message_is_split_not_cut(self):
        text = "".join(f"行{i} " + "あ" * 50 + "\n" for i in range(80))
        parts = diary.split_message(text)
        self.assertEqual(text.rstrip("\n"), "\n".join(parts))
        self.assertTrue(all(len(p) <= 1900 for p in parts))

    def test_bad_dates_in_url(self):
        self.assertFalse(diary._valid_date("2026-02-30"))
        self.assertFalse(diary._valid_date("2026-13-01"))
        self.assertTrue(diary._valid_date("2026-12-08"))
