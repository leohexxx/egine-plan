import contextlib
import io
import json
import tempfile
from pathlib import Path
from unittest import TestCase
from run import main, read, EXAMPLES, compute
from planner.service import trial
from planner.dispatch import dispatch
from planner.verify import check_schedule
from planner.alternatives import alternatives
from test_joint import two_fitters
from test_dispatch import solo


class EntryTests(TestCase):
    def test_final_waits_all_ends(self):
        p=read(EXAMPLES/"gaps.json")
        p.update(window=300)
        p["orders"]=p["orders"][:2]
        a,b=p["orders"]
        a["requires"]=[dict(order=b["id"],node="final",at=1)]
        b["steps"][0].update(end=99,minutes=30)
        b["steps"].append(dict(id="02",start=1,end=2,minutes=120,crew={},kind="wait"))
        p["workers"][0].update(available=[[0,300]],normal=[[0,300]])
        r=trial(p)
        self.assertEqual("optimal",r["code"])
        rows=r["solutions"][0]["rows"]
        self.assertEqual(150,next(x for x in rows if x["order"]==a["id"])["begin"])
        self.assertFalse(check_schedule(p,rows))
        next(x for x in rows if x["order"]==a["id"]).update(begin=60,finish=150)
        self.assertTrue(check_schedule(p,rows))

    def test_default_marked_briefing(self):
        c=two_fitters()
        orders=c["plans"][0]["orders"]
        for o in orders:
            o.update(team="甲班",has_briefing=True)
        result=dispatch(c)
        self.assertEqual(1,len(result["briefings"]))
        self.assertEqual((480,510),tuple(result["briefings"][0][k] for k in ("begin","finish")))
        self.assertFalse(dispatch(two_fitters())["briefings"])

    def test_marked_step_merged_once(self):
        c=two_fitters()
        for o in c["plans"][0]["orders"]:
            o["team"]="甲班"
            o["steps"].insert(0,dict(id="safe",kind="briefing",start=0,end=1,minutes=30))
        r=dispatch(c)
        self.assertTrue(r["verified"])
        self.assertEqual(2,len(r["rows"]))
        self.assertEqual(1,len(r["briefings"]))
        self.assertEqual(2,len(c["plans"][0]["orders"][0]["steps"]))

    def test_grade_as_preference(self):
        c=two_fitters()
        c["workers"][1]["trades"]["钳工"]=3
        self.assertEqual(["W2"],dispatch(c)["rows"][0]["crew"]["钳工"])
        c["workers"][1]["normal"]=[[540,660]]
        self.assertEqual(["W1"],dispatch(c)["rows"][0]["crew"]["钳工"])

    def test_split_weight(self):
        d=dict(solo(),attempts=1)
        r=alternatives(d)["primary"]
        other=alternatives(dict(d,soft_weights={"splits":25}))["primary"]
        self.assertEqual(1,r["splits"])
        self.assertEqual(5,other["soft_score"]-r["soft_score"])
        self.assertEqual(other["rows"],r["rows"])

    def test_cli_patch_and_warning(self):
        src=EXAMPLES/"T01_invalid.json"
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()):
            args=[str(src),"--out",folder]
            self.assertEqual(2,main(args))
            self.assertEqual(0,main(args+["--patches",str(EXAMPLES/"T01_patch.json")]))
            self.assertTrue((Path(folder)/"T01_invalid-select.html").is_file())
            self.assertFalse(read(Path(folder)/"T01_invalid-select.json")["source"]["write_back"])

    def test_unselected_priority_is_not_a_deferral(self):
        d=read(EXAMPLES/"gaps.json")
        s=trial(d)["solutions"][0]
        self.assertEqual(["O2"],s["to_confirm"])
        self.assertEqual(["O3"],s["suggest_defer"])

    def test_cli_does_not_replan_executing(self):
        d=read(EXAMPLES/"dispatch.json")
        with tempfile.TemporaryDirectory() as folder:
            src=Path(folder)/"executing.json"
            src.write_text(json.dumps(dict(d,stage="executing")),encoding="utf8")
            for mode in ("dispatch","unit","company","alternatives","defer"):
                self.assertEqual("review",compute(src,mode)["status"])
