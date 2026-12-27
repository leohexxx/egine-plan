"""Acceptance for the genetic restart path, including actual file I/O."""
import json
from copy import deepcopy
import contextlib
from io import StringIO
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import unittest
from planner.memory_ga import solve,save_record,load_record,digest,validate,clean
from planner.rapid import MaskNetwork
from planner.heuristics import _Network
from planner.scoring import rank,metrics
from planner.verify import check_schedule
from tools.generate_cases import make_case
from run import main,EXAMPLES,read


class GeneticTests(unittest.TestCase):
    def setUp(self):
        self.data=read(EXAMPLES/"memory.json")
        self.next=read(EXAMPLES/"memory_next.json")
        self.train=solve(self.data,seed=125,evaluations=32)
        self.record=deepcopy(self.train["record"])

    def test_same_snapshot_revalidates_without_decoding(self):
        r=solve(self.data,record=self.record,replay_only=True)
        self.assertTrue(r["memory"]["hit"] and r["memory"]["exact_reuse"])
        self.assertEqual(0,r["attempts"])
        self.assertEqual(1,r["checks"])
        self.assertEqual(r["score"],self.train["score"])
        self.assertFalse(validate(self.data,r["rows"]))

    def test_q99_renumber_partial_and_genetic_search(self):
        orig=deepcopy(self.next)
        r=solve(self.next,record=self.record,seed=5,evaluations=45,replay_only=True)
        self.assertFalse(r["memory"]["hit"])
        self.assertTrue(0<r["memory"]["matched"]<6)
        self.assertTrue(0<r["memory"]["pinned"]<6)
        self.assertEqual(r["crossovers"],21)
        self.assertEqual(r["attempts"],45)
        self.assertTrue(r["verified"])
        self.assertTrue(all(row["order"].startswith("N") for row in r["rows"]))
        self.assertFalse(validate(self.next,r["rows"]))
        self.assertEqual(self.next,orig)
        self.assertEqual(self.record,self.train["record"])

    def test_stale_role_and_changed_staff(self):
        # Removing a required trade must invalidate every previous assignment to it.
        for p in self.data["workers"]:
            p["trades"].pop("焊工",None)
        r=solve(self.data,record=self.record,replay_only=True,evaluations=12)
        self.assertEqual("unknown",r["status"])
        self.assertNotIn("record",r)
        self.assertFalse(r["verified"])

    def test_changed_version_and_dependency(self):
        for k in ("version","dependency","minutes","mutex"):
            d=deepcopy(self.data)
            if k=="version":
                d["orders"][0]["version"]="new"
            elif k=="dependency":
                d["orders"][0]["requires"][0]["node"]=4
            elif k=="minutes":
                d["orders"][0]["steps"][0]["minutes"]+=30
            else:
                d["mutex"]=[]
            r=solve(d,record=self.record,evaluations=8)
            self.assertFalse(r["memory"]["hit"])
            self.assertLess(r["memory"]["matched"],6)

    def test_corrupt_and_different_scope_cold_fallback(self):
        for rec in (dict(self.record,version="other"),dict(self.record,rows=[]),{}):
            self.assertFalse(solve(self.data,record=rec,evaluations=3)["memory"]["used_for_search"])
        for k in ("unit","type","plant"):
            r=solve(dict(self.data,**{k:"another"}),record=self.record,evaluations=3)
            self.assertEqual(0,r["memory"]["matched"])

    def test_exact_reuse_rejects_malformed_but_resigned_assignments(self):
        rec=deepcopy(self.record)
        rec["rows"][0]["finish"]+=1000
        rec["checksum"]=digest({k:v for k,v in rec.items() if k!="checksum"})
        r=solve(self.data,record=rec,evaluations=8,replay_only=True)
        self.assertFalse(r["memory"]["exact_reuse"])
        self.assertTrue(r["attempts"]>0)
        self.assertFalse(validate(self.data,r["rows"]))

    def test_hours_rejection_and_invalid_data(self):
        d=deepcopy(self.data)
        d["rules"]["max_work"]=10
        r=solve(d,record=self.record,replay_only=True,evaluations=4)
        self.assertFalse(r["verified"])
        self.assertNotIn("rows",r)
        self.assertIn("last_rejection",r)
        with self.assertRaises(ValueError):
            solve(read(EXAMPLES/"T01_invalid.json"))
        with self.assertRaises(ValueError):
            solve(dict(self.data,stage="executing"))

    def test_temporary_not_inherited(self):
        r=solve(dict(self.data,patches=[{"test":1}]),record=self.record,evaluations=4)
        self.assertIsNone(r.get("record"))
        self.assertEqual(0,r["memory"]["matched"])

    def test_timeout_does_not_prove_infeasible(self):
        r=solve(self.data,seconds=1e-10)
        self.assertEqual("unknown",r["status"])
        self.assertFalse(r["optimality_proven"])

    def test_bitset_decoding_against_original(self):
        for i in range(12):
            d=clean(make_case(i,6))
            net=MaskNetwork(d)
            rng=Random(i+210)
            for _ in range(4):
                common=[rng.random() for i in range(net.tail)]
                ref=_Network(d).decode(common+[0]*len(net.workers))[1]
                fast=net.decode(common+[0]*len(net.orders))
                self.assertEqual(ref,fast)
                if fast is not None:
                    self.assertFalse(check_schedule(d,fast))

    def test_determinism_and_best_so_far(self):
        first=solve(self.data,evaluations=8,seed=125)
        repeat=solve(self.data,evaluations=32,seed=125)
        self.assertEqual(repeat["rows"],self.train["rows"])
        self.assertLessEqual(rank(self.train["score"]),rank(first["score"]))

    def test_sample_files_real_restart(self):
        with TemporaryDirectory() as d,contextlib.redirect_stdout(StringIO()):
            args=["--mode","memory","--out",d,"--evaluations","30"]
            self.assertEqual(0,main(args))
            rec=Path(d)/"memory-memory.record.json"
            self.assertTrue(load_record(rec))
            args+=["--memory-in",str(rec),"--replay"]
            self.assertEqual(0,main([str(EXAMPLES/"memory_next.json"),*args]))
            result=read(Path(d)/"memory_next-memory.json")
            self.assertTrue(result["memory"]["used_for_search"])
            self.assertEqual("feasible",result["status"])
            self.assertFalse(result["source"]["write_back"])
