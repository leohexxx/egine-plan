"""Excel round trip and parse-boundary failures. Files are opened read-only throughout."""

import json
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from openpyxl import load_workbook

from planner.dispatch import dispatch
from planner.exact import optimize
from planner.intake import inspect_plan
from planner.scoring import metrics
from planner.verify import check_schedule
from planner.workbook import read_dispatch_workbook, read_workbook

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "data" / "T01填写示例.xlsx"
EMPTY = ROOT / "data" / "定年修数据底表.xlsx"
JOINT = ROOT / "data" / "联合调度填写示例.xlsx"
JOINT_EMPTY = ROOT / "data" / "联合调度数据底表.xlsx"


def with_input(name, *edits, joint=False):
    # Inject test values in the parser's read stream. Never edit the workbook, even in memory.
    with ExitStack() as stack:
        path = JOINT if joint else SAMPLE
        book = load_workbook(path, read_only=True, data_only=False, keep_links=False)
        stack.callback(book.close)
        ws = book[name]
        original = ws.iter_rows

        def changed(*args, **kwargs):
            for row, cells in enumerate(original(*args, **kwargs), kwargs.get("min_row", 1)):
                cells = list(cells)
                for address, value, *kind in edits:
                    if int(address[1:]) == row:
                        i = ord(address[0]) - ord("A")
                        while i >= len(cells):
                            cells.append(SimpleNamespace(value=None, data_type="n"))
                        cells[i] = SimpleNamespace(value=value, data_type=kind[0] if kind else "s")
                yield tuple(cells)

        stack.enter_context(patch.object(ws, "iter_rows", changed))
        stack.enter_context(patch("planner.workbook.load_workbook", return_value=book))
        return read_dispatch_workbook(path) if joint else read_workbook(path)


class WorkbookTests(unittest.TestCase):
    def test_exact_round_trip(self):
        expected = json.loads((ROOT / "examples" / "T01.json").read_text(encoding="utf-8-sig"))
        actual = read_workbook(SAMPLE)
        self.assertEqual(actual, expected)
        preview = inspect_plan(actual)
        self.assertFalse(preview["errors"])
        self.assertEqual(preview["required"], ["A", "B", "D"])

    def test_exact_solver_and_independent_check(self):
        data = read_workbook(SAMPLE)
        outcome = optimize(data)
        self.assertEqual(outcome["status"], "optimal")
        for mode, expected in [("primary", (240, 2)), ("balanced", (270, 0))]:
            schedule = outcome[mode]
            self.assertEqual(check_schedule(data, schedule), [])
            score = metrics(data, schedule)
            self.assertEqual((score["resume"], score["cost"]), expected)
            self.assertEqual(len(score["selected"]), 6)

    def test_empty_is_not_a_successful_plan(self):
        with self.assertRaisesRegex(ValueError, "排程参数"):
            read_workbook(EMPTY)

    def test_missing_times_or_counts_go_to_intake(self):
        for title, cell, field in [("维标工序", "G8", "minutes"), ("工种定员", "E8", "crew")]:
            with self.subTest(page=title):
                data = with_input(title, (cell, None))
                report = inspect_plan(data)
                self.assertIn("A", report["missing_required"])
                self.assertTrue(any(e["field"] == field for e in report["errors"]))

    def test_missing_predecessor_is_not_removed(self):
        raw = with_input("前置搭接", ("D8", "Z"))
        report = inspect_plan(raw)
        self.assertIn("A", report["missing_required"])
        self.assertTrue(any("Z" in e["message"] for e in report["errors"]))

    def test_grade_pair_and_waiting_crew_go_to_intake(self):
        cases = [
            ([("G11", None)], "grades"),
            ([("B17", "B"), ("C17", "3"), ("D17", "钳工"), ("E17", 1)], "crew"),
        ]
        for edits, field in cases:
            with self.subTest(field=field):
                report = inspect_plan(with_input("工种定员", *edits))
                self.assertIn("B", report["missing_required"])
                self.assertIn("A", report["blocked"])
                self.assertTrue(any(e["field"] == field for e in report["errors"]))

    def test_invalid_or_unlinked_data_has_location(self):
        cases = [
            ("排程参数", [("C8", 0)], "排程参数!C8"),
            ("排程参数", [("I8", 10001)], "排程参数!I8"),
            ("排程参数", [("E8", 360)], "超过停机窗口"),
            ("维标工序", [("G8", 0.5)], "维标工序!G8"),
            ("维标工序", [("G8", "=30+30", "f")], "公式"),
            ("维标工序", [("G8", "#REF!", "e")], "错误值"),
            ("委托清单", [("B7", "单号")], "表头"),
            ("委托清单", [("E8", "中")], "优先级"),
            ("委托清单", [("F8", 1)], "模板列范围外"),
            ("委托清单", [("B9", "A")], "重复"),
            ("工种定员", [("C8", "999")], "无法关联工序"),
            ("工种定员", [("D9", "焊工")], "重复"),
            ("施工互斥", [("B9", "E"), ("C9", "C")], "重复"),
            ("施工互斥", [("C8", "C")], "自身互斥"),
            ("人员名册", [("D8", "不明")], "专门保驾"),
            ("可用时段", [("C8", 360)], "结束时间"),
            ("持证工种", [("B8", "W99")], "无法关联人员号"),
            ("个人履历", [("C9", "SB")], "重复"),
            ("现场条件", [("G8", "安全交底")], "只采集"),
            ("班次占用", [("D8", "请假")], "只采集"),
        ]
        for page, edits, message in cases:
            with self.subTest(page=page, edits=edits):
                with self.assertRaisesRegex(ValueError, message):
                    with_input(page, *edits)

    def test_defaults_and_availability(self):
        data = with_input("人员名册", ("D17", None))
        self.assertFalse(data["workers"][-1].get("reserve", False))
        data = with_input("可用时段", ("B8", None), ("C8", None), ("D8", None), ("E8", None))
        self.assertEqual(data["workers"][0]["available"], [[0, 360]])
        data = with_input("可用时段", ("E8", "不可用"))
        self.assertEqual(data["workers"][0]["available"], [])

    def test_overlapping_absences_once(self):
        data = with_input("可用时段",
                          ("B18", "W04"), ("C18", 120), ("D18", 180), ("E18", "不可用"),
                          ("B19", "W04"), ("C19", 160), ("D19", 200), ("E19", "不可用"),
                          ("B20", "W04"), ("C20", 300), ("D20", 330), ("E20", "不可用"))
        self.assertEqual(data["workers"][3]["available"], [[200, 300], [330, 360]])

    def test_saved_counts_and_sheet_integrity(self):
        for path, expected in [(SAMPLE, [1, 6, 9, 9, 3, 1, 10, 11, 10, 13]), (EMPTY, [0] * 10)]:
            with self.subTest(path=path):
                book = load_workbook(path, read_only=True, data_only=True)
                try:
                    counts = list(book["填报总览"].iter_rows(min_row=8, max_row=28, min_col=3,
                                                           max_col=3, values_only=True))
                    self.assertEqual([val[0] for val in counts[:10]], expected)
                    self.assertTrue(all(val[0] == 0 for val in counts[12:]))
                finally:
                    book.close()

    def test_integrity_all_files(self):
        for path in [SAMPLE, EMPTY, JOINT, JOINT_EMPTY]:
            with self.subTest(path=path), ZipFile(path) as archive:
                self.assertIsNone(archive.testzip())
                tabnames = [k for k in archive.namelist() if k.startswith("xl/worksheets/sheet")
                            and k.endswith(".xml")]
                self.assertEqual(len(tabnames), 17 if path in (JOINT, JOINT_EMPTY) else 22)
                for xml in tabnames:
                    root = ET.fromstring(archive.read(xml))
                    self.assertFalse(root.findall(".//{*}c[@t='e']"))
                    children = [n.tag.split("}")[-1] for n in root]
                    self.assertIn("sheetData", children)
                    for tag in ["conditionalFormatting", "dataValidations", "pageSetup", "tableParts"]:
                        if tag in children:
                            self.assertLess(children.index("sheetData"), children.index(tag))


