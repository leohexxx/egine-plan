"""Small, deterministic in-memory checks; no persisted results or large campaign required."""
from copy import deepcopy
import json
from time import perf_counter
from unittest import TestCase, main
from unittest.mock import patch

import bench
import joint_exact
import joint_hybrid
import joint_search
from planner.calendar_policy import apply_calendars
from planner.multistart import _score


def sample(name):
    return bench.read(bench.V7/"examples"/(name+".json"))


def pair():
    case=sample("external_plan")
    p,=case["plans"]
    p.update(window=240,delivery=0,restart=0,allow_night=False)
    a,=p["orders"]
    p["orders"].append(dict(deepcopy(a),id="J002",standard="S002"))
    case["workers"].append(dict(deepcopy(case["workers"][0]),id="W002"))
    return case


def witness(start=480):
    return [dict(order=f"J00{i+1}",step="1",crew={"焊工":[f"W00{i+1}"]},
                 begin=start+60*i,finish=start+60*(i+1)) for i in range(2)]


def history(case,rows,briefings=None):
    return dict(input=bench.digest(case),case_data=deepcopy(case),rows=deepcopy(rows),
                briefings=deepcopy(briefings or []))


class JointHybrid(TestCase):
    def check(self,d,*,memory=None,budget=.6,objective="time",scope="company"):
        before=deepcopy((d,memory))
        out=[]
        end=perf_counter()+budget
        def emit(rows,talks,meta):
            self.assertLess(perf_counter(),end)
            self.assertIn(meta["phase"],joint_hybrid._PHASES)
            out.append((rows,talks,meta))
        stats=joint_hybrid.run(d,113,end,emit,memory,objective,scope)
        self.assertEqual(before,(d,memory))
        self.assertEqual(len(out),stats["emitted"])
        self.assertEqual(bool(out),stats["status"]=="verified")
        self.assertFalse(stats["optimality_proven"])
        json.dumps(stats,allow_nan=False)
        if out:
            self.assertEqual(stats["best_rank"],min(m["rank"] for _,_,m in out))
        for rows,talks,m in out:
            check=_score(apply_calendars(d),objective,scope,rows,talks)
            self.assertEqual(check["rank"],m["rank"])
            self.assertTrue(check.get("constraints_verified",True))
            self.assertFalse(check.get("temporary_review"))
        return stats,out

    def test_incumbent_reaches_both_integer_backends_for_each_objective(self):
        for goal in ("time","people","overtime"):
            d=pair()
            d["objective"]=goal
            start=540 if goal=="time" else 480
            if goal=="overtime":
                for i,w in enumerate(d["workers"]):
                    w.update(normal=[[540-i*60,600-i*60]],overtime=[[480+i*60,540+i*60]])
            roster=witness(start)
            before=joint_search.recheck(d,roster,[])
            for backend in ("CP","MIP"):
                with self.subTest(goal=goal,backend=backend):
                    out=[]
                    fake=dict(rows=roster,briefings=[],rank=[0,0,-1,-1])
                    with patch.object(joint_search,"seed_solutions",side_effect=AssertionError("cold start")):
                        stats=joint_exact.run(d,backend,113,perf_counter()+3,lambda *r:out.append(r),
                                              incumbent=fake,round_limit=1)
                    self.assertEqual(0,stats["attempts"])
                    self.assertGreater(stats["solve_calls"],0)
                    self.assertEqual(before["rank"],stats["initial_rank"])
                    self.assertLess(stats["best_rank"][2],before["rank"][2])
                    self.assertEqual(1,len(out))
                    rows,talks,meta=out[0]
                    self.assertEqual(meta["rank"],_score(d,goal,"company",rows,talks)["rank"])
                    self.assertEqual(backend,meta["phase"])

    def test_invalid_incumbent_never_trusted(self):
        prior=dict(rows=witness(),briefings=[],verified=True)
        prior["rows"][0]["crew"]["焊工"]=["unknown"]
        for runner,method in ((joint_search,"GA_ALNS"),(joint_exact,"CP"),(joint_exact,"MIP")):
            with self.assertRaises(ValueError):
                runner.run(pair(),method,113,perf_counter()+1,self.fail,incumbent=prior)

    def test_ga_alns_and_original_interfaces(self):
        d=bench.dataset("J30")
        original=deepcopy(d)
        first=next(joint_search.seed_solutions(d,113,perf_counter()+5))[1]
        stats=joint_search.run(d,"GA_ALNS",113,perf_counter()+4,lambda *_:None,
                               incumbent=first,round_limit=2)
        self.assertGreater(stats["crossovers"],0)
        self.assertGreater(stats["repairs"],0)
        self.assertEqual(0,stats["seed_attempts"])
        self.assertEqual(original,d)
        for runner,method in ((joint_search,"SGS"),(joint_exact,"CP")):
            out=[]
            result=runner.run(pair(),method,113,perf_counter()+1,lambda *v:out.append(v))
            self.assertTrue(out)
            self.assertEqual(result["best_rank"],_score(pair(),"time","company",*out[-1][:2])["rank"])

    def test_history_retains_disconnected_orders_and_releases_unavailable_workers(self):
        d=pair()
        record=history(d,witness())
        d["workers"][0]["unavailable"]=[[480,720]]
        stats,out=self.check(d,memory=record,objective="people")
        self.assertEqual("memory",out[0][2]["phase"])
        self.assertEqual(1,stats["memory_reused"])
        self.assertEqual(1,stats["memory_affected"])
        for rows,_,_ in out:
            self.assertEqual({"W002"},{w for r in rows for group in r["crew"].values() for w in group})

    def test_history_renumbers_and_moves_plan(self):
        d=pair()
        record=history(d,witness())
        p,=d["plans"]
        p.update(plan="NEW",begin=510)
        p["orders"][0]["id"]="NEW-1"
        stats,out=self.check(d,memory=record)
        self.assertEqual(2,stats["memory_reused"])
        self.assertEqual("memory",out[0][2]["phase"])
        self.assertEqual({"NEW-1":510,"J002":570},{r["order"]:r["begin"] for r in out[0][0]})

    def test_dirty_closure_covers_dependency_mutex_and_team_briefing(self):
        for link in ("requires","mutex","briefing"):
            with self.subTest(link=link):
                d=pair()
                a,b=d["plans"][0]["orders"]
                talks=[]
                if link=="requires":
                    b["requires"]=[dict(order=a["id"],node=2,at=1)]
                if link=="mutex":
                    d["plans"][0]["mutex"]=[[a["id"],b["id"]]]
                if link=="briefing":
                    for o in (a,b):
                        o.update(team="甲班",has_briefing=True)
                    talks=[dict(plan="P01",team="甲班",begin=480,finish=510,workers=["W001","W002"])]
                record=history(d,witness(510),talks)
                a["steps"][0]["minutes"]=30
                stats,out=self.check(d,memory=record)
                self.assertTrue(out)
                self.assertEqual(1,stats["memory_matched"])
                self.assertEqual(2,stats["memory_affected"])
                self.assertEqual(0,stats["memory_reused"])
                self.assertEqual("construct",out[0][2]["phase"])

    def test_damaged_history_and_different_scope_fall_back(self):
        d=pair()
        bad=history(d,witness())
        bad["rows"][0]["begin"]=540
        for rec,reason in ((bad,"invalid_history"),(dict(bad,input="broken"),"input_mismatch"),
                           (dict(bad,scope="unit"),"scope_mismatch")):
            stats,out=self.check(d,memory=rec)
            self.assertEqual(reason,stats["memory_status"])
            self.assertEqual("construct",out[0][2]["phase"])
            self.assertEqual(0,stats["memory_reused"])

    def test_unit_scope_cannot_borrow(self):
        d=pair()
        for w in d["workers"]:
            w["company"]="乙"
        self.assertFalse(self.check(d,scope="unit")[1])
        self.assertTrue(self.check(d,scope="company")[1])

    def test_authorized_overtime_intersection_and_certificate_validity(self):
        d=sample("external_plan")
        w,=d["workers"]
        del w["normal"]
        d["company_calendars"]={"甲":dict(normal=[[480,540]],overtime=[[540,600]])}
        p=d["plans"][0]
        p["overtime"]=[[540,570]]
        p["orders"][0]["certificates"]={"焊工":["高处"]}
        w["certificates"]={"高处":[[510,570]]}
        stats,out=self.check(d,objective="overtime")
        self.assertEqual(30,stats["best_rank"][2])
        self.assertEqual(30,out[0][2]["overtime"])
        p["orders"][0]["overtime"]=[]
        self.assertFalse(self.check(d)[1])
        del p["orders"][0]["overtime"]
        w["certificates"]={"高处":[[510,540]]}
        self.assertFalse(self.check(d)[1])

    def test_temporary_arrival_is_charged_once_or_held_for_review(self):
        d=sample("temporary_transfer")
        stats,out=self.check(d)
        self.assertEqual("temporary",stats["full_dispatch_reason"])
        self.assertEqual(0,stats["exact_calls"])
        result=_score(d,"time","company",*out[0][:2])
        self.assertEqual(["W1"],result["briefings"][0]["workers"])
        self.assertEqual(0,result["temporary_briefings"][0]["additional_minutes"])
        self.assertEqual(60,result["timeline"]["workers"]["W2"]["totals"]["total"])
        d["events"]=[]
        d["temporary_transfers"][0].pop("preparation_event")
        self.assertEqual("review",self.check(d)[0]["status"])

    def test_shared_equipment_does_not_pass_on_personnel_alone(self):
        d=sample("shared_resources")
        stats,out=self.check(d,memory=history(pair(),witness()))
        self.assertEqual("full_dispatch_required",stats["memory_status"])
        self.assertEqual(0,stats["exact_calls"])
        result=_score(d,"time","company",*out[0][:2])
        self.assertTrue(result["resource_review"]["verified"])
        a,b=sorted(result["rows"],key=lambda r:r["begin"])
        self.assertGreaterEqual(a["begin"],495)
        self.assertGreaterEqual(b["begin"],a["finish"]+15)
        d["resource_mode"]="check"
        self.assertEqual("review",self.check(d)[0]["status"])

    def test_pending_or_stale_external_confirmation_blocks_emission(self):
        d=sample("external_plan")
        rule=dict(plan="P01",unit="U01",source="生产",version=1,status="confirmed",hard=True,max_extend=0)
        d["external"]=dict(sources=["生产"],records=[rule],as_of=480)
        self.assertTrue(self.check(d)[1])
        rule["status"]="pending"
        self.assertEqual("review",self.check(d)[0]["status"])
        rule.update(status="confirmed",valid_until=479)
        self.assertEqual("review",self.check(d)[0]["status"])

    def test_execution_locked_and_overdue_calls(self):
        d=pair()
        self.assertEqual("deadline",self.check(d,budget=-.1)[0]["status"])
        self.assertEqual("review",self.check(dict(d,stage="executing"))[0]["status"])
        d["published_rows"]=witness()
        d["published_rows"][0]["lock_time"]=True
        stats,out=self.check(d)
        self.assertEqual("published_or_locked",stats["full_dispatch_reason"])
        self.assertTrue(out)
        for rows,_,_ in out:
            r=next(r for r in rows if r["order"]=="J001")
            self.assertEqual((480,540),(r["begin"],r["finish"]))


if __name__=="__main__":
    main()
