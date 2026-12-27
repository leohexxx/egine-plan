"""Exercise the public entry points with simultaneous constraints, including historical replay."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from planner.constraints import attach_resources
from planner.dispatch import dispatch,validate_dispatch
from planner.coordination import compare_units
from planner.external import exchange
from planner.multistart import solve,replay
from planner.service import trial
from run import compute

EXAMPLES=Path(__file__).resolve().parents[1]/"examples"


def example(name):
    return json.loads((EXAMPLES/(name+".json")).read_bytes())


class ThirdDeliveryTests(unittest.TestCase):
    def test_q49_check_missing_joint_and_renegotiation(self):
        d=example("shared_resources")
        for p in d["plans"]:
            p.update(window=75,locked=True)
        original=deepcopy(d)
        single=dispatch(dict(d,resource_mode="off"))
        self.assertTrue(single["verified"])
        self.assertEqual(single["resource_review"]["status"],"off")
        check=dispatch(dict(d,resource_mode="check"))
        self.assertTrue(check["personnel_verified"])
        self.assertFalse(check["constraints_verified"])
        self.assertTrue(check["resource_review"]["conflicts"])
        missing=dispatch(dict(d,resources=[]))
        self.assertEqual(missing["status"],"review")
        self.assertFalse(missing["verified"])
        self.assertEqual(missing["selected"],["A","B"])
        report=compare_units(d)
        self.assertIsNone(report["recommendation"])
        self.assertTrue(report["company"]["personnel_verified"])
        cand=report["resource_options"]["candidates"][0]
        self.assertEqual(cand["path"],"additional")
        self.assertEqual(len(cand["added"]),1)
        simulated=dict(d,resources=d["resources"]+cand["added"])
        self.assertTrue(validate_dispatch(simulated,cand["rows"],cand["briefings"])["ok"])
        self.assertFalse(validate_dispatch(d,cand["rows"],cand["briefings"])["ok"])
        self.assertEqual(original,d)

    def test_q49_replay_cannot_hide_a_conflicting_equipment_assignment(self):
        d=example("shared_resources")
        r=solve(d,attempts=2)
        self.assertTrue(r["resource_review"]["verified"])
        self.assertTrue(replay(d,r)["ok"])
        r["resource_review"]["allocations"][0]["resource"]="不存在"
        self.assertFalse(replay(d,r)["ok"])

    def test_q49_attachment_collision_and_unused_record(self):
        d=example("external_plan")
        fit=dict(resource_mode="joint",resources=[dict(id="R1",pool="吊车",units=["U01"],available=[[480,700]])],
                 assignments=[dict(order="J001",step="1",resource_needs=[dict(resource="R1")])])
        ready=attach_resources(d,fit)
        self.assertTrue(dispatch(ready)["resource_review"]["verified"])
        with self.assertRaises(ValueError):
            attach_resources(ready,fit)
        fit["assignments"][0]["step"]="missing"
        with self.assertRaises(ValueError):
            attach_resources(d,fit)
        self.assertNotIn("resources",d)

    def test_q49_short_shift_rebases_calendar_and_bookings_exactly_once(self):
        d=example("gaps")
        d["orders"]=d["orders"][:1]
        d["orders"][0]["steps"][0]["resource_needs"]=[dict(pool="吊车")]
        d.update(resource_mode="joint",resources=[
            dict(id="R",pool="吊车",units=[d["unit"]],available=[[30,150]])],
            resource_bookings=[dict(resource="R",unit=d["unit"],begin=30,finish=60)])
        r=trial(d)
        self.assertTrue(r["business_verified"])
        self.assertEqual(r["solutions"][0]["rows"][0]["begin"],60)
        self.assertEqual(r["solutions"][0]["resource_review"]["allocations"][0]["begin"],540)
        d["resource_bookings"][0]["finish"]=90
        self.assertFalse(trial(d)["business_verified"])

    def test_q56_temporary_with_shared_resource_and_three_sources(self):
        case=example("temporary_transfer")
        case["plans"][0]["orders"][1]["steps"][0]["resource_needs"]=[dict(resource="R")]
        case.update(resource_mode="joint",resources=[dict(id="R",pool="吊车",units=["U1"],available=[[630,660]])],
            external=dict(as_of="2026-12-27T08:00:00+08:00",records=[
              dict(source=s,plan="P1",unit="U1",status="confirmed",hard=True,version=1,
                   allowed_windows=[[540,720]]) for s in ["生产","物流","能介"]]))
        original=deepcopy(case)
        r=dispatch(case)
        self.assertTrue(r["constraints_verified"] and r["verified"])
        temp,=r["temporary_briefings"]
        self.assertEqual(temp["additional_minutes"],0)
        self.assertFalse(temp["completion_confirmed"])
        self.assertEqual(temp["existing_interval"],[600,630])
        self.assertEqual(r["resource_review"]["allocations"][0]["begin"],630)
        view=exchange(case,r)
        self.assertTrue(view["sources_ready"])
        self.assertNotIn("W2",json.dumps(view))
        self.assertEqual(case,original)
        missing_preparation=deepcopy(case)
        missing_preparation["events"]=[]
        missing_preparation["temporary_transfers"][0].pop("preparation_event")
        held=dispatch(missing_preparation)
        self.assertEqual(held["status"],"review")
        self.assertTrue(held["resource_review"]["verified"] and held["external_review"]["ready"])
        self.assertFalse(held["constraints_verified"])
        self.assertFalse(held["verified"])
        case["external"]["records"].pop()
        p=dispatch(case)
        self.assertTrue(p["verified"])
        self.assertFalse(p["constraints_verified"])
        self.assertFalse(exchange(case,p)["sources_ready"])
        case["external"]["records"][0]["allowed_windows"]=[[540,719]]
        self.assertFalse(validate_dispatch(case,r["rows"],r["briefings"])["ok"])
        self.assertFalse(dispatch(case)["verified"])

    def test_q83_recompute_prior_and_changed_window_uses_original_anchor(self):
        source=EXAMPLES/"external_plan.json"
        ext=example("external")
        with TemporaryDirectory() as td:
            previous=Path(td)/"prior.json"
            prev=deepcopy(ext)
            prev["records"]=[dict(source=r["source"],plan="P01",unit="U01",version=1,
                                   status="confirmed",hard=True,allowed_windows=[[480,1080]])
                              for r in prev["records"]]
            previous.write_text(json.dumps(prev),"utf8")
            for row in ext["records"]:
                row["version"]=2
            after=Path(td)/"now.json"
            after.write_text(json.dumps(ext),"utf8")
            report=compute(source,"company",external_in=after,external_before=previous)
            with self.assertRaisesRegex(ValueError,"版本倒退"):
                compute(source,"company",external_in=previous,external_before=after)
            ext["records"][0]["version"]=1
            after.write_text(json.dumps(ext),"utf8")
            with self.assertRaisesRegex(ValueError,"同版内容不同"):
                compute(source,"company",external_in=after,external_before=previous)
        change,=report["external_changes"]["changed"]
        self.assertEqual(change["before"]["start"],480)
        self.assertEqual(change["after"]["start"],780)
        self.assertFalse(report["external_changes"]["write_back"])
        self.assertFalse(report["company"]["verified"])
        self.assertEqual(report["exchange"]["plans"][0]["offset"],300)
        self.assertEqual(report["exchange"]["factory_status"],"待厂部确认")
        self.assertEqual(example("external_plan")["plans"][0]["begin"],480)

    def test_q83_mandatory_moves_do_not_exhaust_all_subsets(self):
        d=example("external_plan")
        d.update(plans=[],workers=[],external=dict(as_of=600,records=[]),max_scenarios=1)
        for i in range(9):
            original=example("external_plan")
            pid=str(i)
            p=original["plans"][0]
            p.update(plan=pid,unit=pid,proposals=[30])
            p["orders"][0].update(id=pid)
            d["plans"].append(p)
            d["workers"].append(dict(original["workers"][0],id=pid))
            for source in ("生产","物流","能介"):
                d["external"]["records"].append(dict(plan=pid,unit=pid,source=source,
                        version=1,status="confirmed",hard=True,offset_range=[30,60]))
        r=compare_units(d)
        self.assertEqual(r["search"]["configured"],1)
        self.assertTrue(r["recommendation"])
        self.assertEqual(len(r["alternatives"][0]["adjustments"]),9)

    def test_q83_shorten_only_rechecked_unlocked_windows(self):
        d=example("external_plan")
        d["plans"][0]["window"]=180
        d["external"]=dict(as_of="2026-12-27T08:00:00+08:00",records=[
            dict(source=s,plan="P01",unit="U01",status="confirmed",hard=True,
                 version=1,allowed_windows=[[480,700]]) for s in ["生产","物流","能介"]])
        r=dispatch(d)
        self.assertEqual(exchange(d,r)["plans"][0]["tested_shortening"],60)
        d["plans"][0]["locked"]=True
        self.assertIsNone(exchange(d,dispatch(d))["plans"][0]["tested_shortening"])
