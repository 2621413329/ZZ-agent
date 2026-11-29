#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
错题分析工程 · 学生知识点画像引擎

输入: data/knowledge_tree.json + data/question_index.json + data/students_*.json
输出: data/student_profile_*.json + docs/学生知识点画像.md

口径（可在 ALGO 里调整）:
  - 选择题：对=1.0，错=0.0
  - 主观题：得分/满分
  - 考点掌握度 = 该考点关联题目得分率的平均
  - 分档：>=0.8 掌握 / 0.5-0.8 薄弱 / <0.5 未掌握
"""
import json
import sys
from pathlib import Path

from _paths import class_arg, get_dirs, load_json, require_tree, students_file

DIRS, KB = get_dirs()
DATA = DIRS.data
DOCS = DIRS.docs

ALGO = {
    "mastered": 0.8,
    "weak": 0.5,
}

LEVEL_LABEL = {2: "掌握", 1: "薄弱", 0: "未掌握"}
LEVEL_MARK = {2: "●", 1: "◐", 0: "○"}


def load(name):
    with open(DATA / name, encoding="utf-8") as f:
        return json.load(f)


def build_point_map(tree):
    """考点 id -> 元信息"""
    pmap = {}
    for book in tree["books"]:
        for unit in book.get("units", []):
            for sec in unit.get("sections", []):
                for pt in sec.get("points", []):
                    pmap[pt["id"]] = {
                        "id": pt["id"],
                        "name": pt["name"],
                        "book": book["name"],
                        "unit": unit["name"],
                        "section": sec["name"],
                        "keywords": pt.get("keywords", []),
                        "error_types": pt.get("error_types", []),
                        "confidence": pt.get("confidence", "mid"),
                    }
    return pmap


def build_legacy_map(tree):
    """旧考点 id -> 现 id。考点改过 id 时在 points.json 里写 legacy_ids，这里读出来给提示用。"""
    legacy = {}
    for book in tree["books"]:
        for unit in book.get("units", []):
            for sec in unit.get("sections", []):
                for pt in sec.get("points", []):
                    for old in pt.get("legacy_ids", []) or []:
                        legacy[old] = pt["id"]
    return legacy


def score_rate(q, student):
    """单题得分率"""
    if q["type"] == "单选":
        ans = student["answers"].get(str(q["no"]), "X")
        return 1.0 if ans == q["answer"] else 0.0
    got = student["subjective"].get(str(q["no"]), 0)
    return got / q["score"] if q["score"] else 0.0


def level_of(rate):
    if rate >= ALGO["mastered"]:
        return 2
    if rate >= ALGO["weak"]:
        return 1
    return 0


def analyze(student, qmap, pmap, point_to_questions):
    """单个学生的知识点画像"""
    detail = []
    for pid, qnos in point_to_questions.items():
        rates = []
        types = set()
        for no in qnos:
            q = qmap[no]
            rates.append(score_rate(q, student))
            types.add("客观" if q["type"] == "单选" else "主观")
        if not rates:
            continue
        rate = sum(rates) / len(rates)
        lv = level_of(rate)
        p = pmap[pid]
        evidence = "客观+主观" if len(types) > 1 else ("客观题" if "客观" in types else "主观题")
        detail.append({
            "point_id": pid,
            "point_name": p["name"],
            "book": p["book"],
            "unit": p["unit"],
            "section": p["section"],
            "rate": round(rate, 3),
            "level": lv,
            "level_label": LEVEL_LABEL[lv],
            "questions": qnos,
            "evidence_count": len(rates),
            "evidence_type": evidence,
            "keywords": p["keywords"],
            "error_types": p["error_types"],
        })
    detail.sort(key=lambda x: (x["level"], x["rate"]))

    # 错题清单
    wrong = []
    for q in qmap.values():
        r = score_rate(q, student)
        if r < 1.0:
            wrong.append({
                "no": q["no"],
                "type": q["type"],
                "score": q["score"],
                "answer": q.get("answer"),
                "student_answer": student["answers"].get(str(q["no"])) if q["type"] == "单选" else None,
                "got": student["subjective"].get(str(q["no"])) if q["type"] == "主观" else None,
                "rate": round(r, 3),
                "points": q["points"],
                "trap": q.get("trap", ""),
            })

    return {
        "name": student["name"],
        "total": student["total"],
        "objective_score": student["objective_score"],
        "subjective_total": sum(student["subjective"].values()),
        "points": detail,
        "wrong_list": wrong,
        "weak_summary": [d for d in detail if d["level"] < 2],
    }


def pick_students_file():
    """挑出真实的学生数据文件，排除模板与隐藏文件。多班时按 --class 过滤。"""
    tag = class_arg()
    f = students_file(DATA, tag)
    if f is None:
        if tag:
            print(f"❌ data/ 下找不到班级 {tag} 的学生数据（students_<考试ID>_{tag}.json）")
        else:
            print("❌ data/ 下找不到学生数据文件（应为 students_<考试ID>_<班级>.json）")
            print("   请先把学生小分转成该格式，参考 references/data-contract.md")
        sys.exit(1)
    if not tag:
        others = [x for x in DATA.glob("students_*.json")
                  if not x.name.startswith("_") and "template" not in x.name.lower()]
        if len(others) > 1:
            print(f"⚠️  发现 {len(others)} 个学生数据文件（多班），本次只处理：{f.name}")
            print("   多班请逐个指定 --class，或用 run_diagnosis.py 一次性跑完")
    return f


def main():
    tree = load_json(require_tree(KB), "知识点树")
    qidx = load("question_index.json")
    sfile = pick_students_file()
    sdata = load(sfile.name)

    # class_tag：优先取 meta，其次从文件名尾部推断（students_<考试ID>_<班级>.json）
    tag = sdata["meta"].get("class_tag") or sfile.stem.rsplit("_", 1)[-1] or "class"

    if not sdata.get("students"):
        print("❌ 学生数据为空——students 数组没有任何记录")
        print("   检查明细表是否读取成功，或学生数据文件是否填错")
        sys.exit(1)

    pmap = build_point_map(tree)
    qmap = {q["no"]: q for q in qidx["questions"]}

    # 考点 -> 题号列表
    point_to_questions = {}
    for q in qidx["questions"]:
        for pid in q["points"]:
            point_to_questions.setdefault(pid, []).append(q["no"])

    # 缺失考点校验
    missing = set(point_to_questions) - set(pmap)
    if missing:
        print(f"❌ 题目引用了树中不存在的考点: {missing}")
        legacy = build_legacy_map(tree)
        for m in sorted(missing):
            if m in legacy:
                print(f"   · {m} 是旧 id，该考点现在的 id 是 {legacy[m]}"
                      f"——更新 data/question_index.json 里的 points 即可")
        sys.exit(1)
    orphan = set(pmap) - set(point_to_questions)
    if orphan:
        print(f"ℹ️  有 {len(orphan)} 个考点本卷未涉及（不进画像）: {sorted(orphan)}")

    profiles = []
    for s in sdata["students"]:
        profiles.append(analyze(s, qmap, pmap, point_to_questions))

    out = {
        "meta": {
            "exam_id": sdata["meta"]["exam_id"],
            "class_name": sdata["meta"]["class_name"],
            "class_tag": tag,
            "student_count": len(profiles),
            "algo": ALGO,
            "level_legend": LEVEL_LABEL,
            "point_count": len(point_to_questions),
            "data_quality_notes": sdata["meta"]["data_quality_notes"],
        },
        "profiles": profiles,
    }
    out_path = DATA / f"student_profile_{sdata['meta']['exam_id']}_{tag}.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    print(f"✅ 画像完成：{len(profiles)} 名学生 / {len(point_to_questions)} 个考点")
    print(f"   输出：{out_path}")

    # 概览
    avg = sum(p["total"] for p in profiles) / len(profiles)
    print(f"   班级均分：{avg:.2f}")
    n_weak = sum(1 for p in profiles for d in p["points"] if d["level"] < 2)
    print(f"   「薄弱+未掌握」的学生×考点条目：{n_weak}")


if __name__ == "__main__":
    main()
