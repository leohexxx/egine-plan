"""现场数据回放。只读还原 Excel 源记录，不改维标、单据、占用或确认意见。"""

from __future__ import annotations

from datetime import date, datetime
import json
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from openpyxl.utils.exceptions import InvalidFileException

# 同一份中文定义供导入器、生成器和字段字典使用。问号表示此列可空。
SCHEMA = {
    "回放范围": ["只填一行。公司层可额外扣除备料、外借等占用，机组净名单已扣除外部占用。", [
        ["统计截止日","日期","履历只计入截止日及以前的记录"],
        ["名单范围","公司|机组净名单","公司层接收外部占用，净名单不能重复扣减"],
        ["回放说明","文本?","说明脱敏数据批次、用途或假设"]]],
    "停机计划": ["只填一行。计划日零点为 0。另计交付与试车只填维标未覆盖的分钟数。", [
        ["计划号","编号","本次定年修计划唯一编号"],["计划日期","日期","停机的当地日期"],
        ["机组","文本","与适用维标一致"],["厂部","文本","用于前后转场判定"],
        ["停机时刻（分）","非负整数","当天零点起算，如 8 时填 480"],
        ["步长（分）","正整数","工序工时须按此步长填写"],
        ["总窗口（分）","正整数","含交付、施工及试车的停机分钟数"],
        ["另计交付（分）","非负整数","维标有交付时填 0"],
        ["另计试车（分）","非负整数","维标有试车时填 0"],
        ["允许夜间","是|否?","空白表示源记录未给出夜间许可，现场需要确认"]]],
    "工时规则": ["只填一行。连续上限必须低于 1440 分钟。参数须由现场确认，不照搬模拟值。", [
        ["连续上限（分）","正整数","累计有效工作不能达到 24 小时"],
        ["有效休息（分）","正整数","不足最短时长的休息不能重置累计工时"],
        ["滚动上限（分）","正整数","任意滚动 24 小时累计最大工作时间"],
        ["同机组（分）","非负整数","同机组不同设备之间"],
        ["同厂部（分）","非负整数","同厂部不同机组之间"],
        ["跨厂部（分）","非负整数","不同厂部之间"],
        ["接班赶路（分）","正整数?","未填时沿用同机组转场参数"]]],
    "夜间定义": ["按日内分钟填报。跨午夜拆为两行，终点最多 1440。", [
        ["开始（分）","非负整数","含起点，每日重复"],
        ["结束（分）","正整数","不含终点，每日重复"]]],
    "本次委托": ["同一计划不能重复引用相同标准项目。版本按基准日期选取，机组与设备都要一致。", [
        ["委托单号","编号","本次唯一"],["标准项目号","编号","对应标准版本"],
        ["指定版本","编号?","留空按基准日自动匹配唯一有效版本"],
        ["设备","文本","与标准版本登记的设备一致"],
        ["优先级","P0|P1|P2","必须实施、优先实施、允许延期"],
        ["派工班组","编号","实际接单班组"],["版本基准日","日期?","留空使用停机计划日期"]]],
    "标准版本": ["按标准项目号和版本分行。生效日算在内，失效日不算在内。同一标准的版本不能重叠。", [
        ["标准项目号","编号","跨版本保持一致"],["版本","编号","同一标准下唯一"],
        ["机组","文本","同一标准跨版本须一致"],["设备","文本","具体设备，如 1 号减速机"],
        ["生效日","日期","含当天"],["失效日","日期?","不含当天，未失效可留空"]]],
    "版本工序": ["版本与工序号共同定位。工时仅用维标，扫码不推算工时。无人等待不列人工定员。", [
        ["标准项目号","编号","对应标准版本"],["版本","编号","对应标准版本"],
        ["工序号","编号","同标准同版本内唯一"],["开始节点","整数","同起点可并行"],
        ["结束节点","整数","同终点须全部完成"],["持续（分）","正整数","填整段持续分钟数，无须乘人数"],
        ["工序类型","施工|无人等待","无人等待连续占自然时间"]]],
    "版本定员": ["一道工序按工种分行。最低等级与达标人数成对填写，达标人数已包含在总人数中。", [
        ["标准项目号","编号","对应版本工序"],["版本","编号","对应版本工序"],
        ["工序号","编号","对应版本工序"],["工种","文本","须与工种等级一致"],
        ["人数","正整数","施工期间同时到位人数"],["最低等级","正整数?","无等级要求时留空"],
        ["达标人数","正整数?","须达到最低等级的人数"]]],
    "标准搭接": ["多条依赖逐行填写，全部满足才能开工。前置节点可输入整数或“末节点”。", [
        ["标准项目号","编号","受限的标准项目"],["版本","编号","受限项目的适用版本"],
        ["本单起点","整数","受限工序的开始节点"],["前置标准项目号","编号","前置项目所用标准号"],
        ["前置节点","节点","填结束节点编号或末节点"]]],
    "搭接确认": ["按原始版本逐条确认。申请修订仅登记待办，只有本次解除才排除该条依赖。", [
        ["计划号","编号","只对这次计划有效"],["目标委托单","编号","受限的本次委托单"],
        ["标准项目号","编号","受限单引用的标准"],["版本","编号","受限单引用的版本"],
        ["本单起点","整数","与原始标准搭接一致"],["前置标准项目号","编号","对应原始搭接"],
        ["前置节点","节点","填编号或末节点，与原始搭接一致"],
        ["确认动作","保留|本次解除|申请修订","申请修订不会自动更新标准或解除依赖"],
        ["确认人代号","编号","记录点检或管理人员的脱敏代号"],["原因","文本","说明本次决定及依据"]]],
    "人员档案": ["人员号必须唯一。扫码关联码用同一脱敏规则生成，切勿使用真实手机号。", [
        ["人员号","编号","本次人员唯一标识"],["所属班组","编号","用于统计班组履历"],
        ["主工种","文本","本人优先工种，合格工种另列"],
        ["扫码关联码","编号?","代替手机号，与扫码记录采用相同脱敏值"],
        ["专门保驾","是|否?","留空为常规人员"]]],
    "工种等级": ["每人每个合格工种一行。主工种也须登记。", [
        ["人员号","编号","对应人员档案"],["合格工种","文本","可独立承担的工种"],
        ["等级","非负整数","0 表示无细分等级"]]],
    "资格时段": ["相对停机的分钟区间。工种资格与专项证件分别填写，抢修的附加证件在抢修证件页指定。", [
        ["人员号","编号","对应人员档案"],["资格类别","工种|证件","按工种或专项证件分别记录"],
        ["工种或证件名","文本","工种须同时出现在工种等级页"],
        ["开始（分）","整数","相对停机，可为负"],["结束（分）","整数","不含终点"]]],
    "个人时间": ["相对停机填写，可为负数。在先工作计入工时。没有特殊限制的人员可省略可用段。", [
        ["人员号","编号","对应人员档案"],
        ["类型","可用|已有工作|不可用|正常班|许可加班|有效休息","已有工作占人并累计工时，休息与不可用须分别判定"],
        ["开始（分）","整数","相对停机，可为负"],["结束（分）","整数","不含终点"]]],
    "外部占用": ["仅公司范围。是否计工时必须逐行确认。工作地点三列一起填或一起留空，缺位置需人工核实。", [
        ["人员号","编号","对应人员档案"],["开始（分）","整数","相对停机，可为负"],
        ["结束（分）","整数","不含终点"],["占用事项","文本","如备料、请假或培训"],
        ["计入工时","是|否","无论计时与否均扣除占用，按现场口径确认"],
        ["厂部","文本?","用于计工时任务的转场判断"],["机组","文本?","与厂部、设备一起填写"],
        ["设备","文本?","不能凭实时位置猜测"]]],
    "历史委托": ["填写历史扫码单号的归属，不重复列本次委托。", [
        ["历史委托单号","编号","供扫码记录引用"],["历史计划号","编号","记录历史所属计划"],
        ["标准项目号","编号","用于归集项目参与次数和参与天数"]]],
    "扫码记录": ["人员号与扫码关联码至少填一项。同人同一天同单开工重复扫码去重。", [
        ["委托单号","编号","历史委托或本次委托"],["发生日期","日期","截止日后的记录不参与本次统计"],
        ["事件","开工|当日完工|项目完工","仅开工贡献履历"],
        ["人员号","编号?","可直接关联人员"],["扫码关联码","编号?","填写脱敏关联码，两者同时填须指向同一人"]]],
    "抢修查询": ["可整页留空。现在与需求开始均从计划日零点起算。未填持续时间时只查可用到何时。", [
        ["当前时刻（分）","整数","从计划日零点起算"],["需求开始（分）","整数","与当前时刻使用同一时钟"],
        ["预计持续（分）","正整数?","无法估计时留空"],["标准项目号","编号","用于施工履历匹配"],
        ["厂部","文本","抢修地点"],["机组","文本","抢修机组"],["设备","文本","抢修设备"]]],
    "抢修定员": ["仅查询推荐。每个工种一行，最低等级与达标人数成对填写。", [
        ["工种","文本","对应个人合格工种"],["需求人数","正整数","同时到位人数"],
        ["最低等级","正整数?","无特殊要求可空"],["达标人数","正整数?","不可超过本工种需求人数"]]],
    "抢修证件": ["每个工种所需专项证件逐行填写。仅用于抢修推荐。", [
        ["工种","文本","对应抢修定员"],["证件名称","文本","须与资格时段的证件名称一致"]]],
    "待核事项": ["仅归档。此页有值时停止导入，避免将尚未接入的限制当成已核验。", [
        ["关联编号","编号","计划号、委托单号或人员号"],["事项类别","文本","如接班、调拨或生产窗口"],
        ["待核内容","文本","填写需人工确认的约束或建议"],["处理意见","文本?","只归档，不执行或写回"]]]
}
INFO = {"回放总览", "字段字典", "START.HERE"}
TEAM_SHEET = "历史班组"
TEAM_FIELDS = [["人员号","编号","对应人员档案"], ["所属班组","编号","当时的实际归属"],
               ["生效日期","日期","含当日"], ["截止日期","日期","不含当日"]]
