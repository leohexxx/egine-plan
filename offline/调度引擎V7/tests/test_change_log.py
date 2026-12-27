"""归档核验。所有测试材料均为内存合成数据，只写临时目录，不能作为审批凭据。"""

from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from planner.change_log import read_confirmed_version, record_changes
from planner.source import prepare_source

ROOT = Path(__file__).resolve().parents[1]


def fixture():
    return json.loads((ROOT / "examples/change_log.json").read_text(encoding="utf-8-sig"))


def exported(data, replacement=None, *, month="07", version="v2"):
    # 仅测试数据契约，无授权、发布和回写功能。
    d = next(x for x in data["decisions"] if x["action"] == "request_revision")
    ref = "test-only/" + version
    start = "2026-" + month + "-01"
    prev = next(s for s in data["catalog"] if s["id"] == d["standard"] and s["version"] == d["version"])
    approval = {k:deepcopy(d[k]) for k in ("plan", "target", "standard", "version", "link")}
    approval.update(status="approved", approved_by="test-only", approval_id=ref,
                    approved_on=start, effective_on=start, new_version=version,
                    replacement=deepcopy(replacement))
    current = dict(deepcopy(prev), version=version, valid_from=start,
                   requires=[] if replacement is None else [deepcopy(replacement)])
    return dict(approval=approval, publication=dict(approval_id=ref, status="published",
                published_on=start, previous=dict(deepcopy(prev),valid_until=start), current=current))


