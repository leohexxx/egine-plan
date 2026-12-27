"""在本目录执行 python -B -m unittest -v test_validate_live。"""
import gzip
import json
import unittest

import validate_live as v


def link(end="s1", start="s2", source="O0001", target="O0002"):
    return {"from": source, "end": end, "to": target, "start": start}


class TestLinks(unittest.TestCase):
    def test_original_and_join(self):
        base = v.base_links()
        self.assertEqual(len(base), 2160)
        self.assertEqual(len(v.expand(base)), 2280)
        self.assertEqual(v.expand([link("n3", "n2")]),
                         [link(a, b) for a in ("s2", "s3") for b in ("s2", "s3")])

    def test_partial_duplicates(self):
        with self.assertRaisesRegex(ValueError, "重复"):
            v.expand([link("n3", "n2"), link("s3", "s2")])

    def test_bad_records_and_wrong_node_side(self):
        for bad in (None, {}, [1], [dict(link(), extra=True)], [link(start=[])],
                    [link(end="n1")], [link(start="n5")], [link(start="s0")],
                    [link(source="O0000")], [link(target="O0401")]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                v.expand(bad)

    def test_deferred_orders_still_checked(self):
        a, b = "O0017", "O0023"
        self.assertTrue({a, b}.isdisjoint(v.SELECTED))
        with self.assertRaisesRegex(ValueError, "自身"):
            v.expand([link("n2", "s1", a, a)])
        with self.assertRaisesRegex(ValueError, "循环"):
            v.expand(v.base_links() + [link("s5", "s1", a, b), link("s5", "s1", b, a)])


class TestRoster(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with gzip.open(v.HISTORY) as f:
            cls.rows = json.load(f)["primary"]["rows"]
        cls.edges = v.expand(v.base_links())

    def changed(self, order="O0001", step="s1", **updates):
        return [dict(row, **updates) if (row["order"], row["step"]) == (order, step) else row
                for row in self.rows]

    def test_three_baselines(self):
        with gzip.open(v.SOURCE.with_name("诊断.json.gz")) as f:
            release = json.load(f)["choices"]["primary"]["release"]
        for rows, people, peak, cost in (
            (self.rows, 689, 622, 1058),
            (release["fixed"]["result"]["rows"], 622, 622, 3925),
            (release["retimed"]["result"]["rows"], 318, 318, 4594),
        ):
            with self.subTest(people=people):
                metrics = v.check(rows, self.edges)
                self.assertEqual((metrics["people"], metrics["peak"], metrics["cost"]),
                                 (people, peak, cost))
                self.assertEqual((metrics["minutes"], metrics["finish"]), (132300, 480))
                self.assertEqual((metrics["orders"], metrics["steps"], metrics["active_edges"]),
                                 (359, 1795, 2075))

    def test_new_dependency_and_missing_predecessor(self):
        with self.assertRaisesRegex(ValueError, "搭接"):
            v.check(self.rows, [link("s5", "s1")])
        with self.assertRaisesRegex(ValueError, "缺少前置"):
            v.check(self.rows, [link(source="O0017")])
        v.check(self.rows, [link(target="O0017")])

    def test_removed_edge_not_reinstated(self):
        # 唯一阻止该时段的关系是本单 s4 → s5。删除后不应暗中沿用旧节点图。
        rows = self.changed(step="s5", begin=30, finish=90, crew={"钳工": ["W0062"]})
        with self.assertRaisesRegex(ValueError, "搭接"):
            v.check(rows, self.edges)
        edited = self.edges.copy()
        edited.remove(link("s4", "s5", "O0001", "O0001"))
        self.assertEqual(v.check(rows, edited)["active_edges"], 2074)

    def test_fixed_scope(self):
        for rows in (self.rows[1:], self.rows + self.rows[:1],
                     [dict(self.rows[0], order="O0017")] + self.rows[1:], [None]):
            with self.assertRaises(ValueError):
                v.check(rows, [])

    def test_time(self):
        for b, e, msg in ((0, 30, "窗口"), (450, 480, "窗口"),
                          (31, 61, "整数倍"), (False, 30, "整数倍"), (30, 90, "工时")):
            with self.subTest(b=b, e=e), self.assertRaisesRegex(ValueError, msg):
                v.check(self.changed(begin=b, finish=e), [])

    def test_crew_and_skills(self):
        for step, crew, msg in (
            ("s1", {"电工": ["W0067"]}, "工种"),
            ("s1", {"钳工": []}, "应安排"),
            ("s1", {"钳工": ["W9999"]}, "人员编号"),
            ("s1", {"钳工": ["W0447"]}, "资质"),
            ("s2", {"钳工": ["W0204", "W0302"]}, "技能等级"),
            ("s2", {"钳工": ["W0041", "W0041"]}, "重复占用"),
        ):
            with self.subTest(crew=crew), self.assertRaisesRegex(ValueError, msg):
                v.check(self.changed(step=step, crew=crew), [])

    def test_overlapping_worker_across_orders(self):
        with self.assertRaisesRegex(ValueError, "重复占用"):
            v.check(self.changed("O0002", crew={"钳工": ["W0041"]}), [])

    def test_mutex(self):
        with self.assertRaisesRegex(ValueError, "互斥"):
            v.check(self.changed("O0245", begin=30, finish=60), [])


if __name__ == "__main__":
    unittest.main()
