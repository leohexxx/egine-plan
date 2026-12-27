"""Recheck real interim CLI output on unchanged input plus the declared strategy."""
from .ga_study import FOLDER,read,dump
from planner.multistart import replay as verify
from .ga_verify import expect

BASE=FOLDER.parent
OUT=BASE/"progress_probe"
FILES={"stream":"shared_scale/1000.input.json.gz","furnace":"furnace_probe/16h.input.json.gz"}


def _summarize(name,interim,final):
    data=read(BASE/FILES[name])
    if name=="furnace":
        data["briefing_strategy"]="release"
        expect(final["briefing_strategy"]=="release","缺少交底构造策略记录")
    expect(final["source"]["write_back"] is False and final["source"]["mode"]=="multistart",
           "须用只读联合试排入口")
    for item in [interim,final]:
        checked=verify(data,item)
        expect(checked["ok"],str(checked["errors"][:2]))
    expect(interim["interim"] and interim["best_attempt"]==interim["evaluated"] and
           not any(x["accepted"] for x in interim["trial_log"][:-1]) and
           final["trial_log"][:interim["evaluated"]]==interim["trial_log"] and
           interim["rank"]>=final["rank"] and interim["elapsed_seconds"]<=final["elapsed_seconds"],
           "首解与终版记录不一致")
    return dict(selected=len(final["selected"]),first_selected=len(interim["selected"]),
        first=interim["elapsed_seconds"],total=final["elapsed_seconds"],attempts=final["evaluated"],
        required=len(final["required"]),strategy=final.get("briefing_strategy","early"))


def collect():
    results={}
    for name in FILES:
        folder=BASE/"trials"/name
        first=read(next(folder.glob("*/verified-001.json")))
        end=read(next(folder.glob("*-multistart.json")))
        results[name]=_summarize(name,first,end)
        dump(OUT/(name+".first.json.gz"),first)
        dump(OUT/(name+".result.json.gz"),end)
    dump(OUT/"summary.json",results)
    return results


def replay():
    results={name:_summarize(name,read(OUT/(name+".first.json.gz")),read(OUT/(name+".result.json.gz")))
             for name in FILES}
    expect(results==read(OUT/"summary.json"),"主入口实测汇总与明细不符")
    return results


if __name__=="__main__":
    print(collect())
