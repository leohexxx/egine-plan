"""Keep labor, transfer losses and dispatch overhead separate. Units are 1/60 of a fen."""
from decimal import Decimal,InvalidOperation
from fractions import Fraction
from collections import Counter,defaultdict
from bridge89 import HOME,E,e,v

FIELDS=('person','overtime','travel','loan','loan_hour')
LABELS=('投入机会成本/人次','加班增量/人时','转场额外损失/人时','借调协调费/去重人','借调服务附加/施工人时')
DEFAULT=dict(person=120,overtime=60,travel=30,loan=150,loan_hour=0)
PROFILES={
    '示例基准':DEFAULT,'人手相对充足':dict(DEFAULT,person=30),
    '人手紧张':dict(DEFAULT,person=300),'严控加班':dict(DEFAULT,overtime=180),
    '转场代价高':dict(DEFAULT,travel=120),'借调不另收费':dict(DEFAULT,loan=0),
    '借调按人时加收':dict(DEFAULT,loan_hour=60)}
SCOPES=('保限','双限','放开')


def require(ok,msg):
    if not ok:raise ValueError(msg)

def as_fen(price):
    if type(price) not in (int,float,str,Decimal):raise ValueError('单价须为非负金额')
    try:
        x=Decimal(str(price))
        require(x.is_finite() and 0<=x<=1000000,'单价需在 0 至 1000000 元之间')
        n=Fraction(x)*100 if x else Fraction(0)
        require(n.denominator==1,'金额最多精确到分')
        return int(n)
    except (InvalidOperation,OverflowError) as exc:raise ValueError('无效金额') from exc


def rates(prices):
    require(isinstance(prices,dict) and set(FIELDS[:4])<=set(prices)<=set(FIELDS),
            '需明确 person、overtime、travel、loan 四项单价，loan_hour 可选，缺报价请用 null')
    return {k:as_fen(prices.get(k,0)) for k in FIELDS}


def units(m):
    return dict(person=m['people']*60,overtime=m['overtime'],travel=m['travel'],
                loan=m['loans']*60,loan_hour=m['loanWork'])


def parts(m,fen):
    return {k:f*fen[k] for k,f in units(m).items()}


def score(m,fen):
    return sum(parts(m,fen).values())


def yuan(amount):
    # Integer rounding, half-up, after summing all line items.
    rounded=(abs(amount)+30)//60
    return ('-' if rounded and amount<0 else '')+f'{rounded//100}.{rounded%100:02d}'


def eligible(m,baseline,scope):
    require(scope in SCOPES,'未知比较口径')
    if scope=='放开':return True
    if m['loans']>baseline['loans']:return False
    return scope!='双限' or (m['overtime']<=baseline['overtime'] and m['travel']<=baseline['travel'])


def rank(row,fen):
    m=row['m']
    return (score(m,fen),m['overtime'],m['travel'],m['loans'],m['people'],m['loanWork'],row['id'])


