#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把学生画像按学期推到学期分析服务。

读 数据/学生画像，按 semesters.json 把考试归入学期，重算掌握度后调用
POST /api/portrait/push。重复执行覆盖同一班、同一学期，不另写一套导入。

新考试只要在 run.json 里写上 exam.semester_id（如 2026-2027-1），
或在 semesters.json 的 exam_semester 里补一行。

用法:
    python3 push_semester.py --store <学生画像目录>
    python3 push_semester.py --project <材料目录> [--class A04]
    python3 push_semester.py --store <学生画像目录> --class A04 --exam E2026G3-02
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
ALGO = "v1-avg"
SEMESTER_RE = re.compile(r"^(\d{4})-(\d{4})-([12])$")


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def level_of(rate: float) -> int:
    if rate >= 0.8:
        return 2
    if rate >= 0.5:
        return 1
    return 0


def trend_of(rates: list[float]) -> str:
    if len(rates) <= 1:
        return "new"
    prev = sum(rates[:-1]) / (len(rates) - 1)
    diff = rates[-1] - prev
    if abs(diff) < 1e-9:
        return "flat"
    return "up" if diff > 0 else "down"


def describe_semester(semester_id: str) -> dict:
    matched = SEMESTER_RE.fullmatch(semester_id or "")
    if not matched:
        sys.exit(f"学期编号要写成 2026-2027-1 这种形式：{semester_id}")
    year = f"{matched.group(1)}-{matched.group(2)}"
    term = "上" if matched.group(3) == "1" else "下"
    return {
        "id": semester_id,
        "school_year": year,
        "term": term,
        "label": f"{year}学年{term}期",
    }


def arg(name: str, default=None):
    argv = sys.argv
    if name in argv:
        index = argv.index(name)
        if index + 1 < len(argv):
            return argv[index + 1]
    return default


