from copy import deepcopy
import unittest
from tools.ga_oracle import OUT,enumerate_legal,placement
from tools.ga_study import read, sample
from planner.memory_ga import solve, clean, validate
from planner.reuse import retention_sets
from planner.rapid import MaskNetwork
from planner.polish import improve
from planner.scoring import rank


class Repair(unittest.TestCase):
    def test_scarcity_improves_priority(self):
        for seed in (71,122,183):
            obj=read(OUT/f"case-13-{seed}.json")
            r=solve(obj["plan"],seed=seed,record=obj["history"],evaluations=48,diversify=True,retain=True)
            self.assertEqual(r["score"]["p1"],1)
            self.assertEqual(r["score"]["p2"],1)
            self.assertEqual(rank(r["score"]),tuple(obj["truth"]["optimum"]))
            self.assertTrue(r["stable"]["verified"])
            self.assertFalse(validate(clean(obj["plan"]),r["stable"]["rows"]))

    def test_polish_only_uses_slack(self):
        j=read(OUT/"case-07-122.json")
        d=j["plan"]
        r=solve(d,seed=122,record=j["history"],evaluations=48,diversify=True,retain=True)
        old=deepcopy(r)
        y=improve(d,r)
        self.assertEqual(r,old)
        self.assertEqual(y["score"]["selected"],r["score"]["selected"])
        self.assertEqual(y["score"]["cost"],8)
        self.assertEqual(y["score"]["resume"],120)
        self.assertEqual(enumerate_legal(d)[placement(y["rows"])],rank(y["score"]))
        replay=solve(d,record=y["record"],replay_only=True)
        self.assertEqual(replay["status"],"revalidated")
        self.assertEqual(replay["score"],y["score"])

    def test_no_polish_on_incompatible_input(self):
        j=read(OUT/"case-07-122.json")
        r=solve(j["plan"],evaluations=4)
        with self.assertRaises(ValueError):
            improve(dict(j["plan"],unit="another"),r)

    def test_nested_pins_keep_required_ancestors(self):
        d=sample(150)
        net=MaskNetwork(clean(d))
        rows=solve(d,evaluations=1)["rows"]
        layers=retention_sets(net,rows)
        self.assertGreaterEqual(len(layers),3)
        for ids,locked in layers:
            self.assertEqual({r["order"] for r in locked},ids)
            self.assertTrue(all(net.ancestors[k]<=ids for k in ids))
        self.assertTrue(all(a[0]>b[0] for a,b in zip(layers,layers[1:])))

    def test_short_entry_rejects_unchecked_special_cases(self):
        d=deepcopy(read(OUT/"case-07-122.json")["plan"])
        with self.assertRaises(ValueError):
            solve(dict(d,experience_weights={}),evaluations=1)
        with self.assertRaises(ValueError):
            solve(dict(d,support_pool=[{"id":"new"}]),evaluations=1)
        d.pop("rules")
        with self.assertRaises(ValueError):
            solve(dict(d,window=1440),evaluations=1)
        d["workers"][0]["normal"]=[[30,50]]
        with self.assertRaises(ValueError):
            solve(d,evaluations=1)

    def test_empty_or_invalid_history_does_not_freeze(self):
        d=read(OUT/"case-07-122.json")["plan"]
        r=solve(d,record={},evaluations=16,diversify=True,retain=True)
        self.assertFalse(r["memory"]["used_for_search"])
        self.assertNotIn("stable",r)
        self.assertEqual(r["strategies"]["repairs"],0)
