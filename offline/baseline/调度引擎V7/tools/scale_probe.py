"""运行 python -B -X utf8 -m tools.scale_probe。仅验证短班模型的输入规模。"""
import csv
import hashlib
import json
import os
from pathlib import Path
import platform
from random import Random
from time import perf_counter

from planner.heuristics import heuristic
from planner.intake import inspect_plan
from planner.scoring import metrics
from planner.verify import check_schedule


OUT = Path(__file__).resolve().parents[1] / "results" / "scale"
CASES = [("T03", 150, 150, 20260103), ("T04", 400, 700, 20260104)]
GA_SEED, BUDGET = 113, 8
Q, E, W = "钳工", "电工", "焊工"


def generate(label, count, people, seed):
    """固定结构和种子。随机化单号、输入顺序、时长、部分工种及履历。"""
    rng = Random(seed)
    ids = [f"O{i+1:04d}" for i in range(count)]
    standards = [f"S{i+1:04d}" for i in range(count)]
    rng.shuffle(ids)
    workers, orders, mutex, witness = [], [], [], []
    for i in range(people):
        pos = i % 10
        main = (Q, Q, Q, Q, Q, Q, E, W, E, W)[pos]
        trades = {main: 2 if pos in (0, 2, 4, 6, 7, 8) else 1}
        if pos in (3, 5):
            trades[E if pos == 3 else W] = 1
        workers.append(dict(id=f"W{i+1:04d}", main=main, trades=trades,
                            history=rng.sample(standards, 4), available=[[0, 480]]))

    for i, oid in enumerate(ids):
        k = i % 10
        priority = ("P0", "P0", "P2", "P1", "P1", "P1", "P1", "P2", "P2", "P2")[k]
        trade = (E, W, E)[k] if k < 3 else rng.choice((E, W))
        chain = [(1, 2, {Q: 1}), (2, 3, {Q: 2}), (2, 3, {trade: 1}),
                 (3, 4, {Q: 1, trade: 1}), (4, 5, {Q: 1})]
        ops = []
        for j, (a, b, crew) in enumerate(chain):
            minutes = rng.choice((60, 90) if j == 3 else (30, 60))
            op = dict(id=f"s{j+1}", start=a, end=b, minutes=minutes, crew=crew)
            if j == 1:
                op["grades"] = {Q: [2, 1]}
            ops.append(op)
        order = dict(id=oid, standard=standards[i], priority=priority, steps=ops)
        if k == 0:
            order["requires"] = [dict(at=1, order=ids[i+2], node=2)]
        if k == 6:
            order["requires"] = [dict(at=3, order=ids[i-j], node=3) for j in (6, 5)]
        if k == 7:
            order["requires"] = [dict(at=2, order=ids[i+1], node=2)]
        if k in (3, 5):
            mutex.append([ids[i-2 if k == 3 else i-1], oid])
        orders.append(order)

        # 只为原始 P0 与其整单前置构造独立见证。每组用九名不同人员。
        # 0 号单延后 60 分钟，覆盖 2 号单首工序的最大时长。
        if k < 3:
            base = i - k
            q1, q2, tech = (workers[base+m]["id"] for m in (2*k, 2*k+1, 6+k))
            at = {1: 90 if k == 0 else 30}
            for op in ops:
                begin = at[op["start"]]
                end = begin + op["minutes"]
                at[op["end"]] = max(end, at.get(op["end"], 0))
                crew = {role: ([q1, q2][:n] if role == Q else [tech])
                        for role, n in op["crew"].items()}
                witness.append(dict(order=oid, step=op["id"], begin=begin, finish=end, crew=crew))
    rng.shuffle(orders)
    rng.shuffle(workers)
    return dict(plan=label, window=480, delivery=30, restart=30, tick=30, tolerance=30,
                workers=workers, orders=orders, mutex=mutex), witness


def run_case(label, count, people, seed):
    t0 = perf_counter()
    data, witness = generate(label, count, people, seed)
    generated = perf_counter() - t0
    digest = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    t0 = perf_counter()
    checked = inspect_plan(data)
    if checked["errors"] or checked["blocked"]:
        raise ValueError(checked["errors"][:3])
    issues = check_schedule(data, witness, required=checked["required"])
    if issues:
        raise ValueError(issues[:3])
    initial = perf_counter() - t0
    for method, budget in (("SGS", 1), ("GA", BUDGET)):
        t0 = perf_counter()
        rows = heuristic(data, genetic=method == "GA", seed=GA_SEED, evaluations=budget)
        elapsed = perf_counter() - t0
        issues, verify_seconds, score = [], None, {}
        status = "未找到方案"
        if rows is not None:
            t0 = perf_counter()
            issues = check_schedule(data, rows, required=checked["required"])
            verify_seconds = perf_counter() - t0
            status = "未通过" if issues else "通过"
            if not issues:
                score = metrics(data, rows)
        selected = set(score.get("selected", []))
        entry = dict(case=label, input_seed=seed, input_sha256=digest, orders=count,
                     operations=count*5, workers=people, required=len(checked["required"]),
                     algorithm=method, ga_seed=GA_SEED if method == "GA" else None,
                     evaluations=budget, generate_s=generated, precheck_witness_s=initial,
                     solve_s=elapsed, verify_s=verify_seconds, status=status)
        for p in ("P0", "P1", "P2"):
            group = {o["id"] for o in data["orders"] if o["priority"] == p}
            entry[p + "_total"] = len(group)
            entry[p + "_done"] = len(selected & group) if score else None
        for field in ("people", "peak", "resume", "cost"):
            entry[field] = score.get(field)
        entry["issues"] = "；".join(issues[:3])
        print(label, method, status, f"{elapsed:.3f} s", flush=True)
        yield entry


