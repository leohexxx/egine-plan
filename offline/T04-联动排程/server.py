"""只在本机提供 T04 试算。原始快照始终从归档读取。"""
import copy
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys
import socket
import hashlib
from threading import Lock
from time import perf_counter
import traceback
from urllib.request import build_opener, ProxyHandler
import webbrowser

import calendar_live
import validate_live as verify


HERE = Path(__file__).resolve().parent
STATIC = HERE.parent / "T04-排程可视化/源文件"
ADDRESS = ("127.0.0.1", 18743)
HOST = "%s:%d" % ADDRESS
URL = "http://" + HOST
BUILD = hashlib.sha256(b"".join((HERE / name).read_bytes() for name in (
    "server.py", "engine_live.py", "calendar_live.py", "validate_live.py"))).hexdigest()[:16]
HEALTH = {"service": "T04-v83-live", "build": BUILD, "ok": True}
GUARD = Lock()
SNAPSHOT = json.loads((STATIC / "data.json").read_text(encoding="utf-8"))
ORIGINAL = verify.expand(verify.base_links())
BASES = [verify.check(p["rows"], ORIGINAL) for p in SNAPSHOT["plans"]]
assert [p["people"] for p in BASES] == [689, 622, 318]


def page():
    read = lambda path: path.read_text(encoding="utf-8")
    parts = {
        "CSS": read(STATIC / "style.css") + "\n" + read(HERE / "live.css"),
        "DATA": json.dumps(SNAPSHOT, ensure_ascii=False).replace("<", "\\u003c"),
        "LOGIC": read(STATIC / "logic.js"),
        "APP": read(HERE / "app.js") + "\n" + read(HERE / "live.js"),
    }
    html = read(HERE / "index.tpl")
    for key, value in parts.items():
        html = html.replace("@@" + key + "@@", value)
    return html.encode()


def calculate(request):
    started = perf_counter()
    if not isinstance(request, dict) or set(request) != {"plan", "links", "goal", "seconds", "calendar"}:
        raise ValueError("请选择基线、搭接关系和排程设置。")
    index = request["plan"]
    if type(index) is not int or index not in range(3):
        raise ValueError("无此基线")
    links = request["links"]
    goal, seconds = request["goal"], request["seconds"]
    if goal not in ("stable", "people", "time") or type(seconds) is not int or not 1 <= seconds <= 60:
        raise ValueError("目标或计算时间无效")
    if not isinstance(links, list) or len(links) > 10000:
        raise ValueError("本次关系表最多支持 10000 条")
    calendar = calendar_live.choose(request["calendar"])
    edges = verify.expand(links)
    for link in edges:
        if link["to"] in verify.SELECTED and link["from"] not in verify.SELECTED:
            raise ValueError(f"{link['to']}/{link['start']} 依赖未排入的 {link['from']}/{link['end']}。"
                             "请核对关系或另行调整承接清单，本次不自动增减委托单。")
    import engine_live
    base = SNAPSHOT["plans"][index]["rows"]
    result = engine_live.solve(copy.deepcopy(base), copy.deepcopy(edges), seconds=seconds, goal=goal)
    summary = {"status": result["status"], "build": BUILD, "message": result.get("message", ""),
               "before": BASES[index].copy(), "calendar": calendar, "plan": index, "edges": len(edges)}
    if result["status"] == "feasible":
        after = verify.check(result["rows"], edges)
        if after["minutes"] != BASES[index]["minutes"]:
            raise ValueError("独立复核发现前后总施工人时不一致。")
        summary.update(rows=result["rows"], after=after)
    summary["elapsed"] = round(perf_counter() - started, 3)
    return summary


class Handler(BaseHTTPRequestHandler):
    server_version = "T04/8.3"

    def reply(self, status, data):
        html = isinstance(data, bytes)
        body = data if html else json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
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

    def do_GET(self):
        if self.headers.get("Host") != HOST:
            return self.reply(403, {})
        if self.path == "/health":
            return self.reply(200, HEALTH)
        if self.path == "/":
            return self.reply(200, page())
        self.reply(404, {})

    def do_POST(self):
        if (self.headers.get("Host") != HOST or self.headers.get("Origin") != URL
                or self.headers.get_content_type() != "application/json"):
            return self.reply(403, {"message": "仅接受本机工作台的请求。"})
        if self.path != "/api/replan":
            return self.reply(404, {})
        if not GUARD.acquire(blocking=False):
            return self.reply(409, {"message": "另一个排程正在运行，请稍后重试。"})
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= 1_200_000:
                raise ValueError("请求尺寸超限或未填写")
            self.connection.settimeout(10)
            data = json.loads(self.rfile.read(length))
            self.reply(200, calculate(data))
        except (ValueError, RecursionError) as exc:
            self.reply(422, {"message": str(exc)})
        except Exception:
            traceback.print_exc()
            self.reply(500, {"message": "引擎运行异常，请查看启动窗口。保留原班表。"})
        finally:
            GUARD.release()


class LocalServer(ThreadingHTTPServer):
    # SO_REUSEADDR can distribute requests between two engines on Windows.
    allow_reuse_address = sys.platform != "win32"

    def server_bind(self):
        if sys.platform == "win32":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def main():
    try:
        httpd = LocalServer(ADDRESS, Handler)
    except OSError as exc:
        opener = build_opener(ProxyHandler({}))
        try:
            with opener.open(URL + "/health", timeout=2) as f:
                running = json.load(f) == HEALTH
        except Exception:
            running = False
        if not running:
            raise RuntimeError(f"端口 {ADDRESS[1]} 已被其他程序或不同版的工作台占用。请先关闭旧版再试。") from exc
        print("本机工作台已启动", URL)
        if "--open" in sys.argv:
            webbrowser.open(URL + "/")
        return
    with httpd:
        import engine_live  # noqa: F401  启动时即检查运行环境
        print("T04 联动排程", URL, "  请保留本窗口，按 Ctrl+C 关闭服务。", flush=True)
        if "--open" in sys.argv:
            webbrowser.open(URL + "/")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
