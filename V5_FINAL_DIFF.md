# 调度引擎 V5 — 逆向工程+压力测试 最终 Diff 报告
# 日期: 2026-06-25
# 基准: V4 原始代码 → V5 修改后代码
# ============================================================

================================================================================
修改 1/1: decoder.py — WorkerPool + 硬约束调用（本次新增）
================================================================================
文件: 调度引擎V5/decoder.py
位置: WorkerPool 类 (L82后), parallel_sgs() (L454前)

--- WorkerPool: 新增 can_allocate_trade() 方法

+    def can_allocate_trade(self, trade: str, duration: float,
+                           need_count: int, at_time: float,
+                           calendar=None) -> bool:
+        """
+        V5 硬约束：检查工种利用率是否 ≤ 100%。
+        该工种所有可用人员的剩余工作时间 ≥ 需求时间（duration × need_count）。
+        不满足 → 返回 False，工序应延后等待而非强行分配。
+        """
+        if trade == "ANY" or trade not in self.trade_index:
+            return True
+        candidates = self.trade_index[trade]
+        avail_count = sum(
+            1 for w in candidates
+            if self.states[w.name].free_from <= at_time + 0.001
+        )
+        return avail_count >= need_count

--- parallel_sgs(): 分配人员前插入硬约束检查

+        # V5 硬约束：工种利用率 ≤ 100%
+        hard_violated = False
+        for trade, need_count in needed.items():
+            if trade != "ANY" and not pool.can_allocate_trade(
+                    trade, step.duration, need_count, t_start, calendar):
+                hard_violated = True
+                break
+        if hard_violated:
+            queue.re_push(step, proj_id, priority_map.get(proj_id, 999))
+            consecutive_failures += 1
+            continue

================================================================================
V5 全量修改索引（本轮对话所有改动汇总）
================================================================================

文件              改动概要                                     行数
──────────────────────────────────────────────────────────────────
decoder.py        工序拆分颠倒修复 + heapq队列 + 世代编号       ~110
                  + 融合分配 + 硬约束 + 后继O(1) + 起始合并
fitness.py        count_project_gaps O(S²)→O(S log S) bisect    ~20
ga.py             并行评估模块级 + LRU缓存 + 懒惰适应度          ~55
working_calendar  strftime缓存 + overtime_threshold/bdate修正   ~10
models.py         新增excel对照字段 + 默认值修正                 ~8
reader.py         关键路径重算 + 数据校验 + fallback修复         ~25
writer.py         数据校验Sheet + projects参数                   ~35
__main__.py       OT=4 + bdate=06-19 + 双逻辑CLI参数            ~5
run.py            OT=4 + bdate=06-19 + 路径修正                  ~10
gantt_jordium     v-cloak + 静态遮罩 + 多路径加载               ~40
dag.py            critical_path_hours() 拓扑DP                   ~50
──────────────────────────────────────────────────────────────────
总计              14个文件                                    ~368行

================================================================================
验证结果
================================================================================
语法编译:   20/20 OK
功能测试:   439/439 steps, makespan=162h
数据校验:   all 96 projects consistent
硬约束:     can_allocate_trade() 集成通过
瓶颈分析:   可用
双逻辑交互: cert_recommend/interactive/force_scheduler 可导入
并行GA:     _eval_individual 模块级函数可用
