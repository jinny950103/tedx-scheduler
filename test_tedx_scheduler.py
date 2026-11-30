"""
TEDx 活動流程重排系統的測試（使用 Python 內建的 unittest，不需要另外安裝套件）

執行方式：python -m unittest -v test_tedx_scheduler

原定流程（手算）：
  開場     13:30-13:40  10 分鐘
  演講一   13:40-14:00  20 分鐘
  觀眾互動 14:00-14:15  15 分鐘
  中場休息 14:15-14:30  15 分鐘
  演講二   14:30-14:50  20 分鐘
  結語     14:50-15:00  10 分鐘

手算推導：
  提前觀眾互動時，互動在 13:40-13:55，演講一最早 13:55 開始。
  演講一開始後還有：演講一 20 + 休息 b + 演講二 20 + 結語 10 = 50 + b 分鐘。
  要在 15:10 前結束：演講一開始時間 <= 15:10 - 50 - b。
    休息 15 分鐘（不縮）：演講一最晚 14:05 開始
    休息  5 分鐘（縮到底）：演講一最晚 14:15 開始
  主持人可以自然帶過 5 分鐘以內的空檔（HOST_GAP_OK = 5）：
    講者 13:45 到，原流程只空 5 分鐘、15:05 結束 -> 維持原流程，全部順延 5 分鐘
    講者 13:46 到，原流程會空 6 分鐘 -> 改成提前觀眾互動（演講一 13:55 開始，沒有空檔）
  所以：
    講者 <= 13:40         -> 原流程不用改
    13:40 < 講者 <= 13:45 -> 維持原流程，主持人多聊幾分鐘
    13:45 < 講者 <= 14:05 -> 提前觀眾互動就能準時
    14:05 < 講者 <= 14:15 -> 還要縮短中場休息
    講者 > 14:15          -> 一定超時，最早結束 = 講者時間 + 55 分鐘

下面每個測試的預期值都是依照上面的推導「先手算」出來的，
不是把程式的輸出抄進來。
"""

import unittest

from tedx_scheduler import (
    reschedule, to_minutes, to_hhmm, format_report, format_comparison, check_plan,
    lay_out, ORIGINAL_PROGRAM,
)


def times(result):
    """把結果轉成 [(段落, 開始, 結束), ...]，方便和手算的時間表比較。"""
    return [
        (row["name"], to_hhmm(row["start"]), to_hhmm(row["end"]))
        for row in result["plan"]["rows"]
    ]


def gaps(result):
    return [
        (to_hhmm(gap["start"]), to_hhmm(gap["end"]), gap["minutes"])
        for gap in result["gaps"]
    ]


ORIGINAL_TIMES = [
    ("開場", "13:30", "13:40"),
    ("演講一", "13:40", "14:00"),
    ("觀眾互動", "14:00", "14:15"),
    ("中場休息", "14:15", "14:30"),
    ("演講二", "14:30", "14:50"),
    ("結語", "14:50", "15:00"),
]


class TestTimeConversion(unittest.TestCase):
    def test_valid_times(self):
        self.assertEqual(to_minutes("13:30"), 13 * 60 + 30)
        self.assertEqual(to_minutes(" 9:05 "), 9 * 60 + 5)
        self.assertEqual(to_minutes("14：10"), 14 * 60 + 10)  # 全形冒號
        self.assertEqual(to_hhmm(13 * 60 + 5), "13:05")

    def test_invalid_times(self):
        for text in ["14:3", "25:00", "14:60", "abc", "", "14.30", "-1:00", "14:30:00"]:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    to_minutes(text)


class TestFourScenarios(unittest.TestCase):
    """四種主要情境。"""

    def test_1_on_time_no_change(self):
        result = reschedule(to_minutes("13:40"))
        self.assertEqual(result["status"], "no_change")
        self.assertEqual(times(result), ORIGINAL_TIMES)
        self.assertEqual(gaps(result), [])

    def test_2_move_interaction_earlier(self):
        result = reschedule(to_minutes("13:55"))
        self.assertEqual(result["status"], "reordered")
        self.assertEqual(times(result), [
            ("開場", "13:30", "13:40"),
            ("觀眾互動", "13:40", "13:55"),
            ("演講一", "13:55", "14:15"),
            ("中場休息", "14:15", "14:30"),
            ("演講二", "14:30", "14:50"),
            ("結語", "14:50", "15:00"),
        ])
        self.assertEqual(gaps(result), [])

    def test_3_shorten_break(self):
        result = reschedule(to_minutes("14:10"))
        self.assertEqual(result["status"], "break_shortened")
        self.assertEqual(result["plan"]["break_cut"], 5)
        self.assertEqual(times(result), [
            ("開場", "13:30", "13:40"),
            ("觀眾互動", "13:40", "13:55"),
            ("演講一", "14:10", "14:30"),
            ("中場休息", "14:30", "14:40"),
            ("演講二", "14:40", "15:00"),
            ("結語", "15:00", "15:10"),
        ])
        self.assertEqual(gaps(result), [("13:55", "14:10", 15)])

    def test_4_cannot_finish_on_time(self):
        result = reschedule(to_minutes("14:20"))
        self.assertEqual(result["status"], "overtime")
        self.assertEqual(to_hhmm(result["plan"]["end"]), "15:15")
        self.assertEqual(result["over_minutes"], 5)
        self.assertEqual(times(result), [
            ("開場", "13:30", "13:40"),
            ("觀眾互動", "13:40", "13:55"),
            ("演講一", "14:20", "14:40"),
            ("中場休息", "14:40", "14:45"),
            ("演講二", "14:45", "15:05"),
            ("結語", "15:05", "15:15"),
        ])


