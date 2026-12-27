"""真实工作簿只读回放，异常值通过读取流注入，避免改写模板或示例。"""

import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from openpyxl import load_workbook

from planner.fieldbook import read_fieldbook, review, SCHEMA
from planner.source import prepare_source

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "data" / "现场回放填写示例.xlsx"
EMPTY = ROOT / "data" / "现场回放采集表.xlsx"


def changed(name, *edits):
    book = load_workbook(SAMPLE, read_only=True, keep_links=False)
    sheet = book[name]
    stream = sheet.iter_rows

    def rows(*args, **kwargs):
        for idx, row in enumerate(stream(*args, **kwargs), kwargs.get("min_row", 1)):
            cells = list(row)
            for addr, value, *kind in edits:
                if idx != int(addr[1:]):
                    continue
                i = ord(addr[0]) - ord("A")
                while len(cells) <= i:
                    cells.append(SimpleNamespace(value=None, data_type="n"))
                cells[i] = SimpleNamespace(value=value, data_type=kind[0] if kind else "s")
            yield tuple(cells)

    with patch.object(sheet, "iter_rows", rows), patch("planner.fieldbook.load_workbook", return_value=book):
        return read_fieldbook(SAMPLE)


class FieldbookTests(unittest.TestCase):
    def test_exact_source_round_trip(self):
        expected = json.loads((ROOT / "examples" / "source.json").read_text(encoding="utf-8-sig"))
        raw = read_fieldbook(SAMPLE)
        self.assertEqual(raw, expected)
        snap = prepare_source(raw)
        self.assertEqual(raw, expected)
        self.assertEqual(snap["binding"]["O1"]["version"], "v2")
        self.assertEqual(snap["plan"]["orders"][1]["requires"], [dict(order="O1", node=2, at=1)])
        self.assertEqual(snap["net"]["W2"]["busy"], [[-90, 30]])
        self.assertEqual(snap["net"]["W2"]["available"], [[60, 300]])
        self.assertEqual(snap["experience"]["people"]["W2"]["S1"], dict(visits=1, days=2))
        self.assertEqual(snap["experience"]["teams"]["甲"]["S1"], dict(visits=1, days=2))
        self.assertFalse(snap["standard_requests"][0]["applied"])
        self.assertEqual(snap["inspection"]["errors"], [])

    def test_template_and_overview_cached_counts(self):
        for path in (SAMPLE, EMPTY):
            with ZipFile(path) as z:
                self.assertIsNone(z.testzip())
            wb = load_workbook(path, read_only=True, data_only=True)
            try:
                for n, name in enumerate(SCHEMA, 8):
                    count = sum(r[0] is not None for r in wb[name].iter_rows(
                        min_row=8, min_col=2, max_col=2, values_only=True))
                    self.assertEqual(wb["回放总览"][f"C{n}"].value, count)
                    if path == EMPTY:
                        self.assertEqual(count, 0)
            finally:
                wb.close()
        with self.assertRaisesRegex(ValueError, "回放范围"):
            read_fieldbook(EMPTY)

    def test_location_and_manual_review(self):
        raw = read_fieldbook(SAMPLE)
        self.assertNotIn("plant", raw["occupancies"][0])
        notes = review(raw)["confirm"]
        self.assertEqual(sum("转场时间" in m for m in notes), 2)
        self.assertTrue(any("修订" in m for m in notes))
        raw = changed("外部占用", ("G9", "冷轧"), ("H9", "机组B"), ("I9", "2号减速机"))
        w2 = prepare_source(raw)["plan"]["workers"][1]
        self.assertEqual(w2["busy_locations"], [
            dict(plant="冷轧", unit="机组B", equipment="2号减速机", begin=0, finish=30)])
        self.assertEqual(sum("转场时间" in m for m in review(raw)["confirm"]), 1)

    def test_source_entry_and_complete_location_replay(self):
        from run import compute
        from planner.service import trial
        pending = compute(SAMPLE, "source")
        self.assertEqual(pending["status"], "review")
        self.assertTrue(any("LOCATION" in msg for solution in pending["trial"]["solutions"]
                            for msg in solution["timeline"]["warnings"]))
        confirmed = changed("外部占用", ("G8", "冷轧"), ("H8", "酸轧A"), ("I8", "1号减速机"),
                            ("G9", "冷轧"), ("H9", "酸轧A"), ("I9", "1号减速机"))
        self.assertEqual(confirmed, json.loads((ROOT / "examples" / "source_confirmed.json")
                                               .read_text(encoding="utf-8-sig")))
        checked = trial(prepare_source(confirmed)["plan"])
        self.assertEqual(checked["code"], "optimal")
        self.assertTrue(checked["solutions"])
        for result in checked["solutions"]:
            self.assertEqual(result["resume"], 90)
            self.assertFalse(result["timeline"]["warnings"])

    def test_bad_occupancy_never_assumes_leave_or_free_transfer(self):
        for name, edit, message in [
            ("外部占用", ("F8", None), "外部占用!F8 缺计入工时"),
            ("外部占用", ("G8", "冷轧"), "同时填写"),
            ("外部占用", ("C8", 0), "结束须晚于开始"),
            ("回放范围", ("C8", "机组净名单"), "重复扣减"),
        ]:
            with self.subTest(field=edit):
                with self.assertRaisesRegex(ValueError, message):
                    changed(name, edit)

    def test_dependency_decision_is_scoped_and_optional(self):
        raw = changed("搭接确认", ("I8", "本次解除"))
        with self.assertRaisesRegex(ValueError, "授权名单"):
            prepare_source(raw)
        raw["link_roles"] = dict(source="测试名单",releasers=["点检甲"])
        snap = prepare_source(raw)
        self.assertTrue(snap["temporary_decisions"][0]["removed"])
        self.assertTrue(snap["binding"]["O2"]["original_links"])
        self.assertFalse(snap["binding"]["O2"]["current_links"])
        self.assertTrue(raw["catalog"][-1]["requires"])
        with self.assertRaisesRegex(ValueError, "适用版本"):
            prepare_source(changed("搭接确认", ("E8", "v9")))
        with self.assertRaisesRegex(ValueError, "有效维标不匹配"):
            prepare_source(changed("本次委托", ("D8", "v1")))
        with self.assertRaisesRegex(ValueError, "设备不匹配"):
            prepare_source(changed("本次委托", ("E8", "其他设备")))
        self.assertEqual(prepare_source(changed("本次委托", ("D8", None)))["binding"]["O1"]["version"], "v2")

    def test_invalid_dates_qualifications_code_or_layout(self):
        for sheet, edit, error in [
            ("待核事项", ("D8", "需另行确认"), "未接入"),
            ("扫码记录", ("E8", "W1"), "不一致"),
            ("人员档案", ("B10", "W1"), "重复记录"),
            ("标准版本", ("F8", "2025-02-29"), "有效日期"),
            ("版本定员", ("G8", 2), "成对"),
            ("版本工序", ("D7", "工序"), "表头"),
            ("版本工序", ("H9", "无人等待"), "人工定员"),
            ("工种等级", ("B8", "W9"), "无法关联"),
            ("停机计划", ("H8", "=100*3", "f"), "含公式"),
            ("回放范围", ("E8", "额外未接入"), "列越界"),
            ("抢修证件", ("B8", "无此工种"), "无法关联"),
        ]:
            with self.subTest(sheet=sheet, field=edit):
                with self.assertRaisesRegex(ValueError, error):
                    changed(sheet, edit)

    def test_optional_and_second_day_fields(self):
        people = changed("个人时间", ("B9", "W1"), ("C9", "正常班"), ("D9", -60), ("E9", 240))
        self.assertEqual(people["plan"]["workers"][0]["normal"], [[-60, 240]])
        self.assertNotIn("minutes", changed("抢修查询", ("D8", None))["rescue"]["request"])
        self.assertIs(changed("停机计划", ("K8", "否"))["plan"]["allow_night"], False)
        self.assertIs(changed("人员档案", ("F8", "是"))["plan"]["workers"][0]["reserve"], True)
        self.assertEqual(changed("标准搭接", ("F8", "2"))["catalog"][-1]["requires"][0]["node"], 2)
        self.assertEqual(changed("扫码记录", ("D9", "当日完工"))["scans"][1]["event"], "day_end")


if __name__ == "__main__":
    unittest.main()