ACTIONS = {"保留":"keep", "本次解除":"exclude_once", "申请修订":"request_revision"}
EVENTS = {"开工":"start", "当日完工":"day_end", "项目完工":"project_end"}
CLOCKS = {"可用":"available", "已有工作":"busy", "不可用":"unavailable",
          "正常班":"normal", "许可加班":"overtime", "有效休息":"rest_periods"}


def _value(v, field, spot):
    name, kind, _ = field
    if isinstance(v, str):
        v = v.strip()
    if v in (None, ""):
        if kind.endswith("?"):
            return None
        raise ValueError(f"{spot} 缺{name}，请确认后填写")
    kind = kind.rstrip("?")
    if kind == "日期":
        if isinstance(v, datetime):
            if v.time() != datetime.min.time():
                raise ValueError(f"{spot} 只填日期，不应带时刻")
            v = v.date()
        if isinstance(v, date):
            return v.isoformat()
        if isinstance(v, str):
            try:
                if date.fromisoformat(v).isoformat() == v:
                    return v
            except ValueError:
                pass
        raise ValueError(f"{spot} 须为有效日期 YYYY-MM-DD")
    if kind == "节点":
        if v in ("末节点", "final"):
            return "final"
        if isinstance(v, str) and v.lstrip("-").isdecimal() and v.count("-") <= 1:
            v = int(v)
        kind = "整数"
    if kind.endswith("整数"):
        if type(v) is float and v.is_integer():
            v = int(v)
        if type(v) is not int or (kind == "非负整数" and v < 0) or (kind == "正整数" and v <= 0):
            raise ValueError(f"{spot} {name} 须为{kind}")
        return v
    if kind == "编号" and type(v) is int and 0 <= v < 10**15:
        v = str(v)
    if not isinstance(v, str):
        raise ValueError(f"{spot} {name} 须为文本")
    if "|" in kind and v not in kind.split("|"):
        raise ValueError(f"{spot} {name} 请选择{kind.replace('|','、')}")
    return v


