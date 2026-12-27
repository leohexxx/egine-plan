"""本机回环模拟，只收合成约束，既不转发也不写入业务系统。"""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path

from planner.external import ExternalHistory, audit_external, load_external


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_json(self, code, payload):
        data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/constraints":
            self.send_json(200, self.server.ledger.snapshot()["payload"])
        elif self.path == "/snapshot":
            self.send_json(200, self.server.ledger.snapshot())
        elif self.path == "/history":
            self.send_json(200, self.server.ledger.history())
        else:
            self.send_json(404, {"error":"未知路径"})

    def do_POST(self):
        if self.path not in ("/audit", "/exchange", "/updates"):
            return self.send_json(404, {"error":"未知路径"})
        if self.headers.get_content_type() != "application/json":
            return self.send_json(415, {"error":"仅接收 JSON"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 2_000_000:
                return self.send_json(413, {"error":"载荷长度不在允许范围"})
            self.connection.settimeout(4)
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError("缺少对象")
            if self.path == "/updates":
                outcome = self.server.ledger.update(data.get("payload"),data.get("expected_revision"))
                return self.send_json(200 if outcome["accepted"] else
                                      400 if outcome["status"]=="invalid" else 409, outcome)
            if self.path == "/audit":
                if not isinstance(data.get("plans"), list) or not data["plans"]:
                    raise ValueError("缺计划清单")
                current = self.server.ledger.snapshot()["payload"]
                if "external" in data:
                    data["external_before"] = current
                else:
                    data["external"] = current
                    data.pop("external_before",None)
                report = audit_external(data)
                return self.send_json(200, report)
            if data.get("kind") != "maintenance_exchange" or not isinstance(data.get("plans"), list):
                raise ValueError("缺少检修测算")
            self.send_json(200, dict(received=len(data["plans"]), write_back=False, factory_status="待厂部确认"))
        except (ValueError, TypeError, TimeoutError, RecursionError):
            self.send_json(400, {"error":"请求格式错误"})


def make_server(payload):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.ledger = ExternalHistory(payload)
    return server


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="仅供合成数据回环联调，按 Ctrl+C 结束")
    parser.add_argument("--input", type=Path, default=Path(__file__).resolve().parents[1]/"examples"/"external.json")
    args = parser.parse_args()
    with make_server(load_external(args.input)) as service:
        print(f"http://127.0.0.1:{service.server_port}", flush=True)
        try:
            service.serve_forever()
        except KeyboardInterrupt:
            pass
