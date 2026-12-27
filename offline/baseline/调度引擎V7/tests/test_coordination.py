from copy import deepcopy
from pathlib import Path
import json
import unittest
from planner.dispatch import dispatch
from planner.service import trial
from planner.coordination import compare_units, replay, cache_record, changes


def get(name="dispatch"):
    return json.loads((Path(__file__).resolve().parents[1]/f"examples/{name}.json").read_text("utf8"))


def bottleneck():
    d=get()
    d["workers"]=[dict(d["workers"][2],normal=[[420,850]])]
    for i,p in enumerate(d["plans"]):
        p["orders"]=[dict(p["orders"][-1],requires=[],priority="P0",briefing=0)]
        p["window"]=90
    d.update(proposals=[90],extensions=[])
    return d


class CoordinationTests(unittest.TestCase):
    def test_pre_completed(self):
        d=get("gaps")
        o=d["orders"][0]
        o["steps"].insert(0,dict(id="pre",minutes=120,crew={"钳工":2},start=0,end=1,pre_completed=True))
        d["orders"][1]["pre_completed"]=True
        r=trial(d)
        self.assertEqual(2,len(r["decisions"]))
        self.assertEqual(150,r["solutions"][0]["resume"])
        self.assertEqual(["O1"],r["solutions"][0]["selected"])
        self.assertEqual(2,len(o["steps"]))

    def test_protected_unit(self):
        d=bottleneck()
        for index in (0,1):
            for i,p in enumerate(d["plans"]):
                p["key_unit"]=i==index
            r=compare_units(d)
            self.assertEqual("unknown",r["company"]["status"])
            self.assertTrue(r["recommendation"].startswith(d["plans"][1-index]["plan"]))
            self.assertEqual(2,len(r["alternatives"]))

    def test_allowed_window(self):
        d=bottleneck()
        d["plans"][0]["locked"]=True
        d["plans"][1]["offset_range"]=[0,60]
        self.assertFalse(compare_units(d)["alternatives"])
        d["plans"][1]["offset_range"]=[0,90]
        d["plans"][1]["allowed_windows"]=[[480,600]]
        self.assertIsNone(compare_units(d)["recommendation"])
        d["plans"][1]["allowed_windows"]=[[480,660]]
        self.assertTrue(compare_units(d)["recommendation"])

    def test_daily(self):
        d=bottleneck()
        d["plans"]=d["plans"][:1]
        job=dict(category="日修",worker="W3",kind="work",trade="焊工",movable=True,begin=480,finish=540,
                 latest_finish=660,plant="冷轧",unit="机组1",equipment="电机",order="日修1")
        d["events"]=[job]
        r=compare_units(d)
        self.assertEqual("协调日修",r["recommendation"])
        self.assertEqual(540,r["adjust_daily"]["daily_changes"][0]["after"]["begin"])
        self.assertEqual(480,job["begin"])
        for key in ("locked","started","mandatory","predecessor"):
            d["events"]=[dict(job,**{key:True})]
            self.assertIsNone(compare_units(d)["adjust_daily"])

    def test_replay(self):
        d=get()
        r=dispatch(d)
        record=cache_record(d,r)
        self.assertTrue(replay(d,record)["used"])
        d["workers"][2]["unavailable"]=[[480,1000]]
        new=replay(d,record)
        self.assertFalse(new["hit"])
        self.assertFalse(new["used"])
        self.assertEqual("unknown",new["status"])
        self.assertRaises(ValueError,cache_record,dict(d,patches=[1]),r)

    def test_stage(self):
        d=get()
        r=dispatch(d)
        old=cache_record(d,r)
        d["stage"]="executing"
        self.assertEqual("review",replay(d,old)["status"])
        d["stage"]="issued"
        d["published_rows"]=deepcopy(r["rows"])
        d["published_rows"][0]["begin"]-=30
        c=compare_units(d)["company"]
        self.assertEqual(1,c["costs"]["changes"])
        self.assertEqual(30,c["changes"]["shift"])
        later=[dict(x,begin=x["begin"]+30,finish=x["finish"]+30) for x in r["rows"]]
        self.assertFalse(changes(r["rows"],later,{x["order"]:30 for x in r["rows"]})["steps"])

    def test_reject_changed_cache(self):
        d=get()
        r=dispatch(d)
        old=cache_record(d,r)
        old["rows"][0]["finish"]+=60
        self.assertFalse(replay(d,old)["used"])
