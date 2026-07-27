"""生成小型测试数据集: 3项目 + 7人员 + 清晰依赖链"""
from openpyxl import Workbook
from openpyxl.styles import Font

# ==================================================================
# 项目 Excel
# ==================================================================
wb = Workbook()

# Sheet 1: 基本信息
ws1 = wb.active
ws1.title = "基本信息"
h1 = ["标准项目编号*", "项目名称", "设备名称", "设备编码", "编制人*",
      "批准人*", "编制时间*", "批准时间*", "编制部门*", "厂部*",
      "骨干主力班组", "总工时", "项目时间/h", "动火等级*", "消防器材*"]
for c, h in enumerate(h1, 1):
    ws1.cell(row=1, column=c, value=h).font = Font(bold=True)

projects_info = [
    ["P_A", "更换泵电机", "1#泵站", "PUMP-001", "张三", "李四",
     "2026-07-01", "2026-07-01", "炼铁厂", "炼铁厂",
     "钳工班", 0, 0, "二级", "灭火器x2"],
    ["P_B", "更换冷却管道", "冷却系统", "COOL-001", "张三", "李四",
     "2026-07-01", "2026-07-01", "炼铁厂", "炼铁厂",
     "钳工班", 0, 0, "二级", "灭火器x2"],
    ["P_C", "更换变压器", "配电室", "TRANS-001", "张三", "李四",
     "2026-07-01", "2026-07-01", "炼铁厂", "炼铁厂",
     "电工班", 0, 0, "一级", "灭火器x4"],
]
for r, row_data in enumerate(projects_info, 2):
    for c, v in enumerate(row_data, 1):
        ws1.cell(row=r, column=c, value=v)

# Sheet 2: 工机具及材料 (空)
ws2 = wb.create_sheet("工机具及材料", 1)
ws2.cell(row=1, column=1, value="")

# Sheet 3: 工种投入
ws3 = wb.create_sheet("工种投入")
for c, h in enumerate(["标准项目编号*", "工种", "人数"], 1):
    ws3.cell(row=1, column=c, value=h).font = Font(bold=True)
trade_data = [
    ["P_A", "QG-钳工", 2], ["P_A", "QZ-起重", 1], ["P_A", "DG-电工", 1],
    ["P_B", "QG-钳工", 2], ["P_B", "HJ-焊接", 2],
    ["P_C", "DG-电工", 2], ["P_C", "QG-钳工", 1], ["P_C", "QZ-起重", 1],
]
for r, row_data in enumerate(trade_data, 2):
    for c, v in enumerate(row_data, 1):
        ws3.cell(row=r, column=c, value=v)

# Sheet 4: 工时工序 (核心!)
ws4 = wb.create_sheet("工时工序")
h4 = ["标准项目编号*", "点检员", "厂部", "作业区", "施工单位",
      "开始节点*", "结束节点*", "时间", "是否虚线*", "是否可打断*",
      "依赖项目编号", "依赖项目节点", "作业方法",
      '危险源<br>(从危险源种类中选取，多种危险源用","分隔)', "安全措施",
      '作业人员代码<br>(规则：工种+序号，序号中间用","分隔)',
      "作业人数", "工时", "使用工具材料编号", "技术要点"]
for c, h in enumerate(h4, 1):
    ws4.cell(row=1, column=c, value=h).font = Font(bold=True)

# 依赖链: P_A(无依赖) → P_B(依赖P_A) → P_C(依赖P_B)
# 共12道工序, 2处跨项目依赖

steps = []
p = None  # placeholder

# ===== P_A: 更换泵电机 (4步, 无跨项目依赖) =====
# [1]→[2] 检查确认 1h QGx2
steps.append(["P_A","赵六","炼铁厂","作业一区","钳工班", 1,2,None,"否","是",
              None,None, "检查确认", "触电","断电挂牌", "QG1,QG2",2,1.0,None,None])
# [2]→[3] 拆卸旧电机 3h QGx2+QZx1
steps.append(["P_A","赵六","炼铁厂","作业一区","钳工班", 2,3,None,"否","是",
              None,None, "拆卸旧电机", "起重伤害","起重机检查", "QG1,QG2,QZ1",3,3.0,None,None])
# [3]→[4] 安装新电机 4h QGx2+QZx1
steps.append(["P_A","赵六","炼铁厂","作业一区","钳工班", 3,4,None,"否","是",
              None,None, "安装新电机", "起重伤害","吊装方案", "QG1,QG2,QZ1",3,4.0,None,None])
# [4]→[5] 试运转 2h DGx1
steps.append(["P_A","赵六","炼铁厂","作业一区","钳工班", 4,5,None,"否","是",
              None,None, "试运转", "触电","绝缘防护", "DG1",1,2.0,None,None])

