"""已确认的日修调整口径，使用与原联合用例相同的分钟轴。"""
from copy import deepcopy
from unittest import TestCase
from planner.coordination import compare_units
from test_joint_policy import daily, scenario, worker, machine

def chain():
    return scenario(events=[
        daily(order="D",priority="P2",change=False),
        daily(order="E",priority="P2",begin=540,finish=600,requires=[{"order":"D"}],change=False)])

class DailyNetwork(TestCase):
    def test_q67_p2_chain_after_adjustment(self):
        case=chain()
        case["events"].reverse()
        before=deepcopy(case)
        report=compare_units(case)
        self.assertEqual(case,before)
        self.assertEqual("协调日修",report["recommendation"])
        changes=report["adjust_daily"]["daily_changes"]
        self.assertEqual([("D",540,600),("E",600,660)],
                         [(v["after"]["order"],v["after"]["begin"],v["after"]["finish"]) for v in changes])
        self.assertTrue(report["adjust_daily"]["daily_network_verified"])

    def test_q67_fixed_successor_and_unresolvable_links(self):
        for flags in [dict(movable=False),dict(latest_finish=659),dict(locked=True),
                      dict(requires=["missing"]),dict(requires=["E"]),dict(priority="P0")]:
            case=chain()
            case["events"][1].update(flags)
            self.assertIsNone(compare_units(case)["adjust_daily"],flags)
        case=chain()
        case["events"][0]["requires"]=["E"]
        self.assertIsNone(compare_units(case)["recommendation"])

    def test_q67_daily_parallel_join_all_predecessors(self):
        case=chain()
        case["workers"].append(worker("B"))
        case["events"].extend([daily(order="D",worker="B",priority="P2",change=False),
                                daily(order="F",worker="B",begin=540,finish=570,change=False)])
        case["events"][1].update(begin=570,finish=630,requires=["D","F"],latest_finish=690)
        changes=compare_units(case)["adjust_daily"]["daily_changes"]
        ends=[p["after"]["finish"] for p in changes if p["after"]["order"] in ("D","F")]
        self.assertEqual(len(ends),3)
        self.assertEqual(max(ends),next(p["after"]["begin"] for p in changes if p["after"]["order"]=="E"))

    def test_q67_explicit_step_sequence_only(self):
        case=chain()
        a,b=case["events"]
        a.update(order="D",step="拆",daily_sequence=1)
        b.update(order="D",step="装",daily_sequence=2,requires=[])
        pairs=compare_units(case)["adjust_daily"]["daily_changes"]
        self.assertEqual(["拆","装"],[p["after"]["step"] for p in pairs])
        self.assertLessEqual(pairs[0]["after"]["finish"],pairs[1]["after"]["begin"])
        for value in (None,1,False):
            b["daily_sequence"]=value
            self.assertIsNone(compare_units(case)["adjust_daily"])

    def test_q67_started_chain_keeps_actual_and_handover_flags(self):
        case=scenario(now=540, plans=[machine(begin=540)],events=[
            daily(order="D",started=True,scanned=True,finish=600,remaining=60,change=False),
            daily(order="E",begin=600,finish=660,requires=["D"],latest_finish=720)])
        plan=compare_units(case)["adjust_daily"]
        self.assertTrue(plan["management_required"])
        self.assertEqual([480,540],plan["daily_changes"][0]["preserved"])
        self.assertEqual(660,plan["daily_changes"][1]["after"]["begin"])
        case["events"][0]["remaining"]=None
        self.assertIsNone(compare_units(case)["adjust_daily"])
