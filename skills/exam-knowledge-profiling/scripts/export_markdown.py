#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
错题分析工程 · Markdown 画像导出

输入: data/student_profile_*.json
输出: docs/学生知识点画像.md
"""
import json
from pathlib import Path

from _paths import class_arg, get_dirs, profile_file

DIRS, KB = get_dirs()
DATA = DIRS.data
DOCS = DIRS.docs

MARK = {2: "●", 1: "◐", 0: "○"}


def load(name):
    with open(DATA / name, encoding="utf-8") as f:
        return json.load(f)


def main():
    f = profile_file(DATA, class_arg())
    if f is None:
        print("❌ data/ 下找不到画像结果，请先运行 analyze_students.py")
        raise SystemExit(1)
    prof = load(f.name)
    meta = prof["meta"]
    profiles = sorted(prof["profiles"], key=lambda x: -x["total"])

    L = []
    L.append(f"# {meta['class_name']} · 学生知识点画像")
    L.append("")
    L.append(f"- 考试：{meta['exam_id']}")
    L.append(f"- 学生数：{meta['student_count']}　考点数：{meta['point_count']}")
    L.append(f"- 掌握度口径：选择题对=100%/错=0%；主观题=得分÷满分；考点取关联题平均")
    L.append(f"- 分档：● 掌握（≥{meta['algo']['mastered']:.0%}）／◐ 薄弱（{meta['algo']['weak']:.0%}–{meta['algo']['mastered']:.0%}）／○ 未掌握（<{meta['algo']['weak']:.0%}）")
    L.append("")
    L.append("> ⚠️ 证据来源标注「主观题」的考点，掌握度偏低可能反映**表述能力**而非知识点缺失，判读时需区分。")
    L.append("")
    L.append("---")
    L.append("")

    # 班级概览
    L.append("## 一、班级概览")
    L.append("")
    avg = sum(p["total"] for p in profiles) / len(profiles)
    L.append(f"- 班级均分：**{avg:.2f}**")
    L.append(f"- 最高：{profiles[0]['name']} {profiles[0]['total']}　最低：{profiles[-1]['name']} {profiles[-1]['total']}")
    L.append("")
    L.append("| 排名 | 姓名 | 总分 | 客观 | 主观 | 薄弱考点数 |")
    L.append("|---|---|---|---|---|---|")
    for i, p in enumerate(profiles, 1):
        weak = sum(1 for d in p["points"] if d["level"] < 2)
        L.append(f"| {i} | {p['name']} | {p['total']} | {p['objective_score']} | {p['subjective_total']} | {weak} |")
    L.append("")

    # 班级薄弱考点
    L.append("## 二、班级共同薄弱点（按掌握度升序）")
    L.append("")
    agg = {}
    for p in profiles:
        for d in p["points"]:
            agg.setdefault(d["point_name"], {"rates": [], "section": d["section"], "ev": d.get("evidence_type", "")})
            agg[d["point_name"]]["rates"].append(d["rate"])
    L.append("| 考点 | 所属框 | 班级掌握度 | 证据来源 | 未掌握人数 |")
    L.append("|---|---|---|---|---|")
    rows = [(k, v) for k, v in agg.items()]
    rows.sort(key=lambda x: sum(x[1]["rates"]) / len(x[1]["rates"]))
    n = len(profiles)
    for name, v in rows[:10]:
        r = sum(v["rates"]) / len(v["rates"])
        fail = sum(1 for x in v["rates"] if x < 0.5)
        L.append(f"| {name} | {v['section']} | {r:.0%} | {v['ev']} | {fail}/{n} |")
    L.append("")

    # 每人
    L.append("---")
    L.append("")
    L.append("## 三、逐生画像")
    L.append("")
    for p in profiles:
        L.append(f"### {p['name']}　总分 {p['total']}（客观 {p['objective_score']}/48，主观 {p['subjective_total']}/52）")
        L.append("")
        weak = [d for d in p["points"] if d["level"] < 2]
        if not weak:
            L.append("全部考点均已掌握。")
            L.append("")
            continue
        L.append(f"薄弱/未掌握 {len(weak)} 个考点，错题 {len(p['wrong_list'])} 道。")
        L.append("")
        L.append("| 考点 | 掌握度 | 状态 | 证据 | 关联题 |")
        L.append("|---|---|---|---|---|")
        for d in sorted(weak, key=lambda x: x["rate"]):
            L.append(f"| {d['point_name']} | {d['rate']:.0%} | {MARK[d['level']]} {d['level_label']} | {d.get('evidence_type','')} | {'、'.join(str(x) for x in d['questions'])} |")
        L.append("")

    DOCS.mkdir(parents=True, exist_ok=True)
    out = DOCS / f"学生知识点画像_{meta.get('class_tag', 'class')}.md"
    out.write_text("\n".join(L), encoding="utf-8")
    print(f"✅ Markdown 画像：{out}")


if __name__ == "__main__":
    main()
