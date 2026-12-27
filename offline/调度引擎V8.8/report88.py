"""Readable offline evidence, each original rule joined by ID and representative test."""
from bridge88 import E,OLD,HOME,v
from gap88 import table
from verify88 import legacy
from verify87 import read
from html import escape as esc
from collections import Counter
import json

S='本轮样例验证'
P='仍部分覆盖'
T='待外部联调'
focus={
 '23b':(S,'分层选单数量缺少上限核验','先保 P0 和必要前置，再依次比较 P1、P2。原 500、1000 单全部完成。模拟验收人员限额后，完成 222/174/88 与 460/319/196 单。原班表复核、容量上界与分组独立计数一致。','只证明四套输入各优先级的完成数量。一般实例在未闭合时只给上界，P1 未闭合则不拿 P2 的条件上界作结论。','分层选单','分层/逐级选单.csv'),
 '50':(P,'大例最低人数缺少紧下界和更低的可行班表','逐机组复机不晚于 S27 且借调不增。500 单从 742 人降至 536 人，最少人数在 257–536 人之间。千单从 1440 人降至 1026 人，区间为 480–1026 人。派工表逐人复核。','区间没有闭合。额外固定新方案的工序时刻时才可用 411 和 789 两个下界。减少投入可能增加转场、加班，详见方案对比。','人数下界/派工压减/区间与接口','对照/最优人数区间.csv'),
 '67':(S,'多人在施、日修后继联动缺失','按实绩冻结已施工部分。多人整组暂停、续作、单岗接替，按节点和工序维护跨单依赖。7 组复验含 6 个可行建议和一组锁定拦截。','每次试算每道工序最多新增一个中断或接替点，原有多段历史需先核准。未接现场实绩，未知时长不自动占人。','多人在施','动态/动态验收.csv')
}

def report():
    legacy()
    previous=read(OLD/'evidence/116条合并复核.csv')
    rules=read(E/'回归/regression/原116项逐条复验.csv')
    summary=v.read(E/'本轮复验.json')
    tests=read(E/'V8.8专项验收.csv')
    assert len(tests)==summary['total'] and all(r['结论']=='通过' for r in tests)
    assert len(set(x['题号'] for x in previous))==116 and set(focus)=={x['题号'] for x in previous if x['V8.7核查']==P}
    head=['题号','业务口径','V8.7核查','V8.8核查','代表测试','复跑结果','原缺口','核查内容','适用范围与待办','本轮证据','关联用例']
    rows=[];fragments=[]
    for x,z in zip(previous,rules,strict=True):
        n=x['题号'];name=x['业务口径'];rep=z['代表测试'];old=x['V8.7核查']
        assert n==z['题号'] and name==z['业务口径'] and rep==x['原代表用例'] and z['用例结果']=='通过'
        if n in focus:
            state,gap,work,left,areas,link=focus[n]
            examples=' / '.join(t['实跑用例'] for t in tests if t['专题'] in areas.split('/'))
            assert examples
        else:
            state=old if old in (T,'历史交付复核') else '既有样例复验'
            gap='—'
            work=x['本轮核查内容'] if n!='113' else '核查历史版本交付。本轮另存 V8.7，在独立目录开发 V8.8。'
            left=x['限制与待办']
            examples=z['补充断言所在测试'] or rep
            link='回归/regression/原116项逐条复验.csv'
        assert (E/link).is_file()
        rows.append([n,name,old,state,rep,z['用例结果'],gap,work,left,link,examples])
        style='seen' if state==S else 'pending' if state in (P,T) else ''
        fragments.append(f"""<details data-id="{n}" data-status="{state}" data-focus="{int(n in focus)}">
<summary><b>{n}</b><span>{esc(name)}</span><i class="{style}">{esc(state)}</i></summary>
<section><p>{esc(work)}</p><aside>{esc(left)}</aside><p>V8.7　{esc(old)}　·　{esc(gap)}<br>代表用例 {esc(rep)}　通过</p>
<small>{esc(examples)}</small><p><a href="evidence/{esc(link)}">查看本轮证据 ↗</a></p></section></details>""")
    table(E/'116条合并复核.csv',head,rows)
    table(E/'3条逐项处置.csv',head,[x for x in rows if x[0] in focus])
    counts=Counter(r[3] for r in rows)
    text=(HOME/'report88.tpl').read_text(encoding='utf8').replace('@@ROWS@@','\n'.join(fragments))
    text=text.replace('@@OPTIONS@@',''.join(f'<option value="{k}">{k}　{val}</option>' for k,val in counts.items()))
    (HOME/'V8.8业务验收.html').write_text(text.replace('@@COUNT@@',str(len(tests))),encoding='utf8')
    print(counts)


def dashboard():
    series=v.read(E/'对照/区间及指标.json')
    cases={}
    for label in ['多人在施与关联日修','不可中断单岗接替','禁换人整组续作','双岗位抢修','后继锁定不能移动']:
        b=v.read(E/f'动态/{label}.json')
        z=b['result']
        cases[label]={k:z.get(k) for k in ['status','now','daily_steps','daily_summary','reason','assignment','transfer','finish_delta']}
    blob=json.dumps(dict(series=series,cases=cases,tiers=read(E/'分层/逐级选单.csv')),ensure_ascii=False,allow_nan=False,separators=(',',':'))
    html=(HOME/'board88.tpl').read_text(encoding='utf8').replace('@@DATA@@',blob.replace('<',r'\u003c'))
    (HOME/'V8.8人数与调度.html').write_text(html,encoding='utf8')

if __name__=='__main__':
    report()
    dashboard()
