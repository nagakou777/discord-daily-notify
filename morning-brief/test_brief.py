"""日付の読み方と締め切りの拾い方の試験。  docker run --rm -v "$PWD":/app:ro -w /app morning-brief:local python -m unittest test_brief"""
import datetime as dt
import tempfile
import unittest
from pathlib import Path

import brief

BASE = dt.date(2026, 11, 24)


class ParseDatesTest(unittest.TestCase):
    def test_forms(self):
        self.assertEqual([(dt.date(2026, 12, 8), False)], brief.parse_dates("12/8 提出時", BASE))
        self.assertEqual([(dt.date(2027, 2, 1), False)], brief.parse_dates("2/1 第14回", BASE))        # 年が無く過去 → 来年
        self.assertEqual([(dt.date(2027, 2, 28), True)], brief.parse_dates("2027年2月ごろ", BASE))
        self.assertEqual([(dt.date(2027, 3, 31), True)], brief.parse_dates("〜3月", BASE))
        self.assertEqual([(dt.date(2026, 11, 30), True)], brief.parse_dates("11月末に行う", BASE))
        self.assertEqual([(dt.date(2026, 12, 24), False)], brief.parse_dates("2026-12-24", BASE))
        self.assertEqual([], brief.parse_dates("ABC・任意", BASE))


class DeadlineTest(unittest.TestCase):
    def _find(self, md):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "tasks.md"
            p.write_text(md, encoding="utf-8")
            cfg = {"tasks": [{"label": "t", "path": str(p)}],
                   "countdown": {"days_ahead": 60, "overdue_days": 14, "max_items": 7}}
            return brief.find_dates(cfg, BASE)[0]

    def test_open_task_with_date(self):
        found = self._find("- [ ] レポートを出す **【12/8 提出時】**\n")
        self.assertEqual([(dt.date(2026, 12, 8), "レポートを出す")], [(d["day"], d["name"]) for d in found])

    def test_done_task_and_its_children_are_skipped(self):
        self.assertEqual([], self._find("- [x] 提出物 **【12/1】**\n  - [ ] 子 **【12/2】**\n"))

    def _both(self, md):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "tasks.md"
            p.write_text(md, encoding="utf-8")
            cfg = {"tasks": [{"label": "t", "path": str(p)}],
                   "countdown": {"days_ahead": 60, "overdue_days": 14, "max_items": 7}}
            return brief.find_dates(cfg, BASE)

    def test_memo_and_bold_dates_are_not_picked(self):
        """メモの行の日付・太字だけの日付は記録として扱い、拾わない（11/24 書き方のルール）"""
        md = "- [ ] 書類を出す\n  - メモ: **結果は 11/25 に届く予定**\n- [ ] 中間報告（**12/2（水）**）\n"
        self.assertEqual(([], []), self._both(md))

    def test_event_is_separate(self):
        md = "- [ ] 打ち合わせの準備をする 【予定 11/30（月）夕方】\n- [ ] 原稿を出す 【11/30（月）23:59】\n"
        deadlines, events = self._both(md)
        self.assertEqual(["原稿を出す"], [d["name"] for d in deadlines])
        self.assertEqual([(dt.date(2026, 11, 30), "打ち合わせの準備をする")], [(e["day"], e["name"]) for e in events])

    def test_task_line_date_wins(self):
        md = "- [ ] 書類を出す **【12/24】**\n  - メモ: **結果は 11/25 に届く予定**\n"
        self.assertEqual([dt.date(2026, 12, 24)], [d["day"] for d in self._find(md)])

    def test_far_and_old_dates_are_skipped(self):
        self.assertEqual([], self._find("- [ ] ジム **【2027年10月】**\n- [ ] 古い **【10/1】**\n"))


class MoreFormsTest(unittest.TestCase):
    def test_month_parts_and_slash_year(self):
        self.assertEqual([(dt.date(2026, 12, 10), True)], brief.parse_dates("12月上旬", BASE))
        self.assertEqual([(dt.date(2026, 12, 31), True)], brief.parse_dates("12月中", BASE))
        self.assertEqual([(dt.date(2027, 2, 1), False)], brief.parse_dates("2027/2/1（月）", BASE))
        self.assertEqual([], brief.parse_dates("11月から通っている", BASE))      # ただの月は日付にしない

    def test_range_uses_the_end(self):
        md = "- [ ] 図を仕上げる 【11/26〜11/28】\n"
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "tasks.md"
            p.write_text(md, encoding="utf-8")
            cfg = {"tasks": [{"label": "t", "path": str(p)}],
                   "countdown": {"days_ahead": 60, "overdue_days": 14, "max_items": 7}}
            self.assertEqual([dt.date(2026, 11, 28)], [x["day"] for x in brief.find_dates(cfg, BASE)[0]])


