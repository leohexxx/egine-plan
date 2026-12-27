"""Versioned, local standard-project overlay. Roles are supplied separately from actions."""
from copy import deepcopy
from pathlib import Path
import sqlite3,json
from contextlib import contextmanager
from bridge87 import HOME,v
from planner.link_policy import actor,check_graph
from review86 import review


def plan_for(data,code):
    plans=[p for p in data['plans'] if p['plan']==code]
    if len(plans)!=1:
        raise ValueError('需唯一的计划号')
    return plans[0]


def key(p):
    return v.stamp([p['plant'],p['unit']])


def index(p):
    by={o['standard']:o for o in p['orders']}
    if len(by)!=len(p['orders']):
        raise ValueError('同一计划下标准号不能重复')
    return by


def descriptor(o):
    return v.stamp([o.get('version'),o['equipment'],[(s['id'],s['start'],s['end']) for s in o['steps']]])


def materialize(data,code,rules):
    d=deepcopy(data)
    p=plan_for(d,code)
    by=index(p)
    for rule in rules:
        current=by.get(rule['target'])
        if current is None:
            continue
        prior=by.get(rule['source'])
        if not prior:
            raise ValueError('缺少已审批前置 '+rule['source']+'，需点检确认')
        if [descriptor(prior),descriptor(current)]!=rule['versions']:
            raise ValueError('标准、设备或工序版本变化，须复核原审批依赖')
        edge=dict(order=prior['id'],node=rule['node'],at=rule['at'])
        if edge not in current.get('requires',[]):
            current.setdefault('requires',[]).append(edge)
    check_graph(dict(p,tick=d['tick']))
    return d


class Catalog:
    """Only explicit proposal and approval calls write. No automatic standard publication."""
    def __init__(self,path,roles):
        self.path=Path(path)
        self.roles=deepcopy(roles)
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.tx() as c:
            c.execute('CREATE TABLE IF NOT EXISTS rev(unit TEXT,n INTEGER,payload TEXT,PRIMARY KEY(unit,n))')
            c.execute('CREATE TABLE IF NOT EXISTS requests(id INTEGER PRIMARY KEY,unit TEXT,base INTEGER,payload TEXT,author TEXT,reason TEXT,result TEXT,reviewer TEXT,channel TEXT)')
            c.execute('CREATE TABLE IF NOT EXISTS log(id INTEGER PRIMARY KEY,ts TEXT DEFAULT CURRENT_TIMESTAMP,unit TEXT,revision INTEGER,request INTEGER,action TEXT,who TEXT,channel TEXT)')

    @contextmanager
    def tx(self):
        c=sqlite3.connect(self.path,timeout=4)
        c.row_factory=sqlite3.Row
        try:
            c.execute('BEGIN IMMEDIATE')
            yield c
            c.commit()
        except Exception:
            c.rollback()
            raise
        finally:
            c.close()

    def snapshot(self,db,unit):
        r=db.execute('SELECT n,payload FROM rev WHERE unit=? ORDER BY n DESC LIMIT 1',(unit,)).fetchone()
        return (r[0],json.loads(r[1])) if r else (0,[])

    def apply(self,data,plan):
        with self.tx() as c:
            n,rules=self.snapshot(c,key(plan_for(data,plan)))
        return n,materialize(data,plan,rules)

    def propose(self,data,plan,author,reason,source,target,node,at,action='add'):
        channel=actor(self.roles,'inspectors',author)
        if not isinstance(reason,str) or not reason.strip():
            raise ValueError('请记录变更原因')
        p=plan_for(data,plan)
        unit=key(p)
        by=index(p)
        if source not in by or target not in by:
            raise ValueError('申请须指定本机组两项标准号')
        edge=dict(source=source,target=target,node=node,at=at,
                  versions=[descriptor(by[source]),descriptor(by[target])])
        with self.tx() as c:
            n,rules=self.snapshot(c,unit)
            if action=='remove':
                hit=[r for r in rules if all(r[k]==edge[k] for k in ('source','target','at','node'))]
                if len(hit)!=1:raise ValueError('只可撤销本地审批层的既有规则')
                rules.remove(hit[0])
            elif action=='add':
                if any(z['order']==by[source]['id'] and z.get('node')==node and z.get('at')==at
                       for z in by[target].get('requires',[])):
                    raise ValueError('原维标已含该搭接')
                if edge in rules:raise ValueError('重复申请')
                rules.append(edge)
            else:raise ValueError('操作须为 add 或 remove')
            materialize(data,plan,rules)
            seq=c.execute('INSERT INTO requests(unit,base,payload,author,reason,result,channel) VALUES(?,?,?,?,?,?,?)',
                          (unit,n,json.dumps(rules,ensure_ascii=False),author,reason,'pending',channel)).lastrowid
            c.execute('INSERT INTO log(unit,revision,request,action,who,channel) VALUES(?,?,?,?,?,?)',
                      (unit,n,seq,action,author,channel))
            return seq

    def decide(self,data,plan,ticket,reviewer,approve):
        channel=actor(self.roles,'releasers',reviewer)
        if type(approve)!=bool:
            raise ValueError('须明确审批结论')
        p=plan_for(data,plan)
        unit=key(p)
        with self.tx() as c:
            r=c.execute('SELECT * FROM requests WHERE id=? AND unit=?',(ticket,unit)).fetchone()
            if not r or r['result']!='pending':
                raise ValueError('申请无效或已结案')
            n,_=self.snapshot(c,unit)
            if approve:
                if reviewer.strip()==r['author'].strip():raise ValueError('修订申请人不得自批')
                if r['base']!=n:raise ValueError('审批基线已更新，请重新提交')
                rules=json.loads(r['payload'])
                required={s[k] for s in rules for k in ('source','target')}
                if not required<=index(p).keys():
                    raise ValueError('审批样本缺少被引用标准')
                materialize(data,plan,rules)
                n+=1
                c.execute('INSERT INTO rev VALUES(?,?,?)',(unit,n,r['payload']))
            decision='approved' if approve else 'rejected'
            c.execute('UPDATE requests SET result=?,reviewer=? WHERE id=?',(decision,reviewer,ticket))
            c.execute('INSERT INTO log(unit,revision,request,action,who,channel) VALUES(?,?,?,?,?,?)',
                      (unit,n,ticket,decision,reviewer,channel))
        return n

    def trail(self,data,plan):
        with self.tx() as c:
            return [dict(r) for r in c.execute('SELECT l.*,r.reason,r.payload FROM log l JOIN requests r ON r.id=l.request WHERE l.unit=? ORDER BY l.id',(key(plan_for(data,plan)),))]


def run(case,request,*,catalog=None):
    req=dict(request)
    plan=req.pop('plan')
    action=req.pop('action','trial')
    store=catalog or Catalog(HOME/'outputs/标准接续.sqlite',{})
    if action in ('propose','decide'):
        if catalog is None:
            raise ValueError('维护请单独提供可信的角色快照')
        if action=='propose':return dict(ticket=store.propose(case,plan,**req),status='pending')
        return dict(revision=store.decide(case,plan,**req),status='recorded')
    if action=='trail':
        return dict(history=store.trail(case,plan))
    if action!='trial':raise ValueError('无法识别操作')
    revision,temp=store.apply(case,plan)
    for z in req.get('links',[]):
        if z['target'] not in {o['id'] for o in plan_for(temp,plan)['orders']}:
            raise ValueError('临时搭接超出本次计划')
    r=review(temp,**req)
    r.update(revision=revision,original=v.stamp(case),read_only=True)
    return r
