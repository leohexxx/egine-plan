"""Render a standalone viewer, binding every band to the actual V8.6 audit clock."""
from pathlib import Path
import json, gzip
import samples86
import engine86

HOME=Path(__file__).resolve().parent
def collect():
    db={}
    for k,title in [('large','大型年修'),('annual','连续监护'),('pause','中断与复工'),('relief','单人接替')]:
        d=getattr(samples86,k)()
        raw=json.loads(gzip.decompress((HOME/'evidence/年修'/f'{k}.json.gz').read_bytes()))
        if raw['source']!=engine86.v.stamp(d):
            raise ValueError('原始样例变更 '+k)
        r=next(x for x in raw['options'] if x['id']==raw['choices']['fast'])
        m,clock,_=engine86.audit(d,r['rows'],r['briefings'],r['cap'])
        if m!=r['m']:
            raise ValueError('原始结果指标不一致 '+k)
        db[k]=dict(title=title,plan=d['plans'][0],workers=d['workers'],rows=r['rows'],m=m,
                   events=clock['events'],ref=r['id'])
        print(k,m['people'],m['count'],m['changes'],m['handover'])
    return db

if __name__=='__main__':
    text=(HOME/'gantt86.tpl').read_text(encoding='utf8')
    body=json.dumps(collect(),ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')
    (HOME/'V8.6年修甘特图.html').write_text(text.replace('@@DATA@@',body),encoding='utf8',newline='\n')
