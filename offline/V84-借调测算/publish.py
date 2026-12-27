"""Bundle the study, all verified schedules and the archived Gantt viewer offline."""
from pathlib import Path
import json,base64
from limited import HERE, V84
import build84
from audit import OUT

def build():
    data=(OUT/'summary.json').read_text(encoding='utf8')
    db=json.loads(data)
    blob=(HERE/'outputs/blob.json').read_text(encoding='utf8')
    assert len(json.loads(blob))==len(db['cases'])+2
    gantt=build84.render('PAYLOAD')
    a=gantt.index("${C.id==='four'?btn('support'")
    b=gantt.index('}'+chr(96)+';',a)+1
    gantt=gantt[:a]+gantt[b:]
    gantt=gantt.replace('四机组联合定修','试验对比').replace('多机组联合排程','借调方案对比')
    a=gantt.index("${C.id==='four'?",gantt.index('function summary()')) if "${C.id==='four'?" in gantt[gantt.index('function summary()'):] else None
    if a is not None and 'V8.1 和 V8.2' in gantt[a:a+1150]:
        b=gantt.index('<h3>查看差异',a)
        gantt=gantt[:a]+'<p>本页只读，调整前后分别对应主表中选定的两个候选。借调人数按跨单位实际施工工号去重。</p>'+gantt[b:]
    gantt=gantt.replace("base='unit';next='company';initIndex()","base=db.left;next=db.right;initIndex()")
    assert 'base=db.left' in gantt and '"PAYLOAD"' in gantt
    doc=(HERE/'dashboard.tpl').read_text(encoding='utf-8')
    doc=doc.replace('@@CASES@@',data).replace('@@BLOB@@',blob).replace('@@FRAME@@',base64.b64encode(gantt.encode()).decode())
    path=HERE/'借调人数与收益.html'
    path.write_text(doc,encoding='utf-8',newline='\n')
    print(len(db['cases']),path.name,path.stat().st_size)

if __name__=='__main__':
    build()