def sensitivity(rows,fen,variable='person'):
    """Exact lower envelope over a single nonnegative price (all other rates constant).
    For each point, return the first and last integer-cent price where it wins, including tie breaks.
    """
    require(variable in FIELDS,'未知变动维度')
    pairs=[(r,units(r['m'])[variable],score(r['m'],fen)-units(r['m'])[variable]*fen[variable],
            rank(r,fen)[1:]) for r in rows]
    out=[]
    for r,a,b,tie in pairs:
        lo,hi=0,100000000
        for other,k,c,t in pairs:
            slope=a-k
            rhs=c-b-int(tie>t)
            if slope>0:hi=min(hi,rhs//slope)
            elif slope<0:lo=max(lo,-((-rhs)//slope))
            elif rhs<0:hi=-1
            if hi<lo:break
        if lo<=hi:out.append(dict(id=r['id'],people=r['m']['people'],min_fen=lo,max_fen=hi))
    out.sort(key=lambda z:z['min_fen'])
    require(out and out[0]['min_fen']==0 and out[-1]['max_fen']==100000000 and all(
        a['max_fen']+1==b['min_fen'] for a,b in zip(out,out[1:])),'价格区间未连续覆盖')
    return out


def compare(rows,prices,scope='保限'):
    require(rows and len({r['id'] for r in rows})==len(rows) and rows[0]['id']=='S27','需原班表与唯一的候选编号')
    base=rows[0]['m']
    pool=[r for r in rows if eligible(r['m'],base,scope)]
    out=dict(scope=scope,reference='S27',candidate_count=len(pool),global_optimum_proven=False,
             smallest=min(pool,key=lambda x:(x['m']['people'],x['m']['loans'],x['id']))['id'])
    if prices is None:
        return dict(out,status='unpriced',recommended=None)
    fen=rates(prices)
    before=score(base,fen)
    selected=sorted(pool,key=lambda x:rank(x,fen))
    details=[]
    for r in selected:
        m=r['m']
        fees=parts(m,fen)
        total=sum(fees.values())
        details.append(dict(id=r['id'],people=m['people'],saved=base['people']-m['people'],
                            cost=total,delta=before-total,fees=fees))
    winners={k:sensitivity(pool,fen,k) for k in FIELDS}
    return dict(out,status='compared',prices_fen=fen,reference_cost=before,recommended=details[0]['id'],
                results=details,breaks=winners)


def reconcile(d,rows,talks,cap):
    """Independent per-worker event ledger. Reconcile each raw cost driver with V8.6."""
    m,c,_=e.audit(d,rows,talks,cap,fixed=True)
    require(c['ok'] and not c['warnings'],'时间轴待核实')
    companies={w['id']:w['company'] for w in d['workers']}
    orders={o['id']:o['company'] for p in d['plans'] for o in p['orders']}
    staff=defaultdict(Counter)
    for a in c['events']:
        w=a['worker'];k=a['kind'];length=a['finish']-a['begin']
        if k=='busy' or (a.get('locked') and k!='transfer'):continue
        z=staff[w]
        z['overtime']+=a['overtime_minutes']
        if k=='transfer':
            z['travel']+=length
            z['travel_overtime']+=a['overtime_minutes']
            z[a['tier']]+=length
        if k=='work' and a['order'] in orders:
            z['people']=1
            z['work']+=length
            if companies[w]!=orders[a['order']]:
                z['loans']=1
                z['loanWork']+=length
    for key in ('people','loans','loanWork','travel','overtime','work'):
        require(sum(x[key] for x in staff.values())==m[key],'账实不符 '+key)
    require({w for w,z in staff.items() if z['loans']}==set(m['borrowed']),'借调工号不符')
    return m,staff


def verified(d,source,candidates):
    """No unverified totals or out-of-scope schedules enter the price comparison."""
    digest=v.stamp(d)
    base=None;data=[];seen={'S27'}
    old=set()
    for cid,name,x in [('S27','原班表',source),*candidates]:
        if base:
            require(type(cid)==str and cid and cid not in seen,'候选编号异常')
            seen.add(cid)
        m,accounts=reconcile(d,x['rows'],x['briefings'],x.get('cap'))
        if 'm' in x:
            require(all(k in m and v.stamp(m[k])==v.stamp(z) for k,z in x['m'].items()),'候选已存统计不符 '+cid)
        people={w for w,z in accounts.items() if z['people']}
        if not base:base=m;old=people
        require(m['work']==base['work'] and m['levels']==base['levels'] and m['count']==base['count'],'工作量或选单不同')
        require(all(t<=base['resume'][k] for k,t in m['resume'].items()),'复机时间推迟')
        summary={k:m[k] for k in ('people','loans','travel','overtime','loanWork','work','count','brief','night','peak','resume','stop','finish')}
        summary['travel_overtime']=sum(z['travel_overtime'] for z in accounts.values())
        data.append(dict(id=cid,group=name,m=summary,added=len(people-old),removed=len(old-people),
                         fingerprint=v.stamp([x['rows'],x['briefings']])))
    require(digest==v.stamp(d),'原始输入被修改')
    return data
