from copy import deepcopy
from time import perf_counter
import unittest
import v81base
from hybrid import context,score
from tail81 import polish,_proposals,_shift
from test_joint_hybrid import pair,witness


class TailTests(unittest.TestCase):
    def setUp(self):
        self.d = context(pair())
        self.plan = self.d["plans"][0]

    def apply(self, rows):
        d=self.d
        old=score(d,rows,[])
        before=deepcopy((d,old))
        offers=[]
        def emit(rows,briefings,meta):
            self.assertEqual(meta["phase"],"tail")
            x=score(d,rows,briefings)
            self.assertLess(x["rank"], (offers[-1] if offers else old)["rank"])
            self.assertEqual(x["selected"],old["selected"])
            offers.append(x)
            return True
        stats=polish(d,old,perf_counter()+2,emit)
        self.assertEqual(before,(d,old))
        self.assertEqual(stats["improvements"],len(offers))
        return stats,offers

    def test_tied_orders_are_advanced_together(self):
        rows=witness(540)
        rows[1].update(begin=540,finish=600)
        stats,offers=self.apply(rows)
        self.assertEqual(stats["saved_minutes"],60)
        self.assertEqual(stats["moves"][0]["tied"],2)
        self.assertEqual(offers[-1]["finish"],60)

    def test_binding_predecessor_moves_with_successor(self):
        self.plan["orders"][1]["requires"]=[dict(at=1,order="J001",node=2)]
        stats,offers=self.apply(witness(510))
        self.assertEqual(stats["saved_minutes"],30)
        self.assertEqual(stats["moves"][0]["orders"],2)
        self.assertEqual(offers[-1]["rows"],witness(480))

    def test_split_segments_move_by_exactly_same_amount(self):
        rows=witness(510)
        rows[1]["finish"]-=30
        rows.append(dict(rows[1],begin=600,finish=630))
        candidates=_proposals(self.d,rows)
        shifted=_shift(rows,candidates[0][-1],self.d["tick"])
        self.assertEqual([r["begin"] for r in shifted],[510,540,570])
        self.assertEqual([r["finish"] for r in shifted],[570,570,600])

    def test_not_available_before_start(self):
        w=self.d["workers"][1]
        w.update(unavailable=[[480,540]])
        stats,offers=self.apply(witness())
        self.assertFalse(offers)
        self.assertEqual(stats["rejected"],1)

    def test_deadline_lock_and_callback_veto(self):
        q=score(self.d,witness(),[])
        before=deepcopy(q)
        for d,end in [(self.d,perf_counter()-1),(dict(self.d,stage="issued"),perf_counter()+2)]:
            self.assertEqual(polish(d,q,end,self.fail)["attempts"],0)
        veto=polish(self.d,q,perf_counter()+2,lambda *_: False)
        self.assertEqual(veto["improvements"],0)
        self.assertEqual(veto["rejected"],1)
        self.assertEqual(q,before)


if __name__=="__main__":unittest.main()
