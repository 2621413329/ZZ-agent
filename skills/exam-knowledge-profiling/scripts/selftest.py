#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
自检：确认 skill 各环节可用

改动脚本或知识库后跑一遍，避免"改了一处、坏了一串"。

用法:
    python3 selftest.py --project <材料目录>
    python3 selftest.py --kb <知识库目录>          # 只查知识库
"""
import json
import subprocess
import sys
from pathlib import Path

from _paths import get_dirs, require_tree

HERE = Path(__file__).resolve().parent
PASS, FAIL, SKIP = "✓", "✗", "–"


def run_script(name, args, timeout=120):
    cmd = [sys.executable, str(HERE / name)] + args
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode == 0, (r.stdout or "") + (r.stderr or "")
    except subprocess.TimeoutExpired:
        return False, "超时"
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"


def main():
    dirs, kb = get_dirs()
    root = dirs.materials
    results = []

    print("=" * 58)
    print("skill 自检")
    print("=" * 58)
    print(f"材料目录：{root}")
    print(f"工程目录：{dirs.work}")
    print(f"知识库　：{kb}")
    print()

    # 1. 脚本完整性
    expected = [
        "_paths.py", "init_kb.py", "check_kb.py", "init_diagnosis.py",
        "check_intake.py", "run_diagnosis.py", "build_docs.py",
        "analyze_students.py", "generate_report.py", "export_markdown.py",
        "import_bank.py", "build_dashboard.py",
        "accumulate_student_profiles.py", "build_class_review.py",
        "build_student_pages.py", "build_board.py", "push_semester.py",
        "extract_original_answers.py", "build_personal_papers.py",
        "build_practice.py", "practice_record.py",
    ]
    missing = [f for f in expected if not (HERE / f).exists()]
    results.append(("脚本齐全", not missing, f"缺：{missing}" if missing else f"{len(expected)} 个"))

    link_tool = HERE.parents[1] / "paper-point-link" / "scripts" / "tool.py"
    results.append(("挂靠工具", link_tool.is_file(), str(link_tool)))

    # 2. 语法编译
    bad_syntax = []
    for name in expected:
        p = HERE / name
        if not p.exists():
            continue
        try:
            compile(p.read_text(encoding="utf-8"), str(p), "exec")
        except SyntaxError as e:
            bad_syntax.append(f"{name}:{e.lineno}")
    results.append(("语法正确", not bad_syntax, "、".join(bad_syntax) if bad_syntax else "全部通过"))

    # 3. 知识库
    tree = require_tree(kb, hard=False)
    results.append(("知识树存在", tree is not None, str(kb / "knowledge_tree.json")))

    ok, out = run_script("check_kb.py", ["--kb", str(kb)])
    results.append(("知识库校验", ok, out.strip().splitlines()[-1] if out.strip() else ""))

    # 4. 依赖
    try:
        __import__("pypdf")
        has_pypdf = True
    except ImportError:
        has_pypdf = False
    results.append(("pypdf（读PDF）", has_pypdf, "缺少则无法解析PDF")) 

    try:
        __import__("openpyxl")
        has_xlsx = True
    except ImportError:
        has_xlsx = False
    results.append(("openpyxl（写Excel）", has_xlsx,
                    "" if has_xlsx else "用 venv 解释器运行即可"))

    # 5. 路径分层（产物必须落在材料目录，中间物在工程目录）
    same = dirs.materials == dirs.work
    under = dirs.materials in dirs.work.parents or dirs.work in dirs.materials.parents
    layered = (not same) and (not under)
    note = "" if layered else "材料目录与工程目录重叠，检查 run.json 的 work_dir"
    results.append(("路径分层", layered,
                    note or f"产物→材料目录，中间物→{dirs.work.name}/"))

    # 6. 诊断数据（如果指定了有效材料目录）
    if (dirs.data / "question_index.json").exists():
        ok, out = run_script("build_docs.py", ["--check", "--project", str(root)])
        # 失败时首行只有「❌ 校验失败：」，根因在后续行；通过时首行才是结论
        lines = [l.strip() for l in out.strip().splitlines() if l.strip()]
        detail = " / ".join(lines[:2]) if lines else ""
        results.append(("试卷索引校验", ok, detail))

    if dirs.data.exists() and list(dirs.data.glob("students_*.json")):
        ok, out = run_script("analyze_students.py", ["--project", str(root)])
        line = [l for l in out.splitlines() if "画像完成" in l]
        results.append(("画像计算", ok, line[0] if line else out.strip()[:60]))
    else:
        results.append(("画像计算", None, "跳过：无学生数据"))

    # 输出
    width = max(len(str(r[0])) for r in results)
    fails = 0
    for name, ok, note in results:
        mark = SKIP if ok is None else (PASS if ok else FAIL)
        if ok is False:
            fails += 1
        print(f"  {mark} {str(name).ljust(width)}  {note}")

    print()
    if fails:
        print(f"❌ {fails} 项未通过")
        return 1
    print("✅ 自检通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
