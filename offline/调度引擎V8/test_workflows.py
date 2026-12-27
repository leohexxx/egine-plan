"""Run V8's CLI on small synthetic inputs only, including real Excel files.

Source workbooks and JSON are staged as immutable copies. Test output never
points at either source tree. Non-hybrid workflows use V7's business services
through V8. Exercise error exits, strict checks and Excel hybrid via Python
subprocesses. Ordinary queries use the same run.main() parser and files in
process to avoid paying for a new solver runtime on each small example.
"""
from contextlib import redirect_stderr, redirect_stdout
import csv
import gzip
from hashlib import sha256
import io
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import boot
import run

ROOT = Path(__file__).resolve().parent
V7 = ROOT.parent / "调度引擎V7"


def sample(key):
    return json.loads((V7 / "examples" / (key + ".json")).read_bytes())


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


class Workflows(unittest.TestCase):
    def setUp(self):
        sandbox = TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.root = Path(sandbox.name)
        self.serial = 0

    def cli(self, mode, source=None, *, extra=(), attachments=None, reject=None,
            review=False, target=None):
        self.serial += 1
        stage = self.root / f"input-{self.serial}"
        stage.mkdir()
        self.dest = target or self.root / f"output-{self.serial}"

        def copy(name, data):
            if isinstance(data, str) and data.endswith(".xlsx"):
                path = stage / data
                path.write_bytes((V7 / "data" / data).read_bytes())
            else:
                path = stage / (name + ".json")
                if isinstance(data, str):
                    path.write_bytes((V7 / "examples" / (data + ".json")).read_bytes())
                else:
                    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            return path

        case = copy("input", mode if source is None else source)
        args = [str(case), "--out", str(self.dest), "--mode", mode, "--seconds", "1.5", *extra]
        attached = {}
        for name, data in (attachments or {}).items():
            path = copy(name, data)
            args.extend(["--" + name, str(path)])
            attached["prior_external" if name == "previous" else name] = path

        def snapshot(folder):
            return {f.relative_to(folder): f.read_bytes() for f in folder.rglob("*") if f.is_file()}

        existing = self.dest.exists()
        before = snapshot(stage)
        saved = snapshot(self.dest) if existing else {}
        if reject or mode == "hybrid" or "--strict" in args:
            cmd = [sys.executable, "-B", "-X", "utf8", str(ROOT / "run.py"), *args]
            proc = subprocess.run(cmd, cwd=self.root, text=True, encoding="utf-8",
                                  capture_output=True, timeout=35)
            code = proc.returncode
            output = (proc.stdout + proc.stderr)[-1500:]
        else:
            log = io.StringIO()
            with redirect_stdout(log), redirect_stderr(log):
                code = run.main(args)
            output = log.getvalue()[-1500:]
        self.assertEqual(snapshot(stage), before, "输入或附件被改写")
        if reject:
            self.assertEqual(code, 2, output)
            self.assertIn(reject, output)
            self.assertNotIn("Traceback", output)
            self.assertEqual(self.dest.exists(), existing)
            self.assertEqual(snapshot(self.dest), saved)
            return

        self.assertEqual(code, 2 if review and "--strict" in args else 0, output)
        result = self.dest / "result.json"
        self.assertTrue(result.is_file(), output)
        r = json.loads(result.read_bytes())
        if mode != "hybrid":
            self.assertEqual(r["source"]["mode"], mode)
            self.assertIs(r["source"]["write_back"], False)
            for key, path in [(None, case), *attached.items()]:
                meta = r["source"][key] if key else r["source"]
                self.assertEqual(meta["file"], path.name)
                self.assertEqual(meta["sha256"], sha256(before[Path(path.name)]).hexdigest())
            self.assertEqual(set(self.dest.iterdir()), {result})
        return r

    def test_q84_q85_q90_q91_q105_forecast_cutover(self):
        plans = self.cli("forecast")["plans"]
        self.assertEqual(plans["A12"]["opening"], "2026-10-31")
        self.assertEqual(plans["D01"]["opening"], "2026-06-04")
        self.assertEqual(plans["B06"]["orders"][0]["id"], "O03")
        self.assertTrue(plans["B06"]["released"])
        a = plans["A06"]
        self.assertEqual(a["opening"], "2026-06-13")  # 补班日
        self.assertEqual((a["phase"], a["actual_count"], a["demand_count"]), ("预测", 2, 4))
        self.assertEqual(a["deferral_checks"][0]["status"], "可能超周期")
        changed = self.cli("forecast", dict(sample("forecast"), as_of=a["opening"]))
        b = changed["plans"]["A06"]
        self.assertEqual((b["phase"], b["demand_count"], b["orders"]), ("实单", 2, a["orders"]))
        self.assertFalse(b["periodic_candidates"])

    def test_q03_q16_q18_q79_q80_source_and_historical_team_workbook(self):
        data = self.cli("source", "现场回放填写示例含历史班组.xlsx", review=True)
        self.assertEqual(data["binding"]["O1"]["version"], "v2")
        self.assertEqual(data["binding"]["O2"]["current_links"],
                         [{"at": 1, "standard": "S1", "node": "final"}])
        self.assertEqual(data["net"]["W2"]["available"], [[60, 300]])
        hist = data["experience"]
        self.assertEqual(hist["people"]["W2"]["S1"], dict(visits=1, days=2))
        self.assertEqual(hist["teams"]["乙"]["S1"], dict(visits=1, days=1))
        self.assertEqual(hist["teams"]["甲"]["S1"], dict(visits=0, days=1))
        self.assertEqual(data["status"], "review")
        self.assertFalse(data["trial"]["business_verified"])
        confirmed = self.cli("source", "source_confirmed")
        self.assertTrue(confirmed["trial"]["business_verified"])
        self.assertEqual(confirmed["inspection"]["required"], ["O1", "O2"])

    def test_q11_unapproved_dependency_release(self):
        data = sample("change_log")
        data["decisions"][0]["authorized"] = True
        data["link_roles"]["releasers"] = []
        self.cli("source", data, reject="授权")

    def test_q28_q32_q39_q51_q107_timeline_rolling_limit(self):
        p = sample("timeline")
        p["rules"]["rolling"] = 660
        valid = self.cli("timeline", p)
        self.assertTrue(valid["ok"])
        self.assertEqual(valid["workers"]["A"]["peak_24"], 660)
        night = valid["workers"]["B"]["totals"]
        self.assertEqual((night["night"], night["overtime"]), (300, 0))
        self.assertEqual(valid["totals"]["transfer"], 90)
        self.assertEqual(valid["totals"]["wait"], 60)
        for row in valid["curves"]:
            self.assertEqual(row["occupied"], row["construction"] + row["transfer"])
            if row["wait"]:
                self.assertEqual(row["occupied"], 0)
        p["rules"]["rolling"] -= 1
        blocked = self.cli("timeline", p, extra=("--strict",), review=True)
        self.assertFalse(blocked["ok"])
        self.assertTrue(any("ROLLING_24" in x and "659" in x for x in blocked["errors"]))

    def test_q59_q60_q61_q62_q65_gaps_with_rejected_hours(self):
        tiers = self.cli("gaps")["tiers"]
        self.assertEqual([row["scope"] for row in tiers], ["P0", "P1", "P2"])
        for i, row in enumerate(tiers):
            self.assertEqual(len(row["orders"]), i + 1)
            for branch in ("support", "normal", "adjusted"):
                choice = row[branch]
                self.assertEqual(choice["hours_status"], "verified")
                self.assertEqual(set(choice["primary"]["selected"]), set(row["orders"]))
                self.assertTrue(choice["primary"]["timeline"]["ok"])
            support = row["support"]["primary"]
            self.assertEqual(support["by_trade"], {"焊工": i} if i else {})
            self.assertEqual(len(support["support"]), i)
            for worker in support["support"].values():
                periods = worker["periods"]
                self.assertEqual(sum(x["finish"]-x["begin"] for x in periods), 90)
            self.assertEqual((row["normal"]["extension"], row["adjusted"]["extension"]),
                             [(0, 0), (150, 60), (240, 150)][i])
        case = sample("gaps")
        case["rules"]["max_work"] = 30
        rejected = self.cli("gaps", case, review=True)["tiers"]
        self.assertEqual(len(rejected), 3)
        for row in rejected:
            for branch in ("support", "normal", "adjusted"):
                self.assertEqual(row[branch]["status"], "unknown")
                self.assertEqual(row[branch]["hours_status"], "failed")
                self.assertNotIn("primary", row[branch])
                self.assertIsNone(row[branch].get("extension"))

    def test_q30_q63_q64_two_joint_support_modes(self):
        for mode in ("joint_support", "support_scale"):
            with self.subTest(mode=mode):
                r = self.cli(mode, "joint_support")
                self.assertTrue(r["verified"])
                self.assertFalse(r["optimality_proven"])
                for key in ("support", "time", "overtime"):
                    item = r[key]
                    self.assertEqual(item["by_trade"], {"电工": 1})
                    self.assertEqual((item["added_minutes"], item["transfer"]), (150, 30))
                    events = [e for e in item["timeline"]["events"]
                              if e["worker"] in item["support"] and e["kind"] == "work"]
                    self.assertEqual({e["order"] for e in events}, {"A", "B"})
                    self.assertTrue(item["verified"] and item["timeline"]["ok"])
                self.assertEqual((r["time"]["makespan"], r["time"]["overtime"]), (150, 60))
                self.assertEqual((r["overtime"]["makespan"], r["overtime"]["overtime"]), (240, 0))
        empty = self.cli("joint_support", dict(sample("joint_support"), support_pool=[]), review=True)
        self.assertEqual(empty["status"], "unknown")
        self.assertFalse(empty["verified"])
        self.assertNotIn("support", empty)

    def test_q68_q75_q94_q102_q103_rescue_and_impact(self):
        r = self.cli("rescue")
        self.assertEqual(r["shortage"], {})
        selected = {x["worker"]: x for x in r["selected"]}
        self.assertEqual({w: x["tier"] for w, x in selected.items()}, dict(A=0, B=0, C=1, D=2))
        self.assertTrue(selected["A"]["reserve"])
        self.assertTrue(selected["D"]["needs_confirmation"])
        self.assertEqual(set(r["release"]), {"WAIT", "ACTIVE"})
        self.assertTrue({"PRE", "P", "LOCK", "STOP"} <= set(r["protected"]))
        unknown = sample("rescue")
        unknown["request"]["minutes"] = None
        open_end = self.cli("rescue", unknown)
        b = next(x for x in open_end["selected"] if x["worker"] == "B")
        self.assertEqual((b["available_until"], b["next_task"]["begin"]), (660, 690))
        urgent = self.cli("rescue", "impact", review=True)
        self.assertFalse(urgent["selected"])
        self.assertEqual(urgent["shortage"], {"焊工": 1})
        effect = urgent["impact"]
        self.assertTrue(effect["management_required"] and effect["delay_measured"])
        self.assertFalse(effect["write_back"])
        self.assertEqual(effect["tested_extension"]["U"]["extend"], 30)

    def test_q17_q77_q78_q108_certificate_covers_full_rescue(self):
        data = sample("rescue_trial")
        team = self.cli("rescue", data)["selected"]
        self.assertEqual({x["worker"] for x in team}, {"A", "C"})
        for x in team:
            details = x["components"]
            self.assertGreater(details["personal"], details["team"])
            self.assertGreater(details["crew_cohesion"], 0)
            self.assertAlmostEqual(x["score"], sum(details.values()))
        data["workers"] = [data["workers"][1], data["workers"][3]]
        for end in (600, 599):
            with self.subTest(end=end):
                data["workers"][1]["certificates"]["焊接证"][0][1] = end
                r = self.cli("rescue", data, review=end < 600)
                self.assertEqual("D" in {w["worker"] for w in r["selected"]}, end == 600)
                self.assertEqual(r["shortage"], {} if end == 600 else {"焊工": 1})

    def test_q46_q50_q53_q54_q96_q97_unit_company_and_dispatch(self):
        local = self.cli("unit", "dispatch", review=True)
        self.assertEqual(local["status"], "unknown")
        self.assertFalse(local["verified"])
        all_units = self.cli("company", "联合调度填写示例.xlsx")
        self.assertEqual(all_units["unit"]["status"], local["status"])
        assigned = all_units["company"]
        self.assertTrue(assigned["verified"])
        self.assertEqual(assigned["people"], 4)
        self.assertEqual(assigned["borrowed"], [
            dict(worker="W3", target="甲", source="乙", order="B", begin=660, finish=720)])
        self.assertEqual(assigned["demand"]["焊工"]["periods"], [[540, 600], [660, 720]])
        self.assertEqual(assigned["demand"]["钳工"]["peak"], 1)
        joint = self.cli("dispatch")
        self.assertEqual(joint["rows"], assigned["rows"])
        self.assertEqual((joint["replacements"], joint["splits"]), (1, 0))
        self.assertEqual(joint["timeline"]["totals"]["briefing"], 120)
        self.assertEqual(joint["timeline"]["totals"]["transfer"], 90)
        by_plan = {b["plan"]: set(b["workers"]) for b in joint["briefings"]}
        self.assertEqual(by_plan, {"J1": {"W1", "W2", "W3"}, "J2": {"W4"}})
        self.assertEqual(len(joint["briefings"]), 2)

    def test_q67_daily_successor_or_locked_work(self):
        raw = sample("impact")
        p = raw["impact_case"]
        first = dict(raw["events"][0], order="D", category="日修", priority="P2",
                     movable=True, latest_finish=660, change=False)
        second = dict(first, order="E", begin=540, finish=600, requires=["D"])
        p.update(extensions=[], events=[second, first])
        choice = self.cli("company", p)["adjust_daily"]
        self.assertTrue(choice["daily_network_verified"])
        changes = [x["after"] for x in choice["daily_changes"]]
        self.assertEqual([(x["order"], x["begin"], x["finish"]) for x in changes],
                         [("D", 540, 600), ("E", 600, 660)])
        second["locked"] = True
        guarded = self.cli("company", p, review=True)
        self.assertIsNone(guarded["adjust_daily"])
        self.assertIsNone(guarded["recommendation"])

    def test_q49_resources_sidecar_and_duplicate(self):
        p = sample("shared_resources")
        attachment = {k: p.pop(k) for k in ("resource_mode", "resources", "resource_bookings")}
        r = self.cli("unit", p, attachments={"resources": attachment})
        self.assertEqual(r["scope"], "unit")
        self.assertTrue(r["verified"] and r["resource_review"]["verified"])
        a, b = sorted(r["resource_review"]["allocations"], key=lambda item: item["begin"])
        self.assertEqual(a["resource"], b["resource"])
        self.assertGreaterEqual(a["begin"], 495)
        self.assertGreaterEqual(b["begin"] - a["finish"], 15)
        self.cli("unit", "shared_resources", attachments={"resources": attachment}, reject="已有共享设备")

    def test_q81_q82_q83_external_shift_requires_confirmation(self):
        files = dict(external="external_updated", previous="external_previous")
        original = self.cli("dispatch", "external_plan", attachments=files, review=True)
        self.assertFalse(original["verified"])
        self.assertEqual(original["status"], "review")
        revised = self.cli("company", "external_plan", attachments=files)
        changes = revised["external_changes"]
        self.assertTrue(changes["read_only"])
        self.assertFalse(changes["write_back"])
        self.assertEqual(changes["factory_status"], "待厂部确认")
        item, = changes["changed"]
        self.assertEqual((item["before"]["start"], item["after"]["start"]), (480, 780))
        statuses = item["after"]["source_status"]
        self.assertEqual(set(statuses), {"生产", "物流", "能介"})
        self.assertTrue(all(v["applied_version"] == 2 for v in statuses.values()))
        self.assertEqual(revised["exchange"]["periods"], [
            dict(plan="P01", trade="焊工", begin=810, finish=870, demand=1)])

    def test_q69_q70_q104_q112_defer_and_alternatives(self):
        r = self.cli("defer")
        self.assertEqual(r["status"], "simulation")
        self.assertEqual(r["excluded"], ["E"])
        self.assertEqual(r["affected"][0]["crew"], {"焊工": ["W3"]})
        self.assertTrue(r["result"]["verified"])
        self.assertEqual(set(r["result"]["selected"]), {"A", "B", "D"})
        # Only its successor's priority now protects A.
        modified = sample("defer")
        predecessor = next(o for p in modified["plans"] for o in p["orders"] if o["id"] == "A")
        predecessor["priority"] = "P2"
        self.cli("defer", dict(modified, defer=["A"]), reject="不能暂缓")
        pair = self.cli("alternatives", "dispatch")
        main, balanced = pair["primary"], pair["balanced"]
        self.assertTrue(main["verified"] and balanced["verified"])
        self.assertEqual(main["scope_counts"], balanced["scope_counts"])
        self.assertLessEqual(balanced["value"], main["value"] + pair["tolerance"])
        self.assertLessEqual(balanced["soft_score"], main["soft_score"])
        self.assertFalse(pair["optimality_proven"])

    def test_q100_executing_no_reschedule_or_overwrite(self):
        r = self.cli("dispatch", dict(sample("dispatch"), stage="executing", now=480), review=True)
        self.assertEqual(r["status"], "review")
        self.assertFalse(r["verified"])
        self.assertNotIn("rows", r)
        self.cli("dispatch", target=self.dest, reject="目录已存在")
        self.cli("dispatch", extra=("--fixed",), reject="专项")
        self.cli("rescue", extra=("--improve",), reject="专项")

    def test_q50_q51_q99_q112_hybrid_short_and_joint_exports(self):
        short = self.cli("hybrid", "T01填写示例.xlsx", extra=("--form", "short"), review=True)
        self.assertEqual(short["status"], "model_only")
        self.assertFalse(short["business_verified"])
        history = json.loads(gzip.decompress((self.dest / "history.json.gz").read_bytes()))
        self.assertTrue((self.dest / "主方案工序.csv").is_file())
        self.assertFalse((self.dest / "主方案人员时间轴.csv").exists())
        replay = self.cli("hybrid", "T01填写示例.xlsx", extra=("--strict", "--no-save"),
                          attachments={"history": history}, review=True)
        self.assertEqual((replay["history"], replay["status"]), ("replayed", "model_only"))
        self.assertFalse(replay["business_verified"])
        self.assertFalse((self.dest / "history.json.gz").exists())
        joint = self.cli("hybrid", "联合调度填写示例.xlsx",
                         extra=("--form", "joint", "--no-save", "--strict"))
        self.assertTrue(joint["business_verified"])
        self.assertFalse(joint["automatic_release"])
        self.assertFalse((self.dest / "history.json.gz").exists())
        for label, key in (("主方案", "primary"), ("平衡方案", "balanced")):
            choice = joint[key]
            orders = read_csv(self.dest / (label + "委托单.csv"))
            self.assertEqual({r["委托单"] for r in orders if r["已排入"] == "True"},
                             set(choice["selected"]))
            staff = read_csv(self.dest / (label + "人员时间轴.csv"))
            self.assertEqual({"交底", "转场", "施工"}, {r["类别"] for r in staff})
            demand = json.loads((self.dest / (label + "工种需求.json")).read_bytes())
            curves = json.loads((self.dest / (label + "人员曲线.json")).read_bytes())
            self.assertEqual(curves["totals"]["transfer"], choice["transfer"])
            minutes = sum((end - start) * count for role in demand.values()
                          for start, end, count in role["curve"])
            self.assertEqual(minutes, curves["totals"]["work"])
            self.assertEqual(len({x["人员"] for x in staff}), choice["people"])

    def test_q111_empty_books_cannot_claim_completion(self):
        for mode, template in (("hybrid", "定年修数据底表.xlsx"),
                               ("source", "现场回放采集表.xlsx"),
                               ("company", "联合调度数据底表.xlsx")):
            with self.subTest(mode=mode):
                self.cli(mode, template, reject="必须且只能填写一行")


if __name__ == "__main__":
    unittest.main()
