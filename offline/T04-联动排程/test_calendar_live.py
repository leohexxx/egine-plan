"""单日计划休息日偏好的独立验收。"""

import json
import unittest

from calendar_live import choose


class TestCalendar(unittest.TestCase):
    def setUp(self):
        self.config = dict(date="2027-01-09", before=0, after=0, enabled=True,
                           weight=3, rest=[], work=[])  # 周六

    def run_case(self, **changes):
        config = {**self.config, **changes}
        before = json.dumps(config)
        result = choose(config)
        self.assertEqual(json.dumps(config), before)
        self.assertEqual(json.loads(json.dumps(result)), result)
        return result

    def test_fixed_rest_day(self):
        result = self.run_case(weight=100)
        self.assertTrue(result["original_rest"])
        self.assertTrue(result["selected_rest"])
        self.assertEqual(result["selected"], "2027-01-09")
        self.assertEqual(result["score"], 100)
        self.assertEqual(result["candidates"], [
            dict(date="2027-01-09", shift=0, rest=True, penalty=100, score=100)
        ])

    def test_rest_only_keeps_date(self):
        result = self.run_case(after=1)
        self.assertEqual(result["shift"], 0)
        self.assertEqual(len(result["candidates"]), 2)

    def test_weight_and_switch(self):
        for weight, enabled, shift, score, penalty in [
            (0, True, 0, 0, 0), (100, False, 0, 0, 0),
            (1, True, 0, 1, 1), (2, True, 0, 2, 2), (3, True, 2, 2, 0)
        ]:
            with self.subTest(weight=weight, enabled=enabled):
                result = self.run_case(after=2, weight=weight, enabled=enabled)
                self.assertEqual((result["shift"], result["score"], result["penalty"]),
                                 (shift, score, penalty))

    def test_move_earlier(self):
        result = self.run_case(before=2, after=2)
        self.assertEqual(result["shift"], -1)
        self.assertEqual(result["selected"], "2027-01-08")
        self.assertTrue(result["original_rest"])
        self.assertFalse(result["selected_rest"])

    def test_extra_rest_and_tie(self):
        result = self.run_case(date="2027-01-08", before=1, after=1,
                               rest=["2027-01-08"], work=["2027-01-09"])
        self.assertTrue(result["original_rest"])
        self.assertFalse(result["selected_rest"])
        self.assertEqual([x["shift"] for x in result["candidates"]], [1, -1, 0])

    def test_weekend_as_workday(self):
        result = self.run_case(work=["2027-01-09"], after=3)
        self.assertFalse(result["original_rest"])
        self.assertEqual(result["shift"], 0)
        self.assertEqual(result["score"], 0)

    def test_undated(self):
        result = self.run_case(date="", before=30, after=30)
        self.assertEqual(result["selected"], "")
        self.assertIsNone(result["original_rest"])
        self.assertIsNone(result["selected_rest"])
        self.assertEqual(result["candidates"], [])
        self.assertEqual(result["score"], 0)

    def test_full_window(self):
        result = self.run_case(date="2028-02-29", before=30, after=30)
        self.assertEqual(len(result["candidates"]), 61)
        self.assertEqual(result["selected"], "2028-02-29")

    def test_invalid(self):
        invalid = [
            {"date": "2027-02-29"}, {"date": "2027-W01-1"}, {"date": None},
            {"date": "20270101"}, {"date": "0001-01-01", "before": 1},
            {"date": "9999-12-31", "after": 1}, {"after": 31}, {"before": -1},
            {"after": False}, {"weight": 101}, {"weight": -1}, {"weight": True},
            {"weight": 3.5}, {"before": "2"}, {"enabled": 1}, {"work": None},
            {"rest": "2027-01-09"}, {"work": [""]}, {"rest": [None]},
            {"date": "", "rest": ["2027-01-09"], "work": ["2027-01-09"]},
        ]
        for changes in invalid:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                choose({**self.config, **changes})
        with self.assertRaises(ValueError):
            choose(None)


if __name__ == "__main__":
    unittest.main()
