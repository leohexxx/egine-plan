"""Q56: field-managed temporary coverage is distinct from planned group attendance."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from planner.coordination import _approved
from planner.dispatch import dispatch, validate_dispatch
from planner.multistart import _score


def sample():
    path=Path(__file__).resolve().parents[1]/"examples/temporary_transfer.json"
    return json.loads(path.read_bytes())


def no_proof():
    data=sample()
    data["events"]=[]
    del data["temporary_transfers"][0]["preparation_event"]
    return data


class TemporaryBriefingTests(unittest.TestCase):
    def test_regrouping_does_not_rebill_preparation(self):
        d=sample()
        old=deepcopy(d)
        for scope in ("company","unit"):
            r=dispatch(d,scope)
            self.assertTrue(r["verified"])
            self.assertEqual(690,r["resume"]["P1"])
            meeting,=r["briefings"]
            self.assertEqual(["W1"],meeting["workers"])
            self.assertEqual((540,570),(meeting["begin"],meeting["finish"]))
            note,=r["temporary_briefings"]
            self.assertEqual("preparation",note["coverage"])
            self.assertEqual([600,630],note["existing_interval"])
            self.assertEqual(0,note["additional_minutes"])
            self.assertFalse(note["completion_confirmed"])
            totals=r["timeline"]["workers"]["W2"]["totals"]
            self.assertEqual((60,0,0),(totals["total"],totals["briefing"],totals["transfer"]))
            self.assertEqual(150,r["timeline"]["totals"]["total"])
            self.assertTrue(_approved(d,r,scope))
        self.assertEqual(old,d)

    def test_real_transfers_use_only_the_configured_path(self):
        for a,b,plant,unit,equipment in ((585,615,"一厂","U1","E2"),
                                         (570,600,"一厂","U2","E1"),
                                         (540,570,"二厂","U2","E2")):
            d=no_proof()
            d["workers"][1]["normal"]=[[a,720]]
            d["events"]=[dict(kind="work",order="外部单",worker="W2",begin=a,finish=b,
                              plant=plant,unit=unit,equipment=equipment)]
            with self.subTest(minutes=630-b):
                result=dispatch(d)
                self.assertTrue(result["verified"])
                note,=result["temporary_briefings"]
                self.assertEqual(("transfer",[b,630]),(note["coverage"],note["existing_interval"]))
                self.assertEqual(630-b,result["timeline"]["totals"]["transfer"])
                self.assertEqual(30,result["timeline"]["totals"]["briefing"])
                self.assertEqual(0,note["additional_minutes"])

    def test_no_proof_proposes_only_and_invalidates_stale_verified_result(self):
        d=no_proof()
        r=dispatch(d)
        self.assertTrue(r["rows"])
        self.assertFalse(r["verified"])
        self.assertEqual("review",r["status"])
        self.assertEqual("pending",r["temporary_briefings"][0]["coverage"])
        self.assertIn("待核实",r["temporary_review"][0])
        check=validate_dispatch(d,r["rows"],r["briefings"])
        self.assertFalse(check["ok"])
        self.assertIn("待核实",str(check["errors"]))
        self.assertFalse(_approved(d,dispatch(sample())))
        with self.assertRaisesRegex(ValueError,"待核实"):
            _score(d,"time","company",r["rows"],r["briefings"])

    def test_published_workers_and_company_loans_never_become_temporary_implicitly(self):
        d=sample()
        r=dispatch(d)
        with self.assertRaises(ValueError):
            dispatch(dict(d,published_rows=r["rows"],stage="issued"))
        d=no_proof()
        del d["temporary_transfers"]
        d["workers"][1]["company"]="检修二"
        self.assertFalse(dispatch(d)["verified"])
        d["plans"][0]["allow_split_briefing"]=True
        out=dispatch(d)
        self.assertTrue(out["verified"])
        self.assertNotIn("temporary_briefings",out)
        self.assertEqual(2,len(out["briefings"]))
        self.assertEqual(60,out["timeline"]["totals"]["briefing"])

    def test_preparation_needs_unique_real_record_for_this_person_and_site(self):
        for k,v in (("team","其他组"),("plan","P2"),("plant","二厂"),("equipment","E2"),
                    ("worker","W1"),("purpose","other"),("begin",530),("kind","wait")):
            d=sample()
            d["events"][0][k]=v
            with self.subTest(field=k),self.assertRaises(ValueError):
                dispatch(d)
        for k in ("events","temporary_transfers"):
            d=sample()
            d[k]+=deepcopy(d[k])
            with self.subTest(field=k),self.assertRaises(ValueError):
                dispatch(d)
        for key,value in (("worker","未登记人员"),("plan","错误计划"),("from_team","甲组"),
                          ("team","乙组"),("order","不存在"),("completed",True)):
            d=sample()
            d["temporary_transfers"][0][key]=value
            with self.subTest(field=key),self.assertRaises(ValueError):
                dispatch(d)

    def test_temporary_exception_cannot_rewrite_formal_coverage(self):
        d=sample()
        r=dispatch(d)
        for ids in ([],["W1","W2"],["W2"]):
            meeting=dict(r["briefings"][0],workers=ids)
            self.assertFalse(validate_dispatch(d,r["rows"],[meeting])["ok"])
        self.assertFalse(validate_dispatch(d,r["rows"],[])["ok"])
        d["workers"][1]["simulated"]=True
        with self.assertRaises(ValueError):
            dispatch(d,allow_simulated=True)

    def test_locked_and_executed_assignments_are_not_rewritten(self):
        d=sample()
        r=dispatch(d)
        d.update(stage="executing",actual_rows=r["rows"],actual_briefings=r["briefings"],now=690)
        before=deepcopy(d)
        out=dispatch(d)
        self.assertEqual("review",out["status"])
        self.assertFalse(out["verified"])
        self.assertNotIn("rows",out)
        self.assertEqual(d,before)
        d=sample()
        d["published_briefings"]=[dict(r["briefings"][0],locked=True,begin=570,finish=600)]
        self.assertFalse(dispatch(d)["verified"])

    def test_when_no_order_has_a_formal_briefing_none_is_synthesized(self):
        d=sample()
        for o in d["plans"][0]["orders"]:
            o.pop("has_briefing")
        out=dispatch(d)
        self.assertTrue(out["verified"])
        self.assertFalse(out["briefings"])
        self.assertEqual("preparation",out["temporary_briefings"][0]["coverage"])
        self.assertEqual(0,out["timeline"]["totals"]["briefing"])

    def test_preparation_never_entitles_an_earlier_start_or_overwork(self):
        d=sample()
        d["rules"]["max_work"]=59
        self.assertFalse(dispatch(d)["verified"])
        d=sample()
        d["plans"][0]["orders"][1]["steps"][0].update(earliest=570,latest_finish=660)
        d["workers"][1]["normal"]=[[540,720]]
        out=dispatch(d)
        self.assertEqual(630,out["temporary_briefings"][0]["first_use"])
        bad=[dict(r,begin=570,finish=600) if r["order"]=="B" else r for r in out["rows"]]
        self.assertFalse(validate_dispatch(d,bad,out["briefings"])["ok"])
