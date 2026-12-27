"""联排接口验收。HTTP 测试使用内存中的请求与响应，不占用外部端口。"""
import io
import json
import unittest
from unittest.mock import Mock, patch

import serve84 as api


def request(**changes):
    base = dict(scope="unit", seconds=3, reuse=True, edges=[], blocked=[])
    base.update(changes)
    return base


def post(path, payload, host=api.HOST, origin=api.URL):
    """Run the actual handler through its request parser on an in-memory socket."""
    sock = Mock()
    body = json.dumps(payload).encode()
    lines = [f"POST {path} HTTP/1.0", f"Host: {host}", f"Origin: {origin}",
             "Content-Type: application/json", f"Content-Length: {len(body)}", "", ""]
    sock.makefile.return_value = io.BytesIO("\r\n".join(lines).encode() + body)
    with patch.object(api.Handler, "log_message"):
        api.Handler(sock, ("127.0.0.1", 19000), None)
    raw = b"".join(c.args[0] for c in sock.sendall.call_args_list)
    head, body = raw.split(b"\r\n\r\n")
    return int(head.split()[1]), json.loads(body)


class ServiceTests(unittest.TestCase):
    def test_static_switch_only(self):
        with patch.object(api.build84, "DOC") as doc:
            doc.read_bytes.return_value = b"test;const live=false;end"
            self.assertEqual(api.page(), b"test;const live=true;end")
            doc.read_bytes.return_value = b"const live=false;const live=false;"
            with self.assertRaises(ValueError):
                api.page()

    def test_http_origin_host_limit_and_schema(self):
        self.assertEqual(post("/api/run", {}, origin="https://example.org")[0], 403)
        self.assertEqual(post("/api/run", {}, host="example.org")[0], 403)
        self.assertEqual(post("/other", {})[0], 404)
        self.assertEqual(post("/api/run", {})[0], 422)
        with api.GUARD:
            self.assertEqual(post("/api/support", {})[0], 409)

    def test_history_replayed_and_scope_rechecked(self):
        for key in ("unit", "local", "company"):
            with self.subTest(key=key):
                status, response = post("/api/run", request(scope=key))
                self.assertEqual(status, 200)
                self.assertEqual((response["status"], response["memory"]), ("feasible", "replayed"))
                answer = response["variant"]
                self.assertTrue(answer["executable"])
                self.assertEqual(answer["metrics"]["count"], 100)
                self.assertEqual(len(answer["byPlan"]), 4)
                if key != "company":
                    self.assertLessEqual(answer["metrics"]["loans"], 0 if key == "unit" else 2)

    def test_invalid_no_bypass_or_baseline_mutation(self):
        target = dict(worker="W001", begin=365, finish=420)
        edge = {"from": "酸轧-01", "end": "拆卸", "to": "镀锌-01", "start": "试验"}
        before = api.views84.load()
        with patch.object(api.joint84, "solve") as solver:
            for args in (dict(seconds=0), dict(scope="../company"), dict(seconds=61), dict(seconds=True),
                         dict(variant={}), dict(reuse=1), dict(blocked=[target]), dict(edges=[edge, edge]),
                         dict(blocked=[dict(target, worker="W999")]), dict(edges=[dict(edge, end="无工序")])):
                with self.subTest(**args), self.assertRaises(ValueError):
                    api.run(request(**args))
            solver.assert_not_called()
        self.assertEqual(before, api.views84.load())

    def test_rejected_history_cannot_reuse_now_blocked_employee(self):
        raw = api.views84.load()
        old = api._snapshot(raw, "unit")
        event = next(e for e in api.views84.check_joint(raw, old, "unit")["timeline"]["events"]
                     if e["kind"] == "work" and not e.get("locked"))
        unavailable = {k: event[k] for k in ("worker", "begin", "finish")}
        # Even a solver that ignores unavailability cannot bypass post-verification.
        with patch.object(api.joint84, "solve", return_value=dict(old, status="feasible")):
            with self.assertRaises(ValueError):
                api.run(request(blocked=[unavailable]))
        self.assertEqual(api.views84.load(), raw)

    def test_extra_edges_and_unknown_do_not_publish_partial_solution(self):
        cycle = {"from": "酸轧-01", "end": "试验", "to": "酸轧-01", "start": "拆卸"}
        result = api.run(request(edges=[cycle]))
        self.assertEqual(result["status"], "review")
        self.assertNotIn("variant", result)
        with patch.object(api.joint84, "solve", return_value=dict(status="unknown", rows=[{}])) as solve:
            result = api.run(request(reuse=False))
            self.assertNotIn("variant", result)
            self.assertIsNone(solve.call_args.kwargs["history"])

    def test_local_over_two_rejected(self):
        old = api._snapshot(api.views84.load(), "company")
        with patch.object(api.joint84, "solve", return_value=dict(old, status="feasible")):
            with self.assertRaisesRegex(ValueError, "两名|最多 2 人"):
                api.run(request(scope="local"))

    def test_support_fixed_and_historical(self):
        query = dict(plan="J2", company="检修二部", trade="钳工", grade=1,
                     begin=840, finish=870, count=3, source="")
        for key in ("fixed", "v81", "v82", "company"):
            status, result = post("/api/support", {"key": key, "request": query})
            self.assertEqual(status, 200)
            self.assertEqual(len(result["recommended"]) + result["shortage"], 3)
        with self.assertRaises(ValueError):
            api.support({"key": "isolated", "request": query})


if __name__ == "__main__":
    unittest.main()
