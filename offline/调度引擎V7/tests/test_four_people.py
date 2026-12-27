"""Fourth-round Q18 / Q77. Synthetic inputs, in-memory books, no business updates."""
from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
import unittest

from openpyxl import Workbook, load_workbook

from planner.fieldbook import read_team_periods, attach_team_periods, read_fieldbook, review
from planner.memory_ga import clean, solve, compare
from planner.rescue import recommend_rescue
from planner.rescue_feedback import replay_feedback
from planner.scoring import metrics
from planner.service import trial
from planner.source import prepare_source
from tools.experience_study import sample

ROOT = Path(__file__).resolve().parents[1]


def book(rows, *, embedded=False):
    if embedded:
        wb = load_workbook(ROOT/"data"/"现场回放填写示例.xlsx")
        tab = wb.create_sheet("历史班组")
    else:
        wb = Workbook()
        tab = wb.active
        tab.title = "历史班组"
    for i, row in enumerate([["人员号", "所属班组", "生效日期", "截止日期"], *rows],7):
        for j, value in enumerate(row,2):
            tab.cell(i,j,value)
    stream = BytesIO()
    wb.save(stream)
    wb.close()
    stream.seek(0)
    return stream


def example(name):
    return json.loads((ROOT/"examples"/(name+".json")).read_bytes())


