"""API checks with isolated requests and an ephemeral loopback HTTP server."""
from copy import deepcopy
from graphlib import CycleError
from http.client import HTTPConnection
import json
from threading import Thread
import unittest
from unittest.mock import patch

import serve85 as api


def payload(**overrides):
    return {**dict(size=100, seconds=10, cap=None), **overrides}


def span(w='W001', a=420, b=480):
    return dict(worker=w, begin=a, finish=b)


EDGE = {'from':'精轧-03', 'end':'拆卸', 'to':'酸轧-12', 'start':'试验'}


class InputTests(unittest.TestCase):
    def test_three_sizes_seed_and_unmodified_response(self):
        for n, count, cap in ((100,180,None), (500,1000,0), (1000,2000,150)):
            answer = {'status':'unknown', 'trace':[{'seed':113}], 'options':[]}
            with self.subTest(n=n), patch.object(api, '_solve', return_value=answer) as solver:
                self.assertIs(api.run(payload(size=n, cap=cap, seconds=300)), answer)
                self.assertEqual(solver.call_args.kwargs, dict(seconds=300, seed=113, cap=cap, edges=[]))
                d, = solver.call_args.args
                self.assertEqual(len(d['workers']), count)
                self.assertEqual(sum(len(p['orders']) for p in d['plans']), n)

    def test_invalid_numbers_and_schema(self):
        cases = [None, {}, {'size':100,'seconds':10}, payload(rows=[]), payload(prices={}),
                 payload(seed=113), payload(seconds=False), payload(seconds=1.5),
                 payload(seconds=0), payload(seconds=301), payload(cap=-1), payload(cap=True),
                 payload(cap='1'), payload(cap=2.5), payload(size=500.0), payload(size=200)]
        with patch.object(api, '_solve') as solver:
            for request in cases:
                with self.subTest(request=request), self.assertRaises(ValueError):
                    api.run(request)
            solver.assert_not_called()

    def test_multiple_availability_entries_merged_without_mutation(self):
        original = api.allocator85.sample(100)
        frozen = deepcopy(original)
        unavailable = [span(),span(a=465,b=500),span(a=500,b=520),span(a=0,b=360),
                       span('W005',610,670),span('W005',660,680)]
        request = payload(blocked=unavailable, cap=0, edges=[EDGE])
        with patch.object(api.allocator85, 'sample', return_value=original), patch.object(api, '_solve') as solver:
            api.run(request)
            supplied = solver.call_args.args[0]
            self.assertEqual(solver.call_args.kwargs['edges'], [EDGE])
            self.assertIsNot(solver.call_args.kwargs['edges'], request['edges'])
            changed = {w['id']:w for w in supplied['workers']}
            self.assertEqual(changed['W001']['unavailable'], [[0,360],[420,520]])
            self.assertEqual(changed['W005']['unavailable'], [[600,680]])
            self.assertEqual(supplied['events'], original['events'])
            self.assertEqual(frozen,original)

    def test_donor_lock_rejection_atomic(self):
        with patch.object(api, '_solve') as solver:
            for n in api.SIZES:
                d = api.allocator85.sample(n)
                e = d['events'][0]
                off = span(e['worker'],e['finish']-1,e['finish']+1)
                with self.subTest(n=n), self.assertRaisesRegex(ValueError, '日修'):
                    api.run(payload(size=n,blocked=[span(e['worker'],0,30),off]))
            solver.assert_not_called()

    def test_bad_ranges_and_ids(self):
        with patch.object(api, '_solve') as solver:
            for blocked in [None, [span('missing')], [span(a=0.1)], [span(a=-1)], [span(a=False)],
                            [span(b=1441)], [span(a=800,b=800)], [{}], [span()]*5001]:
                with self.assertRaises(ValueError):
                    api.run(payload(blocked=blocked))
            solver.assert_not_called()

    def test_edges_and_cycles(self):
        with patch.object(api, '_solve', side_effect=CycleError('cycle')) as solver:
            for bad in [None,[EDGE,EDGE],[dict(EDGE,end='未知')],[{}],[EDGE]*1001,
                        [dict(EDGE,to=EDGE['from'],start=EDGE['end'])]]:
                with self.assertRaises(ValueError):
                    api.run(payload(edges=bad))
            solver.assert_not_called()
            with self.assertRaisesRegex(ValueError, '循环'):
                api.run(payload(edges=[EDGE]))

    def test_real_engine_smoke(self):
        r=api.run(payload(seconds=1,cap=0))
        self.assertIn(r['status'],('unknown','feasible'))
        self.assertEqual((r['orders'], r['limit'], r['seed']), (100,0,113))
        self.assertEqual(r['status']=='feasible', bool(r['options']))
        self.assertTrue(all(x['m']['loans']==0 for x in r['options']))
        json.dumps(r,allow_nan=False)


class HttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = api.LocalServer(('127.0.0.1',0),api.Handler)
        cls.thread = Thread(target=cls.server.serve_forever, kwargs={'poll_interval':.03},daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def request(self,path='/solve',method='POST',data=None,**changes):
        headers={'Content-Type':'application/json; charset=utf-8','Host':api.HOST,'Origin':api.URL}
        headers.update(changes)
        raw = data if isinstance(data,bytes) else json.dumps(data if data is not None else payload()).encode()
        conn=HTTPConnection(*self.server.server_address,timeout=8)
        try:
            with patch.object(api.Handler,'log_message'):
                conn.request(method,path,None if method=='GET' else raw,headers)
                resp=conn.getresponse()
                body=resp.read()
                result=json.loads(body) if resp.headers.get_content_type()=='application/json' else body
                return resp.status,result,resp.headers
        finally:
            conn.close()

    def test_page_is_original_bytes_and_only_public_resources(self):
        sample='<html>检修</html>'.encode()
        with patch.object(api,'page',return_value=sample):
            status,body,h=self.request('/','GET')
            self.assertEqual((status,body), (200,sample))
            self.assertIn("connect-src 'self'",h['Content-Security-Policy'])
            self.assertEqual(h['Cache-Control'],'no-store')
        self.assertEqual(self.request('/health','GET')[:2],(200,api.HEALTH))
        self.assertEqual(self.request('/serve85.py','GET')[0],404)
        self.assertEqual(self.request('/solve','GET')[0],404)
        self.assertEqual(self.request('/','GET',Host='bad.example')[0],403)
        with self.assertRaises(ValueError):
            api.LocalServer(('0.0.0.0',0),api.Handler)

    def test_solver_output_and_batch_errors(self):
        ok={'version':'8.5','status':'feasible','options':[{'id':'实测'}]}
        with patch.object(api,'_solve',return_value=ok) as solver:
            self.assertEqual(self.request(data=payload(edges=[EDGE],blocked=[span()]))[:2],(200,ok))
            status,body,_ = self.request(data=payload(blocked=[span(a=360,b=420)]))
            self.assertEqual((status,body['status']),(422,'review'))
            self.assertIn('日修',body['message'])
            solver.assert_called_once()

    @staticmethod
    def example():
        import views84
        r=views84.read(views84.HOME/'evidence/company.json.gz')
        return {k:r[k] for k in ('rows','briefings')}

    def test_view_returns_rechecked_variants(self):
        sol=self.example()
        before=deepcopy(sol)
        status,body,_=self.request('/view',data={'size':100,'options':[sol,sol]})
        self.assertEqual(status,200)
        self.assertEqual(len(body['variants']),2)
        for x in body['variants']:
            self.assertTrue(x['executable'])
            self.assertEqual((x['metrics']['count'],x['metrics']['work']),(100,23640))
        self.assertEqual(sol,before)
        self.assertEqual(self.request('/view',**{'Content-Length':str(api.MAX_VIEW_BYTES+1)})[0],413)

    def test_view_rejects_false_counts_invalid_members_and_duplicates(self):
        sol=self.example()
        base=dict(size=100,options=[sol])
        row=next(r for r in sol['rows'] if r['crew'])
        role=next(iter(row['crew']))
        cases=[dict(base,options=[]),dict(base,options=[sol]*3),dict(base,fields={}),
               dict(base,options=[dict(sol,rows=sol['rows'][:-1])]),
               dict(base,options=[dict(sol,rows=sol['rows']*5)]),
               dict(base,options=[dict(sol,briefings=sol['briefings'][1:])]),
               dict(base,options=[dict(sol,metrics={'count':100})]),
               dict(base,edges=[EDGE,EDGE])]
        for body in cases:
            with self.assertRaises(ValueError):
                api.view(body)
        row['crew'][role][0]='W-unknown'
        with self.assertRaises(ValueError):
            api.view(base)

    def test_view_rechecks_active_edges_and_blocked_intervals(self):
        sol=self.example()
        early=min(sol['rows'],key=lambda r:r['begin'])
        late=max(sol['rows'],key=lambda r:r['finish'])
        edge={'from':late['order'],'end':late['step'],'to':early['order'],'start':early['step']}
        with self.assertRaisesRegex(ValueError,'搭接'):
            api.view(dict(size=100,options=[sol],edges=[edge]))
        event=next(r for r in sol['rows'] if r['crew'])
        worker=next(iter(event['crew'].values()))[0]
        with self.assertRaises(ValueError):
            api.view(dict(size=100,options=[sol],blocked=[span(worker,event['begin'],event['finish'])]))
        status,body,_=self.request('/view',data=dict(size=100,options=[sol],blocked=[span(a=370,b=410)]))
        self.assertEqual((status,body['status']),(422,'review'))
        self.assertIn('日修',body['message'])

    def test_reject_cross_origin_or_forged_request(self):
        with patch.object(api,'_solve') as solver:
            for h in [{'Origin':'null'}, {'Origin':'http://example.invalid'}, {'Host':'localhost'},
                      {'Content-Type':'text/plain'},{'Content-Encoding':'gzip'},{'Transfer-Encoding':'chunked'}]:
                with self.subTest(h=h):
                    self.assertEqual(self.request(**h)[0],403)
            self.assertEqual(self.request('/api/run')[0],404)
            solver.assert_not_called()

    def test_request_validation_and_concurrency_recovery(self):
        with patch.object(api,'_solve',return_value={'status':'unknown'}) as solver:
            self.assertEqual(self.request(**{'Content-Length':str(api.MAX_BYTES+1)})[0],413)
            for bad in [b'[]', b'{', b'{"size":100,"seconds":1,"cap":0,"cap":1}']:
                self.assertEqual(self.request(data=bad)[0],422)
            with api.GUARD:
                self.assertEqual(self.request()[0],409)
            solver.assert_not_called()
            self.assertEqual(self.request()[:2],(200,{'status':'unknown'}))


if __name__=='__main__':
    unittest.main()
