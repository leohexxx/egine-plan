"""V8.4 本机联排与试借服务。不写入归档，不执行客户端传入的班表。"""
from copy import deepcopy
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import socket
import sys
from threading import Lock
from time import perf_counter
import traceback
from urllib.request import build_opener, ProxyHandler
import webbrowser

import build84
import joint84
import support84
import views84


HERE = Path(__file__).resolve().parent
ADDRESS = ("127.0.0.1", 18744)
HOST = "%s:%d" % ADDRESS
URL = "http://" + HOST
BUILD = hashlib.sha256(b"".join((HERE / file).read_bytes() for file in (
    "serve84.py", "joint84.py", "support84.py", "views84.py", "build84.py"))).hexdigest()[:16]
HEALTH = {"service": "V84-J100K", "build": BUILD, "ok": True}
GUARD = Lock()
SCOPES = ("unit", "local", "company")


def page():
    """Use the packaged page. The sole runtime switch enables loopback API calls."""
    blob = build84.DOC.read_bytes()
    if blob.count(b"const live=false;") != 1:
        raise ValueError("联动页面未就绪，请先检查 V8.4 的 HTML 文件。")
    return blob.replace(b"const live=false;", b"const live=true;")


def _snapshot(data, key):
    if key in ("v81", "v82"):
        return views84.history()[key]
    if key not in (*SCOPES, "fixed"):
        raise ValueError("请选择一套可执行的四机组基线")
    sol = views84.read(build84.E / (key + ".json.gz"))
    if sol.get("source") != views84.stamp(data):
        raise ValueError("归档班表与原输入不一致")
    return sol


def support(payload):
    if not isinstance(payload, dict) or set(payload) != {"key", "request"}:
        raise ValueError("试借需提供原方案及岗位需求")
    data = views84.load()
    return support84.query(data, _snapshot(data, payload["key"]), payload["request"])


def _changes(data, edges, blocked):
    if not isinstance(edges, list) or len(edges) > 1000:
        raise ValueError("额外搭接应为不超过 1000 项的列表")
    jobs = {(o["id"], s["id"]) for p in data["plans"] for o in p["orders"] for s in o["steps"]}
    seen = set()
    for row in edges:
        if (not isinstance(row, dict) or set(row) != {"from", "end", "to", "start"}
                or not all(isinstance(v, str) for v in row.values())):
            raise ValueError("搭接必须填写前置单号、结束工序、后置单号、开始工序")
        a, b = (row["from"], row["end"]), (row["to"], row["start"])
        if a not in jobs or b not in jobs or a == b or (a, b) in seen:
            raise ValueError("额外搭接中有未知端点、自依赖或重复关系")
        seen.add((a, b))
    if not isinstance(blocked, list) or len(blocked) > 1000:
        raise ValueError("人员不可用时段应为不超过 1000 项的列表")
    workers = {w["id"]: w for w in data["workers"]}
    for row in blocked:
        if not isinstance(row, dict) or set(row) != {"worker", "begin", "finish"}:
            raise ValueError("不可用时段需有人员编号、开始及结束分钟")
        w, a, b = row["worker"], row["begin"], row["finish"]
        if not isinstance(w, str) or w not in workers:
            raise ValueError("人员编号不在本次名册")
        if not (type(a) is type(b) is int and 0 <= a < b <= 1440):
            raise ValueError("不可用时段需在样例当日 00:00 至次日 00:00 内，且结束晚于开始")
        for e in data["events"]:
            if e["worker"] == w and e["begin"] < b and a < e["finish"]:
                raise ValueError(f"{w} 不可用时间与锁定任务 {e['order']} 重叠，请先核对日修安排。")
        workers[w].setdefault("unavailable", []).append([a, b])


