"""Read-only, deterministic feedback replay against the original recommendation."""
from collections import Counter
from hashlib import sha256
import json


def recommendation_id(data, result):
    snapshot = dict(version=1, source=data, selected=result["selected"],
                    scoring=result.get("scoring"), shortage=result["shortage"])
    return sha256(json.dumps(snapshot, ensure_ascii=False, sort_keys=True, allow_nan=False,
                             separators=(",",":")).encode("utf8")).hexdigest()


def summarize(result, feedback):
    if (not isinstance(feedback, dict) or set(feedback) != {"recommendation_id","decisions"}
            or not result.get("recommendation_id") or
            feedback.get("recommendation_id") != result["recommendation_id"]):
        raise ValueError("反馈与本次推荐编号不一致，请使用当时的原始输入及评分配置回放")
    rows = feedback["decisions"]
    if not isinstance(rows,list) or not rows:
        raise ValueError("请提供非空反馈 decisions")
    expected = {(c["worker"],c["trade"]): c for c in result["selected"]}
    reviewed, reasons, seen = [], Counter(), set()
    for row in rows:
        if not isinstance(row,dict) or set(row) - {"worker","trade","decision","reason"}:
            raise ValueError("反馈只接收人员、岗位、采纳或拒选及原因")
        key = row.get("worker"),row.get("trade")
        if not all(isinstance(v,str) for v in key) or key not in expected or key in seen:
            raise ValueError("反馈不是本次推荐岗位或已重复反馈")
        seen.add(key)
        action, reason = row.get("decision"),row.get("reason","")
        if action not in ("accepted","rejected") or not isinstance(reason,str):
            raise ValueError("反馈决策为 accepted 或 rejected，原因须为文本")
        if action == "rejected":
            if not reason.strip():
                raise ValueError("拒选须填写原因")
            reasons[reason.strip()] += 1
        recommended = expected[key]
        reviewed.append(dict(row, score=recommended["score"], tier=recommended["tier"],
                             components=recommended.get("components")))
    pending = [dict(worker=w,trade=t) for w,t in sorted(set(expected) - seen)]
    accepted = sum(c["decision"]=="accepted" for c in reviewed)
    return dict(recommendation_id=result["recommendation_id"], recommended=len(expected),
                accepted=accepted, rejected=len(rows)-accepted, pending=pending,
                acceptance_among_reviewed=accepted/len(rows), rejection_reasons=dict(reasons),
                decisions=reviewed, read_only=True, calibrated=False,
                note="采纳比例只统计已有反馈的推荐岗位。未反馈不作拒选，未改变派工、占用或评分配置。")


def replay_feedback(data, feedback):
    """Recompute using the original data, refusing stale or unrelated responses."""
    from .rescue import recommend_rescue
    if not isinstance(data,dict) or "feedback" in data:
        raise ValueError("请传入未携带反馈的原始抢修查询")
    result = recommend_rescue(data)
    if result["errors"]:
        raise ValueError("；".join(result["errors"]))
    result["recommendation_id"] = recommendation_id(data,result)
    return summarize(result,feedback)


if __name__ == "__main__":
    import argparse
    from pathlib import Path
    from .rescue import recommend_rescue

    parser = argparse.ArgumentParser(description="抢修推荐及现场反馈只读回放")
    parser.add_argument("input",type=Path)
    parser.add_argument("--feedback",type=Path)
    args = parser.parse_args()
    query = json.loads(args.input.read_text(encoding="utf-8-sig"))
    try:
        if args.feedback:
            answer = replay_feedback(query,json.loads(args.feedback.read_text(encoding="utf-8-sig")))
        else:
            answer = recommend_rescue(query)
            if answer["errors"]:
                raise ValueError("；".join(answer["errors"]))
            answer["recommendation_id"] = recommendation_id(query,answer)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(answer,ensure_ascii=False,indent=2,allow_nan=False))
