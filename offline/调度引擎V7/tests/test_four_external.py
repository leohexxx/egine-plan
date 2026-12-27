"""第83/68题，使用合成版本与回环模拟。"""
from copy import deepcopy
from http.client import HTTPConnection
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase

from planner.external import (audit_external, fetch_external, merge_external,
                              normalize_external, save_external)
from planner.rescue import recommend_rescue
from run import compute
from test_joint_policy import emergency, scenario, worker
from tools.mock_external import make_server


def external(version=1, **change):
    row = dict(plan="U", unit="U", source="生产", version=version,
               hard=True, status="confirmed", max_extend=0)
    row.update(change)
    return dict(sources=["生产"], records=[row], as_of=480)


class VersionTests(TestCase):
    def test_q83_pending_future_approved_expired(self):
        original = external(valid_until=700)
        newer = external(2,status="pending",max_extend=30)
        base = normalize_external(scenario(external_before=original,external=newer))
        base["plans"][0]["window"] += 30
        report = audit_external(base)
        self.assertFalse(report["ok"] or report["ready"])
        self.assertEqual(1,report["plans"]["U"]["sources"]["生产"]["applied_version"])
        replacement = external(3,max_extend=45,valid_from=490,valid_until=600)
        base["external"] = merge_external(base["external"],replacement)
        self.assertFalse(audit_external(base)["ok"])
        base["external"]["as_of"] = 490
        self.assertTrue(audit_external(base)["ready"] and audit_external(base)["ok"])
        base["external"]["as_of"] = 600
        report = audit_external(base)
        self.assertTrue(report["ok"])
        self.assertFalse(report["ready"])
        self.assertIsNone(report["plans"]["U"]["sources"]["生产"]["applied_version"])
        self.assertEqual(1,len(original["records"]))

    def test_q83_full_delta_and_stale_history(self):
        old = external()
        old["sources"].append("能介")
        old["records"].append(dict(old["records"][0],source="能介"))
        fresh = external(2,status="pending")
        fresh.pop("sources")
        with self.assertRaisesRegex(ValueError,"缺项"):
            merge_external(old,fresh)
        fresh["update_mode"] = "delta"
        with self.assertRaisesRegex(ValueError,"缺少基准"):
            merge_external(None,fresh)
        new = merge_external(old,fresh)
        self.assertEqual(3,len(new["records"]))
        self.assertEqual(new,merge_external(new,fresh))
        with self.assertRaisesRegex(ValueError,"版本倒退"):
            merge_external(new,old)
        for invalid in (external(3,unit="其他"),external(2,max_extend=40),dict(fresh,as_of=400)):
            invalid.pop("sources",None)
            invalid["update_mode"] = "delta"
            with self.assertRaises(ValueError):
                merge_external(new,invalid)

    def test_q83_cli_inherits_pending(self):
        with TemporaryDirectory() as tmp:
            source, old, new = (Path(tmp)/x for x in ("input.json","old.json","new.json"))
            save_external(source,scenario())
            save_external(old,external())
            save_external(new,dict(external(2,status="pending",max_extend=60),update_mode="delta"))
            for mode in ("company","dispatch"):
                report = compute(source,mode,external_before=old,external_in=new)
                self.assertFalse(report["exchange"]["sources_ready"])
                self.assertEqual(0,report["exchange"]["plans"][0]["max_extend"])
                self.assertEqual(2,len(report["external_snapshot"]["records"]))

    def test_q83_http_revision_reconnect_and_reference(self):
        with make_server(external()) as server:
            thread = Thread(target=server.serve_forever,kwargs=dict(poll_interval=.01),daemon=True)
            thread.start()
            def send(path, payload=None):
                conn = HTTPConnection("127.0.0.1",server.server_port,timeout=2)
                try:
                    conn.request("POST" if payload else "GET",path,json.dumps(payload) if payload else None,
                                 headers={"Content-Type":"application/json"})
                    response = conn.getresponse()
                    return response.status,json.loads(response.read())
                finally:
                    conn.close()
            try:
                update = dict(expected_revision=0,payload=external(2,status="pending",max_extend=30))
                self.assertEqual(200,send("/updates",update)[0])
                self.assertEqual("concurrent",send("/updates",update)[1]["status"])
                update["expected_revision"] = 1
                self.assertEqual("duplicate",send("/updates",update)[1]["status"])
                update["payload"] = external(2)
                self.assertEqual("conflict",send("/updates",update)[1]["status"])
                self.assertEqual(1,send("/snapshot")[1]["revision"])
                result = fetch_external(server.server_port,previous=external())
                self.assertEqual(2,len(result["payload"]["records"]))
                self.assertFalse(send("/audit",scenario())[1]["ready"])
                stale = fetch_external(server.server_port,previous=external(3))
                self.assertFalse(audit_external(scenario(external=stale["reference_trial"]))["ready"])
                update["payload"] = external(3,max_extend=60)
                self.assertEqual(2,send("/updates",update)[1]["revision"])
                self.assertTrue(send("/audit",scenario())[1]["ready"])
                self.assertEqual(5,len(send("/history")[1]["events"]))
            finally:
                server.shutdown()
                thread.join(2)


