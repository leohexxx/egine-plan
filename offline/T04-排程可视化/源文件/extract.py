"""Build a sealed T04 snapshot, without changing the scheduler or its source data."""
from pathlib import Path
import json,gzip,hashlib,random
from collections import Counter
here=Path(__file__).resolve().parent
root=here.parent/'egine-plan-hybrid/offline'
src=root/'调度引擎V8.2/班表示例/T04'
def read(p):
 b=p.read_bytes()
 return json.loads(gzip.decompress(b) if p.suffix=='.gz' else b)

data=read(src/'原输入.json')
old=read(root/'调度引擎V8.1/runs/day/T04-v81.json.gz')
new=read(src/'诊断.json.gz')
sig=hashlib.sha256(json.dumps(data,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
assert new['input']==old['input']==sig
rel=new['choices']['primary']['release']
choices=[old['primary'],rel['fixed']['result'],rel['retimed']['result']]
data['plans']=[]
for q,n,label,ver in zip(choices,[689,622,318],['原始排程','固定时刻','窗口调时'],['8.1','8.2','8.2']):
 rows=q['rows']
 used={w for x in rows for crew in x['crew'].values()for w in crew}
 assert len(used)==n and len(rows)==1795 and len(q['selected'])==359
 assert sum((x['finish']-x['begin'])*sum(len(c)for c in x['crew'].values())for x in rows)==132300
 assert set(q['selected'])==set(choices[0]['selected'])=={x['order']for x in rows}
 assert not q['briefings'] and not q['overtime'] and not q['transfer']
 data['plans'].append(dict(label=label,rows=rows,n=n,version=ver))
data['orders'].sort(key=lambda o:o['standard'])
data['workers'].sort(key=lambda w:w['id'])
rng=random.Random(8204)
family='李王张刘陈黄周吴赵孙朱徐马胡郭何林高罗郑梁谢宋唐许韩冯邓曹彭曾肖田董潘袁蔡蒋余于杜程苏魏吕丁任沈姚卢姜崔钟方侯汪邹叶余'
given='志军文伟明华强亮涛海东国勇杰斌建峰俊刚新伟平宁凯鹏飞浩川波康毅诚瑞远阳磊嘉鑫超泽星天思宇安振宏博恒胜成松然'
known=set()
def name():
 while True:
  n=rng.choice(family)+rng.choice(given)+(rng.choice(given)if rng.random()<.72 else '')
  if n not in known:
   known.add(n)
   return n
for idx,w in enumerate(data['workers']):
 w.update(name=name(),team='检修'+str(idx%35+1).zfill(2)+'班')
for i,o in enumerate(data['orders']):
 head=['传动辊组','输送辊道','主减速机','液压泵站','冷却水泵','导向辊','卷取装置','夹送辊','张紧装置','除尘风机','横移机构','传动主轴','冷却装置','支撑辊','升降台','压下机构','联轴器','循环水泵','润滑站','矫直机'][i%20]
 electric='电工'in o['steps'][2]['crew']
 o.update(name=f'{i//20+1:02}号{head}检修',team='检修'+str(i%35+1).zfill(2)+'班')
 for s,n in zip(o['steps'],['拆护罩','机械拆检','电气检测'if electric else'焊缝检查','联调复装'if electric else'组对焊接','复核']):
  s.update(name=n)
data.update(signature=sig,mock=['姓名','项目名称','工序名称','班组'])
(here/'data.json').write_bytes(json.dumps(data,ensure_ascii=False,separators=(',',':')).encode())
print(len(data['workers']),len(data['orders']),sig,[len(p['rows']) for p in data['plans']])
