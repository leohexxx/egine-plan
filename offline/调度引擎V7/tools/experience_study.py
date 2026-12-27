"""Small deterministic, label-free sensitivity check. Does not write any files."""
from datetime import date, timedelta
import json

from planner.experience import COUNTS, compare_weights


def sample():
    """All five eligible welders have equal grades. Two teammates supply history only."""
    workers, scans, refs = [], [], []

    def add(wid, team, days_per_job, trade="焊"):
        workers.append(dict(id=wid, team=team, trades={trade: 3}, main=trade))
        first = date(2026, 5, 1)
        for i, days in enumerate(days_per_job):
            oid = f"{wid}-{i}"
            refs.append(dict(id=oid, plan="PREV", standard="S"))
            for day in range(days):
                scans.append(dict(order=oid, worker=wid, event="start",
                                  date=(first + timedelta(days=day)).isoformat()))
            first += timedelta(days=days + 1)

    add("V", "甲", [1, 1, 1])
    add("D", "乙", [5])
    add("TV", "丙", [])
    add("TD", "丁", [])
    add("L", "戊", [])
    add("H1", "丙", [1] * 6, "钳")
    add("H2", "丁", [9], "钳")
    plan = dict(plan="P", unit="U", plant="F", date="2026-06-01",
                tick=30, delivery=0, restart=0, window=120, start_minute=480, workers=workers,
                rules=dict(max_work=360, rolling=480, rest=480, night=[], transfer=[10, 20, 30]),
                orders=[dict(id="O", standard="S", equipment="E", priority="P0", team="戊")])
    catalog = [dict(id="S", version="v1", unit="U", equipment="E", valid_from="2025-01-01",
                    steps=[dict(id="W", start=1, end=2, minutes=30,
                                crew={"焊": 1}, grades={"焊": [3, 1]})])]
    return dict(scope="unit", as_of=plan["date"], plan=plan, catalog=catalog,
                scan_orders=refs, scans=scans,
                rescue=dict(now=480, request=dict(order="O", step="W", begin=480)))


def study():
    profiles = {key: {key: 120} for key in (*COUNTS, "cross_team")}
    profiles["combined"] = dict(personal_visits=60, personal_days=30, team_visits=12,
                                team_days=12, cross_team=6)
    result = compare_weights(sample(), profiles)
    result["selections"] = {
        key: dict(regular=[r["worker"] for r in value["assignments"]],
                  rescue=[r["worker"] for r in value["rescue"]["selected"]])
        for key, value in result["profiles"].items()
    }
    return result


if __name__ == "__main__":
    print(json.dumps(study(), ensure_ascii=False, indent=2))
