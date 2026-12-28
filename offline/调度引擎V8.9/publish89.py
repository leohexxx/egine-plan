"""Publish the two real replayed sample catalogs. All yuan outputs are illustrative."""
import csv,json
from bridge89 import E,HOME,v,upper88
from compare89 import DEST,path,schedules
from prices89 import FIELDS,DEFAULT,PROFILES,SCOPES,compare,eligible,reconcile,score,rates,yuan,require
from plan89 import selection


def out(name,head,rows):
    with (DEST/name).open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f,lineterminator='\n')
        writer.writerow(head.split())
        writer.writerows(rows)


def export_selected(n,pack,choice):
    d,source=upper88.read(n)
    sol=source if choice['id']=='S27' else next(x for cid,_,x in schedules(n,d,source) if cid==choice['id'])
    require(v.stamp([sol['rows'],sol['briefings']])==choice['fingerprint'],'选中班表不符')
    m,accounts=reconcile(d,sol['rows'],sol['briefings'],sol.get('cap'))
    _,original=reconcile(d,source['rows'],source['briefings'],source.get('cap'))
    ledger=[];total=0
    p=rates(DEFAULT)
    for wid in sorted(set(original)|set(accounts)):
        a=accounts[wid];b=original[wid]
        bill=score(a,p)
        total+=bill
        ledger.append([wid,b['people'],a['people'],a['loans'],a['work'],a['overtime'],a['travel'],
                     a['travel_overtime'],a['loanWork'],yuan(score(b,p)),yuan(bill),yuan(score(b,p)-bill)])
    require(total==score(choice['m'],p),'个人账单对不上')
    require(sum(r[1] for r in ledger)==pack['rows'][0]['m']['people'],'原人数不符')
    out(f'{n}单推荐人员.csv','工号 原参与 新参与 新借调 施工人分 加班人分 转场人分 其中加班转场人分 借调施工人分 原模拟元 新模拟元 原减新元',ledger)
    v.save(DEST/f'{n}单推荐班表.json.gz',dict(id=choice['id'],prices=DEFAULT,source=pack['source'],
            case=d,**selection(sol),m=m,scope='保限',simulation=True))


def render(data):
    payload=dict(packs=data,profiles=PROFILES,keys=FIELDS)
    s=json.dumps(payload,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')
    template=(HOME/'board89.tpl').read_text(encoding='utf8')
    (HOME/'V8.9成本测算.html').write_text(template.replace('@@DATA@@',s),encoding='utf8')


def publish():
    allrows=[];costs=[];switch=[];data=[];bounds=[]
    summary=v.read(E/'本轮复验.json')
    v.save(HOME/'示例单价.json',DEFAULT)
    for n in (500,1000):
        pack=v.read(path(n))
        require(pack['checked']==summary['catalog'][str(n)],'验收与样例不对应')
        with (E/'锁时/I4锁定工序时刻.csv').open(encoding='utf-8-sig') as f:
            pack['lock']=int(next(r for r in csv.DictReader(f) if int(r['委托单数'])==n)['有效下界'])
        data.append(pack)
        rows=pack['rows'];base=rows[0]['m']
        by={r['id']:r for r in rows}
        b=pack['limits']
        bounds.append([n,b['cap'],b['oldLower'],b['oldUpper'],b['lower'],b['upper'],b['upper']-b['lower']])
        for scope in SCOPES:
            for profile,prices in PROFILES.items():
                result=compare(rows,prices,scope)
                top=result['results'][0]
                m=by[top['id']]['m']
                costs.append([n,scope,profile,*[prices[k] for k in FIELDS],result['candidate_count'],top['id'],
                    top['people'],top['saved'],m['loans'],m['overtime']/60,m['travel']/60,yuan(top['cost']),yuan(top['delta'])])
                if prices!=DEFAULT:continue
                for key in FIELDS:
                    for entry in result['breaks'][key]:
                        switch.append([n,scope,key,entry['min_fen']/100,entry['max_fen']/100,entry['id'],entry['people']])
                if scope!='保限':continue
                export_selected(n,pack,by[top['id']])
                print(n,top,by[top['id']],flush=True)
                for q in compare(rows,DEFAULT,'放开')['results']:
                    r=by[q['id']];a=r['m']
                    allrows.append([n,r['id'],r['group'],a['people'],q['saved'],r['removed'],r['added'],a['peak'],
                        a['loans'],a['loanWork'],a['work'],a['brief'],a['overtime'],a['travel'],a['travel_overtime'],
                        *[a['resume']['J'+str(i)] for i in range(1,5)],*[yuan(q['fees'][k]) for k in FIELDS],
                        yuan(q['cost']),yuan(q['delta']),int(eligible(a,base,'保限')),int(eligible(a,base,'双限')),
                        int(r['id']==top['id']),r['fingerprint']])
    out('各档成本.csv','单量 编号 生成方式 投入 净减少 退出 新进 峰值 借调人数 借调施工人分 总施工人分 交底人分 加班人分 转场人分 加班转场交集人分 J1复机分 J2复机分 J3复机分 J4复机分 投入元 加班元 转场元 借调元 借调附加元 模拟总元 比原少元 保限合格 双限合格 保限示例推荐 班表指纹',allrows)
    out('费率情景.csv','单量 范围 场景 投入单价 加班单价 转场单价 借调单价 借调工时单价 候选数 推荐 投入 净减少 借调人数 加班人时 转场人时 模拟总元 比原少元',costs)
    out('单价切换区间.csv','单量 范围 调整参数 从元含 至元含 推荐 投入',switch)
    out('最少人数区间.csv','单量 借调上限 旧下界 旧可行 现下界 现可行 剩余差距',bounds)
    render(data)


if __name__=='__main__':publish()
