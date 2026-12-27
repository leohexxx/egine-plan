"""按需留存单次搭接决定、标准修订申请和外部发布凭据，不修改业务输入。"""

from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

from .forecast import _day, _key
from .intake import inspect_plan
from .link_policy import actor, check_graph
from .source import _catalog, _link, prepare_source


def _encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def _digest(value):
    return sha256(_encode(value)).hexdigest()


def _equal(left, right, error):
    # 区分布尔值和数字，避免把导出件里的 true 当作节点 1。
    if _encode(left) != _encode(right):
        raise ValueError(error)


def _collect(raw, snapshot):
    expected = prepare_source(raw)
    if snapshot is not None:
        for k in ("binding", "temporary_decisions", "standard_requests", "plan"):
            _equal(snapshot.get(k), expected[k], f"快照与原始数据不一致 {k}")
    base = dict(source_sha256=_digest(raw), as_of=raw["as_of"], plan_date=raw["plan"]["date"])
    result = dict(temporary=[], requests=[], confirmed=[])
    for bucket, name in (("temporary", "temporary_decisions"), ("requests", "standard_requests")):
        for item in expected[name]:
            binding = expected["binding"][item["target"]]
            row = dict(base, decision=item, binding=binding)
            if bucket == "requests":
                row["basis"] = next(s for s in raw["catalog"] if
                                    (s["id"], s["version"]) == (item["standard"], item["version"]))
            result[bucket].append(deepcopy(row))
    return result


def _matches(decision, approval):
    fields = ("plan", "target", "standard", "version", "link")
    return all(k in approval and _encode(decision[k]) == _encode(approval[k]) for k in fields)


def _checked(request, release):
    """本入口仅核对单条搭接新增、解除或改接，其余内容必须保持一致。"""
    a, p = release.get("approval"), release.get("publication")
    if not isinstance(a, dict) or not isinstance(p, dict):
        raise ValueError("须同时提供业务侧审批和发布导出")
    if a.get("status") != "approved" or p.get("status") != "published":
        raise ValueError("只接收业务侧已批准且已发布的记录")
    ref = _key(a, "approval_id")
    _key(a, "approved_by")
    if _key(p, "approval_id") != ref:
        raise ValueError("审批号与发布凭据不一致")
    d = request["decision"]
    adding = d["action"]=="request_addition"
    if (not adding and d["action"] != "request_revision") or not _matches(d, a):
        raise ValueError("审批未对应本计划、委托单、维标版本及原始搭接")
    old, new = p.get("previous"), p.get("current")
    if not isinstance(old, dict) or not isinstance(new, dict):
        raise ValueError("缺少业务系统导出的前版截止记录或新版维标")
    start = _day(new.get("valid_from"))
    if not (_day(a.get("approved_on")) <= _day(p.get("published_on")) <= start):
        raise ValueError("审批、发布和生效日期顺序错误")
    if _day(a.get("effective_on")) != start or _day(request["binding"]["standard_as_of"]) >= start:
        raise ValueError("生效日期与审批不一致或影响原单的版本基准日")
    basis = request["basis"]
    if basis.get("valid_until") and basis["valid_until"] != new["valid_from"]:
        raise ValueError("不得覆盖原先已确定的维标截止日")
    _equal(old, dict(basis, valid_until=new["valid_from"]), "业务侧前版与原维标或有效期不一致")
    if _key(new, "version") == old["version"] or _key(a, "new_version") != new["version"]:
        raise ValueError("新版本号缺失、重复或不匹配")
    if "replacement" not in a:
        raise ValueError("审批须明确改接内容，明确解除时 replacement 填 null")
    links = deepcopy(basis.get("requires",[]))
    if not adding:
        links.remove(d["link"])
    revised = a["replacement"]
    if adding:
        _equal(d["link"],revised,"新增搭接与申请内容不符")
    if revised is not None:
        sid, _, node = _link(revised)
        if (sid == basis["id"] or revised in links or (not adding and revised == d["link"]) or
                node not in {s["start"] for s in basis["steps"]}):
            raise ValueError("改接目标重复、指向自身、未变化或起点无效")
        links.append(revised)
    actual = new.get("requires", [])
    if not isinstance(actual, list) or sorted(map(_encode, actual)) != sorted(map(_encode, links)):
        raise ValueError("新版搭接与审批内容不一致")
    # 生效起点、版本和搭接之外，严禁捎带修改工时、工序、机组、设备。
    def rest(s):
        return {k:v for k,v in s.items() if k not in ("requires","version","valid_from","valid_until")}
    _equal(rest(basis), rest(new), "新版额外修改了审批范围外的维标内容")
    _catalog([old, new])
    return new


