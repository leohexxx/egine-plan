from unittest import TestCase
from pathlib import Path
from tools.full_review import hours_case, verify, inventory, ROOT
from tools.scale_probe import generate, CASES
from planner.inputs import normalize
from planner.scoring import metrics
from planner.fieldbook import read_fieldbook
from planner.source import prepare_source

class FullReview(TestCase):
    def test_q113_hours_controls_and_roster(self):
        for spec in CASES:
            case=hours_case(spec[0])
            _,witness=generate(*spec)
            candidate=dict(rows=witness,score=metrics(normalize(case),witness))
            report=verify(case,candidate)
            self.assertEqual(report["required"],45 if spec[0]=="T03" else 120)
            self.assertEqual(report["workers"],spec[2])
            self.assertEqual(report["totals"]["overtime"],0)
            case["rules"]["max_work"]=1
            with self.assertRaises(ValueError):
                verify(case,candidate)

    def test_q113_manifest_and_acceptance(self):
        from tools.acceptance import question_index
        from tools.coverage_map import EVIDENCE
        files=inventory(ROOT)
        self.assertIn("tools/full_review.py",files)
        self.assertEqual(116,len(question_index()))
        for n in range(1,8):
            key=f"T0{n}"
            self.assertTrue(any(key in p for p in files) or key in (ROOT/"tools/extended_cases.py").read_text("utf8"))
        for k in "11 18 67 68 77 83 87 113".split():
            self.assertIn(EVIDENCE[k][0],files)
            self.assertTrue(EVIDENCE[k][1])

    def test_q18_updated_workbook(self):
        with_history=read_fieldbook(ROOT/"data/现场回放填写示例含历史班组.xlsx")
        current=prepare_source(with_history)["experience"]["teams"]
        self.assertEqual(current["甲"]["S1"],dict(visits=0,days=1))
        self.assertEqual(current["乙"]["S1"],dict(visits=1,days=1))
        old=prepare_source(read_fieldbook(ROOT/"data/现场回放填写示例.xlsx"))
        self.assertEqual(old["experience"]["teams"]["甲"]["S1"]["visits"],1)