def read_env_file(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def api_config(store: Path) -> tuple[str, str, str]:
    read_env_file(REPO / "apps" / "学期分析" / ".env")
    read_env_file(store / "semester-api.env")
    base = os.environ.get("ZZ_API_BASE", "https://zz.lcxxingyu.fun").rstrip("/")
    login = os.environ.get("ZZ_API_LOGIN", "")
    password = os.environ.get("ZZ_API_PASSWORD", "")
    if not login or not password:
        sys.exit(
            "缺少学期分析接口账号。请在环境变量或 apps/学期分析/.env 写入\n"
            "  ZZ_API_BASE=https://zz.lcxxingyu.fun\n"
            "  ZZ_API_LOGIN=管理员账号\n"
            "  ZZ_API_PASSWORD=管理员密码"
        )
    return base, login, password


def request_json(url: str, payload: dict | None = None, token: str | None = None) -> dict:
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        sys.exit(f"接口返回 {exc.code}：{detail}")
    except urllib.error.URLError as exc:
        sys.exit(f"连不上学期分析服务：{exc.reason}")


def project_exam(project: Path) -> tuple[str, str]:
    run_path = project / "run.json"
    if not run_path.exists():
        sys.exit(f"材料目录没有 run.json：{project}")
    run = load_json(run_path)
    exam = run.get("exam") or {}
    exam_id = exam.get("id") or ""
    semester_id = exam.get("semester_id") or ""
    work_rel = run.get("work_dir") or ""
    qpath = (project / work_rel / "data" / "question_index.json").resolve() if work_rel else None
    if qpath and qpath.exists():
        meta = (load_json(qpath).get("meta") or {})
        exam_id = meta.get("exam_id") or exam_id
    if not exam_id:
        sys.exit("run.json 里没有考试编号")
    return exam_id, semester_id


def load_registry(path: Path) -> dict:
    if not path.exists():
        return {"semesters": [], "exam_semester": {}}
    data = load_json(path)
    data.setdefault("semesters", [])
    data.setdefault("exam_semester", {})
    return data


def remember_exam(store: Path, exam_id: str, semester_id: str) -> dict:
    path = store / "semesters.json"
    registry = load_registry(path)
    current = registry["exam_semester"].get(exam_id)
    if current and current != semester_id:
        sys.exit(f"{exam_id} 已归入学期 {current}，与这次写的 {semester_id} 不一致")
    changed = False
    if current != semester_id:
        registry["exam_semester"][exam_id] = semester_id
        changed = True
    if not any(item.get("id") == semester_id for item in registry["semesters"]):
        registry["semesters"].append(describe_semester(semester_id))
        changed = True
    if changed:
        save_json(path, registry)
        print(f"已登记 {exam_id} → {semester_id}（{path}）")
    return registry


def blank(value):
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def as_int_list(values) -> list[int]:
    nums = []
    for value in values or []:
        try:
            nums.append(int(value))
        except (TypeError, ValueError):
            continue
    return nums


def as_text_list(values) -> list[str]:
    return [str(value) for value in (values or []) if value not in (None, "")]


def build(store: Path, registry: dict, only_class: str | None, only_semester: str | None) -> list[dict]:
    exam_semester = registry.get("exam_semester") or {}
    semesters = {item["id"]: item for item in registry.get("semesters") or []}
    exams_raw = load_json(store / "exams.json")["exams"]
    exam_info: dict[str, dict] = {}
    class_exams: dict[str, set[str]] = {}
    unmapped = []
    for item in exams_raw:
        exam_id = item["exam_id"]
        semester_id = exam_semester.get(exam_id)
        class_tag = item["class_tag"]
        if only_class and class_tag != only_class:
            continue
        if semester_id is None:
            if exam_id not in unmapped:
                unmapped.append(exam_id)
            continue
        if only_semester and semester_id != only_semester:
            continue
        info = {"name": item["name"], "date": item.get("date") or None, "semester_id": semester_id}
        if exam_id in exam_info and (
            exam_info[exam_id]["name"] != info["name"] or exam_info[exam_id]["date"] != info["date"]
        ):
            sys.exit(f"同一考试在不同班的名称或日期不一致：{exam_id}")
        exam_info[exam_id] = info
        class_exams.setdefault(class_tag, set()).add(exam_id)
    if unmapped and not only_semester:
        sys.exit(
            "这些考试还没有学期。在材料目录 run.json 加上 exam.semester_id，"
            "或写入 数据/学生画像/semesters.json 的 exam_semester：\n  "
            + "、".join(unmapped)
        )
    if only_semester and not class_exams:
        sys.exit("这场考试还没有写进学生画像，先跑完累积再推送")

    roster = load_json(store / "students.json")["students"]
    by_id = {}
    for item in roster:
        if only_class and item["class_tag"] != only_class:
            continue
        if item["class_tag"] not in class_exams:
            continue
        by_id[item["student_id"]] = {
            "id": item["student_id"],
            "name": item["name"],
            "class_tag": item["class_tag"],
        }

    profiles = {}
    classes: dict[str, str] = {}
    for path in sorted((store / "classes").glob("*/*/profile.json")):
        data = load_json(path)
        meta = data["meta"]
        class_tag = meta["class_tag"]
        if class_tag not in class_exams:
            continue
        classes.setdefault(class_tag, meta.get("class_name") or "")
        sid = meta["student_id"]
        current = by_id.get(sid)
        if current is None:
            by_id[sid] = {"id": sid, "name": meta["name"], "class_tag": class_tag}
        elif current["name"] != meta["name"] or current["class_tag"] != class_tag:
            sys.exit(f"学生注册与画像不一致：{sid} {current['name']} / {meta['name']}")
        for exam_id in data.get("exam_summaries", {}):
            if exam_id in class_exams.get(class_tag, set()) and exam_id not in exam_semester:
                sys.exit(f"{meta['name']} 有未归入学期的考试 {exam_id}")
        profiles[sid] = data

    for tag in list(classes):
        portrait = store / "classes" / tag / "_班级画像.json"
        if portrait.exists():
            classes[tag] = load_json(portrait)["meta"]["class_name"]
        elif not classes[tag]:
            sys.exit(f"班级 {tag} 没有名称")
    for item in by_id.values():
        classes.setdefault(item["class_tag"], "")
    missing = [tag for tag, name in classes.items() if not name]
    if missing:
        sys.exit("这些班没有班级名称：" + "、".join(missing))

    exam_dates = {eid: info["date"] or "9999-99-99" for eid, info in exam_info.items()}
    totals: dict[tuple[str, str], dict[str, float]] = {}
    for sid, prof in profiles.items():
        tag = by_id[sid]["class_tag"]
        for exam_id, summary in prof.get("exam_summaries", {}).items():
            if exam_id not in class_exams.get(tag, set()) or summary.get("absent"):
                continue
            totals.setdefault((tag, exam_id), {})[sid] = float(summary["total"])

    seq_by_semester: dict[str, dict[str, int]] = {}
    for semester_id in sorted({info["semester_id"] for info in exam_info.values()}):
        ordered = sorted(
            (eid for eid, info in exam_info.items() if info["semester_id"] == semester_id),
            key=lambda eid: (exam_dates[eid], eid),
        )
        seq_by_semester[semester_id] = {eid: index + 1 for index, eid in enumerate(ordered)}

    payloads = []
    for tag in sorted(classes):
        students = [stu for stu in by_id.values() if stu["class_tag"] == tag]
        semester_ids = sorted({exam_info[eid]["semester_id"] for eid in class_exams.get(tag, set())})
        scores = []
        points = []
        point_exams = []
        class_points: dict[tuple[str, str], dict] = {}
        sitting_avgs: dict[str, list[float]] = {}
        seen_avg: set[str] = set()
        for stu in sorted(students, key=lambda item: item["id"]):
            prof = profiles.get(stu["id"])
            summaries = prof.get("exam_summaries", {}) if prof else {}
            for exam_id in sorted(class_exams[tag], key=lambda eid: exam_dates[eid]):
                summary = summaries.get(exam_id)
                semester_id = exam_info[exam_id]["semester_id"]
                sat = summary is not None and not summary.get("absent")
                if not sat:
                    scores.append({
                        "student_id": stu["id"],
                        "semester_id": semester_id,
                        "exam_id": exam_id,
                        "total": None,
                        "objective_score": None,
                        "subjective_score": None,
                        "class_avg": None,
                        "rank": None,
                        "absent": True,
                    })
                    continue
                peer = totals.get((tag, exam_id), {})
                total = float(summary["total"])
                class_avg = round(sum(peer.values()) / len(peer), 2)
                rank = 1 + sum(1 for value in peer.values() if value > total)
                if exam_id not in seen_avg:
                    seen_avg.add(exam_id)
                    sitting_avgs.setdefault(semester_id, []).append(class_avg)
                scores.append({
                    "student_id": stu["id"],
                    "semester_id": semester_id,
                    "exam_id": exam_id,
                    "total": round(total, 2),
                    "objective_score": None if summary.get("objective") is None else round(float(summary["objective"]), 2),
                    "subjective_score": None if summary.get("subjective") is None else round(float(summary["subjective"]), 2),
                    "class_avg": class_avg,
                    "rank": rank,
                    "absent": False,
                })
            if not prof:
                continue
            by_semester: dict[str, dict[str, dict]] = {}
            for point in prof.get("points", {}).values():
                seen = set()
                for hist in point.get("history", []):
                    exam_id = hist["exam_id"]
                    if exam_id in seen or exam_id not in exam_info:
                        continue
                    seen.add(exam_id)
                    semester_id = exam_info[exam_id]["semester_id"]
                    slot = by_semester.setdefault(semester_id, {}).setdefault(point["point_id"], {
                        "point": point,
                        "history": [],
                    })
                    slot["history"].append(hist)
            for semester_id, point_map in by_semester.items():
                for point_id, slot in point_map.items():
                    point = slot["point"]
                    history = sorted(slot["history"], key=lambda hist: exam_dates.get(hist["exam_id"], "9999-99-99"))
                    rates = [float(hist["rate"]) for hist in history]
                    avg = round(sum(rates) / len(rates), 3)
                    level = level_of(avg)
                    points.append({
                        "student_id": stu["id"],
                        "semester_id": semester_id,
                        "point_id": point_id,
                        "point_name": point["point_name"],
                        "book": blank(point.get("book")),
                        "unit": blank(point.get("unit")),
                        "section": blank(point.get("section")),
                        "avg_rate": avg,
                        "level": level,
                        "tested_count": len(rates),
                        "trend": trend_of(rates),
                    })
                    acc = class_points.setdefault((semester_id, point_id), {
                        "point_name": point["point_name"],
                        "book": blank(point.get("book")),
                        "unit": blank(point.get("unit")),
                        "section": blank(point.get("section")),
                        "tested": 0,
                        "levels": [0, 0, 0],
                        "rate_sum": 0.0,
                    })
                    acc["tested"] += 1
                    acc["levels"][level] += 1
                    acc["rate_sum"] += avg
                    for hist in history:
                        point_exams.append({
                            "student_id": stu["id"],
                            "semester_id": semester_id,
                            "exam_id": hist["exam_id"],
                            "point_id": point_id,
                            "rate": round(float(hist["rate"]), 4),
                            "level": int(hist["level"]) if hist.get("level") is not None else level_of(float(hist["rate"])),
                            "level_label": blank(hist.get("level_label")),
                            "evidence_type": blank(hist.get("evidence_type")),
                            "question_nos": as_int_list(hist.get("questions")),
                            "error_types": as_text_list(hist.get("error_types")),
                        })
        roster_count = len(students)
        payloads.append({
            "semesters": [semesters.get(sid) or describe_semester(sid) for sid in semester_ids],
            "exams": [
                {
                    "semester_id": info["semester_id"],
                    "exam_id": exam_id,
                    "name": info["name"],
                    "exam_date": info["date"],
                    "seq": seq_by_semester[info["semester_id"]][exam_id],
                }
                for exam_id, info in sorted(exam_info.items(), key=lambda item: (item[1]["date"] or "", item[0]))
                if info["semester_id"] in semester_ids
            ],
            "classes": [{"tag": tag, "name": classes[tag]}],
            "students": students,
            "class_semesters": [
                {
                    "class_tag": tag,
                    "semester_id": semester_id,
                    "student_count": roster_count,
                    "class_avg": round(sum(avgs) / len(avgs), 2),
                    "algo_version": ALGO,
                }
                for semester_id, avgs in sorted(sitting_avgs.items())
                if avgs
            ],
            "scores": scores,
            "points": points,
            "point_exams": point_exams,
            "class_points": [
                {
                    "class_tag": tag,
                    "semester_id": semester_id,
                    "point_id": point_id,
                    "point_name": acc["point_name"],
                    "book": acc["book"],
                    "unit": acc["unit"],
                    "section": acc["section"],
                    "tested": acc["tested"],
                    "level0": acc["levels"][0],
                    "level1": acc["levels"][1],
                    "level2": acc["levels"][2],
                    "avg_rate": round(acc["rate_sum"] / acc["tested"], 3),
                }
                for (semester_id, point_id), acc in sorted(class_points.items())
            ],
            "replace": [
                {
                    "class_tag": tag,
                    "semester_id": semester_id,
                    "exam_ids": sorted(
                        eid for eid in class_exams[tag] if exam_info[eid]["semester_id"] == semester_id
                    ),
                }
                for semester_id in semester_ids
            ],
        })
    return payloads


def summarize(payloads: list[dict]) -> str:
    scores = [row for item in payloads for row in item["scores"]]
    absent = sum(1 for row in scores if row["absent"])
    return (
        f"班级 {sum(len(item['classes']) for item in payloads)}，"
        f"学生 {sum(len(item['students']) for item in payloads)}，"
        f"成绩 {len(scores) - absent}，缺考 {absent}，"
        f"考点 {sum(len(item['points']) for item in payloads)}，"
        f"逐场考点 {sum(len(item['point_exams']) for item in payloads)}，"
        f"班级考点 {sum(len(item['class_points']) for item in payloads)}"
    )


def main() -> int:
    if "--help" in sys.argv or "-h" in sys.argv:
        print(__doc__)
        return 0
    project = arg("--project")
    store_arg = arg("--store")
    only_class = arg("--class")
    exam_id = arg("--exam")
    semester_hint = ""
    if project:
        materials = Path(project).expanduser().resolve()
        found, semester_hint = project_exam(materials)
        exam_id = exam_id or found
        store = Path(store_arg).expanduser().resolve() if store_arg else materials.parent.parent / "学生画像"
    elif store_arg:
        store = Path(store_arg).expanduser().resolve()
    else:
        sys.exit("请指定 --store <学生画像目录>，或 --project <材料目录>")
    if not (store / "exams.json").exists():
        sys.exit(f"找不到学生画像：{store}")

    registry = load_registry(store / "semesters.json")
    only_semester = None
    if exam_id:
        if semester_hint:
            registry = remember_exam(store, exam_id, semester_hint)
        only_semester = (registry.get("exam_semester") or {}).get(exam_id)
        if not only_semester:
            sys.exit(
                f"{exam_id} 还没有学期。请在 run.json 写 exam.semester_id，"
                "或在 semesters.json 的 exam_semester 里补上这一场"
            )
        print(f"推送考试 {exam_id} → 学期 {only_semester}")

    payloads = build(store, registry, only_class, only_semester)
    if not payloads:
        sys.exit("没有可推送的班级")
    print(summarize(payloads))
    if "--dry-run" in sys.argv:
        print("只检查，未推送")
        return 0

    base, login, password = api_config(store)
    token = request_json(f"{base}/api/login", {"login_name": login, "password": password})["token"]
    for payload in payloads:
        tag = payload["classes"][0]["tag"]
        result = request_json(f"{base}/api/portrait/push", payload, token)
        print(
            f"  {tag} 已写入：学生 {result['students']}，成绩 {result['scores']}，"
            f"考点 {result['points']}，逐场 {result['point_exams']}"
        )
    print(f"学期分析已更新：{base}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
