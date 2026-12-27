"""Read-only V6 replay. All imports, fixtures and tests run in a disposable copy."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

SOURCE = Path(__file__).resolve().parents[2] / "调度引擎V6"
IGNORED = {".git", "__pycache__", ".pytest_cache", ".idea", ".调度缓存"}
SUFFIXES = {".py", ".yaml", ".yml", ".ini", ".xlsx", ".txt"}


def files():
    for path in sorted(SOURCE.rglob("*")):
        key = path.relative_to(SOURCE)
        if (path.is_file() and path.suffix.lower() in SUFFIXES
                and key.parts[0] != "docs" and not IGNORED.intersection(key.parts)):
            yield key


def fingerprint():
    digest = hashlib.sha256()
    keys = list(files())
    if not keys:
        raise FileNotFoundError(SOURCE)
    for key in keys:
        digest.update(key.as_posix().encode() + b"\0")
        digest.update(hashlib.sha256((SOURCE / key).read_bytes()).digest())
    return len(keys), digest.hexdigest()


def probes():
    # This function is only entered under the temporary directory.
    from 调度引擎V6.models import Project, Step, Worker, WorkerAssign
    from 调度引擎V6.reader import build_worker_trade_index
    from 调度引擎V6.decoder import parallel_sgs
    from 调度引擎V6.schedule_checks import problem_graph, schedule_errors
    from 调度引擎V6.working_calendar import WorkingCalendar
    from 调度引擎V6.cert_recommend import _calc_peak_demand
    from 调度引擎V6.ga_search import objective_key

    def task(i, a, b, hours=1, split=True):
        return Step(i, i, f"step-{i}", hours, a, b, splittable=split,
                    workers=[WorkerAssign("QG", 1)], worker_count=1)

    people = [Worker("W", {"QG"})]
    index = build_worker_trade_index(people)
    results = {}
    joined = Project("A", "join", steps=[task(1, 1, 3), task(2, 1, 3), task(3, 3, 4)])
    try:
        graph, _ = problem_graph([joined])
        results["join"] = len(graph)
    except ValueError as exc:
        results["join"] = str(exc)

    p = Project("B", "adjacent", steps=[task(1, 1, 2), task(2, 2, 3)])
    schedule = parallel_sgs([p], [p.id], people, index)
    results["adjacent"] = {
        "intervals": [(s.start, s.end) for s in schedule.step_schedules.values()],
        "peak": _calc_peak_demand(schedule, "QG"),
        "validation": schedule_errors(schedule, [p], people),
    }
    calendar = WorkingCalendar({"default": {day: [["08:00", "12:00"], ["14:00", "18:00"]]
                                           for day in WorkingCalendar.DAY_NAMES}})
    for hours in (1, 5):
        p = Project("C", "fixed", steps=[task(1, 1, 2, hours, False)])
        r = parallel_sgs([p], [p.id], people, index, calendar)
        s = r.step_schedules[("C", 2)]
        results[f"fixed_{hours}h"] = dict(start=s.start, end=s.end, overtime=s.is_overtime)
    p = Project("D", "split", steps=[task(1, 1, 2, 5)])
    r = parallel_sgs([p], [p.id], people, index, calendar)
    step = r.step_schedules[("D", 2)]
    results["window"] = {
        "natural_hours": step.end - step.start, "working_hours": r.makespan,
        "min_people_accepts_5h": objective_key(r, mode="min_people", deadline=5)[0] == 1,
    }
    print(json.dumps(results, indent=2, ensure_ascii=False))


def main():
    before = fingerprint()
    print("V6 snapshot", *before, flush=True)
    with TemporaryDirectory(prefix="maintenance-baseline-") as temp:
        copy = Path(temp, SOURCE.name)
        for key in files():
            destination = copy / key
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(SOURCE / key, destination)
        cmd = [sys.executable, "-B", "-X", "utf8"]
        subprocess.run(cmd + ["-m", "pytest", "-q", "-p", "no:cacheprovider"],
                       cwd=copy, check=True, timeout=180)
        driver = Path(temp, "probe_v6.py")
        shutil.copyfile(__file__, driver)
        subprocess.run(cmd + [str(driver), "--copy"], cwd=temp, check=True, timeout=60)
    if fingerprint() != before:
        raise RuntimeError("V6 输入有变化，请重新核对工作树。")
    print("V6 snapshot unchanged")


if __name__ == "__main__":
    if sys.argv[1:] == ["--copy"]:
        probes()
    else:
        main()