def run(payload):
    started = perf_counter()
    if not isinstance(payload, dict) or set(payload) != {"scope", "seconds", "reuse", "edges", "blocked"}:
        raise ValueError("请提供调度范围、时间预算、历史复用、搭接和不可用时段")
    scope, seconds, reuse = payload["scope"], payload["seconds"], payload["reuse"]
    if scope not in SCOPES or type(reuse) is not bool:
        raise ValueError("调度范围或历史复用开关无效")
    if type(seconds) is not int or not 1 <= seconds <= 60:
        raise ValueError("时间预算应为 1 至 60 秒的整数")
    source = views84.load()
    history = _snapshot(source, scope) if reuse else None
    data = deepcopy(source)
    edges = payload["edges"]
    _changes(data, edges, payload["blocked"])
    # Independent copies prevent candidate-side mutation from changing the acceptance input.
    sol = joint84.solve(deepcopy(data), scope, seconds=seconds, seed=113, history=history,
                        edges=deepcopy(edges))
    response = {"status": sol["status"], "message": sol.get("message", ""),
                "memory": sol.get("memory", "cold")}
    if sol["status"] == "feasible":
        variant = views84.compute(views84.fixture(data), views84.convert(data, sol, scope, edges), scope)
        if not variant["executable"]:
            raise ValueError("复核仍有冲突或缺口，已保留原方案。")
        if scope == "local" and variant["metrics"]["loans"] > 2:
            raise ValueError("少借调方案超过两名外借人员。")
        response["variant"] = variant
    response["elapsed"] = round(perf_counter() - started, 4)
    return response


class Handler(BaseHTTPRequestHandler):
    server_version = "Joint/8.4"

    def reply(self, status, data):
        html = isinstance(data, bytes)
        body = data if html else json.dumps(data, ensure_ascii=False, allow_nan=False,
                                           separators=(",", ":")).encode()
        self.send_response(status)
        self.send_header("Content-Type", ("text/html" if html else "application/json") + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; "
                         "style-src 'unsafe-inline'; connect-src 'self'; img-src data:; "
                         "base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (ConnectionError, TimeoutError):
            pass

    def fail(self, status, message):
        self.reply(status, {"status": "review", "message": message})

    def do_GET(self):
        if self.headers.get("Host") != HOST:
            return self.fail(403, "只允许从本机访问")
        if self.path == "/health":
            return self.reply(200, HEALTH)
        if self.path == "/":
            try:
                return self.reply(200, page())
            except (OSError, ValueError):
                return self.fail(503, "工作台页面暂不可用，请核对交付文件。")
        self.fail(404, "未知资源")

    def do_POST(self):
        if (self.headers.get("Host") != HOST or self.headers.get("Origin") != URL
                or self.headers.get_content_type() != "application/json"
                or self.headers.get("Transfer-Encoding") is not None):
            return self.fail(403, "仅接受本机工作台的 JSON 请求")
        operation = {"/api/run": run, "/api/support": support}.get(self.path)
        if operation is None:
            return self.fail(404, "未知操作")
        if not GUARD.acquire(blocking=False):
            return self.fail(409, "已有排程或试借正在运行，请稍后重试。")
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= 300_000:
                raise ValueError("请求尺寸超限或为空")
            self.connection.settimeout(10)
            body = json.loads(self.rfile.read(length))
            self.reply(200, operation(body))
        except (UnicodeError, json.JSONDecodeError, RecursionError):
            self.fail(422, "请检查输入的 JSON 格式。")
        except ValueError as exc:
            self.fail(422, str(exc))
        except Exception:
            traceback.print_exc()
            self.fail(500, "试算异常，请核对当前输入和服务窗口。原班表未更改。")
        finally:
            GUARD.release()


class LocalServer(ThreadingHTTPServer):
    allow_reuse_address = sys.platform != "win32"

    def server_bind(self):
        if sys.platform == "win32":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def main():
    if "--check" in sys.argv:
        data = views84.load()
        for key in (*SCOPES, "fixed", "v81", "v82"):
            views84.check_joint(data, _snapshot(data, key), "unit" if key == "unit" else "company")
        print("已核验六套基线。工作台页面", len(page()), "字节。环境检查通过，未启动服务。")
        return
    try:
        page()
        httpd = LocalServer(ADDRESS, Handler)
    except OSError as exc:
        if not build84.DOC.is_file():
            raise RuntimeError("缺少 V8.4 HTML 页面，请检查解压目录。") from exc
        opener = build_opener(ProxyHandler({}))
        try:
            with opener.open(URL + "/health", timeout=2) as f:
                running = json.load(f) == HEALTH
        except Exception:
            running = False
        if not running:
            raise RuntimeError(f"端口 {ADDRESS[1]} 正被其他程序或版本占用。请先关闭旧版再试。") from exc
        print("已复用本机工作台", URL)
        if "--open" in sys.argv:
            webbrowser.open(URL + "/")
        return
    with httpd:
        print("V8.4 多机组联合排程", URL, "  请保留本窗口，按 Ctrl+C 结束。", flush=True)
        if "--open" in sys.argv:
            webbrowser.open(URL + "/")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
