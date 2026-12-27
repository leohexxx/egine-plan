"""业务数据导出处的正反例，所有输入均为合成快照。"""
import json
import unittest
from copy import deepcopy
from pathlib import Path

from planner.forecast import forecast
from planner.service import trial
from planner.source import prepare_source


def sample(name):
    path = Path(__file__).resolve().parents[1] / "examples" / (name + ".json")
    return json.loads(path.read_text(encoding="utf-8"))


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.data = sample("source")
        self.plan = self.data["plan"]
        self.order = self.plan["orders"][0]

    def prepared(self):
        return prepare_source(self.data)

    def test_q03_version_equipment_binding(self):
        original = deepcopy(self.data)
        result = self.prepared()
        self.assertEqual(original, self.data)
        self.assertEqual(result, json.loads(json.dumps(result, allow_nan=False)))
        self.assertEqual("v2", result["binding"]["O1"]["version"])
        self.assertEqual(60, result["plan"]["orders"][0]["steps"][0]["minutes"])
        self.order.update(id="O0", version="v1", standard_as_of="2026-05-31")
        earlier = self.prepared()["plan"]["orders"][0]
        self.assertEqual(90, earlier["steps"][0]["minutes"])
        self.order.update(standard_as_of="2026-06-01")
        with self.assertRaisesRegex(ValueError, "不匹配"):
            self.prepared()
        self.order.pop("version")
        self.assertEqual("v2", self.prepared()["binding"]["O0"]["version"])
        for field, value in [("equipment", "2号减速机"), ("unit", "错误机组"),
                             ("standard", "未知"), ("steps", []), ("version", "v3")]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.order[field] = value
                self.prepared()
            self.order.pop(field)
            self.order.update(standard="S1", equipment="1号减速机")
        self.plan["orders"].append(dict(self.order, id="重复"))
        with self.assertRaisesRegex(ValueError, "重复"):
            self.prepared()

    def test_q03_ambiguous_catalog_and_forecast_mismatch(self):
        old = self.data["catalog"][0]
        for key, value in [("valid_until", "2026-06-07"), ("version", "v2"),
                           ("equipment", "2号减速机"), ("valid_until", "2024-06-01")]:
            before = old[key]
            with self.subTest(key=key), self.assertRaises(ValueError):
                old[key] = value
                self.prepared()
            old[key] = before
        self.order.update(standard_as_of="2024-01-01")
        with self.assertRaisesRegex(ValueError, "无有效"):
            self.prepared()
        d = sample("forecast")
        d["standards"][0]["version"] = "v3"
        d["plans"][0]["orders"][0]["equipment"] = "另一设备"
        r = forecast(d)["plans"]["A06"]
        self.assertFalse(r["usable"])
        self.assertEqual(2, len(r["errors"]))

    def test_q11_separate_change_records(self):
        decision = self.data["decisions"][0]
        one = self.prepared()
        self.assertFalse(one["standard_requests"][0]["applied"])
        self.assertEqual([], one["temporary_decisions"])
        dep = [dict(at=1, order="O1", node=2)]
        self.assertEqual(dep, one["plan"]["orders"][1]["requires"])
        decision["action"] = "exclude_once"
        self.data["link_roles"] = dict(source="测试名单",releasers=["点检甲"])
        two = self.prepared()
        self.assertEqual([], two["standard_requests"])
        self.assertTrue(two["temporary_decisions"][0]["removed"])
        self.assertEqual([], two["plan"]["orders"][1]["requires"])
        self.assertEqual([decision["link"]], two["binding"]["O2"]["original_links"])
        self.assertEqual([], two["binding"]["O2"]["current_links"])
        self.assertEqual(dep, one["plan"]["orders"][1]["requires"])
        self.plan.update(plan="A07", date="2026-07-01")
        with self.assertRaisesRegex(ValueError, "本计划"):
            self.prepared()
        self.data["decisions"] = []
        self.assertEqual(dep, self.prepared()["plan"]["orders"][1]["requires"])
        # 上游已发布新版，下一次引用才改变。
        prior = self.data["catalog"][-1]
        new = dict(prior, version="v2", valid_from="2026-07-01", requires=[])
        prior.update(valid_until="2026-07-01")
        self.data["catalog"].append(new)
        self.plan["orders"][1]["version"] = "v2"
        self.assertEqual([], self.prepared()["plan"]["orders"][1]["requires"])

    def test_q11_missing_prerequisite_never_auto_removed(self):
        self.plan["orders"].pop(0)
        decision = self.data["decisions"][0]
        for action in ("keep", "request_revision"):
            decision["action"] = action
            result = self.prepared()
            self.assertTrue(result["inspection"]["missing_required"])
            self.assertEqual("invalid", result["rescue"]["status"])
        decision["action"] = "exclude_once"
        self.data["link_roles"] = dict(source="测试名单",releasers=["点检甲"])
        self.assertEqual([], self.prepared()["inspection"]["errors"])
        for key, value in (("version", "v9"), ("confirmed_by", ""), ("reason", ""),
                           ("standard", "S3"), ("link", dict(at=1, standard="S1", node=4))):
            original = decision[key]
            with self.subTest(key=key), self.assertRaises(ValueError):
                decision[key] = value
                self.prepared()
            decision[key] = original

    def test_q16_net_calendar_union(self):
        self.data["occupancies"] += [
            dict(worker="W2", begin=20, finish=180, kind="培训", counts_as_work=False),
            dict(worker="W2", begin=-15, finish=20, kind="外借施工", counts_as_work=True)]
        result = self.prepared()
        net = result["net"]["W2"]
        self.assertEqual([[-90, 30]], net["busy"])
        self.assertEqual([[-90, 180]], net["blocked"])
        self.assertEqual((180, 120), (net["removed_minutes"], net["available_minutes"]))
        self.assertEqual([[180, 300]], net["available"])
        solution = trial(result["plan"])["solutions"][-1]
        self.assertTrue(solution["verified"], solution["issues"])
        self.assertEqual(180, next(r["begin"] for r in solution["rows"] if r["order"] == "O2"))
        self.assertEqual(120, solution["timeline"]["workers"]["W2"]["totals"]["busy"])
        self.data.update(scope="unit", plan=result["plan"])
        with self.assertRaisesRegex(ValueError, "公司层"):
            self.prepared_from_net(result)
        self.data["occupancies"] = []
        net_again = self.prepared_from_net(result)["net"]["W2"]
        self.assertEqual([[180, 300]], net_again["available"])
        self.assertEqual(0, net_again["removed_minutes"])
        self.assertEqual(net["busy"], net_again["busy"])

    def prepared_from_net(self, result):
        self.data["plan"] = dict(self.plan, workers=result["plan"]["workers"])
        return self.prepared()

    def test_q16_occupation_requires_clock_and_identity(self):
        e = self.data["occupancies"][0]
        for key, value in (("worker", "unknown"), ("finish", -100), ("counts_as_work", 1)):
            old = e[key]
            with self.subTest(key=key), self.assertRaises(ValueError):
                e[key] = value
                self.prepared()
            e[key] = old

    def test_q18_scan_to_team_and_dispatch(self):
        result = self.prepared()
        self.assertEqual({"visits": 1, "days": 2}, result["experience"]["teams"]["甲"]["S1"])
        w = result["plan"]["workers"][0]
        self.assertEqual({"S1": 1}, w["team_history"])
        self.assertEqual({}, w["history"])
        self.assertEqual("乙", result["plan"]["orders"][0]["team"])

        def welder(plan):
            sol = trial(plan)["solutions"][-1]
            self.assertTrue(sol["verified"], sol["issues"])
            return next(r["crew"]["焊"] for r in sol["rows"] if r["order"] == "O1")
        self.assertEqual(["W1"], welder(result["plan"]))
        # 同一项目履历落到乙组实际参与者后，个人经验优先。
        self.data["scans"].append(dict(worker="W3", order="PREV", event="start", date="2026-05-10"))
        self.assertEqual(["W3"], welder(self.prepared()["plan"]))
        self.plan["workers"][2]["available"] = []
        self.assertEqual(["W1"], welder(self.prepared()["plan"]))

    def test_q77_scan_to_rescue(self):
        def choice():
            r = self.prepared()["rescue"]
            self.assertEqual("recommended", r["status"], r)
            return r["selected"][0]
        winner = choice()
        self.assertEqual(("W1", 0, 1), (winner["worker"], winner["personal_jobs"], winner["team_jobs"]))
        self.data["scans"].append(dict(worker="W3", order="PREV", event="start", date="2026-05-09"))
        self.assertEqual("W3", choice()["worker"])
        self.data["rescue"]["request"]["team"] = "甲"
        self.data["rescue"]["rescue_weights"] = {"same_team": 10}
        self.assertEqual("W1", choice()["worker"])
        # 绝对 600～660 对应相对 120～180。缺一分钟也不能派。
        self.plan["workers"][0]["certificates"]["焊接证"] = [[0, 179]]
        self.assertEqual("W3", choice()["worker"])
        self.plan["workers"][2]["trades"]["焊"] = 2
        self.assertEqual("shortage", self.prepared()["rescue"]["status"])
        self.plan["workers"][2]["trades"]["焊"] = 3
        self.data["occupancies"].append(dict(worker="W3", begin=120, finish=180,
                                             kind="备件倒运", counts_as_work=True))
        self.assertEqual("shortage", self.prepared()["rescue"]["status"])

    def test_q77_scan_gates_rescue_release(self):
        self.order.update(priority="P2", scanned=False)
        self.plan["orders"].pop()
        self.data["decisions"] = []
        self.plan["workers"][2]["available"] = []
        self.data["rescue"]["events"] = [dict(worker="W1", order="O1", kind="work", begin=600,
                                              finish=660, unit="酸轧A", plant="冷轧", equipment="1号减速机")]
        self.assertEqual(1, self.prepared()["rescue"]["selected"][0]["tier"])
        self.data["scans"].append(dict(worker="W1", order="O1", event="start", date="2026-06-08"))
        self.assertEqual(2, self.prepared()["rescue"]["selected"][0]["tier"])
        self.assertFalse(self.order["scanned"])
        self.data["catalog"][1]["steps"][0]["split"] = False
        self.assertEqual("shortage", self.prepared()["rescue"]["status"])


