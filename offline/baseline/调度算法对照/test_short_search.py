import unittest
from unittest.mock import patch
from time import perf_counter
from bench import dataset,score,digest
from planner.memory_ga import clean
import short_search as search


class SearchTests(unittest.TestCase):
    def test_restarts_preserve_matching_genes_and_rows(self):
        data=clean(dataset("T01H"))
        genes_by_rows={}
        observed=[]
        counter=[0]
        orig_decode=search.MaskNetwork.decode
        orig_destroy=search.Space.destroy_repair
        def decode(net,g,locked):
            rows=orig_decode(net,g,locked)
            if rows is not None:genes_by_rows[id(rows)]=g
            counter[0]+=1
            return rows
        def checked(space,rows,g,op,how):
            self.assertIs(genes_by_rows[id(rows)],g)
            if counter[0]%51==0:observed.append(counter[0])
            return orig_destroy(space,rows,g,op,how)
        with patch.object(search.MaskNetwork,"decode",decode),patch.object(search.Space,"destroy_repair",checked),patch.object(search,"now",lambda:counter[0]):
            stats=search.run(data,"ALNS",113,155,lambda *a:None)
        self.assertEqual(observed,[51,102,153])
        self.assertEqual(stats["restart_best"],3)

    def test_short_methods_submit_valid_monotone_candidates(self):
        for method in ("TS","SA","ALNS","GA_ALNS","GA","SGS"):
            data=clean(dataset("T01H"))
            fingerprint=digest(data)
            rr=[]
            s=search.run(data,method,113,perf_counter()+.15,lambda rows,b,meta:rr.append((rows,b)))
            scores=[score(data,*r)["rank"] for r in rr]
            self.assertTrue(scores,method)
            self.assertTrue(all(x>y for x,y in zip(scores,scores[1:])))
            self.assertEqual(digest(data),fingerprint)
            self.assertGreater(s["attempts"],0)
            if method in ("GA_ALNS","ALNS"):self.assertGreater(s["repairs"],0)
            if method=="GA_ALNS":self.assertGreater(s["crossovers"],0)

    def test_overdue_cannot_submit(self):
        d=clean(dataset("T01H"))
        for m in ("ALNS","GA","SA","TS","SGS","GA_ALNS"):
            search.run(d,m,113,perf_counter()-1,lambda *args:self.fail(m))
