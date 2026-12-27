"""Bounded miniature runs. No call to the 500- or 1,000-order benchmark."""
from copy import deepcopy
import json
from random import Random
import unittest
from unittest.mock import patch

import joint_search as js
from planner.dispatch import dispatch
from planner.multistart import _score


def example(name="dispatch"):
    return json.loads((js.boot.V7/"examples"/f"{name}.json").read_text(encoding="utf8"))


def scarce():
    def job(k,level):
        return dict(id=k,company="甲",standard="S"+k,equipment="阀",priority="P0",
                    steps=[dict(id="焊",start=1,end=2,crew={"焊工":1},minutes=60,
                                grades={"焊工":[level,1]})])
    return dict(tick=30,min_segment=60,rules=dict(max_work=600,rolling=780,rest=480,
                transfer=[15,30,60],handover=30,night=[[0,360],[1320,1440]]),
                workers=[dict(id="A",company="甲",normal=[[480,540]],trades={"焊工":3}),
                         dict(id="B",company="甲",normal=[[480,600]],trades={"焊工":1})],
                plans=[dict(plan="检修",unit="机组",plant="厂",begin=480,delivery=0,
                            restart=0,window=120,orders=[job("先报",1),job("高等级",3)])])


def pool():
    data = example()
    for p in data["plans"]:
        proto = p["orders"][-1]
        for i in range(3):
            oid = f"{p['plan']}-{i}"
            o = dict(deepcopy(proto),id=oid,standard="标准"+oid,briefing=0,
                     requires=[],priority="P1" if i==0 else "P2")
            o["steps"][0]["minutes"] = 30
            p["orders"].append(o)
    return data


def check_trial(source,trial):
    canonical = deepcopy(source)
    candidate = deepcopy(trial)
    assert candidate.pop("briefing_strategy")=="release"
    for record in (canonical,candidate):
        record.pop("weights",None)
        record.pop("briefing_strategy",None)
        for p in record["plans"]:
            p["orders"].sort(key=lambda o:o["id"])
    assert candidate==canonical


def bounded(data, method, seconds=9.5, seed=113):
    """Each real V7 decode advances the test clock by one. Only the timer is synthetic."""
    history,steps = [],[]
    def decode(trial,scope):
        check_trial(data,trial)
        steps.append(js._encode(trial))
        return dispatch(trial,scope)

    def receive(rows,briefings,meta):
        measured = _score(data,"time","company",rows,briefings)
        assert measured["rank"]==meta["rank"]
        assert len(steps)<seconds
        history.append(deepcopy(meta))

    with patch.object(js,"perf_counter",side_effect=lambda:float(len(steps))), \
         patch.object(js,"dispatch",side_effect=decode):
        stats=js.run(data,method,seed,seconds,receive)
    return stats,history,steps


class SeedTests(unittest.TestCase):
    def test_fixed_seed_order_independent_clones_and_failure_counts(self):
        data = scarce()
        before = deepcopy(data)
        seeds = list(js.seed_cases(data,seed=17))
        self.assertEqual(js.RULES,tuple(name for name,_ in seeds))
        for _,trial in seeds:
            check_trial(data,trial)
        seeds[0][1]["workers"].clear()
        self.assertEqual(2,len(seeds[1][1]["workers"]))
        stats = {}
        results = list(js.seed_solutions(data,17,js.perf_counter()+5,stats))
        self.assertEqual("grade_first",results[0][0])
        self.assertEqual(4,stats["attempts"])
        self.assertEqual(len(results),stats["valid"])
        self.assertGreater(stats["failures"]["unknown"],0)
        self.assertEqual(data,before)

    def test_every_method_starts_with_same_two_seeds_and_recovers(self):
        data = scarce()
        for method in js.METHODS:
            with self.subTest(method=method):
                stats,hist,steps = bounded(data,method,3.5)
                self.assertEqual(2,stats["seed_attempts"])
                self.assertEqual(1,stats["seed_valid"])
                self.assertEqual(["grade_first"],hist[0]["operators"])
                self.assertEqual(js._encode(data),steps[0])
                self.assertEqual(hist[0]["rank"],stats["seed_rank"])

    def test_terminal_order_pressure_respects_restart(self):
        data = example()
        raw = dispatch(data)
        result = _score(data,"time","company",raw["rows"],raw["briefings"])
        s = js._state(js._encode(data),result,data)
        for plan in data["plans"]:
            supported = {o["id"] for o in plan["orders"]}
            last = max((row for row in result["rows"] if row["order"] in supported),
                       key=lambda row:row["finish"])
            self.assertIn(last["order"],s.blocked)

    def test_public_t02_one_seed_revalidated(self):
        data = example("T02_joint")
        key,res = next(js.seed_solutions(data,113,js.perf_counter()+5))
        self.assertEqual("original",key)
        self.assertTrue(res["verified"])
        self.assertEqual(res["rank"],_score(data,"time","company",res["rows"],res["briefings"])["rank"])