def report(runs):
    def num(value):
        if value is None:
            return "—"
        return f"{value:.4f}" if isinstance(value, float) else str(value)

    lines = [
        "# T03 与 T04 单班规模试验",
        "",
        "本次只看大批工单能否进入短班模型、启发式方法能排出什么结果，以及结果能否通过独立检查。"
        "每种规模只测一份合成输入，每种算法各运行一次。两种规模都不构成完整业务验收。",
        "",
        "## 结果",
        "",
        "各级按原始优先级列出完成数与总数。必做范围同时包含 P0 的 P2 整单前置。"
        "复机从停机起按分钟计，包含两端预留。用人为实际去重人数，峰值按同一时刻统计。",
        "",
        "| 样例 | 方法 | 独立核验 | P0 | P1 | P2 | 用人 | 峰值 | 复机分钟 | 匹配罚分 |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in runs:
        counts = [num(r[p + "_done"]) + "/" + str(r[p + "_total"]) for p in ("P0", "P1", "P2")]
        fields = [r["case"], r["algorithm"], r["status"], *counts,
                  *(num(r[k]) for k in ("people", "peak", "resume", "cost"))]
        lines.append("| " + " | ".join(fields) + " |")
    lines += [
        "",
        "仅对返回班表且核验通过的结果计算人员和工期。未找到方案不能推断无解。"
        "比较时先看必做履约，再依次看 P1、P2、复机分钟和匹配罚分。结果均无全局最优性证明。",
        "",
        "## 同机单次耗时",
        "",
        "| 样例 | 方法 | 生成输入含见证（秒） | 预检和见证校验（秒） | 求解（秒） | 独立验算（秒） |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for r in runs:
        fields = [r["case"], r["algorithm"],
                  *(num(r[k]) for k in ("generate_s", "precheck_witness_s", "solve_s", "verify_s"))]
        lines.append("| " + " | ".join(fields) + " |")
    lines += [
        "",
        "同一规模的两行共用一次生成和预检。求解含各自的候选集构建，验算单计，"
        "不含导入模块、汇总指标与写报告。测试机器可能同时运行其他进程，"
        "不能据此承诺生产耗时或判断 1 分钟、5 分钟目标是否达标。",
        "",
        "## 场景和复现",
        "",
        f"- 环境为 {platform.system()} {platform.release()}，{platform.machine()}，"
        f"Python {platform.python_version()}，逻辑处理器数 {os.cpu_count()}。",
    ]
    for r in runs[::2]:
        lines.append(f"- {r['case']} 固定种子 {r['input_seed']}，{r['orders']} 张单，"
                     f"{r['operations']} 道工序，{r['workers']} 名在册人员，"
                     f"计入必要前置后共 {r['required']} 张必做单。")
    lines += [
        "- 8 小时停机，交付与恢复各 30 分钟，可排 7 小时，时间粒度 30 分钟。"
        "每单 5 道工序，含并行汇合和两名钳工中至少一名达到二级的组合要求。"
        "每 10 单含 4 条跨单依赖和 2 对互斥，组间共享人员。"
        "两种规模使用同一生成规则，但 T04 人员相对单量更充裕。",
        "- 每组构造必做单及全部前置的班表见证，运行前按原始需求独立校验。"
        "见证只说明必做范围存在可行排法，不提供给求解器。独立验算检查窗口、整单完整性、"
        "节点依赖、施工互斥、资格等级、人员可用性和重复占用。",
        f"- SGS 确定性解码一次。GA 种子 {GA_SEED}，共 {BUDGET} 次评估，含一次 SGS 初始解。"
        "两者共用解码器，计算预算不同，不能把差异单独归因于搜索方法。",
        "- 限同一施工区域、单一短班、整道工序固定人员。尚未覆盖跨班疲劳、转场、"
        "拆分和换人、真实机组工艺及其他未纳入的现场约束。",
        "- 在 V7 根目录运行 `python -B -X utf8 -m tools.scale_probe`。"
        "[逐次记录](runs.csv)含输入摘要、实测耗时和校验信息。",
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    records = [row for scenario in CASES for row in run_case(*scenario)]
    OUT.mkdir(exist_ok=True, parents=True)
    with (OUT / "runs.csv").open("w", encoding="utf-8-sig", newline="") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=records[0].keys())
        writer.writeheader()
        writer.writerows(records)
    (OUT / "规模试验.md").write_text(report(records), encoding="utf-8")
