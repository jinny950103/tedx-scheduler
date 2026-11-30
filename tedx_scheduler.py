"""
TEDx 活動流程重排系統

情境：活動開始前，第一位講者臨時通知會晚到。
使用者輸入講者最早能上台的時間，程式會試排幾種流程，
選出現場可以採用的安排，並列出變動原因與主持人需要處理的空檔。

規則：
1. 開場時間固定（EVENT_START）。
2. 演講時長不能縮短。
3. 中場休息可以縮短，但至少保留 MIN_BREAK 分鐘。
4. 活動最晚在 LATEST_END 結束（剛好在 LATEST_END 結束算準時）。

有好幾種排法都能準時結束時，依序比較：
  (1) 休息縮短的分鐘數越少越好（保護觀眾的休息時間）
  (2) 主持人要撐場的空檔越少越好；但空檔在 HOST_GAP_OK 分鐘以內，
      視為主持人可以自然帶過，當作沒有空檔
  (3) 被移動位置的段落越少越好（現場越少改動越好）
所以講者只晚一點點時，會維持原流程讓主持人多聊幾分鐘，而不是更動順序。
如果所有排法都會超時，選結束時間最早的那一個。

所有時間在程式內部都用「從 0 點起算的分鐘數」計算，
只有輸入與輸出時才轉成 HH:MM。
"""

import unicodedata

EVENT_START = "13:30"   # 開場時間（固定）
LATEST_END = "15:10"    # 活動最晚結束時間
MIN_BREAK = 5           # 中場休息至少保留的分鐘數
HOST_GAP_OK = 5         # 主持人可以自然帶過的空檔上限（分鐘）
LATE_TALK = "演講一"     # 晚到的講者負責的段落

# 原始流程：每一段是一個字典，整份流程是一個串列
ORIGINAL_PROGRAM = [
    {"name": "開場", "minutes": 10, "type": "opening"},
    {"name": "演講一", "minutes": 20, "type": "talk"},
    {"name": "觀眾互動", "minutes": 15, "type": "interaction"},
    {"name": "中場休息", "minutes": 15, "type": "break"},
    {"name": "演講二", "minutes": 20, "type": "talk"},
    {"name": "結語", "minutes": 10, "type": "closing"},
]


# ---------------------------------------------------------------
# 時間轉換
# ---------------------------------------------------------------

def to_minutes(text):
    """把 "HH:MM" 轉成從 0 點起算的分鐘數。格式錯誤時丟出 ValueError。"""
    cleaned = text.strip().replace("：", ":")  # 也接受全形冒號
    parts = cleaned.split(":")
    if (
        len(parts) != 2
        or not parts[0].isdecimal()
        or not parts[1].isdecimal()
        or len(parts[1]) != 2
    ):
        raise ValueError(f"時間格式應為 HH:MM，例如 13:55（收到：{text!r}）")

    hour = int(parts[0])
    minute = int(parts[1])
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"時間超出範圍，小時應為 0-23、分鐘應為 00-59（收到：{text!r}）")
    return hour * 60 + minute


def to_hhmm(minutes):
    """把分鐘數轉回 "HH:MM"。"""
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


# ---------------------------------------------------------------
# 排程計算（只回傳資料，不印東西，方便測試）
# ---------------------------------------------------------------

def find_break_minutes(program):
    """找出流程中中場休息原本的長度；沒有休息就回傳 None。"""
    for segment in program:
        if segment["type"] == "break":
            return segment["minutes"]
    return None


def build_candidate_orders(program=ORIGINAL_PROGRAM, late_talk=LATE_TALK):
    """
    產生要試排的段落順序：
      - 原流程
      - 提前觀眾互動：把晚到講者「之後」的第一個觀眾互動移到該演講之前
    回傳 [(方案名稱, 段落串列), ...]
    """
    candidates = [("原流程", list(program))]

    names = [segment["name"] for segment in program]
    talk_index = names.index(late_talk)

    interaction_index = None
    for i in range(talk_index + 1, len(program)):
        if program[i]["type"] == "interaction":
            interaction_index = i
            break

    if interaction_index is not None:
        moved = list(program)
        interaction = moved.pop(interaction_index)
        moved.insert(talk_index, interaction)
        candidates.append(("提前觀眾互動", moved))

    return candidates


