import json
import unittest
from copy import deepcopy
from pathlib import Path
from planner.service import trial, resolved
from planner.fixed import gaps,solve_fixed
from planner.inputs import normalize
from planner.verify import check_schedule
from planner.exact import optimize


def load(name='T01'):
    return json.loads((Path(__file__).resolve().parents[1]/f"examples/{name}.json").read_text("utf8"))


class ServiceTests(unittest.TestCase):
    def test_two_plans(self):
        d=load()
        r=trial(d)
        self.assertEqual("optimal",r["code"])
        self.assertEqual([(240,2),(270,0)],[(s["resume"],s["cost"]) for s in r["solutions"]])
        self.assertEqual(["A","B","D"],r["required"])
        self.assertTrue(all(s["verified"] and len(s["selected"])==6 for s in r["solutions"]))
        self.assertEqual("missing_rules",r["solutions"][0]["timeline"]["status"])
        self.assertEqual(load(),d)

    def test_fixed(self):
        d=load()
        self.assertEqual(4,trial(d,mode="people")["solutions"][0]["people"])
        self.assertEqual(240,trial(d,mode="time")["solutions"][0]["resume"])
        self.assertEqual(0,trial(d,mode="overtime")["solutions"][0]["overtime"])
        self.assertEqual(d,load())

    def test_gaps(self):
        d=load("gaps")
        r=gaps(d)
        self.assertEqual([(0,0,0),(1,150,60),(2,240,150)],[
          (t["support"]["primary"]["added"],t["normal"]["extension"],t["adjusted"]["extension"])
          for t in r["tiers"]])
        self.assertEqual(180,r["tiers"][-1]["support"]["primary"]["added_minutes"])
        self.assertEqual({"焊工":2},r["tiers"][-1]["support"]["primary"]["by_trade"])
        self.assertEqual(load("gaps"),d)

    def test_unextendible(self):
        d=load("gaps")
        d["workers"]=[]
        t=gaps(d)["tiers"][0]
        self.assertEqual("infeasible",t["normal"]["status"])
        self.assertNotIn("extension",t["normal"])
        d=load("gaps")
        d["orders"][0]["steps"][0]["minutes"]=210
        self.assertEqual("infeasible",gaps(d)["tiers"][0]["support"]["status"])

    def test_partial_then_patch(self):
        d=load("T01_invalid")
        r=trial(d)
        self.assertEqual("partial",r["code"])
        self.assertIn("A",r["missing_required"])
        self.assertNotIn("A",r["solutions"][0]["selected"])
        self.assertTrue(r["solutions"])
        r=trial(d,load("T01_patch"))
        self.assertEqual("optimal",r["code"])
        self.assertTrue(r["patches"])
        self.assertEqual(load("T01_invalid"),d)

    def test_preserve_p0(self):
        self.assertTrue(any("A" in e for e in check_schedule(load(),[],required=["E"])))

    def test_adjacent_available(self):
        d=load("gaps")
        d["orders"]=d["orders"][:1]
        w=d["workers"][0]
        w["available"]=[[30,60],[60,120]]
        self.assertEqual("optimal",trial(d)["code"])
        w["validity"]={"焊工":[[30,119]]}
        self.assertEqual("infeasible",trial(d)["code"])
        self.assertEqual("unknown",trial(d,engine="ga")["code"])

    def test_weights(self):
        d=load()
        d["weights"]["secondary"]=.01
        self.assertRaises(ValueError,optimize,d)

    def test_one_use_link(self):
        d=load()
        link=d["orders"][0]["requires"][0]
        d["link_roles"]=dict(source="测试名单",releasers=["点检"])
        action=dict(action="exclude_once",target="A",link=link,confirmed_by="点检",reason="本次不适用")
        patched,trace=resolved(d,[action])
        self.assertTrue(trace[0]["removed"])
        self.assertNotIn(link,patched["orders"][0]["requires"])
        for label in ("keep","request_revision"):
            self.assertEqual(d,resolved(d,[dict(action,action=label)])[0])
        self.assertEqual(dict(load(),link_roles=dict(source="测试名单",releasers=["点检"])),d)

    def test_dedup_buffers(self):
        d=dict(load(),delivery_in_standard=True,restart_in_standard=True)
        p=resolved(d)[0]
        self.assertEqual((0,0),(p["delivery"],p["restart"]))

    def test_default_available(self):
        d=load()
        w=d["workers"][0]
        del w["available"]
        w.update(unavailable=[[0,30],[15,60]],busy=[[50,100]])
        self.assertEqual([[100,360]],normalize(d)["workers"][0]["available"])

    def test_block_invalid_hours(self):
        d=load()
        d["rules"]=dict(max_work=30,rest=480,rolling=720,transfer=[0,0,0],night=[])
        self.assertEqual("invalid",trial(d)["code"])
