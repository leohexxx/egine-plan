"""按固定种子生成单机组短班输入，不根据任何求解结果筛选样本。"""
from random import Random


def make_case(seed: int, size: int = 6) -> dict:
    """6 单配 10 人，30 单配 50 人。相邻种子在紧、宽停机窗口之间切换。"""
    if type(size) is not int or size < 6:
        raise ValueError("对照样例至少需要 6 张委托单")
    rng = Random(seed)
    window = (240, 480, 300, 420, 360)[seed % 5]
    fitter, welder, electrician = "钳工", "焊工", "电工"
    standards = [f"S{i:03d}" for i in range(1, size + 1)]
    ids = [f"O{i:03d}" for i in range(1, size + 1)]
    rng.shuffle(ids)

    # 每十人一名高级焊工，另有一名兼具普通焊工资格的钳工。
    # 保留完整主班，同时让部分人员晚到或早退，所有工单共享同一资源池。
    workers = []
    for i in range((size * 5 + 2) // 3):
        pos = i % 10
        main = welder if pos == 0 else electrician if pos < 4 else fitter
        trades = {main: 2 if pos in (0, 1, 4) else rng.choice((1, 1, 2))}
        if pos == 5:
            trades[welder] = 1
        if pos == 3:
            trades[fitter] = 1
        begin, end = 0, window
        if pos in (2, 6, 8):
            begin = rng.choice((60, 90))
        if pos in (3, 7, 9):
            end -= rng.choice((60, 90))
        workers.append(dict(id=f"W{i+1:03d}", main=main, trades=trades,
                            available=[[begin, end]],
                            history=rng.sample(standards, rng.randint(1, min(size, 4)))))

    def step(sid, a, b, minutes, crew, skilled=None):
        item = dict(id=str(sid), start=a, end=b, minutes=minutes, crew=crew)
        if skilled:
            item["grades"] = {skilled: [2, 1]}
        if not crew:
            item["kind"] = "wait"
        return item

    orders, mutex = [], []
    # 六单一组，跨单依赖与互斥只在组内产生，组间仍竞争同一批技术人员。
    # 只让部分 P2 成为必要前置。工序数量和工时独立于调度算法。
    for i in range(size):
        pos = i % 6
        order = dict(id=ids[i], standard=standards[i],
                     priority=("P2", "P0", "P0", "P1", "P1", "P2")[pos])
        short = rng.choice((30, 60))
        if pos == 0:
            ops = [step(1, 1, 2, short, {fitter: 2}, fitter)]
        elif pos == 1:
            ops = [step(1, 1, 2, short, {welder: 1}, welder),
                   step(2, 2, 3, 30, {fitter: 1})]
            order["requires"] = [dict(at=1, order=ids[i-1], node=2)]
        elif pos == 2:
            # 两个工序汇到同一节点，后续作业需同时等齐。
            ops = [step(1, 1, 2, short, {electrician: 1}),
                   step(2, 1, 2, 30, {fitter: 1}),
                   step(3, 2, 3, short, {electrician: 1}, electrician)]
        elif pos == 3:
            ops = [step(1, 1, 2, rng.choice((60, 90, 120)), {welder: 1, fitter: 1}, welder)]
            if rng.choice((True, False)):
                ops.append(step(2, 2, 3, 30, {}))
            mutex.append([ids[i-1], ids[i]])
        elif pos == 4:
            ops = [step(1, 1, 2, short, {electrician: 1, fitter: 1}),
                   step(2, 2, 3, rng.choice((60, 90)), {welder: 1})]
            order["requires"] = [dict(at=2, order=ids[i-2], node=2)]
        else:
            ops = [step(1, 1, 2, rng.choice((60, 90, 120)), {welder: 1}, welder)]
            mutex.append([ids[i], ids[i-1]])
        order["steps"] = ops
        orders.append(order)
    rng.shuffle(orders)
    return dict(plan=f"case-{size}-{seed}", window=window, tick=30, delivery=30,
                restart=30, tolerance=30, workers=workers, orders=orders, mutex=mutex)