class TitleTest(unittest.TestCase):
    def test_numbers_do_not_stick_together(self):
        self.assertEqual("12/17 11:00〜の打合せで出すたたき台を作る", brief._title("12/17（木）11:00〜の打合せで出すたたき台を作る 【12/17（木）】"))


class CheckTest(unittest.TestCase):
    def kinds(self, line, under=False):
        return [k for k, _ in brief.check_line(line, BASE, under)]

    def test_kinds(self):
        self.assertEqual([], self.kinds("- [ ] レポートを出す 【12/8（火）】"))
        self.assertEqual(["拾えない"], self.kinds("- [ ] 11/30（月）23:59までに原稿を出す"))
        self.assertEqual(["拾えない"], self.kinds("- [ ] 中間報告をする（**12/2（水）**）"))
        self.assertEqual([], self.kinds("- [ ] 中間報告をする 【予定 12/2（水）】"))
        self.assertEqual([], self.kinds("- [ ] 第2稿を提出する（日付は未定。11/7 に一旦削除）"))
        self.assertEqual(["メモの日付"], self.kinds("  - メモ: **11月末に行う。まだ**", under=True))
        self.assertEqual([], self.kinds("  - メモ: **11/7 時点の残り**：図", under=True))
        self.assertEqual(["形"], self.kinds("- [] 箱が崩れている"))
        self.assertEqual(["あいまい"], self.kinds("- [ ] 点検を予約する 【2027年2月ごろ】"))


if __name__ == "__main__":
    unittest.main()


class FixesDec8Test(unittest.TestCase):
    """12/8 に直した不具合の試験（NOTES.md）。"""
    def test_month_only_deadline_past_stays_this_year(self):
        base = dt.date(2026, 12, 8)
        self.assertEqual([(dt.date(2026, 11, 30), True)], brief.parse_dates("【11月末】", base))     # 8日過ぎ。来年にしない
        self.assertEqual([(dt.date(2027, 1, 31), True)], brief.parse_dates("【1月末】", base))
        self.assertEqual([(dt.date(2027, 10, 10), True)], brief.parse_dates("【10月上旬】", base))    # 1か月より前 → 来年

    def test_ical_utc_is_japan_time(self):
        ev = lambda s: f"BEGIN:VEVENT\nDTSTART{s}\nEND:VEVENT"
        self.assertEqual((dt.date(2026, 12, 8), "08:00"), brief.ical_start(ev(":20261207T230000Z")))
        self.assertEqual((dt.date(2026, 12, 8), "14:00"), brief.ical_start(ev(";TZID=Asia/Tokyo:20261208T140000")))
        self.assertEqual((dt.date(2026, 12, 8), None), brief.ical_start(ev(";VALUE=DATE:20261208")))

    def test_split_message_keeps_lines(self):
        text = "".join(f"・記事{i} https://example.com/{'a' * 40}\n" for i in range(60))
        parts = brief.split_message(text)
        self.assertGreater(len(parts), 1)
        self.assertTrue(all(len(p) <= 1900 for p in parts))
        self.assertEqual(text.rstrip("\n"), "\n".join(parts))      # 行の途中で切らず、何も落とさない
        self.assertTrue(all(len(p) <= 1900 for p in brief.split_message("x" * 5000)))


class SuggestTodayTest(unittest.TestCase):
    def test_free_pick_is_never_a_dated_task(self):
        """🌱 は、日付の無いタスクだけから選ぶ（近い締め切り・遠い締め切り・予定・一覧からあふれた物は入れない）。"""
        md = ("- [ ] 近いレポートを書く 【11/30】\n- [ ] 次のレポートを書く 【12/5】\n- [ ] あふれるレポートを書く 【12/6】\n"
              "- [ ] 遠い申し込みをする 【2027/8/1】\n- [ ] 打ち合わせの準備をする 【予定 12/1】\n- [ ] 本棚を整理する\n")
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "tasks.md"
            p.write_text(md, encoding="utf-8")
            cfg = {"tasks": [{"label": "t", "path": str(p)}],
                   "countdown": {"days_ahead": 60, "overdue_days": 14, "max_items": 2}}
            for i in range(30):
                base = BASE + dt.timedelta(days=i % 5)
                picks = brief.suggest_today(cfg, brief.find_dates(cfg, base)[0], base)
                self.assertEqual(["🌱 本棚を整理する（少しだけ進める）"], [x for x in picks if x.startswith("🌱")])