def _check_links(current, catalog):
    """按新版生效日核对涉及的标准及全部前置。当前计划的临时解除不能跨期带入。"""
    day = _day(current["valid_from"])
    pending, orders = [current["id"]], {}
    while pending:
        sid = pending.pop()
        if sid in orders:
            continue
        norms = [s for a,b,s in catalog.get(sid, []) if a <= day and (b is None or day < b)]
        if len(norms) != 1 or norms[0]["unit"] != current["unit"]:
            raise ValueError(f"改接前置 {sid} 在生效日无可核对的同机组版本")
        links = [dict(order=source, node=node, at=at)
                 for source, node, at in map(_link, norms[0].get("requires", []))]
        pending.extend(r["order"] for r in links)
        orders[sid] = dict(id=sid, standard=sid, priority="P0",
                           steps=norms[0].get("steps"), requires=links)
    plan = dict(tick=1, orders=list(orders.values()))
    inspected = inspect_plan(plan)
    if inspected["errors"]:
        raise ValueError(f"新版改接或工序有误 {inspected['errors'][0]['message']}")
    check_graph(plan)


def simulate_revision(raw, review, publication=None):
    """Sandboxed one-request workflow. No write, no authorization of official records."""
    if not isinstance(review,dict):
        raise ValueError("模拟审批须指定申请、审核人和状态")
    requests = _collect(raw,None)["requests"]
    matches = [r for r in requests if _matches(r["decision"],review)]
    if len(matches)!=1:
        raise ValueError("找不到唯一对应的标准修订申请")
    request, roles = matches[0], raw.get("link_roles")
    original, d = request["basis"],request["decision"]
    by, ref = _key(review,"approved_by"), _key(review,"approval_id")
    source = actor(roles,"maintainers",by)
    if _day(review.get("approved_on"))<_day(raw["as_of"]):
        raise ValueError("审核日期不能早于申请快照")
    status = _key(review,"status")
    if status not in ("approved","rejected"):
        raise ValueError("审批状态须为 approved 或 rejected")
    output = dict(simulation_only=True,write_back=False,applied=False,request=request,
                  authorization_source=source,review=dict(deepcopy(review),simulation_only=True),status=status,
                  trace=["requested",status],previous_version=d["version"],new_version=None)
    if status=="rejected":
        _key(review,"reason")
        if publication is not None:
            raise ValueError("驳回的申请不可发布")
        return output
    version = _key(review,"new_version")
    start = _key(review,"effective_on")
    adding = d["action"]=="request_addition"
    if "replacement" not in review:
        raise ValueError("审核须明确 replacement，解除填 null")
    links = deepcopy(original.get("requires",[]))
    if not adding:
        links.remove(d["link"])
    if review["replacement"] is not None:
        links.append(deepcopy(review["replacement"]))
    old = dict(deepcopy(original),valid_until=start)
    new = dict(deepcopy(original),version=version,valid_from=start,requires=links)
    new.pop("valid_until",None)
    published = review["approved_on"]
    if publication is not None:
        if (not isinstance(publication,dict) or publication.get("approval_id")!=ref
                or publication.get("new_version")!=version):
            raise ValueError("模拟发布须对应原审批号和新版本")
        actor(roles,"maintainers",publication.get("published_by"))
        published = _key(publication,"published_on")
    release = dict(approval=dict(deepcopy(review),simulation_only=True),
                   publication=dict(status="published",approval_id=ref,published_on=published,
                                    previous=old,current=new,simulation_only=True))
    _checked(request,release)
    others = [s for s in raw["catalog"] if (s["id"],s["version"])!=(old["id"],old["version"])]
    _check_links(new,_catalog([*others,old,new]))
    if publication is not None:
        output.update(status="published",publication=dict(deepcopy(publication),simulation_only=True),
                      previous=old,current=new,new_version=version)
        output["trace"].append("published")
    return output


def _confirmed(records):
    """同批归档内检查审批号、版本冲突及后续版本对前版的截止日期。"""
    approvals, adjusted, versions = set(), {}, {}
    for entry in records:
        release = entry["release"]
        ref = release["approval"]["approval_id"]
        current = _checked(entry["request"], release)
        old = release["publication"]["previous"]
        key = current["id"], current["version"]
        prior = old["id"], old["version"]
        if ref in approvals or key in versions or prior in adjusted:
            raise ValueError("审批号、发布版本或前版已关联其他归档")
        approvals.add(ref)
        adjusted[prior] = old
        versions[key] = deepcopy(current)
    for key in versions.keys() & adjusted.keys():
        versions[key].setdefault("valid_until", adjusted[key]["valid_until"])
        _equal(versions[key], adjusted[key], "前后版本导出不连续")
    _catalog(list({**adjusted, **versions}.values()))
    return versions


