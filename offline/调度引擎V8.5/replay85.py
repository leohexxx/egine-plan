"""Recheck every saved option against the current admission code. Keep the cold runs intact."""
import csv,hashlib
from pathlib import Path
from engine85 import HOME, v, audit, sample, choose


def main():
    ev=HOME/'evidence'
    digest=hashlib.sha256()
    for name in ['engine85.py','allocator85.py','history85.py','pair85.py']:
        digest.update((HOME/name).read_bytes())
    rows=[]
    for file in sorted((ev/'V85').glob('*.json.gz')):
        key=file.name.split('.')[0]
        record=v.read(file)
        d=sample(int(key.split('-')[0]))
        v.require(record['source']==v.stamp(d),'输入不匹配')
        for r in record['options']:
            m=audit(d,r,r['cap'])
            v.require(m==r['m'] and m['loans']<=record['limit'],r['id'])
            rows.append([key,r['id'],m['loans'],m['people'],m['work'],m['stop'],digest.hexdigest(),'通过'])
        ranking=choose(record['options'],record['begins'],limit=record['limit'])
        v.require(all(record[k]==x for k,x in ranking.items()),'推荐顺序有变')
        print(key,len(record['options']),record['choices'],flush=True)
    target=ev/'复核/当前引擎复验.csv'
    with target.open('w',encoding='utf-8-sig',newline='') as f:
        out=csv.writer(f,lineterminator='\n')
        out.writerow(['样例','方案','实借','施工人数','施工人分','累计台分','四个核心文件合并SHA256','当前引擎复验'])
        out.writerows(rows)


if __name__=='__main__':
    main()
