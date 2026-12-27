"""Opt-in rescue scoring. Hard qualification and release checks stay in rescue.py."""
from collections import Counter
from math import isfinite
from .experience import _team, _count

INITIAL = dict(grade=35, personal=30, team=15, crew_cohesion=10, main=10)


def policy(data):
    profile = data.get("rescue_profile", "legacy")
    if profile not in ("trial", "legacy"):
        raise ValueError("rescue_profile 仅支持 trial 或 legacy")
    if profile == "legacy":
        if "rescue_metric" in data:
            raise ValueError("rescue_metric 仅用于 trial 抢修试验")
        return None
    if "experience_weights" in data:
        raise ValueError("trial 使用独立五项权重，请勿同时指定旧版 experience_weights")
    metric = data.get("rescue_metric", "visits")
    if metric not in ("visits", "days"):
        raise ValueError("rescue_metric 须为 visits 或 days")
    custom = data.get("rescue_weights", {})
    if not isinstance(custom, dict) or set(custom) - INITIAL.keys():
        raise ValueError("trial 仅支持五项权重，原派工班组偏好 same_team 请用 legacy")
    raw = {**INITIAL, **custom}
    if not all(type(v) in (int,float) and isfinite(v) and v >= 0 for v in raw.values()):
        raise ValueError("trial 权重须为有限非负数")
    total = sum(raw.values())
    if not isfinite(total) or total <= 0:
        raise ValueError("trial 权重总和须为正且有限")
    return dict(profile="trial", calibrated=False, metric=metric,
                weights={k: v / total * 100 for k,v in raw.items()},
                note="现场试验权重，未根据采纳记录自动调参。技能按同工种合格人选最高等级折算，"
                     "履历按次数或天数除以该值加一折算。同组协作按入选队友中的同组比例计算。")


def score_people(data, query, people, candidates, settings):
    """For the same trade the denominator ignores rejected applicants."""
    maxima = Counter()
    weights = settings["weights"]
    for row in candidates:
        maxima[row["trade"]] = max(maxima[row["trade"]], row["grade"])
    for row in candidates:
        person = people[row["worker"]]
        role = row["trade"]
        personal, team = row["personal_jobs"], row["team_jobs"]
        if settings["metric"] == "days":
            standard = query.get("standard")
            personal = _count(person.get("history_days",{}), standard, "history_days")
            team = _team(data, person, "history_days", standard)
        factors = dict(grade=row["grade"]/max(1,maxima[role]), personal=personal/(1+personal),
                       team=team/(1+team), crew_cohesion=0, main=int(person.get("main")==role))
        parts = {key: round(weights[key]*value, 6) for key,value in factors.items()}
        row.update(score=round(sum(parts.values()),6), components=parts, max_grade=maxima[role],
                   personal_evidence=personal, team_evidence=team)
    settings["grade_maxima"] = dict(maxima)


def explain_selection(result, settings):
    """Cooperation is the selected group's bonus, never a personal credential."""
    chosen = result["selected"]
    by_team = Counter(c["team"] for c in chosen if c["team"])
    weight = settings["weights"]["crew_cohesion"]
    winners = {}
    for row in chosen:
        friends = by_team[row["team"]]-1 if row["team"] else 0
        bonus = round(weight*friends/max(1,len(chosen)-1),6)
        row["components"] = dict(row["components"], crew_cohesion=bonus)
        row["base_score"] = row["score"]
        row["score"] = round(row["score"]+bonus,6)
        row["same_team_peers"] = friends
        row["reason"] = ("无需释放原任务", "须确认释放未开工 P2", "须确认中断已开工 P2")[row["tier"]]
        winners[row["worker"],row["trade"]] = row
    used = {r["worker"] for r in chosen}
    for row in result["candidates"]:
        key = row["worker"], row["trade"]
        if key in winners:
            row.update(recommended=True, reason=winners[key]["reason"], selected_score=winners[key]["score"])
        elif row["worker"] in used:
            row.update(recommended=False, reason="已推荐到其他岗位，同一时段不能兼岗")
        else:
            row.update(recommended=False, reason="资格和时段合格，按释放顺位、等级名额和组合评分列为备选")
    settings["team_score"] = round(sum(c["score"] for c in chosen),6)
    settings["optimality_proven"] = False
    result["scoring"] = settings