def lay_out(order, earliest_start, break_minutes, start_time):
    """
    依照順序把每一段排上時間。
    earliest_start：{段落名稱: 最早能開始的分鐘數}，例如講者最早上台時間。
    如果某段還不能開始，就會出現空檔（gap_before），需要主持人處理。
    """
    rows = []
    clock = start_time
    for segment in order:
        if segment["type"] == "break" and break_minutes is not None:
            minutes = break_minutes
        else:
            minutes = segment["minutes"]

        start = max(clock, earliest_start.get(segment["name"], clock))
        rows.append({
            "name": segment["name"],
            "type": segment["type"],
            "start": start,
            "end": start + minutes,
            "minutes": minutes,
            "gap_before": start - clock,
        })
        clock = start + minutes
    return rows


def count_moved(order, program):
    """計算有幾段的位置和原流程不同。"""
    moved = 0
    for i, segment in enumerate(order):
        if segment["name"] != program[i]["name"]:
            moved += 1
    return moved


def try_order(label, order, earliest_start, program, start_time, latest_end, min_break):
    """
    用某一種順序試排：先用完整的休息時間，
    超時的話一分鐘一分鐘縮短休息，最多縮到 min_break。
    """
    full_break = find_break_minutes(program)
    if full_break is None:
        break_options = [None]
    else:
        break_options = list(range(full_break, min(min_break, full_break) - 1, -1))

    for break_minutes in break_options:
        rows = lay_out(order, earliest_start, break_minutes, start_time)
        if rows[-1]["end"] <= latest_end:
            break
    # 迴圈結束時，rows 是「最早準時的排法」，或是休息已縮到最短、仍超時的排法

    if full_break is None:
        break_cut = 0
    else:
        break_cut = full_break - break_minutes

    return {
        "label": label,
        "rows": rows,
        "end": rows[-1]["end"],
        "on_time": rows[-1]["end"] <= latest_end,
        "break_cut": break_cut,
        "host_gap": sum(row["gap_before"] for row in rows),
        "moved": count_moved(order, program),
    }


def check_plan(rows, arrival, program=ORIGINAL_PROGRAM, late_talk=LATE_TALK,
               start_time=None, min_break=MIN_BREAK):
    """
    檢查一份排好的時間表有沒有違反限制條件。
    回傳違規說明的串列；空串列代表全部通過。
    （不檢查是否準時：超時是「結果」，不是「違規」，另外用 on_time 判斷。）
    """
    if start_time is None:
        start_time = to_minutes(EVENT_START)
    problems = []

    # 每一段都要出現，而且只出現一次
    names = [row["name"] for row in rows]
    expected = [segment["name"] for segment in program]
    if sorted(names) != sorted(expected):
        problems.append(f"段落不完整或重複：{names}")
        return problems  # 段落都不對，後面的檢查沒有意義

    by_name = {row["name"]: row for row in rows}
    original = {segment["name"]: segment for segment in program}

    # 開場固定在第一段、時間不變
    opening = [s["name"] for s in program if s["type"] == "opening"]
    if opening:
        if rows[0]["name"] != opening[0] or rows[0]["start"] != start_time:
            problems.append(f"開場必須是第一段，並在 {to_hhmm(start_time)} 開始")

    for row in rows:
        # 每一段的長度要和開始、結束時間一致
        if row["end"] - row["start"] != row["minutes"]:
            problems.append(f"{row['name']}的時間和長度對不上")
        # 演講時長完整
        if row["type"] == "talk" and row["minutes"] != original[row["name"]]["minutes"]:
            problems.append(f"{row['name']}被縮短了（{row['minutes']} 分鐘）")
        # 休息至少保留 min_break 分鐘
        if row["type"] == "break" and row["minutes"] < min_break:
            problems.append(f"{row['name']}只剩 {row['minutes']} 分鐘，少於 {min_break} 分鐘")

    # 講者不能在最早上台時間之前開始
    if by_name[late_talk]["start"] < arrival:
        problems.append(f"{late_talk}在 {to_hhmm(by_name[late_talk]['start'])} 開始，早於講者能上台的時間")

    # 段落之間不能重疊
    for before, after in zip(rows, rows[1:]):
        if after["start"] < before["end"]:
            problems.append(f"{before['name']}和{after['name']}時間重疊")

    return problems


