#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
知识库校验

检查知识点树结构、考点 id 唯一性、题库引用完整性，并列出待核教材项。

用法:
    python3 check_kb.py --kb <知识库目录>
"""
import sys
from collections import Counter

from _paths import get_context, load_json, require_tree

CONF_LABEL = {"high": "高", "mid": "中", "low": "低"}


def main():
    _, kb = get_context()
    tree_path = require_tree(kb)
    tree = load_json(tree_path, "知识点树")

    errors, warns, lows = [], [], []
    elective_low = 0
    ids = Counter()
    n_units = n_secs = n_pts = 0

    for book in tree.get("books", []):
        is_elective = book.get("id", "").startswith("X")
        for unit in book.get("units", []):
            n_units += 1
            if unit.get("confidence") == "low":
                if is_elective:
                    elective_low += 1
                else:
                    lows.append((book["name"], unit["name"], "课", unit.get("verify", "")))
            for sec in unit.get("sections", []):
                n_secs += 1
                if sec.get("confidence") == "low":
                    lows.append((book["name"], unit["name"], sec["name"], sec.get("verify", "")))
                for pt in sec.get("points", []):
                    n_pts += 1
                    ids[pt["id"]] += 1
                    if pt.get("confidence") == "low":
                        lows.append((book["name"], unit["name"],
                                     f"{sec['name']} / {pt['name']}", pt.get("verify", "")))
                    if not pt.get("name"):
                        errors.append(f"考点缺名称：{pt.get('id')}")
                    for q in pt.get("questions", []):
                        if not q.startswith("Q"):
                            warns.append(f"{pt['id']} 的题目引用格式异常：{q}（应为 Q<题号>）")

    dup = [i for i, c in ids.items() if c > 1]
    if dup:
        errors.append(f"考点 id 重复：{dup}")

    # 题库校验（可选）
    bank_path = kb / "question_bank.json"
    bank_info = None
    if bank_path.exists():
        try:
            bank = load_json(bank_path, "题库")
            qs = bank.get("questions", [])
            bank_info = {"count": len(qs), "broken": [], "unmounted": []}
            for q in qs:
                pids = q.get("point_ids", [])
                if not pids:
                    bank_info["unmounted"].append(q.get("id", "?"))
                for pid in pids:
                    if pid not in ids:
                        bank_info["broken"].append(f"{q.get('id')} → {pid}")
        except SystemExit:
            pass

    # 输出
    print("=" * 58)
    print("知识库校验")
    print("=" * 58)
    print(f"路径：{kb}")
    print(f"规模：{len(tree.get('books', []))} 模块 / {n_units} 课 / {n_secs} 框 / {n_pts} 考点")
    print()

    if lows:
        print(f"⚠️  必修模块待核教材项（{len(lows)} 条）——核对后把 confidence 改为 high")
        for b, u, s, v in lows:
            print(f"   · {s}")
            if v:
                print(f"     {v}")
        print()

    if elective_low:
        print(f"ℹ️  选修模块有 {elective_low} 个课时条目仅到「课」级，未展开框与考点（非错误，待有对应试卷时再补）")
        print()

    if bank_info is not None:
        print("题库：")
        print(f"  题目 {bank_info['count']} 道")
        if bank_info["broken"]:
            print(f"  ❌ 引用了不存在的考点（{len(bank_info['broken'])} 处）：")
            for x in bank_info["broken"][:10]:
                print(f"     · {x}")
        if bank_info["unmounted"]:
            print(f"  ⚠️  未挂任何考点的题（{len(bank_info['unmounted'])} 道）：{bank_info['unmounted'][:8]}")
        if not bank_info["broken"] and not bank_info["unmounted"]:
            print("  ✅ 引用完整")
        print()

    if warns:
        print("⚠️  提醒：")
        for w in warns[:10]:
            print(f"   - {w}")
        if len(warns) > 10:
            print(f"   ...另有 {len(warns)-10} 条")
        print()

    if errors:
        print("❌ 错误（需修复）：")
        for e in errors:
            print(f"   - {e}")
        return 1

    print("✅ 知识库结构正常")
    return 0


if __name__ == "__main__":
    sys.exit(main())
