"""Loopback-only V8.5 viewer and solve API. Requests can only amend a fresh sample."""
from collections import defaultdict
from copy import deepcopy
from graphlib import CycleError
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import socket
import sys
from threading import Lock
import traceback
from urllib.request import ProxyHandler, build_opener
import webbrowser

import allocator85


HERE = Path(__file__).resolve().parent
DOC = HERE / 'V8.5借调调度.html'
ADDRESS = ('127.0.0.1', 18745)
HOST = '%s:%d' % ADDRESS
URL = 'http://' + HOST
SIZES = (100, 500, 1000)
MAX_BYTES = 512_000
MAX_VIEW_BYTES = 4 * 1024 * 1024
GUARD = Lock()


def build_id():
    hash_ = sha256()
    for path in ('serve85.py', 'allocator85.py', 'engine85.py', 'pair85.py', 'history85.py',
                 '../V84-借调测算/limited.py', '../调度引擎V8.4/views84.py'):
        p = HERE / path
        if p.is_file():
            hash_.update(path.encode())
            hash_.update(p.read_bytes())
    return hash_.hexdigest()[:16]


HEALTH = {'service': 'V85', 'ok': True, 'build': build_id()}


def page():
    return DOC.read_bytes()


def _unique(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError('JSON 字段重复')
        result[k] = v
    return result


def _changes(data, edges, blocked):
    if not isinstance(edges, list) or len(edges) > 1000:
        raise ValueError('额外搭接应为不超过 1000 项的列表')
    if not isinstance(blocked, list) or len(blocked) > 5000:
        raise ValueError('人员不可用时段应为不超过 5000 项的列表')
    jobs = {(o['id'], s['id']) for p in data['plans'] for o in p['orders'] for s in o['steps']}
    seen = set()
    for e in edges:
        if (not isinstance(e, dict) or set(e) != {'from','end','to','start'} or
                not all(isinstance(v, str) for v in e.values())):
            raise ValueError('请提供前置单号、结束工序、后置单号、开始工序')
        a, b = (e['from'], e['end']), (e['to'], e['start'])
        if a not in jobs or b not in jobs or a == b or (a, b) in seen:
            raise ValueError('搭接关系中有未知工序、自依赖或重复记录')
        seen.add((a,b))

    workers = {w['id']: w for w in data['workers']}
    locks = defaultdict(list)
    for e in data.get('events', []):
        locks[e['worker']].append(e)
    added = defaultdict(list)
    for r in blocked:
        if not isinstance(r, dict) or set(r) != {'worker','begin','finish'}:
            raise ValueError('不可用时段需提供工号、开始分钟、结束分钟')
        w, a, b = r['worker'], r['begin'], r['finish']
        if not isinstance(w, str) or w not in workers:
            raise ValueError('人员编号不在本次名册')
        if type(a) is not int or type(b) is not int or not 0 <= a < b <= 1440:
            raise ValueError('不可用时段须在当日 00:00 至次日 00:00 内，使用整数分钟，结束须晚于开始')
        for event in locks[w]:
            if event['begin'] < b and a < event['finish']:
                raise ValueError(f"{w} 不可用时间与锁定任务 {event['order']} 重叠，请先核对日修安排。")
        added[w].append([a,b])
    # Validate every interval before adding anything. Half-open intervals can touch.
    for w, spans in added.items():
        combined = []
        for a,b in sorted([*workers[w].get('unavailable', []), *spans]):
            if combined and a <= combined[-1][1]:
                combined[-1][1] = max(combined[-1][1], b)
            else:
                combined.append([a,b])
        workers[w]['unavailable'] = combined


def _solve(data, **options):
    import engine85
    if not options.get('edges'):
        from history85 import matches
        options['history']=matches(data)
    return engine85.solve(data, **options)


def run(payload):
    required = {'size','seconds','cap'}
    if not isinstance(payload, dict) or not required <= set(payload) <= required | {'edges','blocked'}:
        raise ValueError('请提供样例规模、求解秒数和借调上限。可附加搭接与不可用时段')
    n, seconds, cap = payload['size'], payload['seconds'], payload['cap']
    if type(n) is not int or n not in SIZES:
        raise ValueError('请选择 100、500 或 1000 单样例')
    if type(seconds) is not int or not 1 <= seconds <= 300:
        raise ValueError('求解预算须为 1 至 300 秒的整数')
    if cap is not None and (type(cap) is not int or cap < 0):
        raise ValueError('借调上限须为非负整数，自动测算可传 null')
    data = deepcopy(allocator85.sample(n))
    edges = deepcopy(payload.get('edges', []))
    _changes(data, edges, payload.get('blocked', []))
    try:
        return _solve(data, seconds=seconds, seed=113, cap=cap, edges=edges)
    except CycleError as exc:
        raise ValueError('搭接形成循环，请调整前置关系。') from exc


def _validate_witness(raw, option):
    """Check bounded, known worker IDs and actual sample jobs before replaying a client roster."""
    if not isinstance(option,dict) or set(option) != {'rows','briefings'}:
        raise ValueError('每套班表仅包含工序派工和交底记录')
    steps={(o['id'], s['id']):(p['plan'], s) for p in raw['plans']
           for o in p['orders'] for s in o['steps']}
    groups={(p['plan'],o['team']) for p in raw['plans'] for o in p['orders'] if o.get('briefing')}
    people={w['id'] for w in raw['workers']}
    rows, briefings = option['rows'], option['briefings']
    maximum=sum(max(1, s['minutes']//raw['tick']) for _,s in steps.values())
    if not isinstance(rows,list) or not len(steps)<=len(rows)<=maximum:
        raise ValueError('派工条数超出该样例的工序范围')
    if not isinstance(briefings,list) or len(briefings)!=len(groups):
        raise ValueError('集中交底批数与样例不符')

    def valid_team(items):
        return (isinstance(items,list) and len(items)<=len(people)
                and all(isinstance(w,str) and w in people for w in items)
                and len(set(items))==len(items))

    def valid_time(item):
        a,b=item['begin'],item['finish']
        return type(a) is type(b) is int and 0<=a<b<=1440

    consumed=defaultdict(int)
    fields={'order','step','begin','finish','crew'}
    for r in rows:
        if (not isinstance(r, dict) or set(r) not in (fields,fields|{'plan'}) or not valid_time(r)
                or not isinstance(r['order'],str) or not isinstance(r['step'],str)):
            raise ValueError('工序派工字段或时刻有误')
        job=r['order'],r['step']
        if job not in steps:
            raise ValueError('班表含未知工序')
        plan,s=steps[job]
        crew=r['crew']
        if (r.get('plan',plan)!=plan or not isinstance(crew,dict) or set(crew)!=set(s['crew'])
                or not all(valid_team(crew[t]) and len(crew[t])==n for t,n in s['crew'].items())):
            raise ValueError('计划号、工种、人数或人员编号与样例不符')
        consumed[job]+=r['finish']-r['begin']
    if any(consumed[k]!=s['minutes'] for k,(_,s) in steps.items()):
        raise ValueError('工序不完整或施工时长不符')
    for b in briefings:
        if (not isinstance(b,dict) or set(b)!={'plan','team','begin','finish','workers'}
                or not valid_time(b) or not isinstance(b['plan'],str) or not isinstance(b['team'],str)
                or (b['plan'],b['team']) not in groups or not valid_team(b['workers'])):
            raise ValueError('交底批次、工号或时刻不符')
        groups.remove((b['plan'],b['team']))


def view(payload):
    import views84
    if not isinstance(payload,dict) or not {'size','options'}<=set(payload)<={'size','edges','blocked','options'}:
        raise ValueError('请提供样例规模、班表和本次搭接及不可用时段')
    size,options=payload['size'],payload['options']
    if type(size) is not int or size not in SIZES:
        raise ValueError('请选择 100、500 或 1000 单样例')
    if not isinstance(options,list) or not 1<=len(options)<=2:
        raise ValueError('请选择一至两套班表')
    raw=deepcopy(allocator85.sample(size))
    edges=payload.get('edges',[])
    _changes(raw,edges,payload.get('blocked',[]))
    for option in options:
        _validate_witness(raw,option)
    variants=[]
    for option in options:
        try:
            converted=views84.convert(raw,deepcopy(option),'company',edges)
            result=views84.compute(views84.fixture(raw),converted,'company')
        except (KeyError, TypeError, AssertionError, IndexError, ValueError) as exc:
            raise ValueError('班表未通过复核，请检查本次条件和人员时间轴。'+str(exc)[:150]) from exc
        if not result['executable']:
            raise ValueError('班表存在冲突或缺口')
        variants.append(result)
    return {'variants':variants}


class Handler(BaseHTTPRequestHandler):
    server_version = 'Scheduling/8.5'

    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def reply(self, status, value):
        html = isinstance(value, bytes)
        body = value if html else json.dumps(value, ensure_ascii=False,
                                           allow_nan=False, separators=(',',':')).encode()
        try:
            self.connection.settimeout(90)
            self.send_response(status)
            self.send_header('Content-Type', ('text/html' if html else 'application/json') + '; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('Content-Security-Policy',
                             "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                             "connect-src 'self'; frame-src 'self' blob:; img-src data: blob:; "
                             "base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
            self.end_headers()
            self.wfile.write(body)
        except (ConnectionError, TimeoutError):
            pass

    def fail(self, status, message):
        self.reply(status, {'status': 'review', 'message': message})

    def do_GET(self):
        if self.headers.get_all('Host') != [HOST]:
            return self.fail(403, '只允许从本机访问')
        if self.path == '/health':
            return self.reply(200, HEALTH)
        if self.path == '/':
            try:
                return self.reply(200, page())
            except OSError:
                return self.fail(503, '工作台页面暂不可用，请检查交付文件。')
        self.fail(404, '未知资源')

    def do_POST(self):
        if (self.headers.get_all('Host') != [HOST] or self.headers.get_all('Origin') != [URL]
                or len(self.headers.get_all('Content-Type', [])) != 1
                or self.headers.get_content_type() != 'application/json'
                or 'Transfer-Encoding' in self.headers or 'Content-Encoding' in self.headers):
            return self.fail(403, '仅接受来自本机工作台的 JSON 请求')
        operation = {'/solve':run, '/view':view}.get(self.path)
        if operation is None:
            return self.fail(404, '未知操作')
        lengths = self.headers.get_all('Content-Length', [])
        if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdigit() or len(lengths[0])>8:
            return self.fail(422, '请求长度无效')
        size = int(lengths[0])
        if not 0 < size <= (MAX_VIEW_BYTES if self.path == '/view' else MAX_BYTES):
            return self.fail(413, '请求超限或内容为空')
        if not GUARD.acquire(blocking=False):
            return self.fail(409, '工作台正在试算，请等待本轮完成。')
        try:
            raw = self.rfile.read(size)
            if len(raw) != size:
                return self.fail(422, '请求内容不完整')
            payload = json.loads(raw.decode('utf8'), object_pairs_hook=_unique)
            self.reply(200, operation(payload))
        except (UnicodeError, json.JSONDecodeError, RecursionError):
            self.fail(422, '请检查请求的 JSON 格式。')
        except ValueError as e:
            self.fail(422, str(e))
        except TimeoutError:
            self.fail(408, '等待请求超时')
        except Exception:
            traceback.print_exc()
            self.fail(500, '试算异常，请核对服务窗口。原计划未变。')
        finally:
            GUARD.release()


class LocalServer(ThreadingHTTPServer):
    allow_reuse_address = sys.platform != 'win32'

    def server_bind(self):
        if self.server_address[0] != '127.0.0.1':
            raise ValueError('工作台仅允许在本机运行')
        if sys.platform == 'win32':
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def main():
    import engine85
    if not callable(engine85.solve):
        raise RuntimeError('未找到 V8.5 调度引擎')
    try:
        content = page()
    except OSError as exc:
        raise RuntimeError('未找到 V8.5借调调度.html，请检查解压目录。') from exc
    if '--check' in sys.argv:
        if not content.decode('utf-8').strip():
            raise ValueError('空白工作台页面')
        for n in SIZES:
            d = allocator85.sample(n)
            if not d['workers'] or sum(len(p['orders']) for p in d['plans']) != n:
                raise RuntimeError(f'样例 {n} 不完整')
        print('自适应调度环境和 100、500、1000 单输入检查通过，未运行求解，页面字节数', len(content))
        return
    try:
        httpd = LocalServer(ADDRESS, Handler)
    except OSError as exc:
        try:
            opener = build_opener(ProxyHandler({}))
            with opener.open(URL + '/health', timeout=2) as f:
                running = json.load(f) == HEALTH
        except Exception:
            running = False
        if not running:
            raise RuntimeError('端口 18745 被其他程序或旧版本占用，请核对原服务。') from exc
        print('本机工作台已启动', URL)
        if '--open' in sys.argv:
            webbrowser.open(URL + '/')
        return
    with httpd:
        print('V8.5 自适应调度', URL, '保留此窗口可继续试算，按 Ctrl+C 关闭。', flush=True)
        if '--open' in sys.argv:
            webbrowser.open(URL + '/')
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