# ===== P_B: 更换冷却管道 (4步, 第3步依赖P_A[5]) =====
# [1]→[2] 排水泄压 1h QGx2
steps.append(["P_B","赵六","炼铁厂","作业一区","钳工班", 1,2,None,"否","是",
              None,None, "排水泄压", "烫伤","冷却后操作", "QG1,QG2",2,1.0,None,None])
# [2]→[3] 拆除旧管道 4h QGx2+HJx1
steps.append(["P_B","赵六","炼铁厂","作业一区","钳工班", 2,3,None,"否","是",
              None,None, "拆除旧管道", "起重高温","吊装降温", "QG1,QG2,HJ1",3,4.0,None,None])
# [3]→[4] 安装新管道 4h QGx2+HJx1 (依赖 P_A[5]=试运转)
steps.append(["P_B","赵六","炼铁厂","作业一区","钳工班", 3,4,None,"否","是",
              "P_A",5, "安装新管道", "起重高温","吊装降温", "QG1,QG2,HJ1",3,4.0,None,None])
# [4]→[5] 焊接固定 2h HJx2 (不可打断)
steps.append(["P_B","赵六","炼铁厂","作业一区","焊工班", 4,5,None,"否","否",
              None,None, "焊接固定", "火灾","配备灭火器", "HJ1,HJ2",2,2.0,None,None])

# ===== P_C: 更换变压器 (4步, 第3步依赖P_B[5]) =====
# [1]→[2] 断电确认 1h DGx1
steps.append(["P_C","赵六","炼铁厂","作业一区","电工班", 1,2,None,"否","是",
              None,None, "断电确认", "触电","验电", "DG1",1,1.0,None,None])
# [2]→[3] 拆除旧变压器 4h QGx1+DGx1
steps.append(["P_C","赵六","炼铁厂","作业一区","电工班", 2,3,None,"否","是",
              None,None, "拆除旧变压器", "触电起重","验电吊装", "QG1,DG1",2,4.0,None,None])
# [3]→[4] 安装新变压器 4h QGx1+QZx1 (依赖 P_B[5]=焊接固定)
steps.append(["P_C","赵六","炼铁厂","作业一区","电工班", 3,4,None,"否","是",
              "P_B",5, "安装新变压器", "触电起重","验电吊装", "QG1,QZ1",2,4.0,None,None])
# [4]→[5] 恢复送电 2h DGx2
steps.append(["P_C","赵六","炼铁厂","作业一区","电工班", 4,5,None,"否","是",
              None,None, "恢复送电", "触电","绝缘测试", "DG1,DG2",2,2.0,None,None])

for r, row_data in enumerate(steps, 2):
    for c, v in enumerate(row_data, 1):
        ws4.cell(row=r, column=c, value=v)

wb.save("测试数据_项目_小型.xlsx")
print("[OK] 测试数据_项目_小型.xlsx")

# ==================================================================
# 人员 Excel (7个人, 4个工种)
# ==================================================================
wb2 = Workbook()
ws = wb2.active
headers = ["姓名", "QG-钳工", "HJ-焊接", "DG-电工", "QZ-起重", "炼铁厂"]
for c, h in enumerate(headers, 1):
    ws.cell(row=1, column=c, value=h).font = Font(bold=True)

workers = [
    ["钳工A", "v", None, None, None, 20],      # 纯钳工, 20次经验
    ["钳工B", "v", None, None, "v", 15],       # 钳工+起重
    ["电工A", None, None, "v", None, 18],       # 纯电工
    ["焊工A", None, "v", None, None, 12],       # 纯焊工
    ["焊工B", None, "v", None, None, 10],       # 纯焊工
    ["焊工C", None, "v", None, None, 8],        # 纯焊工
    ["多能工", "v", "v", "v", None, 25],       # 钳工+焊工+电工(全能)
]
for r, row_data in enumerate(workers, 2):
    for c, v in enumerate(row_data, 1):
        ws.cell(row=r, column=c, value=v)

wb2.save("测试数据_人员_小型.xlsx")
print("[OK] 测试数据_人员_小型.xlsx")
print()
print("=== 数据集说明 ===")
print("3个项目: P_A(更换泵电机) -> P_B(更换冷却管道) -> P_C(更换变压器)")
print("  依赖链: P_B的第3步 依赖 P_A的第5步(试运转)")
print("          P_C的第3步 依赖 P_B的第5步(焊接固定)")
print("  每个项目4道工序, 共12道工序")
print()
print("7个人员: 钳工Ax2, 电工A, 焊工Ax3, 多能工")
print("  钳工A: QG-钳工")
print("  钳工B: QG-钳工 + QZ-起重")
print("  电工A: DG-电工")
print("  焊工A: HJ-焊接")
print("  焊工B: HJ-焊接")
print("  焊工C: HJ-焊接")
print("  多能工: QG-钳工 + HJ-焊接 + DG-电工 (全能)")