class TestBoundaries(unittest.TestCase):
    """剛好卡在邊界上的情況。"""

    def test_speaker_early(self):
        result = reschedule(to_minutes("13:00"))
        self.assertEqual(result["status"], "no_change")
        self.assertEqual(times(result), ORIGINAL_TIMES)

    def test_small_delay_keeps_original_order(self):
        # 空檔剛好 5 分鐘：主持人帶過，不改順序
        result = reschedule(to_minutes("13:45"))
        self.assertEqual(result["status"], "shifted")
        self.assertEqual(times(result), [
            ("開場", "13:30", "13:40"),
            ("演講一", "13:45", "14:05"),
            ("觀眾互動", "14:05", "14:20"),
            ("中場休息", "14:20", "14:35"),
            ("演講二", "14:35", "14:55"),
            ("結語", "14:55", "15:05"),
        ])
        self.assertEqual(gaps(result), [("13:40", "13:45", 5)])

    def test_six_minute_gap_moves_interaction(self):
        # 原流程會空 6 分鐘，超過上限，改成提前互動
        result = reschedule(to_minutes("13:46"))
        self.assertEqual(result["status"], "reordered")
        self.assertEqual(times(result)[1], ("觀眾互動", "13:40", "13:55"))
        self.assertEqual(times(result)[2], ("演講一", "13:55", "14:15"))
        self.assertEqual(gaps(result), [])

    def test_ends_exactly_at_1510_without_cutting_break(self):
        result = reschedule(to_minutes("14:05"))
        self.assertEqual(result["status"], "reordered")
        self.assertEqual(to_hhmm(result["plan"]["end"]), "15:10")
        self.assertEqual(result["plan"]["break_cut"], 0)
        self.assertEqual(gaps(result), [("13:55", "14:05", 10)])

    def test_break_cut_to_exactly_minimum(self):
        result = reschedule(to_minutes("14:15"))
        self.assertEqual(result["status"], "break_shortened")
        break_row = [r for r in result["plan"]["rows"] if r["type"] == "break"][0]
        self.assertEqual(break_row["minutes"], 5)
        self.assertEqual(to_hhmm(result["plan"]["end"]), "15:10")

    def test_one_minute_over(self):
        result = reschedule(to_minutes("14:16"))
        self.assertEqual(result["status"], "overtime")
        self.assertEqual(to_hhmm(result["plan"]["end"]), "15:11")
        self.assertEqual(result["over_minutes"], 1)


class TestRulesAlwaysHold(unittest.TestCase):
    """不管講者幾點到，這些規則都不能被打破。"""

    def test_rules_for_every_minute(self):
        for arrival in range(to_minutes("13:00"), to_minutes("15:30") + 1):
            with self.subTest(arrival=to_hhmm(arrival)):
                result = reschedule(arrival)
                rows = result["plan"]["rows"]
                by_name = {row["name"]: row for row in rows}

                # 每一段都出現且只出現一次
                self.assertEqual(sorted(by_name), sorted(n for n, _, _ in ORIGINAL_TIMES))
                # 開場時間固定
                self.assertEqual(rows[0]["name"], "開場")
                self.assertEqual(to_hhmm(rows[0]["start"]), "13:30")
                # 演講時長完整
                self.assertEqual(by_name["演講一"]["minutes"], 20)
                self.assertEqual(by_name["演講二"]["minutes"], 20)
                # 休息至少 5 分鐘
                self.assertGreaterEqual(by_name["中場休息"]["minutes"], 5)
                # 講者不會在到達前上台
                self.assertGreaterEqual(by_name["演講一"]["start"], arrival)
                # 段落之間不重疊
                for before, after in zip(rows, rows[1:]):
                    self.assertLessEqual(before["end"], after["start"])
                # 準時與否的判斷和結束時間一致
                self.assertEqual(result["plan"]["on_time"], rows[-1]["end"] <= to_minutes("15:10"))