def _rows(sheet):
    name = sheet.title
    fields = TEAM_FIELDS if name == TEAM_SHEET else SCHEMA[name][1]
    n = len(fields)+1
    sheet.reset_dimensions()
    seen = False
    for line, cells in enumerate(sheet.iter_rows(min_row=7), 7):
        vals = [c.value for c in cells]
        loc = f"{name} 第 {line} 行"
        if line == 7:
            if vals[1:n] != [f[0] for f in fields] or any(v is not None for v in vals[n:]):
                raise ValueError(f"{loc} 表头与原模板不一致")
            seen = True
            continue
        if all(v in (None, "") for v in vals):
            continue
        if name == "待核事项":
            raise ValueError(f"{loc} 有未接入的现场约束或意见，须先人工核实，原件请另存归档")
        if line > 5007:
            raise ValueError(f"{loc} 超过总览核对范围")
        for i, cell in enumerate(cells):
            if cell.value is not None and (not 1 <= i < n or cell.data_type in {"f","e"}):
                raise ValueError(f"{name}!{get_column_letter(i+1)}{line} 列越界或含公式、错误值")
        vals += [None]*(n-len(vals))
        yield loc, tuple(_value(vals[i], f, f"{name}!{get_column_letter(i+1)}{line}")
                         for i,f in enumerate(fields,1))
    if not seen:
        raise ValueError(f"{name} 缺少第 7 行表头")


