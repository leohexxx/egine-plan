"""Q83 本机合成约束。只试算检修窗口，不代替外部系统审批。"""
from copy import deepcopy
from pathlib import Path
import json
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase

from planner.coordination import compare_units
from planner.dispatch import dispatch, validate_dispatch
from planner.external import (audit_external, exchange, fetch_external, load_external,
                              normalize_external, save_external)
from tools.mock_external import make_server

EXAMPLES = Path(__file__).resolve().parents[1]/"examples"


def fixture():
    return dict(load_external(EXAMPLES/"external_plan.json"),
                external=load_external(EXAMPLES/"external.json"))


class ExternalWindows(TestCase):
    def test_q83_reject_original_then_check_5_to_6_hour_overlap(self):
        data = fixture()
        original = deepcopy(data)
        self.assertFalse(dispatch(data)["verified"])
        normalized = normalize_external(data)
        self.assertEqual([300,360], normalized["plans"][0]["offset_range"])
        self.assertEqual(normalized, normalize_external(normalized))
        self.assertFalse(audit_external(normalized)["ok"])
        result = compare_units(data)
        self.assertIn("平移 300 分钟", result["recommendation"])
        self.assertEqual([300,330,360], [a["offset"] for a in result["alternatives"]])
        output = exchange(data, result)
        self.assertTrue(output["personnel_verified"] and output["constraints_ok"] and output["sources_ready"])
        self.assertEqual("待厂部确认", output["factory_status"])
        self.assertEqual(900, output["plans"][0]["estimated_resume"])
        self.assertEqual((810,870), tuple(output["periods"][0][k] for k in ("begin","finish")))
        self.assertEqual(original, data)

    def test_q83_minimum_offset_not_bypassed_by_legal_base_window(self):
        data = fixture()
        data["external"]["records"] = [dict(source="生产", plan="P01", version=1,
            status="confirmed", hard=True, offset_range=[30,60])]
        baseline = dispatch({k:v for k,v in data.items() if k!="external"})
        self.assertFalse(validate_dispatch(data, baseline["rows"], [])["ok"])
        trial = normalize_external(data)
        trial["plans"][0]["begin"] += 60
        self.assertTrue(audit_external(deepcopy(trial))["ok"])
        trial["plans"][0]["begin"] += 1
        self.assertFalse(audit_external(trial)["ok"])

    def test_q83_no_intersection_and_empty_approval(self):
        for change in ({"offset_range":[0,120]}, {"allowed_windows":[]}):
            data = fixture()
            data["external"]["records"][0].update(change)
            result = compare_units(data)
            self.assertIsNone(result["recommendation"])
            self.assertEqual([], result["alternatives"])

    def test_q83_forbidden_periods_and_non_joinable_original_windows(self):
        data = fixture()
        data["external"]["records"] = [dict(source="生产", plan="P01", version=1,
            status="confirmed", hard=True, forbidden_windows=[[0,480],[600,800]])]
        self.assertTrue(audit_external(data)["ok"])
        data["plans"][0]["window"] += 1
        self.assertFalse(audit_external(data)["ok"])
        data["plans"][0].update(window=120, allowed_windows=[[480,550],[530,600]])
        self.assertFalse(audit_external(data)["ok"])

    def test_q83_locks_active_records_and_elapsed_windows(self):
        for changes in (dict(stage="executing"),dict(now=490)):
            data = dict(fixture(), **changes)
            self.assertIsNone(compare_units(data)["recommendation"])
        data = fixture()
        data["external"]["records"][0]["locked"] = True
        self.assertIsNone(compare_units(data)["recommendation"])
        data = fixture()
        data["actual_rows"] = [dict(order="J001",step="1",begin=510,finish=540,crew={"焊工":["W001"]})]
        data["now"] = 540
        self.assertIsNone(compare_units(data)["recommendation"])

    def test_q83_expired_missing_and_suggestions_do_not_certify_or_bind(self):
        data = fixture()
        records = data["external"]["records"]
        records[0]["hard"] = False
        records[1]["status"] = "advisory"
        records[2]["valid_until"] = data["external"]["as_of"]
        report = audit_external(data)
        self.assertTrue(report["ok"])
        self.assertFalse(report["ready"])
        sources = report["plans"]["P01"]["sources"]
        self.assertEqual("expired", sources["能介"]["state"])
        self.assertEqual("advisory", sources["物流"]["state"])
        records.pop()
        self.assertEqual("missing", audit_external(data)["plans"]["P01"]["sources"]["能介"]["state"])
        self.assertTrue(dispatch(data)["verified"])
        self.assertFalse(dispatch(data)["constraints_verified"])

    def test_q83_out_of_order_duplicate_and_superseding_updates(self):
        data = fixture()
        records = data["external"]["records"]
        updated = dict(records[0], version=2, offset_range=[330,420])
        records[:0] = [updated, deepcopy(updated)]
        report = audit_external(data)["plans"]["P01"]
        self.assertEqual([330,360], report["offset_range"])
        self.assertEqual(2, len(report["sources"]["生产"]["ignored"]))
        records.append(dict(updated, version=3, status="pending", offset_range=[0,10]))
        status = audit_external(data)["plans"]["P01"]["sources"]["生产"]
        self.assertEqual(("pending",2), (status["state"],status["applied_version"]))
        records.append(dict(updated, offset_range=[0,30]))
        self.assertEqual("invalid", audit_external(data)["plans"]["P01"]["sources"]["生产"]["state"])
        self.assertIsNone(compare_units(data)["recommendation"])

    def test_q83_malformed_data_cannot_erase_hard_constraints(self):
        for update in (dict(version=0),dict(unit="unknown"),dict(hard="false"),
                       dict(offset_range=[65,30]),dict(allowed_windows=[[1,1]])):
            data = fixture()
            data["external"]["records"][0].update(update)
            self.assertFalse(audit_external(data)["ok"], update)
            self.assertFalse(dispatch(data)["verified"], update)