class TestReasonsAndReport(unittest.TestCase):
    def test_reasons_for_shortened_break(self):
        reasons = reschedule(to_minutes("14:10"))["reasons"]
        self.assertEqual(reasons["開場"], "未變動")
        self.assertIn("移到演講一之前", reasons["觀眾互動"])
        self.assertIn("講者最早 14:10 才能上台", reasons["演講一"])
        self.assertIn("縮短 5 分鐘", reasons["中場休息"])
        self.assertIn("順延 10 分鐘", reasons["演講二"])

    def test_overtime_reason_does_not_claim_on_time(self):
        reasons = reschedule(to_minutes("14:20"))["reasons"]
        self.assertIn("已縮到最短 5 分鐘", reasons["中場休息"])
        self.assertNotIn("前結束", reasons["中場休息"])

    def test_report_mentions_overtime(self):
        report = format_report(reschedule(to_minutes("14:20")))
        self.assertIn("所有排法都會超時", report)
        self.assertIn("最早能結束：15:15", report)
        self.assertIn("超時 5 分鐘", report)


def good_rows():
    """原定流程的時間表（一定合法），讓每個測試各自弄壞一個地方。"""
    return lay_out(ORIGINAL_PROGRAM, {}, 15, to_minutes("13:30"))


class TestCheckPlan(unittest.TestCase):
    """規則檢查函式要能抓到每一種違規。"""

    def test_valid_plan_passes(self):
        self.assertEqual(check_plan(good_rows(), to_minutes("13:40")), [])

    def test_overlap(self):
        rows = good_rows()
        rows[2]["start"] -= 5  # 觀眾互動提早 5 分鐘開始，和演講一重疊
        rows[2]["end"] -= 5
        self.assertTrue(any("重疊" in p for p in check_plan(rows, to_minutes("13:40"))))

    def test_talk_shortened(self):
        rows = good_rows()
        rows[1]["minutes"] = 15
        rows[1]["end"] = rows[1]["start"] + 15
        self.assertTrue(any("演講一被縮短" in p for p in check_plan(rows, to_minutes("13:40"))))

    def test_break_too_short(self):
        rows = good_rows()
        rows[3]["minutes"] = 4
        rows[3]["end"] = rows[3]["start"] + 4
        self.assertTrue(any("少於 5 分鐘" in p for p in check_plan(rows, to_minutes("13:40"))))

    def test_talk_before_arrival(self):
        # 原定流程演講一 13:40 開始，但講者 13:50 才到
        problems = check_plan(good_rows(), to_minutes("13:50"))
        self.assertTrue(any("早於講者能上台的時間" in p for p in problems))

    def test_opening_moved(self):
        rows = good_rows()
        rows[0]["start"] += 5
        rows[0]["end"] += 5
        self.assertTrue(any("開場" in p for p in check_plan(rows, to_minutes("13:40"))))

    def test_missing_segment(self):
        rows = good_rows()[:-1]  # 少了結語
        self.assertTrue(any("不完整" in p for p in check_plan(rows, to_minutes("13:40"))))

    def test_every_candidate_is_checked(self):
        for arrival in range(to_minutes("13:00"), to_minutes("15:30") + 1):
            with self.subTest(arrival=to_hhmm(arrival)):
                result = reschedule(arrival)
                for plan in result["all_plans"]:
                    self.assertIn("violations", plan)
                self.assertEqual(result["plan"]["violations"], [])


class TestComparison(unittest.TestCase):
    """方案比較表：兩個方案都要列出來，並標出採用哪一個。"""

    def test_both_plans_listed_for_1410(self):
        result = reschedule(to_minutes("14:10"))
        by_label = {plan["label"]: plan for plan in result["all_plans"]}
        self.assertEqual(sorted(by_label), ["原流程", "提前觀眾互動"])
        # 手算：原流程演講一 14:10-14:30，互動 14:30-14:45，休息縮到 5 分 14:45-14:50，
        # 演講二 14:50-15:10，結語 15:10-15:20 -> 15:20 結束，超時
        self.assertEqual(to_hhmm(by_label["原流程"]["end"]), "15:20")
        self.assertFalse(by_label["原流程"]["on_time"])
        self.assertEqual(by_label["原流程"]["host_gap"], 30)
        self.assertEqual(to_hhmm(by_label["提前觀眾互動"]["end"]), "15:10")
        self.assertTrue(by_label["提前觀眾互動"]["on_time"])
        self.assertEqual(by_label["提前觀眾互動"]["break_cut"], 5)
        self.assertEqual(by_label["提前觀眾互動"]["host_gap"], 15)
        self.assertEqual(by_label["提前觀眾互動"]["moved"], 2)

    def test_table_marks_chosen_plan(self):
        table = format_comparison(reschedule(to_minutes("14:10")))
        self.assertIn("→ 提前觀眾互動", table)
        self.assertIn("  原流程", table)
        self.assertIn("方案比較", format_report(reschedule(to_minutes("14:10"))))


if __name__ == "__main__":
    unittest.main()