def _item(index, key, loc):
    if key not in index:
        raise ValueError(f"{loc} 无法关联 {key}")
    return index[key]


def _put(index, key, value, loc):
    if key in index:
        raise ValueError(f"{loc} 重复记录 {key}")
    index[key] = value


def _optional(**fields):
    return {k:v for k,v in fields.items() if v is not None}


def _interval(a,b,loc):
    if a >= b:
        raise ValueError(f"{loc} 结束须晚于开始")
    return [a,b]


def _crew(item, role, count, level, amount, loc):
    _put(item["crew"], role, count, loc)
    if level is not None or amount is not None:
        if level is None or amount is None or amount > count:
            raise ValueError(f"{loc} 最低等级和达标人数需成对，达标人数不能超过定员")
        item.setdefault("grades", {})[role] = [level, amount]


def _assemble(t):
    for name in ("回放范围", "停机计划", "工时规则"):
        if len(t[name]) != 1:
            raise ValueError(f"{name} 必须且只能填写一行")
    for name in ("夜间定义","本次委托","标准版本","人员档案"):
        if not t[name]:
            raise ValueError(f"{name} 至少填写一条记录")
    day,scope,description = t["回放范围"][0][1]
    pid,dt,unit,plant,start,tick,window,delivery,restart,allow = t["停机计划"][0][1]
    limit,rest,rolling,same,inside,cross,handover = t["工时规则"][0][1]
    if start >= 1440 or limit >= 1440 or rolling > 1440 or delivery + restart > window:
        raise ValueError("请核对停机时刻、工时上限和交付试车预留")
    night = [_interval(a,b,loc) for loc,(a,b) in t["夜间定义"]]
    if any(b > 1440 for a,b in night):
        raise ValueError("夜间定义结束时刻须小于或等于 1440")
    rule = dict(max_work=limit, rest=rest, rolling=rolling, night=night,
                transfer=[same,inside,cross], **_optional(handover=handover))
    plan = dict(plan=pid, date=dt, unit=unit, plant=plant, start_minute=start, tick=tick,
                window=window, delivery=delivery, restart=restart, rules=rule, orders=[], workers=[])
    if allow:
        plan["allow_night"] = allow == "是"
    data = dict(as_of=day, scope="company" if scope=="公司" else "unit", plan=plan,
                catalog=[], decisions=[], occupancies=[], scan_orders=[], scans=[],
                **_optional(description=description))
    versions, steps, workers, ids, phones = {}, {}, {}, {}, {}
    for loc,(oid,sid,version,device,priority,team,asof) in t["本次委托"]:
        _put(ids, oid, pid, loc)
        plan["orders"].append(dict(id=oid, standard=sid, equipment=device, priority=priority,
                                   team=team, **_optional(version=version, standard_as_of=asof)))
    for loc,(sid,v,u,e,a,b) in t["标准版本"]:
        if b:
            _interval(a,b,loc)
        record = dict(id=sid,version=v,unit=u,equipment=e,valid_from=a,steps=[],**_optional(valid_until=b))
        _put(versions, (sid,v), record, loc)
        data["catalog"].append(record)
    for loc,(sid,v,k,a,b,mins,kind) in t["版本工序"]:
        step = dict(id=k,start=a,end=b,minutes=mins,crew={})
        if kind == "无人等待":
            step["kind"]="wait"
        _put(steps,(sid,v,k),step,loc)
        _item(versions,(sid,v),loc)["steps"].append(step)
    for loc,(sid,v,k,trade,n,level,amount) in t["版本定员"]:
        step = _item(steps,(sid,v,k),loc)
        if step.get("kind")=="wait":
            raise ValueError(f"{loc} 无人等待不能填写人工定员")
        _crew(step,trade,n,level,amount,loc)
    for loc,(sid,v,at,other,node) in t["标准搭接"]:
        _item(versions,(sid,v),loc).setdefault("requires",[]).append(dict(at=at,standard=other,node=node))
    for _,(p,oid,sid,v,at,other,node,action,who,reason) in t["搭接确认"]:
        data["decisions"].append(dict(plan=p,target=oid,standard=sid,version=v,action=ACTIONS[action],
                                      link=dict(at=at,standard=other,node=node),confirmed_by=who,reason=reason))
    for loc,(wid,team,main,phone,reserve) in t["人员档案"]:
        worker = dict(id=wid,team=team,main=main,trades={},**_optional(phone=phone))
        if reserve:
            worker["reserve"] = reserve=="是"
        if phone:
            _put(phones,phone,wid,loc)
        _put(workers,wid,worker,loc)
        plan["workers"].append(worker)
    for loc,(wid,trade,grade) in t["工种等级"]:
        _put(_item(workers,wid,loc)["trades"],trade,grade,loc)
    for loc,(wid,kind,name,a,b) in t["资格时段"]:
        person = _item(workers,wid,loc)
        if kind=="工种" and name not in person["trades"]:
            raise ValueError(f"{loc} 本人未登记该工种 {name}")
        key = "validity" if kind=="工种" else "certificates"
        person.setdefault(key,{}).setdefault(name,[]).append(_interval(a,b,loc))
    for loc,(wid,kind,a,b) in t["个人时间"]:
        _item(workers,wid,loc).setdefault(CLOCKS[kind],[]).append(_interval(a,b,loc))
    for loc,(wid,a,b,kind,work,f,u,e) in t["外部占用"]:
        if scope != "公司":
            raise ValueError(f"{loc} 请改用公司范围，机组净名单不能重复扣减")
        _item(workers,wid,loc)
        _interval(a,b,loc)
        if any((f,u,e)) and not all((f,u,e)):
            raise ValueError(f"{loc} 厂部、机组、设备必须同时填写或同时留空")
        data["occupancies"].append(dict(worker=wid,begin=a,finish=b,kind=kind,counts_as_work=work=="是",
                                        **_optional(plant=f,unit=u,equipment=e)))
    for loc,(oid,p,sid) in t["历史委托"]:
        _put(ids,oid,p,loc)
        data["scan_orders"].append(dict(id=oid,plan=p,standard=sid))
    for loc,(oid,dt,event,wid,phone) in t["扫码记录"]:
        _item(ids,oid,loc)
        if not wid and not phone:
            raise ValueError(f"{loc} 缺人员号或扫码关联码")
        if wid:
            _item(workers,wid,loc)
        if phone and _item(phones,phone,loc) != (wid or phones[phone]):
            raise ValueError(f"{loc} 人员号与扫码关联码不一致")
        data["scans"].append(dict(order=oid,date=dt,event=EVENTS[event],**_optional(worker=wid,phone=phone)))
    if t["抢修查询"] or t["抢修定员"] or t["抢修证件"]:
        if len(t["抢修查询"]) != 1 or not t["抢修定员"]:
            raise ValueError("抢修须一条查询和至少一条工种定员，未查询请全部留空")
        now,begin,mins,standard,f,u,e = t["抢修查询"][0][1]
        req = dict(begin=begin,standard=standard,plant=f,unit=u,equipment=e,crew={},**_optional(minutes=mins))
        for loc,(role,n,level,amount) in t["抢修定员"]:
            _crew(req,role,n,level,amount,loc)
        for loc,(role,cert) in t["抢修证件"]:
            _item(req["crew"],role,loc)
            certs = req.setdefault("certificates",{}).setdefault(role,[])
            if cert in certs:
                raise ValueError(f"{loc} 重复证件")
            certs.append(cert)
        data["rescue"] = dict(request=req, now=now, events=[])
    return data