class SearchTests(unittest.TestCase):
    def test_methods_actually_search_and_only_publish_strict_improvements(self):
        data = pool()
        initial = deepcopy(data)
        for method in js.METHODS:
            with self.subTest(method=method):
                stats,history,steps = bounded(data,method)
                self.assertEqual(initial,data)
                self.assertTrue(history)
                self.assertEqual(stats["best_rank"],history[-1]["rank"])
                self.assertTrue(all(a["rank"]>b["rank"] for a,b in zip(history,history[1:])))
                self.assertEqual(len(history),stats["improvements"])
                self.assertEqual(stats["attempts"],len(steps))
                self.assertEqual(stats["attempts"],stats["valid"]+sum(stats["failures"].values()))
                self.assertEqual(stats["seed_attempts"]+stats["search_attempts"],stats["attempts"])
                self.assertGreater(stats["search_attempts"],0)
                if method in ("GA","GA_ALNS"):
                    self.assertGreater(stats["crossovers"],0)
                if method in ("SA","TS"):
                    self.assertGreater(stats["neighbors"],0)
                if method in ("ALNS","GA_ALNS"):
                    self.assertGreater(stats["repairs"],0)
                    self.assertNotEqual({1.0},set(stats["weights"]["repair"].values()))
                if method=="SGS":
                    self.assertGreater(stats["operators"]["random_restart"],0)
                self.assertNotIn("rows",stats)
                json.dumps(stats,allow_nan=False)
                json.dumps(history,allow_nan=False)

    def test_fixed_seed_repeats_at_equal_decode_count(self):
        data = pool()
        for method in ("GA_ALNS","TS","SA"):
            a = bounded(data,method,6.5,seed=7)
            b = bounded(data,method,6.5,seed=7)
            self.assertEqual(a,b)
        self.assertNotEqual(bounded(data,"SA",6.5,seed=17)[2],bounded(data,"SA",6.5,seed=18)[2])

    def test_priority_queue_operators_keep_every_plan_intact(self):
        case = pool()
        rng = Random(3)
        hood = js._Neighborhood(case)
        a = js._encode(case)
        for _ in range(30):
            b = js._fresh(a,rng)
            x = js._crossover(a,b,rng)
            x,_ = js._move(x,rng)
            a,_ = hood.propose(x,frozenset(),rng)
            check_trial(case,js._materialize(case,a))
        with self.assertRaises(ValueError):
            js._materialize(case,js._Gene((a.queues[0][1:],a.queues[1])))

    def test_trial_tiebreak_does_not_change_real_weight_score(self):
        data = example()
        data["weights"] = {"unfamiliar":200,"secondary":7,"team":3}
        gene = js._Gene(js._encode(data).queues,3)
        trial = js._materialize(data,gene)
        stats = {}
        js._init_stats(stats)
        r = js._decode(data,trial,js.perf_counter()+5,stats)
        self.assertIsNotNone(r)
        original = _score(data,"time","company",r["rows"],r["briefings"])
        wrong = _score(trial,"time","company",r["rows"],r["briefings"])
        self.assertNotEqual(wrong["rank"],original["rank"])
        self.assertEqual(r["rank"],original["rank"])


class Guards(unittest.TestCase):
    def test_deadline_before_and_during_decode(self):
        for budget in (-1,.5):
            stats,history,steps = bounded(example(),"GA",budget)
            self.assertEqual([],history)
            self.assertEqual(1 if budget>0 else 0,len(steps))
            self.assertIsNone(stats["best_rank"])
            if steps:
                self.assertEqual({"deadline":1},stats["failures"])

    def test_reject_late_validation(self):
        data = example()
        clock = [0]
        def late(*args):
            r = _score(*args)
            clock[0]=2
            return r
        with patch.object(js,"perf_counter",side_effect=lambda:clock[0]),patch.object(js,"_score",side_effect=late):
            history = []
            stats = js.run(data,"ALNS",1,1,lambda *v:history.append(v))
        self.assertEqual([],history)
        self.assertEqual({"deadline":1},stats["failures"])

    def test_execution_and_locked_data_never_published(self):
        stats,history,steps = bounded(dict(example(),stage="executing"),"TS")
        self.assertEqual(([],[]),(history,steps))
        self.assertEqual("executing",stats["stop"])
        data = example()
        data["plans"][0]["orders"][0]["locked"] = True
        stats,history,_ = bounded(data,"GA_ALNS",5.5)
        self.assertEqual([],history)
        self.assertEqual(0,stats["valid"])

    def test_corrupt_result_cannot_pass(self):
        data = example()
        normal = dispatch(data)
        for error in ("false_metadata","illegal_interval","old_warning"):
            bad = deepcopy(normal)
            if error=="illegal_interval":
                bad["rows"][0]["finish"]+=30
            elif error=="false_metadata":
                bad["people"]+=1
            else:
                bad["timeline"]["warnings"].append("unknown location")
            with patch.object(js,"dispatch",return_value=bad):
                self.assertEqual([],list(js.seed_solutions(data,10,js.perf_counter()+5)))

    def test_invalid_method_or_unbounded_deadline(self):
        with self.assertRaises(ValueError):
            js.run(example(),"typo",0,1,None)
        with self.assertRaises(ValueError):
            js.run(example(),"GA",0,float("inf"),None)


if __name__=="__main__":
    unittest.main()
