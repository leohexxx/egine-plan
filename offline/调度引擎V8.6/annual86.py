"""Rebuild the full handover witnesses, not only totals."""
from engine86 import HOME, solve, v, audit
import samples86 as s
import csv

def main():
    ev=HOME/'evidence/年修'
    ev.mkdir(exist_ok=True,parents=True)
    summary=[]
    for f in (s.annual,s.pause,s.relief,s.large):
        d=f()
        res=solve(d,seconds=45)
        v.require(res['status']=='feasible' and v.stamp(d)==res['source'],f.__name__)
        for r in res['options']:
            m,clock,_=audit(d,r['rows'],r['briefings'],r['cap'])
            v.require(m==r['m'],'复核不符')
            summary.append([f.__name__,r['id'],r['id']==res['choices']['fast'],m['count'],len(r['rows']),
                            m['work']/60,m['people'],m['loans'],m['peak'],m['splits'],m['changes'],m['handover']/60,
                            m['travel']/60,m['overtime']/60,m['night']/60,m['stop']/60,res['elapsed']])
        v.save(ev/(f.__name__+'.json.gz'),res)
        v.save(ev/(f.__name__+'.input.json.gz'),d)
        print(f.__name__,res['status'],len(res['options']),res['elapsed'])
    with (ev/'各样例候选.csv').open('w',encoding='utf-8-sig',newline='') as fh:
        out=csv.writer(fh,lineterminator='\n')
        out.writerow(['样例','编号','工期优先','单量','工序片段','施工人时','去重人数','借调人数','施工峰值','中断次数','换岗人次','接班提前人时（含在转场内）','转场人时','加班人时','夜间人时','累计台时','本轮秒'])
        out.writerows(summary)

if __name__=='__main__':
    main()
