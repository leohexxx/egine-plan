"""Verify link decisions against the separately supplied, read-only role snapshot."""
from .intake import inspect_plan


def actor(roles, group, name):
    if not isinstance(roles,dict) or not isinstance(roles.get("source"),str) or not roles["source"].strip():
        raise ValueError("搭接变更需提供有来源的授权名单 link_roles")
    members = roles.get(group)
    if (not isinstance(members,list) or not all(isinstance(v,str) and v.strip() for v in members)
            or not isinstance(name,str) or name not in members):
        raise ValueError(f"未在授权名单 {group} 中找到对应人员")
    return roles["source"]


def permission(decision, roles):
    action = decision["action"]
    if action=="exclude_once":
        return actor(roles,"releasers",decision["confirmed_by"])
    if action in ("add_once","request_addition"):
        actor(roles,"inspectors",decision.get("proposed_by"))
        return actor(roles,"inspectors",decision["confirmed_by"])
    return None


def check_graph(plan):
    check = inspect_plan(plan)
    for error in check["errors"]:
        if error["field"]=="cycle" or error["field"].startswith("requires"):
            raise ValueError(f"新增搭接未通过核验 {error['message']}")
    for order in check["data"]["orders"]:
        links = [(r["order"],r["node"],r["at"]) for r in order.get("requires",[])]
        if len(set(links))!=len(links):
            raise ValueError("搭接在展开整单结束节点后重复")
