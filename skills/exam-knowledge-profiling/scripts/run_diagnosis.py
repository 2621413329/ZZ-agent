#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一次性诊断运行器（一键全流程，支持多班）

两层结构：
  考试级（一次）：材料体检 → 知识点索引文档
  班级级（每班一遍）：画像 → Excel → Markdown → 仪表盘 → 画像累积 → 讲评意见 → 学情画像页

多班数据隔离：每个班的产物文件名都带班级 tag，学生画像层按 classes/<班>/ 分目录，
班级之间不互相引用、不做跨班对比。

用法:
    python3 run_diagnosis.py --project <材料目录>
    python3 run_diagnosis.py --project <材料目录> --class A04
    python3 run_diagnosis.py --project <材料目录> --from review
"""
import json
import subprocess
import sys
from pathlib import Path

from _paths import (class_tags, get_dirs, is_output_file, require_tree,
                    resolve_board, resolve_store)

HERE = Path(__file__).resolve().parent

EXAM_STEPS = [
    ("intake", "材料完整性体检", "check_intake.py"),
    ("docs", "知识点索引文档", "build_docs.py"),
]
CLASS_STEPS = [
    ("profile", "学生掌握度画像", "analyze_students.py"),
    ("report", "Excel 报告", "generate_report.py"),
    ("markdown", "Markdown 画像", "export_markdown.py"),
    ("dashboard", "可视化仪表盘", "build_dashboard.py"),
    ("accumulate", "学生画像累积", "accumulate_student_profiles.py"),
    ("review", "班级讲评意见", "build_class_review.py"),
    ("pages", "学生学情画像页", "build_student_pages.py"),
]
BOARD_STEP = ("board", "总入口看板（班级/考试选择）", "build_board.py")
PUSH_STEP = ("push", "推送到学期分析", "push_semester.py")
ALL_IDS = [s[0] for s in EXAM_STEPS] + [s[0] for s in CLASS_STEPS] + [BOARD_STEP[0], PUSH_STEP[0]]


def run(script, project, tag=None):
    cmd = [sys.executable, str(HERE / script), "--project", str(project)]
    if tag:
        cmd += ["--class", tag]
    return subprocess.run(cmd).returncode == 0


def has_module(name):
    try:
        __import__(name)
        return True
    except ImportError:
        return False


def check_prereq(step, dirs):
    if step == "docs":
        p = dirs.data / "question_index.json"
        if not p.exists():
            return False, f"缺少试卷索引 {p}——需先把每道题挂到知识点上（见 references/mounting-rules.md）"
        d = json.loads(p.read_text(encoding="utf-8"))
        if not d.get("questions"):
            return False, "试卷索引里还没有题目（questions 为空）"
        bare = [
            str(q.get("no"))
            for q in d["questions"]
            if not (q.get("points") or q.get("point_ids"))
        ]
        if bare:
            return False, (
                "试卷索引有题未挂考点（points 为空）：题 "
                + "、".join(bare[:20])
                + ("…" if len(bare) > 20 else "")
                + "。挂完再跑，见 references/mounting-rules.md"
            )
    if step in ("profile", "report", "markdown", "dashboard", "accumulate", "review", "pages"):
        cands = [f for f in dirs.data.glob("students_*.json")
                 if not f.name.startswith("_") and "template" not in f.name.lower()]
        if not cands:
            return False, "缺少学生数据（data/students_<考试ID>_<班级>.json）——需先把小分表转成该格式"
        s = json.loads(cands[0].read_text(encoding="utf-8"))
        if not s.get("students"):
            return False, f"{cands[0].name} 里 students 为空"
    if step == "report" and not has_module("openpyxl"):
        return False, ("当前解释器缺少 openpyxl。请用装了它的解释器运行，例如：\n"
                       "  ~/.workbuddy/binaries/python/envs/default/bin/python run_diagnosis.py ...")
    return True, ""


def main():
    dirs, kb = get_dirs()
    start = None
    if "--from" in sys.argv:
        start = sys.argv[sys.argv.index("--from") + 1]
        if start not in ALL_IDS:
            print(f"❌ 未知步骤：{start}（可选：{', '.join(ALL_IDS)}）")
            return 1

    only = None
    if "--class" in sys.argv:
        only = sys.argv[sys.argv.index("--class") + 1]

    print("=" * 58)
    print("考试诊断 · 全流程")
    print("=" * 58)
    print(f"材料目录：{dirs.materials}")
    print(f"工程目录：{dirs.work}")
    print(f"知识库　：{kb}")

    if not require_tree(kb, hard=False):
        return 1

    do_exam = [s for s in EXAM_STEPS if not start or ALL_IDS.index(s[0]) >= ALL_IDS.index(start)]
    do_class = [s for s in CLASS_STEPS if not start or ALL_IDS.index(s[0]) >= ALL_IDS.index(start)]
    do_board = not start or ALL_IDS.index(BOARD_STEP[0]) >= ALL_IDS.index(start)
    do_push = not start or ALL_IDS.index(PUSH_STEP[0]) >= ALL_IDS.index(start)

    ok = 0
    for step, label, script in do_exam:
        print(f"\n── {label} " + "─" * max(0, 40 - len(label)))
        good, msg = check_prereq(step, dirs)
        if not good:
            print(f"⛔ 无法继续：{msg}")
            return 1
        if not run(script, dirs.materials):
            print(f"\n⛔ 「{label}」失败，流程中止。")
            return 1
        ok += 1

    if do_class:
        tags = [only] if only else class_tags(dirs.data)
        if not tags:
            print("⛔ data/ 下没有可识别的班级（students_<考试ID>_<班级>.json）")
            return 1
        print(f"\n识别到 {len(tags)} 个班级：{', '.join(tags)}")
        for tag in tags:
            print(f"\n{'=' * 58}\n【班级 {tag}】\n{'=' * 58}")
            for step, label, script in do_class:
                print(f"\n── {label} " + "─" * max(0, 40 - len(label)))
                good, msg = check_prereq(step, dirs)
                if not good:
                    print(f"⛔ 无法继续：{msg}")
                    return 1
                if not run(script, dirs.materials, tag):
                    print(f"\n⛔ 「{label}」（{tag}）失败，流程中止。")
                    return 1
                ok += 1

    if do_board:
        print(f"\n── {BOARD_STEP[1]} " + "─" * max(0, 40 - len(BOARD_STEP[1])))
        if not run(BOARD_STEP[2], dirs.materials):
            print("\n⛔ 「总入口看板」失败（其余产物已生成）")
            return 1
        ok += 1

    if do_push:
        print(f"\n── {PUSH_STEP[1]} " + "─" * max(0, 40 - len(PUSH_STEP[1])))
        if not run(PUSH_STEP[2], dirs.materials, only):
            print("\n⛔ 「推送到学期分析」失败。本地画像和看板已经生成，修好后可只重推：")
            print(f"   python \"{HERE / PUSH_STEP[2]}\" --project \"{dirs.materials}\"")
            return 1
        ok += 1

    print("\n" + "=" * 58)
    print(f"✅ 全部完成（{ok} 个步骤执行）")
    print("=" * 58)
    print(f"产物目录：{dirs.reports}")
    for f in sorted(dirs.reports.glob("*")):
        if f.is_file() and is_output_file(f):
            print(f"   · {f.name}")
    store = resolve_store(dirs.materials)
    if store.exists():
        print(f"学生画像层（数据）：{store}")
    board = resolve_board(dirs.materials)
    if (board / "index.html").exists():
        print(f"看板入口（人看）：{board / 'index.html'}")
        print("   ↑ 双击这一个文件即可：选班级 → 选考试 → 看讲评与向量图")
    return 0


if __name__ == "__main__":
    sys.exit(main())