def reschedule(
    arrival,
    program=ORIGINAL_PROGRAM,
    late_talk=LATE_TALK,
    start_time=None,
    latest_end=None,
    min_break=MIN_BREAK,
    host_gap_ok=HOST_GAP_OK,
):
    """
    主要函式：輸入講者最早上台時間（分鐘數），回傳重排結果（字典）。
    """
    if start_time is None:
        start_time = to_minutes(EVENT_START)
    if latest_end is None:
        latest_end = to_minutes(LATEST_END)

    baseline = lay_out(program, {}, find_break_minutes(program), start_time)
    earliest_start = {late_talk: arrival}

    plans = []
    for label, order in build_candidate_orders(program, late_talk):
        plan = try_order(label, order, earliest_start, program, start_time, latest_end, min_break)
        # 每一個候選方案都先通過規則檢查，才有資格被選
        plan["violations"] = check_plan(
            plan["rows"], arrival, program, late_talk, start_time, min_break
        )
        plans.append(plan)

    valid_plans = [plan for plan in plans if not plan["violations"]]
    if not valid_plans:
        raise RuntimeError(f"沒有任何方案通過規則檢查：{[p['violations'] for p in plans]}")

    def counted_gap(plan):
        # 空檔在可接受範圍內，當作 0（主持人可以自然帶過）
        if plan["host_gap"] <= host_gap_ok:
            return 0
        return plan["host_gap"]

    on_time_plans = [plan for plan in valid_plans if plan["on_time"]]
    if on_time_plans:
        best = min(
            on_time_plans,
            key=lambda plan: (plan["break_cut"], counted_gap(plan), plan["moved"]),
        )
    else:
        best = min(
            valid_plans,
            key=lambda plan: (plan["end"], plan["host_gap"], plan["moved"]),
        )

    same_as_baseline = all(
        row["name"] == base["name"] and row["start"] == base["start"] and row["end"] == base["end"]
        for row, base in zip(best["rows"], baseline)
    )
    if not best["on_time"]:
        status = "overtime"
    elif best["break_cut"] > 0:
        status = "break_shortened"
    elif best["moved"] > 0:
        status = "reordered"
    elif same_as_baseline:
        status = "no_change"
    else:
        status = "shifted"

    return {
        "status": status,
        "arrival": arrival,
        "late_talk": late_talk,
        "latest_end": latest_end,
        "min_break": min_break,
        "baseline": baseline,
        "plan": best,
        "all_plans": plans,
        "over_minutes": max(0, best["end"] - latest_end),
        "gaps": find_gaps(best["rows"]),
        "reasons": explain_changes(baseline, best["rows"], arrival, late_talk, latest_end, min_break),
    }


def find_gaps(rows):
    """列出主持人需要處理的空檔。"""
    gaps = []
    for row in rows:
        if row["gap_before"] > 0:
            gaps.append({
                "start": row["start"] - row["gap_before"],
                "end": row["start"],
                "minutes": row["gap_before"],
                "before": row["name"],
            })
    return gaps


def explain_changes(baseline, rows, arrival, late_talk, latest_end, min_break):
    """回傳 {段落名稱: 變動原因}。"""
    base_by_name = {}
    base_index = {}
    for i, row in enumerate(baseline):
        base_by_name[row["name"]] = row
        base_index[row["name"]] = i

    reasons = {}
    for i, row in enumerate(rows):
        base = base_by_name[row["name"]]
        notes = []

        if row["name"] == late_talk and row["start"] == arrival and arrival > base["start"]:
            notes.append(f"講者最早 {to_hhmm(arrival)} 才能上台")

        if i != base_index[row["name"]]:
            if row["type"] == "interaction":
                notes.append(f"移到{late_talk}之前，先用互動填補等待講者的時間")
            elif row["name"] == late_talk:
                notes.append("觀眾互動提前，演講往後挪")

        if not notes and row["start"] != base["start"]:
            shift = row["start"] - base["start"]
            if shift > 0:
                notes.append(f"前面段落變動，順延 {shift} 分鐘")
            else:
                notes.append(f"前面段落變動，提前 {-shift} 分鐘")

        if row["minutes"] < base["minutes"]:
            cut = base["minutes"] - row["minutes"]
            if rows[-1]["end"] <= latest_end:
                notes.append(
                    f"縮短 {cut} 分鐘，才能在 {to_hhmm(latest_end)} 前結束（至少保留 {min_break} 分鐘）"
                )
            else:
                notes.append(f"縮短 {cut} 分鐘，已縮到最短 {min_break} 分鐘，盡量減少超時")

        reasons[row["name"]] = "；".join(notes) if notes else "未變動"
    return reasons


# ---------------------------------------------------------------
# 輸出（把結果轉成文字）
# ---------------------------------------------------------------

def display_width(text):
    """中文字在終端機佔兩格，用來對齊表格。"""
    width = 0
    for ch in text:
        width += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return width


def pad(text, width):
    return text + " " * max(0, width - display_width(text))


def format_time_range(row):
    return f"{to_hhmm(row['start'])}-{to_hhmm(row['end'])}"