def _periods(sheet):
    entries = {}
    for loc, (wid, team, start, end) in _rows(sheet):
        _interval(start, end, loc)
        entries.setdefault(wid, []).append({"from": start, "until": end, "team": team})
    from .experience import team_spans
    for wid, values in entries.items():
        team_spans(wid, values)
    return entries


def read_team_periods(path):
    """读取独立附表或完整回放文件中的历史班组页。"""
    book = load_workbook(path, read_only=True, data_only=False, keep_links=False)
    try:
        if TEAM_SHEET not in book:
            raise ValueError("未找到历史班组工作表")
        entries = _periods(book[TEAM_SHEET])
        if not entries:
            raise ValueError("历史班组附表为空")
        return entries
    finally:
        book.close()


def attach_team_periods(data, periods):
    """只在副本中挂接有效期，不用历史归属替换现有人员名册。"""
    from copy import deepcopy
    from .experience import team_spans
    result = deepcopy(data)
    plan = result["plan"] if isinstance(result.get("plan"), dict) else result
    workers = {}
    for w in plan["workers"]:
        _put(workers, w["id"], w, "人员档案")
    for wid, values in periods.items():
        w = _item(workers, wid, "历史班组")
        if "team_periods" in w or w.get("simulated"):
            raise ValueError(f"历史班组 {wid} 已有归属明细或属于模拟人员，不可覆盖")
        team_spans(wid, values)
        w["team_periods"] = deepcopy(values)
    return result


