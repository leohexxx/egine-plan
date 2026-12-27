"""Fourth-round Q11/Q87 acceptance regressions using only synthetic snapshots."""
from copy import deepcopy
import json
from pathlib import Path
from unittest import TestCase

from planner.change_log import record_changes, simulate_revision
from planner.forecast import forecast
from planner.short_scope import prepare_short
from planner.source import prepare_source


def example(name):
    return json.loads((Path(__file__).resolve().parents[1]/"examples"/(name+".json")).read_bytes())


class LinkTests(TestCase):
    def setUp(self):
        self.raw = example("change_log")
        self.add = dict(self.raw["decisions"][1],action="add_once",proposed_by="示例代号乙",
                        link=dict(at=1,standard="S3",node="final"))
        self.raw["decisions"] = [self.add]

    def test_q11_once_is_hard_and_scoped(self):
        before = deepcopy(self.raw)
        snap = prepare_source(self.raw)
        self.assertEqual(snap["inspection"]["required"],["D1","D2","D3"])
        self.assertEqual(snap["plan"]["orders"][1]["requires"][-1],dict(order="D3",node=2,at=1))
        self.assertEqual(len(record_changes(self.raw,snap)["temporary"]),1)
        self.assertEqual(self.raw,before)
        base = prepare_source(dict(self.raw,decisions=[]))["plan"]
        self.assertEqual(len(base["orders"][1]["requires"]),1)
        decision = dict(self.add,link=dict(order="D3",node="final",at=1))
        check, trace = prepare_short(dict(base,link_roles=self.raw["link_roles"]),decisions=[decision])
        self.assertEqual(check["required"],["D1","D2","D3"])
        self.assertTrue(trace[0]["added"])
        with self.assertRaisesRegex(ValueError,"授权名单"):
            prepare_short(base,decisions=[decision])

    def test_q11_no_self_authorization_or_missing_prerequisite(self):
        for d in (dict(self.add,proposed_by="路人"),dict(self.add,confirmed_by="路人"),
                  dict(self.add,link=dict(self.add["link"],standard="S9")),
                  dict(self.add,link=dict(self.add["link"],standard="S1",node=2)),
                  dict(self.add,target="D1",standard="S1")):
            with self.subTest(d=d), self.assertRaises(ValueError):
                prepare_source(dict(self.raw,decisions=[d]))
        raw=example("change_log")
        raw["decisions"][0].update(confirmed_by="示例代号乙",authorized=True)
        with self.assertRaisesRegex(ValueError,"授权名单"):
            prepare_source(raw)

    def test_q11_revision_lifecycle_and_later_binding(self):
        self.add["action"]="request_addition"
        original = deepcopy(self.raw)
        review = {k:self.add[k] for k in ("plan","standard","target","version","link")}
        review.update(approval_id="APP1",approved_by="示例维标员",approved_on="2026-06-10",
                      status="approved",new_version="v2",effective_on="2026-07-01",replacement=self.add["link"])
        pub = dict(approval_id="APP1",new_version="v2",published_on="2026-06-12",published_by="示例维标员")
        self.assertEqual(len(prepare_source(self.raw)["binding"]["D2"]["current_links"]),1)
        rejected = dict(review,status="rejected",reason="待补材料")
        self.assertIsNone(simulate_revision(self.raw,rejected)["new_version"])
        self.assertNotIn("current",simulate_revision(self.raw,review))
        for r,p in ((rejected,pub),(dict(review,approved_by="点检"),pub),(review,dict(pub,new_version="v3")),
                    (review,dict(pub,published_by="点检")),(review,dict(pub,published_on="2026-06-09"))):
            with self.assertRaises(ValueError):
                simulate_revision(self.raw,r,p)
        sim = simulate_revision(self.raw,review,pub)
        self.assertEqual(sim["trace"],["requested","approved","published"])
        self.assertFalse(sim["applied"])
        self.assertEqual(self.raw,original)
        with self.assertRaisesRegex(ValueError,"模拟"):
            record_changes(self.raw,release=sim)
        later = deepcopy(self.raw)
        later["catalog"][1]=sim["previous"]
        later["catalog"].append(sim["current"])
        later.update(decisions=[],as_of="2026-07-01")
        later["plan"].update(plan="J07",date=later["as_of"])
        self.assertEqual(prepare_source(later)["inspection"]["required"],["D1","D2","D3"])
        with self.assertRaisesRegex(ValueError,"循环"):
            self.raw["catalog"][2]["requires"][0]["standard"]="S2"
            simulate_revision(self.raw,review,pub)


