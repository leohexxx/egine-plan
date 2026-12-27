"""Independent V8.8 analysis entry. Proposals never modify production records."""
from pathlib import Path
import argparse
from bridge88 import HOME,OLD,E,v
import upper88,lower88,gap88,priority88,live88

def execute(mode,pack):
    d=pack['case']
    q=pack['request']
    if mode=='lower':return lower88.run(d,**q)
    return {'upper':upper88,'gap':gap88,'counts':priority88,'live':live88}[mode].run(d,q)


def sample(mode,size,scenario):
    if mode=='live':
        d,q=live88.demo()
    elif mode=='counts':
        blob=v.read(E/f'分层/{size}-资格限额.json.gz')
        d,q=blob['case'],dict(roster=blob['result']['roster'])
    else:
        d,s=priority88.baseline(size)
        if mode=='lower':q=dict(roster=s)
        else:q=dict(source=s,**upper88.SCENES[scenario])
    return dict(case=d,request=q)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=['gap','upper','lower','live','counts'])
    arg=parser.add_mutually_exclusive_group(required=True)
    arg.add_argument('--input',type=Path)
    arg.add_argument('--demo',action='store_true')
    parser.add_argument('--size',type=int,default=500,choices=[500,1000])
    parser.add_argument('--scenario',choices=list(upper88.SCENES),default='保限')
    parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args()
    if args.out.exists() or not args.out.name.endswith(('.json','.json.gz')):
        parser.error('请选择新建的 JSON 或 JSON.GZ 文件')
    data=sample(args.mode,args.size,args.scenario) if args.demo else v.read(args.input)
    res=execute(args.mode,data)
    v.save(args.out,res)
    print(args.mode,res.get('status'),args.out)
    if args.mode=='gap':
        for key,x in res['intervals'].items():print(key,x['lower'],x['upper'],'净减',x['minimum_saved'])
    if res.get('status') in ('review','unknown','capacity_conflict'):
        raise SystemExit(2)

if __name__=='__main__':main()
