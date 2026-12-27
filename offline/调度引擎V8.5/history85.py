"""Read-only, optional memory library. A matching hash is a filter, never approval."""
from allocator85 import HOME,v


def matches(data):
    study=HOME.parent/'V84-借调测算'
    index=study/'结果/summary.json'
    if not index.exists():
        return
    source=v.read(index)
    if source.get('source')!=v.stamp(data):
        return
    # Keep meaningful speed/loan tradeoffs plus original fastest extremes.
    records=source['cases']
    byid={r['id']:r for r in records}
    best=min(r['stop'] for r in records)
    tied=[r for r in records if r['stop']==best]
    order=[*reversed(source['curve']),min(tied,key=lambda r:(r['loans'],r['people']))['id'],
           min(tied,key=lambda r:r['people'])['id'],
           min(tied,key=lambda r:r['travel']+r['overtime'])['id']]
    for key in dict.fromkeys(order):
        file=(study/byid[key]['file']).resolve()
        if not file.is_relative_to(study.resolve()) or not file.is_file():
            continue
        r=v.read(file)
        if r.get('source')==source['source']:
            yield dict(rows=r['rows'],briefings=r['briefings'],original=key)


def reviewed(data):
    from engine85 import audit
    for k,r in enumerate(matches(data),1):
        try:
            m=audit(data,r)
        except (ValueError,TypeError,KeyError):
            continue
        yield dict(id='H%02d'%k,phase='借调专题复核',cap=None,m=m,**r)