class RouteTests(unittest.TestCase):
    def setUp(self):
        self.data = sample("forecast_routes")
        self.rule = self.data["replacement_rules"][0]
        self.short, self.long, self.old, self.new = self.data["plans"]

    def rows(self):
        return forecast(self.data)["plans"]

    def test_q87_configured_replacement(self):
        rows = self.rows()
        self.assertEqual("A20", rows["A16"]["covered_by"])
        self.assertEqual("2026-07-15", rows["A16"]["replacement"]["next_short_date"])
        self.assertEqual("测试管理组", rows["A16"]["replacement"]["confirmed_by"])
        self.assertEqual([], rows["A16"]["disposition"]["unresolved"])
        self.assertIsNone(rows["A16"]["demand_count"])
        self.assertEqual(1, rows["A20"]["demand_count"])
        # 明示替代窗口本身不会自动划转任何一张委托单。
        self.data["transfers"].pop(0)
        self.short.pop("next_short_date")
        rows = self.rows()
        self.assertIsNone(rows["A16"]["replacement"]["next_short_date"])
        self.assertEqual(["A1"], rows["A16"]["disposition"]["unresolved"])
        self.assertEqual(0, rows["A20"]["demand_count"])
        self.short.update(start_minute=600)
        self.assertIn("covered_by", self.rows()["A16"])
        self.rule.update(criterion="same_start")
        self.assertFalse(self.rows()["A16"]["usable"])
        self.rule.update(criterion="contains")
        self.short.update(start_minute=780)
        self.assertFalse(self.rows()["A20"]["usable"])
        self.rule.update(criterion="overlap")
        self.assertIn("covered_by", self.rows()["A16"])
        self.data["replacement_rules"] = []
        self.assertFalse(self.rows()["A20"]["usable"])
        del self.data["replacement_rules"]
        self.assertIsNone(self.rows()["A16"]["replacement"]["confirmed_by"])

    def test_q87_ambiguous_short_or_invalid_rule(self):
        self.data["transfers"] = []
        self.data["replacement_rules"].append(self.rule)
        with self.assertRaisesRegex(ValueError, "重复"):
            self.rows()
        self.data["replacement_rules"].pop()
        self.rule.update(confirmed_by="")
        with self.assertRaisesRegex(ValueError, "confirmed_by"):
            self.rows()
        self.rule.update(confirmed_by="测试", criterion="overlap")
        self.short["next_short_date"] = self.short["date"]
        with self.assertRaisesRegex(ValueError, "晚于"):
            self.rows()
        self.short.pop("next_short_date")
        self.long["limits"] = dict(earliest="2026-06-16")
        self.assertNotIn("covered_by", self.rows()["A16"])
        del self.long["limits"]
        self.new.update(unit="酸轧A", date="2026-06-15", type="24H", window=1440)
        rows = self.rows()
        self.assertNotIn("covered_by", rows["A16"])
        self.assertFalse(rows["A16"]["usable"])

    def test_q92_confirmed_successor(self):
        before = deepcopy(self.data)
        result = forecast(self.data)
        self.assertEqual(before, self.data)
        self.assertEqual(result, json.loads(json.dumps(result, allow_nan=False)))
        rows = result["plans"]
        self.assertEqual("撤销", rows["B06"]["phase"])
        self.assertEqual([["2026-06-17T08:00", "2026-06-18T00:00"]], rows["B06"]["released"])
        self.assertIsNone(rows["B06"]["demand_count"])
        self.assertEqual(3, rows["B06"]["actual_count"])
        source = rows["B06"]["disposition"]
        self.assertEqual(["B3"], source["unresolved"])
        self.assertEqual(["move", "archive"], [r["action"] for r in source["decisions"]])
        self.assertEqual([source["decisions"][0]], rows["B07"]["incoming"])
        self.assertEqual(["B1"], [o["id"] for o in rows["B07"]["orders"]])
        self.assertEqual(1, rows["B07"]["demand_count"])
        self.assertEqual("2026-07-03", rows["B07"]["date"])
        self.assertEqual("2026-06-19", rows["B07"]["cycles"][0]["due"])
        self.assertEqual("2026-07-05", result["simulation"]["B07"]["date"])
        self.assertEqual([], rows["B07"]["released"])
        self.assertTrue(rows["B07"]["actual_only"])
        self.assertTrue(result["simulation"]["B07"]["actual_only"])
        self.data["transfers"][1]["same_occurrence"] = False
        self.assertFalse(self.rows()["B07"]["actual_only"])
        self.data["transfers"] = []
        self.assertEqual(["B1", "B2", "B3"], self.rows()["B06"]["disposition"]["unresolved"])
        self.assertEqual([], self.rows()["B07"]["orders"])

    def test_q92_reject_unsafe_transfer(self):
        route = self.data["transfers"][1]
        for key, value in [("orders", ["B1", "B1"]), ("orders", ["B9"]), ("to_plan", "B06"),
                           ("to_plan", "A20"), ("to_plan", "B08"), ("confirmed_by", ""),
                           ("from_plan", "B07"), ("same_occurrence", 1)]:
            prior = route[key]
            with self.subTest(field=key, value=value), self.assertRaises(ValueError):
                route[key] = value
                self.rows()
            route[key] = prior
        self.new["orders"] = [dict(id="NEW", standard="S2", priority="P2")]
        with self.assertRaisesRegex(ValueError, "重复开单"):
            self.rows()
        self.new["orders"] = []
        self.data.update(workers=[dict(id="W", team="甲")],
                         scans=[dict(order="B1", worker="W", date="2026-06-07", event="start")])
        with self.assertRaisesRegex(ValueError, "实施记录"):
            self.rows()

    def test_q92_incompatible_simulation_keeps_official_destination(self):
        self.short["proposal"] = {"date": "2026-07-15"}
        out = forecast(self.data)
        self.assertTrue(out["plans"]["A20"]["usable"])
        self.assertEqual(1, out["plans"]["A20"]["demand_count"])
        for key in ["A16", "A20"]:
            self.assertFalse(out["simulation"][key]["usable"])
            self.assertIn("承接关系失效", str(out["simulation"][key]["errors"]))
