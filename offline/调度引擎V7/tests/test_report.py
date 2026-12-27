import unittest

from planner.report import _crew_curve, render_html


class ReportTests(unittest.TestCase):
    def test_no_schedule_and_temporary_data(self):
        result = {
            "plan": "<script>broken</script>", "missing_required": ["A"],
            "errors": [{"order": "B", "message": "缺少工时 & 人数"}],
            "patches": [{"order": "B", "field": "minutes", "value": 60}],
        }
        page = render_html(result)
        self.assertNotIn("<script>", page)
        for phrase in ("暂无可展示方案", "整次按期尚不能确认", "当次补值", "缺少工时 &amp; 人数"):
            self.assertIn(phrase, page)

    def test_curve_and_details(self):
        rows = [
            {"begin": 0, "finish": 30, "crew": {"钳工": ["A&B"]}},
            {"begin": 30, "finish": 60, "crew": {"钳工": ["C", "D"]}},
            {"begin": 60, "finish": 90, "crew": {}},
        ]
        self.assertEqual(_crew_curve(rows, 90), [[0, 30, 1], [30, 60, 2], [60, 90, 0]])
        page = render_html({"window": 90, "solutions": [
            {"title": "主目标方案", "rows": rows, "verified": True},
            {"title": "综合平衡方案", "rows": []},
        ]})
        for phrase in ("A&amp;B", "无人值守", "主目标方案", "综合平衡方案",
                       "样例约束核验通过", "+30 ～ +60", "实际施工人数", "暂无可展示工序"):
            self.assertIn(phrase, page)
