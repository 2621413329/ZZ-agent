#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""学生画像累积层：把「考试中心」的单考数据汇总成「学生中心」的持久画像。

口径（2026-11-27 与老师确认）：
  - 历次考试切片 exams/<exam_id>.json 只追加，永不改写；
  - profile.json 每次从该生全部切片重算，是唯一可变文件；
  - 知识点 current = 历次实测得分率的算术平均（只在考过的次数上平均，缺测不计）；
  - 掌握等级沿用 0.8/0.5 阈值：≥0.8 掌握 / ≥0.5 薄弱 / <0.5 未掌握；
  - trend：最近一次得分率 与 此前历次均值 比较（up/down/flat/new）。

目录（store 根，默认 <材料目录父目录>/学生画像）：
  students.json            学生注册表（student_id 机器对账，目录名用姓名）
  exams.json               考试注册表
  classes/<班级tag>/_班级画像.json
  classes/<班级tag>/<姓名>/profile.json
  classes/<班级tag>/<姓名>/exams/<exam_id>.json
"""
import argparse
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _paths import resolve_work  # noqa: E402

ALGO_VERSION = "v1-avg"
MASTERED, WEAK = 0.8, 0.5
LEVEL_LABEL = {2: "掌握", 1: "薄弱", 0: "未掌握"}


def level_of(rate):
    if rate >= MASTERED:
        return 2
    if rate >= WEAK:
        return 1
    return 0


def load_json(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def save_json(p, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def find_data_file(data_dir, prefix, tag=None):
    hits = sorted(data_dir.glob(f"{prefix}*.json"))
    if tag:
        hits = [h for h in hits if h.stem.endswith("_" + tag)]
    if not hits:
        sys.exit(f"错误：{data_dir} 下找不到 {prefix}*.json")
    return hits[0]


def main():
    ap = argparse.ArgumentParser(description="累积学生画像 store")
    ap.add_argument("--project", required=True, help="材料目录（含 run.json）")
    ap.add_argument("--store", default=None,
                    help="学生画像根目录，默认 <材料目录上两级>/学生画像"
                        "（材料目录在 诊断/ 下时即工作区根的 学生画像/）")
    ap.add_argument("--work-dir", default=None,
                    help="工程目录（含 data/），默认由 run.json 或 _工程_ 前缀规则解析")
    ap.add_argument("--class", dest="class_tag", default=None,
                    help="多班时指定班级 tag（如 A04）")
    ap.add_argument("--force", action="store_true",
                    help="允许重写已存在的考试切片（默认跳过）")
    args = ap.parse_args()

    project = Path(args.project).resolve()
    work = Path(args.work_dir).resolve() if args.work_dir else resolve_work(project)
    data_dir = work / "data"
    store = Path(args.store).resolve() if args.store \
        else project.parent.parent / "学生画像"

    tag = args.class_tag
    students_raw = load_json(find_data_file(data_dir, "students_", tag))
    qindex = load_json(find_data_file(data_dir, "question_index"))
    profiles_raw = load_json(find_data_file(data_dir, "student_profile_", tag))

    exam_id = qindex["meta"]["exam_id"]
    class_tag = tag or students_raw["meta"].get("class_tag") or profiles_raw["meta"]["class_tag"]
    class_name = students_raw["meta"]["class_name"]
    quality_notes = students_raw["meta"].get("data_quality_notes", [])

    # ---- 注册表 ----
    students_reg_p = store / "students.json"
    students_reg = load_json(students_reg_p) if students_reg_p.exists() \
        else {"students": []}
    by_name = {s["name"]: s for s in students_reg["students"]}

    def sid_for(name):
        if name in by_name:
            return by_name[name]["student_id"]
        seq = sum(1 for s in students_reg["students"]
                  if s["class_tag"] == class_tag) + 1
        sid = f"S-{class_tag}-{seq:03d}"
        rec = {"student_id": sid, "name": name, "class_tag": class_tag}
        students_reg["students"].append(rec)
        by_name[name] = rec
        return sid

    exams_reg_p = store / "exams.json"
    exams_reg = load_json(exams_reg_p) if exams_reg_p.exists() \
        else {"exams": []}
    if not any(e["exam_id"] == exam_id for e in exams_reg["exams"]):
        exams_reg["exams"].append({
            "exam_id": exam_id,
            "name": qindex["meta"]["name"],
            "date": qindex["meta"]["date"],
            "class_tag": class_tag,
            "total_score": qindex["meta"]["total_score"],
            "source": students_raw["meta"].get("source", ""),
            "data_quality_notes": quality_notes,
        })
    save_json(exams_reg_p, exams_reg)

    # ---- 班级排名与均分 ----
    totals = {s["name"]: s["total"] for s in students_raw["students"]}
    class_avg = round(sum(totals.values()) / len(totals), 2)
    ranks = {}
    for name, t in totals.items():
        ranks[name] = 1 + sum(1 for v in totals.values() if v > t)

    # ---- 逐生写切片 + 重算 profile ----
    prof_by_name = {p["name"]: p for p in profiles_raw["profiles"]}
    class_dir = store / "classes" / class_tag
    class_points = {}
    class_rows = []

    for name in totals:
        sid = sid_for(name)
        sdir = class_dir / name
        slice_p = sdir / "exams" / f"{exam_id}.json"

        reuse = False
        if slice_p.exists() and not args.force:
            old = load_json(slice_p)
            reuse = {x["point_id"] for x in old.get("points", [])} == \
                {x["point_id"] for x in (prof_by_name.get(name) or {"points": []})["points"]}
            if reuse:
                print(f"  跳过已存在切片：{name} {exam_id}")
            else:
                print(f"  切片与最新画像不一致（考点 id 有变动），按最新画像重建：{name}")
        if not reuse:
            prof = prof_by_name.get(name)
            stu = next(s for s in students_raw["students"] if s["name"] == name)
            slice_data = {
                "exam_id": exam_id,
                "exam_name": qindex["meta"]["name"],
                "date": qindex["meta"]["date"],
                "total": stu["total"],
                "objective_score": stu["objective_score"],
                "subjective": stu["subjective"],
                "points": prof["points"] if prof else [],
                "wrong_list": prof["wrong_list"] if prof else [],
                "data_quality_notes": quality_notes,
            }
            save_json(slice_p, slice_data)

        # 从全部切片重算累积 profile
        slices = sorted((sdir / "exams").glob("*.json"))
        points = {}
        exam_hist, summaries = [], {}
        for sp in slices:
            d = load_json(sp)
            eid = d["exam_id"]
            exam_hist.append(eid)
            summaries[eid] = {
                "total": d["total"],
                "objective": d["objective_score"],
                "subjective": sum(d["subjective"].values())
                if isinstance(d["subjective"], dict) else d["subjective"],
                "class_avg": class_avg,
                "rank": ranks.get(name),
                "absent": False,
            }
            for pt in d["points"]:
                pid = pt["point_id"]
                ent = points.setdefault(pid, {
                    "point_id": pid, "point_name": pt["point_name"],
                    "book": pt["book"], "unit": pt["unit"],
                    "section": pt["section"], "history": [],
                })
                ent["history"].append({
                    "exam_id": eid, "rate": pt["rate"], "level": pt["level"],
                    "level_label": pt["level_label"],
                    "evidence_type": pt.get("evidence_type", ""),
                    "error_types": pt.get("error_types", []),
                    "questions": pt.get("questions", []),
                })

        for pid, ent in points.items():
            rates = [h["rate"] for h in ent["history"]]
            avg = round(sum(rates) / len(rates), 3)
            latest = ent["history"][-1]["rate"]
            if len(rates) == 1:
                trend = "new"
            else:
                prev = sum(rates[:-1]) / (len(rates) - 1)
                diff = latest - prev
                trend = "flat" if abs(diff) < 1e-9 else ("up" if diff > 0 else "down")
            ent["current"] = {
                "avg_rate": avg,
                "level": level_of(avg),
                "level_label": LEVEL_LABEL[level_of(avg)],
                "tested_count": len(rates),
                "trend": trend,
            }

        profile = {
            "meta": {
                "student_id": sid, "name": name, "class_tag": class_tag,
                "class_name": class_name,
                "algo_version": ALGO_VERSION, "algo_rule": "current=历次实测得分率算术平均",
                "updated_at": str(date.today()),
                "level_legend": LEVEL_LABEL,
            },
            "exam_history": exam_hist,
            "exam_summaries": summaries,
            "points": points,
        }
        save_json(sdir / "profile.json", profile)

        # 班级画像聚合
        class_rows.append({"name": name, "student_id": sid,
                           "total": totals[name], "rank": ranks[name]})
        for pid, ent in points.items():
            cp = class_points.setdefault(pid, {
                "point_id": pid, "point_name": ent["point_name"],
                "book": ent["book"], "unit": ent["unit"], "section": ent["section"],
                "tested": 0, "level_count": {"0": 0, "1": 0, "2": 0}, "rate_sum": 0.0,
            })
            cp["tested"] += 1
            cp["level_count"][str(ent["current"]["level"])] += 1
            cp["rate_sum"] += ent["current"]["avg_rate"]

    class_profile = {
        "meta": {"class_tag": class_tag, "class_name": class_name,
                 "student_count": len(class_rows), "algo_version": ALGO_VERSION},
        "exams": exam_hist,
        "class_avg": class_avg,
        "students": sorted(class_rows, key=lambda r: r["rank"]),
        "points": sorted(({
            **{k: v for k, v in cp.items() if k != "rate_sum"},
            "avg_rate": round(cp["rate_sum"] / cp["tested"], 3),
        } for cp in class_points.values()),
            key=lambda x: x["avg_rate"]),
    }
    save_json(class_dir / "_班级画像.json", class_profile)
    save_json(students_reg_p, students_reg)

    print(f"完成：{len(totals)} 名学生 → {store}")
    print(f"  班级 {class_tag} 均分 {class_avg}，考试 {exam_id} 已登记")


if __name__ == "__main__":
    main()