class PeopleTests(unittest.TestCase):
    def test_q18_historical_sheet_and_fallback(self):
        raw = read_fieldbook(ROOT/"data"/"现场回放填写示例.xlsx")
        old = deepcopy(raw)
        prior = prepare_source(raw)["experience"]["team_review"]
        self.assertEqual(["W2"],prior["fallback_workers"])
        self.assertTrue(any("历史班组" in x for x in review(raw)["confirm"]))
        records = [["W2","甲","2026-05-01","2026-05-10"],["W2","乙","2026-05-10","2026-06-01"]]
        via_attachment = attach_team_periods(raw,read_team_periods(book(records)))
        via_workbook = read_fieldbook(book(records,embedded=True))
        self.assertEqual(old,raw)
        self.assertEqual(via_attachment,via_workbook)
        history = prepare_source(via_workbook)["experience"]
        self.assertTrue(history["team_review"]["verified"])
        self.assertEqual({"visits":1,"days":1},history["teams"]["甲"]["S1"])
        self.assertEqual({"visits":0,"days":1},history["teams"]["乙"]["S1"])
        self.assertEqual({"visits":1,"days":2},history["people"]["W2"]["S1"])

    def test_q18_history_rejects_unknown_overlapping_and_partial_dates(self):
        raw = example("source")
        row = ["W2","甲","2026-05-01","2026-05-10"]
        with self.assertRaisesRegex(ValueError,"重叠"):
            read_team_periods(book([row,row]))
        with self.assertRaisesRegex(ValueError,"关联"):
            attach_team_periods(raw,read_team_periods(book([["ghost",*row[1:]]])))
        with self.assertRaisesRegex(ValueError,"未覆盖"):
            prepare_source(attach_team_periods(raw,read_team_periods(book([row]))))
        with self.assertRaisesRegex(ValueError,"公式"):
            read_team_periods(book([["=1",*row[1:]]]))

    def test_q18_memory_matches_regular_and_replays(self):
        previous = None
        for dim, winner in {"personal_visits":"V","personal_days":"D","team_visits":"TV",
                            "team_days":"TD","cross_team":"L"}.items():
            raw = sample()
            raw["plan"].update(type="定修",experience_weights={dim:120})
            plan = prepare_source(raw)["plan"]
            untouched = deepcopy(plan)
            exact = trial(plan,engine="exact")["solutions"][0]
            result = solve(plan,evaluations=1)
            self.assertEqual(plan,untouched)
            self.assertEqual([winner],exact["rows"][0]["crew"]["焊"])
            self.assertEqual(exact["rows"][0]["crew"],result["rows"][0]["crew"])
            self.assertEqual(exact["cost"],result["score"]["cost"])
            self.assertEqual(metrics(plan,result["rows"]),result["score"])
            replay = solve(plan,evaluations=1,record=result["record"],replay_only=True)
            self.assertTrue(replay["memory"]["exact_reuse"])
            self.assertEqual(result["score"],replay["score"])
            if previous:
                changed = solve(plan,evaluations=1,record=previous,replay_only=True)
                self.assertFalse(changed["memory"]["exact_reuse"])
                paired = compare(plan,evaluations=2,record=previous)
                self.assertTrue(paired["verified"])
                self.assertEqual(exact["cost"],paired["score"]["cost"])
            previous = result["record"]

    def test_q18_direct_team_counts_and_bad_values(self):
        raw = sample()
        plan = prepare_source(raw)["plan"]
        plan["experience_weights"] = {"team_visits":120}
        for w in plan["workers"]:
            w.pop("team_history")
        direct = solve(plan,evaluations=1)
        self.assertEqual(["TV"],direct["rows"][0]["crew"]["焊"])
        self.assertEqual(metrics(plan,direct["rows"]),direct["score"])
        plan["workers"][0]["history_days"] = {"S": -1}
        with self.assertRaisesRegex(ValueError,"非负"):
            clean(plan)

    def test_q77_trial_contributions_and_hard_limits(self):
        data = example("rescue_trial")
        before = deepcopy(data)
        out = recommend_rescue(data)
        self.assertEqual(before,data)
        self.assertEqual(dict(grade=35,personal=30,team=15,crew_cohesion=10,main=10),
                         out["scoring"]["weights"])
        self.assertEqual(["A","C"],[r["worker"] for r in out["selected"]])
        self.assertEqual(168.75,out["scoring"]["team_score"])
        self.assertEqual(3,out["scoring"]["grade_maxima"]["焊工"])
        self.assertEqual(1,out["cooperation"]["same_team_pairs"])
        for entry in out["selected"]:
            self.assertAlmostEqual(entry["score"],sum(entry["components"].values()))
            self.assertEqual(10,entry["components"]["crew_cohesion"])
        self.assertTrue(any(r["worker"]=="D" and "证书" in str(r["reasons"]) for r in out["rejected"]))
        self.assertTrue(any(r["worker"]=="B" and not r["recommended"] for r in out["candidates"]))
        data["request"]["grades"]["钳工"] = [4,1]
        self.assertEqual(["A","B"],[r["worker"] for r in recommend_rescue(data)["selected"]])

    def test_q77_release_tier_overrides_cooperation(self):
        d = example("rescue_trial")
        d.update(rescue_weights={"crew_cohesion":10000},orders=[dict(id="P",priority="P2",scanned=False)],
                 events=[dict(worker="C",order="P",begin=540,finish=600)])
        r = recommend_rescue(d)
        self.assertEqual(["A","B"],[row["worker"] for row in r["selected"]])
        self.assertEqual([],r["release"])
        self.assertAlmostEqual(100,sum(r["scoring"]["weights"].values()))
        d["workers"][1]["available"] = []
        self.assertEqual(["P"],recommend_rescue(d)["release"])
        d["orders"][0]["lock_workers"] = True
        self.assertEqual({"钳工":1},recommend_rescue(d)["shortage"])

    def test_q77_feedback_replay_and_staleness(self):
        data = example("rescue_trial")
        feedback = example("rescue_feedback")
        checked = replay_feedback(data,feedback)
        self.assertEqual((1,1,0.5), (checked["accepted"],checked["rejected"],checked["acceptance_among_reviewed"]))
        self.assertEqual(checked,recommend_rescue(dict(data,feedback=feedback))["feedback_review"])
        self.assertEqual({"现场另有临时任务":1},checked["rejection_reasons"])
        self.assertFalse(checked["calibrated"])
        partial = dict(feedback,decisions=feedback["decisions"][:1])
        self.assertEqual(1,len(replay_feedback(data,partial)["pending"]))
        with self.assertRaisesRegex(ValueError,"编号"):
            replay_feedback(dict(data,now=481),feedback)
        for rows in ([dict(feedback["decisions"][0],worker="D")],
                     [dict(feedback["decisions"][1],reason=" ")],feedback["decisions"]*2):
            with self.assertRaises(ValueError):
                replay_feedback(data,dict(feedback,decisions=rows))

    def test_q77_source_days_and_legacy(self):
        data = sample()
        data["rescue"].update(rescue_profile="trial",rescue_metric="days")
        r = prepare_source(data)["rescue"]
        self.assertEqual("D",r["selected"][0]["worker"])
        self.assertEqual(5,r["selected"][0]["personal_evidence"])
        d = example("rescue_trial")
        d.pop("rescue_profile")
        self.assertEqual(recommend_rescue(d),recommend_rescue(dict(d,rescue_profile="legacy")))
        invalid = [{"rescue_profile":"typo"},{"rescue_profile":"trial","rescue_weights":{"grade":-1}},
                   {"rescue_profile":"trial","rescue_weights":{"same_team":10}},
                   {"rescue_profile":"trial","experience_weights":{"personal_visits":10}}]
        for options in invalid:
            self.assertEqual("invalid",recommend_rescue(dict(d,**options))["status"])
