"""Restart alternatives. Only complete, previously checked order subgraphs may be pinned."""
from collections import defaultdict
from copy import copy


def retention_sets(net,rows):
    by_order=defaultdict(list)
    for r in rows:
        by_order[r["order"]].append(r)
    retained=set(by_order)
    layers=[]
    # Protection is temporary. Release optional and then important orders.
    # Dependencies must follow every retained operation into the proposal.
    for allowed in (("P0","P1","P2"),("P0","P1"),("P0",)):
        keep={oid for oid in retained if net.orders[oid]["priority"] in allowed}
        todo=list(keep)
        while todo:
            k=todo.pop()
            for ancestor in net.ancestors[k]-keep:
                if ancestor not in retained:
                    raise ValueError("原班表缺少保留项目的前置")
                keep.add(ancestor)
                todo.append(ancestor)
        for numerator in (4,3,2,1) if allowed==("P0",) else (4,):
            selected=set(sorted(keep)[:(len(keep)*numerator+3)//4])
            # A subset is admissible only with every predecessor pinned.
            todo=list(selected)
            while todo:
                node=todo.pop()
                newer=net.ancestors[node]-selected
                todo.extend(newer)
                selected.update(newer)
            if selected and (not layers or len(layers[-1][0])>len(selected)):
                layers.append((selected,[r for oid in sorted(selected) for r in by_order[oid]]))
    return layers


def diversified(net,mode):
    """Create a shallow alternative of the same network, modifying only cost tie-breaks."""
    d=copy(net)
    d.roles={}
    requested={slot[1] for slots in net.roles.values() for slot in slots}
    assets=defaultdict(int)
    for wid,w in net.workers.items():
        for trade in set(w["trades"]) & requested:
            assets[trade]|=net.bit[wid]
    additional={}
    for t in requested:
        alternatives=0
        for other in requested-{t}:
            alternatives|=assets[other]
        additional[t]=alternatives
    for k,slots in net.roles.items():
        new=[]
        for total,trade,fit,prefer in slots:
            if mode=="specialist":
                m=additional[trade]
                tiers=tuple(x for mask in (~m,m) for p in prefer if (x:=p&mask))
            elif mode=="explore":
                tiers=(assets[trade],)
            else:
                raise ValueError(mode)
            new.append((total,trade,fit,tiers))
        d.roles[k]=new
    return d
