from copy import deepcopy
from pathlib import Path
import unittest
import json
from planner.dispatch import dispatch,validate_dispatch
from planner.service import demand


def example():
    return json.loads((Path(__file__).resolve().parents[1]/"examples/dispatch.json").read_text("utf8"))


def solo():
    case = example()
    case["plans"] = case["plans"][:1]
    case["workers"] = case["workers"][:1]
    p=case["plans"][0]
    p["orders"] = p["orders"][:1]
    a=p["orders"][0]
    a["briefing"]=0
    a["steps"][0].update(minutes=90,split=True,change=False)
    case["workers"][0]["normal"]=[[480,540],[600,630]]
    return case


class DispatchTests(unittest.TestCase):
    def test_company_vs_unit(self):
        case=example()
        orig=deepcopy(case)
        self.assertEqual("unknown",dispatch(case,"unit")["status"])
        r=dispatch(case)
        self.assertEqual("feasible",r["status"])
        self.assertEqual(4,r["people"])
        self.assertEqual(["E"],r["eligible_deferrals"])
        self.assertEqual(["W3"],[x["worker"] for x in r["borrowed"]])
        self.assertEqual(360,r["timeline"]["totals"]["work"])
        self.assertEqual(1,demand(r["rows"])["焊工"]["peak"])
        self.assertEqual(case,orig)

    def test_shared_briefing(self):
        c=example()
        r=dispatch(c)
        b=r["briefings"]
        self.assertEqual([480,480],[x["begin"] for x in b])
        self.assertEqual(["W1","W2","W3"],b[0]["workers"])
        self.assertEqual(120,r["timeline"]["totals"]["briefing"])
        b[0]["workers"].pop()
        self.assertFalse(validate_dispatch(c,r["rows"],b)["ok"])
        self.assertFalse(validate_dispatch(c,r["rows"],[])["ok"])

    def test_no_split_individual_relief(self):
        c=example()
        r=dispatch(c)
        self.assertEqual((0,1),(r["splits"],r["replacements"]))
        self.assertEqual(90,r["timeline"]["totals"]["transfer"])
        c["plans"][0]["orders"][0]["steps"][0]["change"]=False
        self.assertFalse(validate_dispatch(c,r["rows"],r["briefings"])["ok"])

    def test_split_short_tail(self):
        c=solo()
        r=dispatch(c)
        self.assertEqual(1,r["splits"])
        self.assertEqual([(480,540),(600,630)],[(x["begin"],x["finish"]) for x in r["rows"]])
        self.assertTrue(r["verified"])
        s=c["plans"][0]["orders"][0]["steps"][0]
        s["split"]=False
        self.assertFalse(validate_dispatch(c,r["rows"],[])["ok"])
        self.assertEqual("unknown",dispatch(c)["status"])

    def test_reject_fragment(self):
        c=solo()
        c["workers"][0]["normal"]=[[480,510],[600,660]]
        self.assertEqual("unknown",dispatch(c)["status"])
        s=c["plans"][0]["orders"][0]["steps"][0]
        s["minutes"]=30
        self.assertEqual(1,len(dispatch(c)["rows"]))

    def test_concurrent_crew_and_grade(self):
        c=solo()
        w=c["workers"][0]
        c["workers"] += [dict(w,id="Z",trades={"钳工":1})]
        s=c["plans"][0]["orders"][0]["steps"][0]
        s.update(crew={"钳工":2}, grades={"钳工":[3,1]})
        r=dispatch(c)
        self.assertTrue(r["ok"])
        w["trades"]["钳工"]=2
        self.assertFalse(validate_dispatch(c,r["rows"],[])["ok"])
        self.assertEqual("unknown",dispatch(c)["status"])

    def test_invalid_predecessor(self):
        c=example()
        c["plans"][0]["orders"][0]["steps"][0]["minutes"]=None
        r=dispatch(c)
        self.assertTrue(r["defects"])
        self.assertFalse(r["verified"])
        self.assertNotIn("B",r["selected"])

    def test_dependency_and_mutex(self):
        c=example()
        r=dispatch(c)
        b=next(row for row in r["rows"] if row["order"]=="B")
        b.update(begin=600,finish=660)
        self.assertTrue(any("节点" in x for x in validate_dispatch(c,r["rows"],r["briefings"])["errors"]))
        c["plans"][1]["mutex"]=[["D","E"]]
        self.assertTrue(any("干涉" in x for x in validate_dispatch(c,r["rows"],r["briefings"])["errors"]))

    def test_optional_rollback(self):
        c=example()
        e=c["plans"][1]["orders"][1]
        e["steps"].append(dict(id="2",start=2,end=3,minutes=90,crew={"缺证工":1}))
        r=dispatch(c)
        self.assertTrue(r["verified"])
        self.assertEqual(["E"],r["deferred"])
        self.assertFalse(any(x["order"]=="E" for x in r["rows"]))

    def test_night_and_wait(self):
        c=solo()
        p=c["plans"][0]
        p["begin"]=1350
        c["workers"][0]["normal"]=[[1350,1800]]
        self.assertEqual("unknown",dispatch(c)["status"])
        p["allow_night"]=True
        self.assertEqual(90, dispatch(c)["timeline"]["totals"]["night"])
        p["allow_night"]=False
        p["orders"][0]["steps"][0].update(crew={},kind="wait")
        self.assertEqual(0, dispatch(c)["people"])

    def test_existing_busy(self):
        c=solo()
        c["events"]=[dict(kind="busy",worker="W1",begin=480,finish=530)]
        self.assertEqual("unknown",dispatch(c)["status"])

    def test_expiry(self):
        c=solo()
        c["workers"][0]["validity"]={"钳工":[[400,629]]}
        self.assertEqual("unknown",dispatch(c)["status"])