class TestChangeLog(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)/"log"
        self.data = fixture()

    def save(self, release=None):
        return record_changes(self.data, directory=self.path, release=release)

    def test_preview_and_plan_scope(self):
        before = deepcopy(self.data)
        snap = prepare_source(self.data)
        logged = record_changes(self.data, snap)
        self.assertEqual(logged["saved"], [])
        self.assertFalse(self.path.exists())
        self.assertEqual(logged["confirmed"], [])
        self.assertTrue(logged["temporary"][0]["decision"]["removed"])
        self.assertFalse(logged["requests"][0]["decision"]["applied"])
        self.assertEqual(snap["binding"]["D3"]["current_links"], [])
        self.assertTrue(snap["binding"]["D2"]["current_links"])
        self.assertEqual(self.data, before)
        self.data["plan"]["plan"] = "DEMO-J07"
        self.data["decisions"] = []
        self.assertTrue(prepare_source(self.data)["binding"]["D3"]["current_links"])

    def test_snapshot_mismatch_is_rejected_before_writing(self):
        snapshot = prepare_source(self.data)
        snapshot["standard_requests"][0]["applied"] = True
        with self.assertRaisesRegex(ValueError, "快照与原始数据"):
            record_changes(self.data, snapshot, directory=self.path)
        self.assertFalse(self.path.exists())

    def test_separate_idempotent_pending_files_do_not_publish(self):
        a = self.save()
        self.assertEqual({Path(f).parent.name for f in a["saved"]}, {"temporary", "requests"})
        self.assertNotIn("D-W1", "".join(Path(f).read_text(encoding="utf-8") for f in a["saved"]))
        self.assertEqual(self.save(), a)
        self.assertEqual(len(list(self.path.rglob("*.json"))), 2)
        with self.assertRaisesRegex(ValueError, "没有对应"):
            read_confirmed_version(self.path, "S2", "v1")

    def test_external_export_requires_matching_approval_and_exact_revision(self):
        cases = [
            ("approval", "approval_id", "other"), ("approval", "status", "pending"),
            ("approval", "approved_by", " "), ("approval", "target", "D3"),
            ("approval", "version", "v9"), ("approval", "effective_on", "2026-06-19"),
            ("approval", "approved_on", "2026-08-02"), ("approval", "new_version", "v6"),
            ("publication", "status", "draft"), ("publication", "previous", {}),
            ("publication", "published_on", "2026-08-01"),
            ("current", "unit", "非该机组"), ("current", "equipment", "无关设备"),
            ("current", "steps", []), ("current", "requires", [self.data["decisions"][1]["link"]]),
        ]
        for scope,k,v in cases:
            with self.subTest(scope=scope, key=k):
                evidence = exported(self.data)
                record = evidence[scope] if scope in evidence else evidence["publication"]["current"]
                record[k] = v
                with self.assertRaises(ValueError):
                    self.save(evidence)
                self.assertFalse(self.path.exists())
        with self.assertRaisesRegex(ValueError, "改接"):
            self.save(exported(self.data, dict(at=1, standard="S1", node=9)))

    def test_confirmed_release_exact_version_and_future_plan(self):
        evidence = exported(self.data)
        before = deepcopy(evidence)
        self.assertEqual(record_changes(self.data, release=evidence)["saved"], [])
        result = self.save(evidence)
        self.assertEqual(result, self.save(evidence))
        self.assertEqual(len(result["saved"]), 3)
        self.assertEqual(evidence, before)
        self.assertEqual(self.data, fixture())
        self.assertTrue(prepare_source(self.data)["binding"]["D2"]["current_links"])
        with self.assertRaisesRegex(ValueError, "有效期"):
            read_confirmed_version(self.path, "S2", "v2", on="2026-06-30")
        current = read_confirmed_version(self.path, "S2", "v2", on="2026-07-01")
        self.assertEqual(current, evidence["publication"]["current"])
        later = deepcopy(self.data)
        later["plan"].update(plan="DEMO-J07",date="2026-07-01")
        later.update(decisions=[], as_of="2026-07-01")
        later["catalog"][1] = evidence["publication"]["previous"]
        later["catalog"].append(current)
        status = prepare_source(later)["binding"]
        self.assertFalse(status["D2"]["current_links"])
        self.assertTrue(status["D3"]["current_links"])

    def test_conflicting_export_cannot_replace_an_existing_version(self):
        self.save(exported(self.data))
        conflict = exported(self.data, dict(at=1, standard="S1", node=2))
        with self.assertRaisesRegex(ValueError, "关联其他归档"):
            self.save(conflict)
        self.assertEqual(read_confirmed_version(self.path, "S2", "v2")["requires"], [])

    def test_new_dependency_cannot_use_a_temporary_exception_to_mask_a_cycle(self):
        # D3 在本次临时解除对 D2 的前置，长期版本仍需等 D2。
        self.data["decisions"][0]["link"]["standard"] = "S2"
        self.data["catalog"][2]["requires"][0]["standard"] = "S2"
        self.assertFalse(prepare_source(self.data)["inspection"]["errors"])
        with self.assertRaisesRegex(ValueError, "循环依赖"):
            self.save(exported(self.data, dict(at=1, standard="S3", node="final")))
        self.assertFalse(self.path.exists())

    def test_later_release_closes_previous_without_overwriting_original(self):
        link = dict(at=1, standard="S1", node=2)
        first = exported(self.data, link)
        path = Path(self.save(first)["saved"][-1])
        old_bytes = path.read_bytes()
        self.data["catalog"][1] = first["publication"]["previous"]
        self.data["catalog"].append(first["publication"]["current"])
        self.data["plan"].update(plan="DEMO-J07",date="2026-07-10")
        self.data.update(as_of="2026-07-10",decisions=[dict(self.data["decisions"][1],
                          plan="DEMO-J07", version="v2",link=link)])
        self.save(exported(self.data, month="08", version="v3"))
        self.assertEqual(path.read_bytes(), old_bytes)
        self.assertEqual(read_confirmed_version(self.path, "S2", "v2")["valid_until"], "2026-08-01")
        with self.assertRaisesRegex(ValueError, "有效期"):
            read_confirmed_version(self.path, "S2", "v2",on="2026-08-01")
        self.assertEqual(read_confirmed_version(self.path,"S2","v3",on="2026-08-01")["requires"], [])

    def test_changed_archive_is_not_overwritten_or_reused(self):
        evidence = exported(self.data)
        path = Path(self.save(evidence)["saved"][-1])
        path.write_text("{}",encoding="utf-8")
        for call in (lambda:self.save(evidence), lambda:read_confirmed_version(self.path,"S2","v2")):
            with self.assertRaisesRegex(ValueError, "摘要不一致"):
                call()
        self.assertEqual(path.read_text(encoding="utf-8"), "{}")


if __name__ == "__main__":
    unittest.main()