class ExternalExchange(TestCase):
    def test_q83_no_person_identifiers_or_internal_comments(self):
        data = fixture()
        data["workers"][0].update(id="person-private", name="姓名不可见")
        data["external"]["records"][0]["notes"] = "姓名不可见"
        summary = exchange(data, compare_units(data))
        text = json.dumps(summary, ensure_ascii=False)
        for value in ("person-private", "姓名不可见", "J001", "workers"):
            self.assertNotIn(value, text)
        self.assertEqual(1, summary["plans"][0]["people"])

    def test_q83_shortening_requires_joint_verification(self):
        data = fixture()
        data["plans"][0]["window"] += 60
        report = compare_units(data)
        summary = exchange(data, report)
        self.assertEqual(60, summary["plans"][0]["tested_shortening"])
        self.assertFalse(summary["equipment_verified"] or summary["resources_verified"])
        selected = next(row["result"] for row in report["alternatives"]
                        if row["label"] == report["recommendation"])
        for status in ("conflict","review","verified"):
            selected["resource_review"] = dict(status=status, verified=status=="verified")
            summary = exchange(data, report)
            self.assertEqual(status=="verified", summary["resources_verified"])
            if status != "verified":
                self.assertIsNone(summary["plans"][0]["tested_shortening"])

    def test_q83_old_loan_measurements_not_reused_after_window_move(self):
        data = fixture()
        report = compare_units(data)
        report["loan_capacity"] = dict(direct=dict(requests=[
            dict(begin=480, finish=540, trade="焊工", workers=["W001"], shortage=0)]))
        self.assertEqual([], exchange(data, report)["capacity"])

    def test_q83_json_and_excel_exchange_round_trip(self):
        data = fixture()
        summary = exchange(data, compare_units(data))
        data["external"]["records"][0]["notes"] = "=1+2"
        with TemporaryDirectory() as directory:
            for suffix in ("xlsx","json"):
                file = Path(directory)/("example."+suffix)
                for known in (summary, data["external"]):
                    save_external(file, known)
                    self.assertEqual(known, load_external(file))

    def test_q83_local_api_rejects_a_stale_snapshot(self):
        data = fixture()["external"]
        prior = deepcopy(data)
        prior["records"][0]["version"] += 1
        with make_server(data) as server:
            self.assertEqual("127.0.0.1",server.server_address[0])
            thread = Thread(target=server.serve_forever, kwargs={"poll_interval":0.05}, daemon=True)
            thread.start()
            try:
                latest = fetch_external(server.server_port)
                self.assertEqual(data, latest["payload"])
                stale = fetch_external(server.server_port, previous=prior)
                self.assertEqual("stale", stale["status"])
                self.assertEqual(prior, stale["reference"])
                self.assertTrue(stale["reference_only"])
                self.assertIsNone(stale["payload"])
            finally:
                server.shutdown()
                thread.join(5)
