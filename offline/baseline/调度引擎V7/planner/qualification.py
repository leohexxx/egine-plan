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