class EmergencyTests(TestCase):
    def examine(self,data):
        initial = deepcopy(data)
        result = recommend_rescue(data)
        self.assertEqual(initial,data)
        self.assertIn("impact",result,result)
        impact = result["impact"]
        self.assertFalse(impact["write_back"])
        self.assertTrue(impact["management_required"])
        self.assertEqual(list("ABCDE"),[o["code"] for o in impact["options"]])
        self.assertTrue(all(o["management_required"] and not o["write_back"] for o in impact["options"]))
        return impact

    def test_q68_extension_against_original_window(self):
        for rule in (dict(max_extend=0),dict(max_extend=60,locked=True),dict(max_extend=15),
                     dict(max_extend=45,allowed_windows=[[480,540]])):
            data = emergency()
            data["impact_case"]["external"] = external(**rule)
            impact = self.examine(data)
            self.assertFalse(impact["delay_measured"],rule)
            self.assertNotIn("plans",impact)
            self.assertIsNone(impact["options"][-1]["extension_minutes"])
            if rule.get("locked") or rule["max_extend"]==0:
                self.assertTrue(impact["options"][-1]["violates_limits"])
        data = emergency()
        data["impact_case"]["external"] = external(max_extend=30)
        impact = self.examine(data)
        extension = impact["options"][-1]
        self.assertTrue(impact["delay_measured"])
        self.assertEqual({"U":30},extension["extension_minutes"])
        self.assertEqual({"U":570},extension["resume"])
        self.assertEqual(["OU"],extension["affected_orders"])
        self.assertTrue(extension["required_complete"])
        self.assertEqual({"焊工":1},extension["shortage"])
        self.assertFalse(extension["violates_limits"])
        self.assertFalse(recommend_rescue(data)["selected"])

    def test_q68_pending_missing_expired_and_reference(self):
        for payload in (external(status="pending"),dict(external(),records=[]),
                        external(valid_until=480),dict(external(),reference_only=True)):
            data = emergency()
            data["impact_case"]["external"] = payload
            impact = self.examine(data)
            self.assertEqual("review",impact["status"])
            self.assertFalse(impact["delay_measured"])
            self.assertTrue(all(o["resume"] is None for o in impact["options"]))

    def test_q68_equipment_conflict_and_unconfirmed_transfer(self):
        data = emergency()
        case = data["impact_case"]
        case.update(resource_mode="check",resources=[
            dict(id="C",pool="起重",units=["U"],available=[[480,540]])])
        case["plans"][0]["orders"][0]["steps"][0]["resource_needs"]=[dict(resource="C")]
        self.assertFalse(self.examine(data)["delay_measured"])
        case["resources"][0]["available"] = [[480,600]]
        self.assertTrue(self.examine(data)["delay_measured"])
        data["request"]["resource_needs"] = [dict(resource="未知")]
        self.assertFalse(self.examine(data)["delay_measured"])
        data = emergency()
        data["temporary_transfers"] = [dict(worker="A")]
        self.assertEqual("review",self.examine(data)["status"])

    def test_q68_standby_cross_company_and_defer(self):
        for company,index in (("乙",0),("甲",2)):
            data = emergency()
            data.pop("impact_workers")
            for obj in (data,data["impact_case"]):
                obj["workers"].append(worker("B",reserve=True,company=company))
            option = self.examine(data)["options"][index]
            self.assertEqual("measured",option["status"])
            self.assertEqual([],option["affected_orders"])
            self.assertEqual(["B"],option["candidates"])
            self.assertEqual({"U":0},option["extension_minutes"])
        data = emergency()
        data.pop("impact_workers")
        for order in (data["orders"][0],data["impact_case"]["plans"][0]["orders"][0]):
            order.update(priority="P2",scanned=False)
        option = self.examine(data)["options"][1]
        self.assertEqual("measured",option["status"])
        self.assertEqual(["OU"],option["deferred"])
        data["events"][0]["locked"] = True
        self.assertNotEqual("measured",self.examine(data)["options"][1]["status"])

    def test_q68_adjustment_and_unknown(self):
        data = emergency()
        data["impact_case"]["plans"][0]["window"] = 90
        option = self.examine(data)["options"][3]
        self.assertEqual("measured",option["status"])
        self.assertEqual(["OU"],option["affected_orders"])
        self.assertEqual({"U":0},option["extension_minutes"])
        del data["request"]["minutes"]
        impact = self.examine(data)
        self.assertFalse(impact["delay_measured"])
        self.assertTrue(all(o["resume"] is None and o["extension_minutes"] is None
                            for o in impact["options"]))