class ReplacementTests(TestCase):
    def setUp(self):
        self.data = example("forecast_routes")
        self.data["plans"] = self.data["plans"][:2]
        self.data["transfers"] = self.data["transfers"][:1]
        self.short,self.long = self.data["plans"]
        self.short.update(cycle_days=28,last_done="2026-05-18")
        self.short["orders"].append(dict(id="D",standard="S2",priority="P2"))
        self.data["standards"][1]["unit"]="酸轧A"
        self.defer = dict(from_plan="A16",action="defer",orders=["D"],confirmed_by="管理组")
        self.data["transfers"].append(self.defer)

    def test_q87_required_and_pending_protected(self):
        self.defer["next_date"]="2026-07-18"
        for priority in ("P0","P1"):
            data=deepcopy(self.data)
            data["plans"][0]["orders"][0]["priority"]=priority
            data["transfers"].pop(0)
            rows=forecast(data)["plans"]
            self.assertFalse(rows["A20"]["dispatch_ready"])
            self.assertFalse(rows["A16"]["replacement"]["confirmed"])
            self.assertEqual(rows["A16"]["pending_count"],1)
        for state in (dict(started=True),dict(lock_time=True),dict(scanned=True),dict(actual_begin=1)):
            data=deepcopy(self.data)
            data["plans"][0]["orders"][0].update(state)
            rows=forecast(data)["plans"]
            self.assertEqual(rows["A16"]["pending_count"],2)
            self.assertFalse(rows["A20"]["dispatch_ready"])
            self.assertFalse(rows["A20"]["orders"])

    def test_q87_defer_requires_window_and_latest_even_if_only_issue(self):
        for when,accepted in ((None,False),("2026-07-18",True),("2026-07-19",False)):
            self.defer.update(next_date=when)
            rows=forecast(self.data)["plans"]
            self.assertEqual(accepted,rows["A20"]["dispatch_ready"])
            self.assertEqual(accepted,rows["A16"]["replacement"]["confirmation_ready"])
            self.assertEqual(int(not accepted),rows["A16"]["pending_count"])
        self.defer["next_date"]="2026-07-18"
        self.short["orders"][1]["latest"]="2026-07-17"
        self.assertFalse(forecast(self.data)["plans"]["A20"]["dispatch_ready"])
        self.short["orders"][1].pop("latest")
        self.data["standards"][1].pop("last_done")
        self.assertFalse(forecast(self.data)["plans"]["A20"]["dispatch_ready"])

    def test_q87_machine_and_order_dates_are_separate(self):
        self.defer.update(next_date="2026-07-18")
        self.data.update(as_of="2026-06-17")
        def update():
            return forecast(self.data)["plans"]["A16"]["cycle_update"]
        self.assertFalse(update()["refreshed"])
        record=dict(short_plan="A16",long_plan="A20",performed_on="2026-06-15",
                    completed_on="2026-06-16",completed_orders=["A1"])
        self.data.update(replacement_completions=[record])
        self.assertFalse(update()["refreshed"])
        self.assertTrue(update()["projects"]["A1"]["refreshed"])
        record.update(assumes_short_cycle=True,management_confirmed_by="管理组甲")
        before=deepcopy(self.data)
        result=update()
        self.assertEqual(before,self.data)
        self.assertEqual((result["last_done"],result["next_due"]),("2026-06-15","2026-07-13"))
        self.assertFalse(result["projects"]["D"]["refreshed"])
        self.assertEqual(result["projects"]["D"]["last_done"],"2026-05-20")
        record["completed_orders"]=[]
        self.assertFalse(update()["projects"]["A1"]["refreshed"])
        for invalid in (dict(completed_orders=["D"]),dict(completed_on="2026-06-20"),
                        dict(management_confirmed_by=""),dict(performed_on="2026-06-14")):
            self.data["replacement_completions"]=[dict(record,**invalid)]
            with self.assertRaises(ValueError):
                update()
