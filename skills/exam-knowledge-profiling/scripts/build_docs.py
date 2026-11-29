#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
知识点与试卷索引 · 文档生成器

从知识库的知识树 + 本次诊断的试卷索引生成 docs/*.md。

用法:
    python3 build_docs.py --project <诊断目录>           # 生成文档
    python3 build_docs.py --check --project <诊断目录>   # 只校验
"""
import json
import sys
from pathlib import Path

from _paths import get_dirs, load_json, require_tree

DIRS, KB = get_dirs()
DATA = DIRS.data
DOCS = DIRS.docs

CONF_LABEL = {"high": "高", "mid": "中", "low": "低（需核教材）"}


def load(name):
    p = DATA / name
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def validate(tree, qidx):
    """校验 JSON 结构与交叉引用"""
    errors, warns = [], []

    # 收集所有考点 id，同时记下改过 id 的旧映射（考点条目的 legacy_ids）
    point_ids = set()
    legacy = {}
    for book in tree["books"]:
        for unit in book.get("units", []):
            for sec in unit.get("sections", []):
                for pt in sec.get("points", []):
                    if pt["id"] in point_ids:
                        errors.append(f"重复考点 id: {pt['id']}")
                    point_ids.add(pt["id"])
                    for old in pt.get("legacy_ids", []) or []:
                        legacy[old] = pt["id"]

    # 检查题目引用的考点是否存在；引用了旧 id 的，指出该改成哪个
    for q in qidx["questions"]:
        for pid in q.get("points", []):
            if pid not in point_ids:
                if pid in legacy:
                    errors.append(f"第{q['no']}题引用了旧考点 id {pid}，应改为 {legacy[pid]}")
                else:
                    errors.append(f"第{q['no']}题引用了不存在的考点: {pid}")

    # 反向检查：考点声明了题目，题目是否回指
    q_nos = {str(q["no"]) for q in qidx["questions"]}
    for book in tree["books"]:
        for unit in book.get("units", []):
            for sec in unit.get("sections", []):
                for pt in sec.get("points", []):
                    for qref in pt.get("questions", []):
                        no = qref.lstrip("Q")
                        if no not in q_nos:
                            warns.append(f"考点 {pt['id']} 声明了不存在的题目 {qref}")
                        elif qref not in [f"Q{q['no']}" for q in qidx["questions"]]:
                            warns.append(f"考点 {pt['id']} 的题目引用格式异常 {qref}")

    # low 置信度清单（只收必修1-4 中「有考点」或「有明确待核项」的条目；
    # 选修的课级骨架不逐条列入，单独汇总，避免淹没真正要紧的待核点）
    lows = []
    elective_pending = []
    for book in tree["books"]:
        is_elective = book["id"].startswith("X")
        for unit in book.get("units", []):
            if unit.get("confidence") == "low":
                if is_elective:
                    elective_pending.append((book["name"], unit["name"]))
                else:
                    lows.append((book["name"], unit["name"], "课", unit.get("verify", "")))
            for sec in unit.get("sections", []):
                if sec.get("confidence") == "low":
                    lows.append((book["name"], unit["name"], sec["name"], sec.get("verify", "")))
                for pt in sec.get("points", []):
                    if pt.get("confidence") == "low":
                        lows.append((book["name"], unit["name"], f"{sec['name']} / {pt['name']}", pt.get("verify", "")))
    return errors, warns, lows, elective_pending


def build_skeleton(tree, qidx, lows, elective_pending):
    """生成知识点骨架文档"""
    lines = []
    lines.append("# 高中政治知识点树 · 骨架")
    lines.append("")
    lines.append(f"> 版本 {tree['meta']['version']} ｜ 更新 {tree['meta']['updated']}")
    lines.append("")
    lines.append(f"**范围说明**：{tree['meta']['scope_note']}")
    lines.append("")
    lines.append(f"> ⚠️ {tree['meta']['caution']}")
    lines.append("")
    lines.append("## 置信度说明")
    lines.append("")
    lines.append("| 档位 | 含义 |")
    lines.append("|---|---|")
    for k, v in tree["meta"]["confidence_legend"].items():
        lines.append(f"| {CONF_LABEL.get(k, k)} | {v} |")
    lines.append("")
    lines.append("---")
    lines.append("")

    for book in tree["books"]:
        lines.append(f"## {book['name']}")
        if book.get("note"):
            lines.append("")
            lines.append(f"> {book['note']}")
        lines.append("")
        for unit in book.get("units", []):
            lines.append(f"### {unit['name']}")
            lines.append("")
            secs = unit.get("sections", [])
            if not secs:
                lines.append("_（待补框题与考点）_")
                lines.append("")
                continue
            for sec in secs:
                pts = sec.get("points", [])
                if not pts:
                    lines.append(f"- {sec['name']}")
                    continue
                lines.append(f"- **{sec['name']}**")
                for pt in pts:
                    qs = "、".join(pref.replace("Q", "第") + "题" for pref in pt.get("questions", []))
                    conf = CONF_LABEL.get(pt.get("confidence"), "?")
                    lines.append(f"  - {pt['name']}　`{conf}`{'　→ ' + qs if qs else ''}")
                    if pt.get("verify"):
                        lines.append(f"    - ⚠️ {pt['verify']}")
            lines.append("")

    if lows:
        lines.append("---")
        lines.append("")
        lines.append("## 待核清单（必修1-4 · 必核）")
        lines.append("")
        lines.append("| 模块 | 位置 | 待核内容 |")
        lines.append("|---|---|---|")
        for b, u, s, v in lows:
            lines.append(f"| {b} | {s} | {v or '框题/考点名称需确认'} |")
        lines.append("")

    if elective_pending:
        lines.append("## 选修模块待补（暂未展开）")
        lines.append("")
        lines.append(f"选必1-3 共 {len(elective_pending)} 个课时条目目前只到「课」级，框题与考点尚未建立。" \
                     "等有对应试卷时再补，避免凭记忆批量录入出错。")
        lines.append("")

    return "\n".join(lines)


def short_name(full, keep_prefix=True):
    """把「第三课 xxx」「第一框 yyy」压成「第三课」「第一框」"""
    if not full:
        return ""
    head = full.split(" ")[0]
    return head


def build_index(tree, qidx):
    """生成试卷知识点索引"""
    # 考点 id -> 完整路径
    path_map = {}
    for book in tree["books"]:
        for unit in book.get("units", []):
            for sec in unit.get("sections", []):
                for pt in sec.get("points", []):
                    path_map[pt["id"]] = (book["name"], unit["name"], sec["name"], pt)

    lines = []
    lines.append(f"# 试卷知识点索引 · {qidx['meta']['name']}")
    lines.append("")
    lines.append(f"- 考试时间：{qidx['meta']['date']}　满分：{qidx['meta']['total_score']}　时长：{qidx['meta']['duration_min']}分钟")
    lines.append(f"- 覆盖模块：{'、'.join(qidx['meta']['scope_books'])}")
    lines.append(f"- 说明：{qidx['meta']['scope_note']}")
    lines.append("")
    lines.append("## 选择题（1-16，每题3分）")
    lines.append("")
    lines.append("| 题号 | 答案 | 模块 | 课 | 框 | 考点 | 能力 | 陷阱 |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for q in qidx["questions"]:
        if q["type"] != "单选":
            continue
        rows = []
        for pid in q["points"]:
            if pid in path_map:
                b, u, s, pt = path_map[pid]
                rows.append((b, short_name(u), short_name(s), pt["name"]))
            else:
                rows.append(("⚠️", "未找到", pid, ""))
        for i, (b, u, s, pt_name) in enumerate(rows):
            no = str(q["no"]) if i == 0 else ""
            ans = q.get("answer", "") if i == 0 else ""
            ab = q.get("ability", "") if i == 0 else ""
            trap = (q.get("trap", "") or "").replace("|", "／") if i == 0 else ""
            lines.append(f"| {no} | {ans} | {b.replace('必修', '必')} | {u} | {s} | {pt_name} | {ab} | {trap} |")
    lines.append("")
    lines.append("## 非选择题（17-21，共52分）")
    lines.append("")
    for q in qidx["questions"]:
        if q["type"] != "主观":
            continue
        lines.append(f"### 第 {q['no']} 题（{q['score']}分）")
        lines.append("")
        lines.append(f"- **指定模块**：{q.get('module_declared', '—')}")
        lines.append(f"- **考查能力**：{q.get('ability', '')}")
        lines.append(f"- **情境**：{q.get('stem_gist', '')}")
        locs = []
        for pid in q["points"]:
            if pid in path_map:
                b, u, s, pt = path_map[pid]
                locs.append(f"{s} / {pt['name']}")
        lines.append(f"- **关联考点**：{'；'.join(locs)}")
        lines.append("")
        lines.append("| 采分点 | 分值 |")
        lines.append("|---|---|")
        for sp in q.get("scoring_points", []):
            lines.append(f"| {sp['point']} | {sp['score']} |")
        if q.get("note"):
            lines.append("")
            lines.append(f"> {q['note']}")
        lines.append("")

    return "\n".join(lines)


def main():
    tree = load_json(require_tree(KB), "知识点树")
    qidx = load("question_index.json")
    errors, warns, lows, elective_pending = validate(tree, qidx)

    if errors:
        print("❌ 校验失败：")
        for e in errors:
            print("  -", e)
        if "--check" in sys.argv:
            sys.exit(1)

    if warns:
        print("⚠️ 警告：")
        for w in warns:
            print("  -", w)

    if "--check" in sys.argv:
        print("✅ JSON 校验通过" if not errors else "❌ 存在错误")
        return

    DOCS.mkdir(parents=True, exist_ok=True)
    (DOCS / "知识点骨架.md").write_text(build_skeleton(tree, qidx, lows, elective_pending), encoding="utf-8")
    (DOCS / "试卷知识点索引.md").write_text(build_index(tree, qidx), encoding="utf-8")

    # 统计
    n_books = len(tree["books"])
    n_units = sum(len(b.get("units", [])) for b in tree["books"])
    n_secs = sum(len(u.get("sections", [])) for b in tree["books"] for u in b.get("units", []))
    n_pts = sum(len(s.get("points", [])) for b in tree["books"] for u in b.get("units", []) for s in u.get("sections", []))
    print(f"✅ 生成完成：{n_books} 模块 / {n_units} 课 / {n_secs} 框 / {n_pts} 考点")
    print(f"   必修1-4 必核项：{len(lows)} 项")
    print(f"   选修待补课时：{len(elective_pending)} 个")
    print(f"   输出：{DOCS}")


if __name__ == "__main__":
    main()