def format_schedule(rows):
    lines = [pad("段落", 10) + pad("時間", 14) + "長度"]
    for row in rows:
        lines.append(pad(row["name"], 10) + pad(format_time_range(row), 14) + f"{row['minutes']} 分鐘")
    return "\n".join(lines)


def format_comparison(result):
    """把所有候選方案並排比較，標出採用的是哪一個。"""
    latest = to_hhmm(result["latest_end"])
    lines = [f"方案比較（最晚 {latest} 結束）："]
    lines.append(
        "  " + pad("方案", 16) + pad("結束", 8) + pad("準時", 8)
        + pad("休息縮短", 10) + pad("主持人空檔", 12) + pad("移動段落", 10) + "規則檢查"
    )
    for plan in result["all_plans"]:
        mark = "→ " if plan is result["plan"] else "  "
        lines.append(
            mark
            + pad(plan["label"], 16)
            + pad(to_hhmm(plan["end"]), 8)
            + pad("是" if plan["on_time"] else "否", 8)
            + pad(f"{plan['break_cut']} 分", 10)
            + pad(f"{plan['host_gap']} 分", 12)
            + pad(f"{plan['moved']} 段", 10)
            + ("通過" if not plan["violations"] else "；".join(plan["violations"]))
        )
    lines.append(f"  （→ 是採用的方案；主持人空檔 {HOST_GAP_OK} 分鐘以內視為可自然帶過）")
    return "\n".join(lines)


def format_report(result):
    plan = result["plan"]
    latest = to_hhmm(result["latest_end"])
    lines = []

    lines.append("=" * 60)
    lines.append(f"{result['late_talk']}講者最早上台時間：{to_hhmm(result['arrival'])}")

    plan_name = plan["label"]
    if plan["break_cut"] > 0:
        plan_name += f" + 中場休息縮短 {plan['break_cut']} 分鐘"
    lines.append(f"採用方案：{plan_name}")

    if plan["on_time"]:
        lines.append(f"預計結束：{to_hhmm(plan['end'])}（準時，最晚 {latest}）")
    else:
        lines.append("【注意】所有排法都會超時。")
        lines.append(
            f"最早能結束：{to_hhmm(plan['end'])}，超時 {result['over_minutes']} 分鐘。"
            "以下是最接近準時的排法："
        )

    if result["gaps"]:
        total = sum(gap["minutes"] for gap in result["gaps"])
        lines.append(f"主持人需要撐場：共 {total} 分鐘")
    else:
        lines.append("主持人需要撐場：無")

    lines.append("")
    lines.append(format_comparison(result))

    lines.append("")
    base_by_name = {row["name"]: row for row in result["baseline"]}
    lines.append(pad("段落", 10) + pad("原時間", 14) + pad("新時間", 14) + "變動原因")
    lines.append("-" * 60)
    for row in plan["rows"]:
        base = base_by_name[row["name"]]
        lines.append(
            pad(row["name"], 10)
            + pad(format_time_range(base), 14)
            + pad(format_time_range(row), 14)
            + result["reasons"][row["name"]]
        )

    if result["gaps"]:
        lines.append("")
        lines.append("主持人需要處理的空檔：")
        for gap in result["gaps"]:
            lines.append(
                f"  {to_hhmm(gap['start'])}-{to_hhmm(gap['end'])}（{gap['minutes']} 分鐘）："
                f"{gap['before']}開始前，等待講者，請主持人暖場"
            )

    lines.append("=" * 60)
    return "\n".join(lines)


# ---------------------------------------------------------------
# 終端機操作
# ---------------------------------------------------------------

def main():
    print("TEDx 活動流程重排系統")
    print(f"開場固定 {EVENT_START}，最晚 {LATEST_END} 結束，中場休息至少保留 {MIN_BREAK} 分鐘。")
    print()
    print("原定流程：")
    baseline = lay_out(
        ORIGINAL_PROGRAM, {}, find_break_minutes(ORIGINAL_PROGRAM), to_minutes(EVENT_START)
    )
    print(format_schedule(baseline))
    print()

    while True:
        try:
            text = input(f"請輸入{LATE_TALK}講者最早能上台的時間（HH:MM，輸入 q 離開）：")
        except (EOFError, KeyboardInterrupt):
            print()
            break

        if text.strip().lower() == "q":
            break

        try:
            arrival = to_minutes(text)
        except ValueError as error:
            print(error)
            continue

        print(format_report(reschedule(arrival)))
        print()


if __name__ == "__main__":
    main()
