"""
调度引擎 V6 — 本地 HTTP 服务器 (用于甘特图 ES Modules)

用法:
  python 调度引擎V6/serve.py
  然后浏览器访问: http://localhost:8765/gantt_jordium.html

ES Modules 需要 HTTP 协议，不能直接用 file:// 打开。
"""
import http.server
import os
import sys
import socket

# Force the directory to the V6 directory
os.chdir(os.path.dirname(os.path.abspath(__file__)))
SERVE_DIR = os.getcwd()

# 查找 V6 JSON 数据文件（修复: 原代码查找 V5 文件名导致找不到数据）
import shutil
parent_dir = os.path.dirname(SERVE_DIR)
src_json = os.path.join(SERVE_DIR, "甘特图数据_V6.json")
if not os.path.exists(src_json):
    # Try parent directory
    alt_src = os.path.join(parent_dir, "甘特图数据_V6.json")
    if os.path.exists(alt_src):
        shutil.copy(alt_src, src_json)
        print(f"Copied gantt data to: {src_json}")

# 兼容旧版 V5 文件名
if not os.path.exists(src_json):
    v5_src = os.path.join(SERVE_DIR, "甘特图数据_V5.json")
    if os.path.exists(v5_src):
        src_json = v5_src

print(f"Serving: {SERVE_DIR}")
print(f"Gantt data: {'[READY]' if os.path.exists(src_json) else '[MISSING - run scheduler first]'}")
sys.stdout.flush()


class CORSHandler(http.server.SimpleHTTPRequestHandler):
    """允许 CORS + 缓存控制"""
    def end_headers(self):
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', '*')
        # JS modules need correct MIME type
        self.send_header('Cache-Control', 'no-cache')
        super().end_headers()

    def do_OPTIONS(self):
        self.send_response(200)
        self.end_headers()

    def log_message(self, format, *args):
        # Cleaner logging
        sys.stdout.write(f"  {args[0]}\n")
        sys.stdout.flush()


def find_free_port(start=8765, max_attempts=10):
    """Find a free port starting from `start`"""
    for port in range(start, start + max_attempts):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(('localhost', port)) != 0:
                return port
    return start


if __name__ == '__main__':
    port = find_free_port(8765)
    print(f"\n{'='*60}")
    print(f"  Jordium Gantt Server V6")
    print(f"  http://localhost:{port}/gantt_jordium.html")
    print(f"  {SERVE_DIR}")
    print(f"  Ctrl+C to stop")
    print(f"{'='*60}\n")
    sys.stdout.flush()

    try:
        http.server.test(HandlerClass=CORSHandler, port=port)
    except KeyboardInterrupt:
        print("\nServer stopped")