def read_fieldbook(path) -> dict:
    """还原原始快照，随后交给 planner.source.prepare_source 绑定版本和复核搭接。"""
    try:
        book = load_workbook(path, read_only=True, data_only=False, keep_links=False)
    except (BadZipFile, KeyError, InvalidFileException) as exc:
        raise ValueError("请使用未加密的现场回放采集表 .xlsx") from exc
    try:
        unknown = set(book.sheetnames)-SCHEMA.keys()-INFO-{TEAM_SHEET}
        missing = SCHEMA.keys()-set(book.sheetnames)
        if unknown or missing:
            raise ValueError(f"现场回放工作表不一致，缺少 {sorted(missing)}，未接入 {sorted(unknown)}")
        data = _assemble({name:list(_rows(book[name])) for name in SCHEMA})
        if TEAM_SHEET in book:
            data = attach_team_periods(data, _periods(book[TEAM_SHEET]))
        return data
    finally:
        book.close()


def review(data):
    """只生成核实提示，不补造现场值。"""
    from .source import prepare_source
    snapshot = prepare_source(data)
    notes = []
    notes.extend(snapshot["experience"]["team_review"]["warnings"])
    p = data["plan"]
    if "allow_night" not in p:
        notes.append("停机计划未明确夜间施工许可，涉夜作业须确认。")
    for w in p["workers"]:
        if not w["trades"]:
            notes.append(f"{w['id']} 缺少合格工种，不会自动授予主工种资格。")
        if "available" not in w and "normal" not in w:
            notes.append(f"{w['id']} 未提供班次或可用区间，按默认窗口扣除已知占用。")
    for i,e in enumerate(data["occupancies"],1):
        if e["counts_as_work"] and not e.get("equipment"):
            notes.append(f"外部占用记录 {i}（{e['worker']}，{e['kind']}）未给出完整地点，转场时间需人工确认。")
    if snapshot["standard_requests"]:
        notes.append("存在标准修订申请，原有搭接继续生效。")
    if data.get("rescue"):
        notes.append("抢修查询未载入其他实时任务，推荐前须核对最新现场占用。")
    return dict(inspection=snapshot["inspection"], confirm=notes)


if __name__ == "__main__":
    import argparse
    parser=argparse.ArgumentParser(description="只读复核现场回放快照")
    parser.add_argument("path",nargs="?")
    parser.add_argument("--schema",action="store_true")
    args=parser.parse_args()
    if args.schema:
        print(json.dumps(SCHEMA, ensure_ascii=False))
    elif args.path:
        try:
            result=review(read_fieldbook(args.path))
        except (OSError,ValueError) as exc:
            parser.error(str(exc))
        print(json.dumps(result,ensure_ascii=False,indent=2))
        if result["inspection"]["errors"]:
            raise SystemExit(1)
    else:
        parser.error("请指定文件路径")