class DispatchWorkbookTests(unittest.TestCase):
    def test_joint_roundtrip_and_two_scopes(self):
        d = read_dispatch_workbook(JOINT)
        self.assertEqual(d, json.loads((ROOT / "examples/dispatch.json").read_text(encoding="utf-8-sig")))
        self.assertEqual(dispatch(d, scope="unit")["status"], "unknown")
        result = dispatch(d, scope="company")
        self.assertEqual(result["status"], "feasible")
        self.assertTrue(result["verified"])
        self.assertEqual(result["resume"], {"J1": 750, "J2": 630})
        self.assertEqual([b["worker"] for b in result["borrowed"]], ["W3"])
        self.assertEqual(len(result["briefings"]), 2)

    def test_wrong_template_and_empty(self):
        for fn, path in [(read_dispatch_workbook, SAMPLE), (read_workbook, JOINT),
                         (read_dispatch_workbook, JOINT_EMPTY)]:
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "未接入|联合参数"):
                fn(path)

    def test_joint_rejects_inconsistent_rows(self):
        cases = [
            ("联合参数", [("D8", 1440)], "连续上限"),
            ("夜间定义", [("C8", 1441)], "夜间定义"),
            ("停机计划", [("B9", "J1")], "计划号重复"),
            ("计划加班", [("B8", "J3"), ("C8", 480), ("D8", 540)], "计划号未登记"),
            ("联合委托", [("I9", 45)], "交底时长冲突"),
            ("联合工序", [("G8", "无人等待")], "不能中断或换人"),
            ("前置搭接", [("D8", "D")], "跨计划搭接"),
            ("施工互斥", [("B8", "A"), ("C8", "E")], "跨计划引用"),
            ("人员日历", [("C8", "不可用")], "正常班"),
            ("联合人员", [("F8", "夜班")], "指定班次未定义")
        ]
        for name, edits, message in cases:
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, message):
                with_input(name, *edits, joint=True)

    def test_joint_history_calendar_and_limits(self):
        case = with_input("人员日历", ("F8", "白班"), ("B14", "W1"), ("C14", "不可用"),
                          ("D14", 535), ("E14", 570), joint=True)
        self.assertEqual(case["workers"][0]["shifts"], {"白班": [[480, 570]]})
        self.assertEqual(case["workers"][0]["unavailable"], [[535, 570]])
        case = with_input("计划加班", ("B8", "J1"), ("C8", 510), ("D8", 780), joint=True)
        self.assertEqual(case["plans"][0]["overtime"], [[510, 780]])
        case = with_input("在先任务", ("B8", "W1"), ("C8", "已有工作"), ("D8", -180), ("E8", -90),
                          ("F8", "R0"), ("G8", "冷轧"), ("H8", "机组1"), ("I8", "电机"),
                          ("J8", "是"), joint=True)
        self.assertEqual(case["events"][0]["begin"], -180)
        self.assertEqual(case["events"][0]["kind"], "busy")
        self.assertTrue(case["events"][0]["allow_night"])


if __name__ == "__main__":
    unittest.main()