def _load(directory):
    items = {}
    if any((Path(directory)/folder).is_symlink() for folder in ("confirmed", "requests")):
        raise ValueError("归档目录不允许为链接")
    for path in (Path(directory)/"confirmed").glob("*.json"):
        if path.is_symlink():
            raise ValueError("归档文件不允许为链接")
        entry = json.loads(path.read_text(encoding="utf-8"))
        if _digest(entry) != path.stem:
            raise ValueError("发布归档内容与文件摘要不一致")
        request = entry["request"]
        source = Path(directory)/"requests"/(_digest(request)+".json")
        if not source.is_file() or source.is_symlink() or _digest(json.loads(
                source.read_text(encoding="utf-8"))) != source.stem:
            raise ValueError("缺失对应的原始修订申请或其内容已变动")
        items[path.stem] = entry
    return items


def _file(directory, category, item):
    target = Path(directory)/category
    if target.is_symlink():
        raise ValueError("归档目录不允许为链接")
    path = target/(_digest(item)+".json")
    if path.is_symlink() or (path.exists() and path.read_bytes() != _encode(item)):
        raise ValueError("本地归档与待保存内容不一致，拒绝覆盖")
    return path


def record_changes(raw, snapshot=None, *, directory=None, release=None):
    """默认仅返回三组记录。仅给出 directory 时新增本地档案，永不覆盖已有档案。"""
    out = _collect(raw, snapshot)
    if release is not None:
        approval = release.get("approval") if isinstance(release, dict) else None
        if any(isinstance(r,dict) and r.get("simulation_only") for r in
               (release,approval,release.get("publication") if isinstance(release,dict) else None)):
            raise ValueError("模拟材料不可归档为正式发布")
        if not isinstance(approval, dict):
            raise ValueError("须提供业务侧审批导出")
        matches = [r for r in out["requests"] if _matches(r["decision"], approval)]
        if len(matches) != 1:
            raise ValueError("找不到唯一对应的标准修订申请")
        current = _checked(matches[0], release)
        previous = release["publication"]["previous"]
        other = [s for s in raw["catalog"] if (s["id"], s["version"]) !=
                 (previous["id"], previous["version"])]
        _check_links(current, _catalog([*other, previous, current]))
        out["confirmed"].append(dict(request=deepcopy(matches[0]), release=deepcopy(release)))
    saved = []
    if directory is not None:
        if out["confirmed"]:
            records = _load(directory)
            for row in out["confirmed"]:
                records[_digest(row)] = row
            _confirmed(records.values())
        paths = [(_file(directory, name, row), row) for name, rows in out.items() for row in rows]
        for path, row in paths:
            path.parent.mkdir(exist_ok=True, parents=True)
            if not path.exists():
                with path.open("xb") as f:
                    f.write(_encode(row))
            saved.append(str(path))
    return dict(out, saved=saved)


def read_confirmed_version(directory, standard, version, *, on=None):
    """按标准项目和版本读取已核对的外部导出副本，绝不自动替换下一次计划。"""
    row = _confirmed(_load(directory).values()).get((standard, version))
    if row is None:
        raise ValueError("没有对应的正式发布导出记录")
    if on is not None and (_day(on) < _day(row["valid_from"]) or
                           (row.get("valid_until") and _day(on) >= _day(row["valid_until"]))):
        raise ValueError("查询日期不在该版本已知有效期内")
    return row


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="本次搭接记录及外部维标发布核对")
    parser.add_argument("source", type=Path)
    parser.add_argument("--directory", type=Path, help="不指定时只预览，不保存")
    parser.add_argument("--release", type=Path, help="外部已审批并发布的导出件")
    parser.add_argument("--simulate", type=Path, help="模拟审批与可选发布，不落库")
    args = parser.parse_args()
    try:
        if args.source.suffix.lower() == ".xlsx":
            from .fieldbook import read_fieldbook
            data = read_fieldbook(args.source)
        else:
            data = json.loads(args.source.read_text(encoding="utf-8-sig"))
        evidence = json.loads(args.release.read_text(encoding="utf-8-sig")) if args.release else None
        if args.release and not isinstance(evidence, dict):
            raise ValueError("发布导出须含 approval 和 publication 两项")
        if args.simulate:
            if args.directory or args.release:
                raise ValueError("模拟审批不得与正式发布或归档混用")
            simulation = json.loads(args.simulate.read_text(encoding="utf-8-sig"))
            output = simulate_revision(data,simulation["review"],simulation.get("publication"))
        else:
            output = record_changes(data,directory=args.directory,release=evidence)
        print(json.dumps(output,ensure_ascii=False,indent=2))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
