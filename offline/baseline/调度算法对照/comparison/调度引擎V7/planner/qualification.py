"""A trade in trades is a confirmed qualification. Optional validity may narrow it."""
def qualified(worker, trade, a, b):
    if trade not in worker["trades"]:
        return False
    validity = worker.get("validity", {})
    if trade not in validity:
        return True
    covered = a
    for start, end in sorted(validity[trade]):
        if type(start) is not int or type(end) is not int or start >= end:
            raise ValueError("证书有效时段错误")
        if start <= covered < end:
            covered = end
    return covered >= b


def certificate_needs(order, step):
    """整单要求按工种继承，工序只可追加证书。"""
    general, local = order.get("certificates", {}), step.get("certificates", {})
    roles = set(step.get("crew", order.get("crew", {})))
    all_roles = roles | {t for s in order.get("steps", []) if isinstance(s,dict)
                         for t in s.get("crew", {}) or {}}
    for source, allowed in ((general,all_roles), (local,roles)):
        if (not isinstance(source,dict) or source.keys()-allowed or
                any(not isinstance(names,list) or any(not isinstance(n,str) or not n.strip()
                    for n in names) for names in source.values())):
            raise ValueError("附加证书须按施工工种列明名称")
    return {t: sorted(set(general.get(t,[])+local.get(t,[]))) for t in sorted(roles)
            if t in general or t in local}


def certified(worker, names, a, b):
    """每种附加证书都要覆盖整段，连续的续证区间可以拼接。"""
    if not isinstance(names, list) or any(not isinstance(n, str) or not n.strip() for n in names):
        raise ValueError("证书要求须列明证书名称")
    for name in names:
        certs = worker.get("certificates", {})
        if not isinstance(certs, dict) or not isinstance(certs.get(name, []), list):
            raise ValueError("证书有效期须按证书名称列出时段")
        windows = certs.get(name, [])
        if not all(isinstance(p, (list, tuple)) and len(p) == 2 and
                   type(p[0]) is type(p[1]) is int and p[0] < p[1] for p in windows):
            raise ValueError(f"{name} 证书时段无效")
        until = a
        for start, end in sorted(windows):
            if start <= until < end:
                until = end
        if until < b:
            return False
    return True
