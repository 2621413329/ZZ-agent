#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""新建一次诊断（考试分析实例）

用法:
    python3 init_diagnosis.py --project <材料目录> \\
        --exam-id E2026G3-02 \\
        --exam-name "高三上期第二次段考" \\
        --date 2026-11-15 \\
        --class-name "高2024级思想政治A04班" \\
        --class-tag A04 \\
        --semester 2026-2027-1 \\
        --kb "…/知识库" \\
        [--work "…/_工程_二段"]

只建目录和 run.json，不复制脚本与知识树——引擎和知识库都由外部统一维护。

一次考试分成两处：
  材料目录（--project）  老师上传试题/答案/小分的地方，产物也落在这里
  工程目录（--work）     中间数据与文档，默认 <材料目录的父目录>/_工程_<材料目录名>
"""
import json
import os
import sys
from pathlib import Path

from _paths import WORK_PREFIX, resolve_kb

RUN_TMPL = {
    "exam": {
        "id": "",
        "name": "",
        "date": "",
        "total_score": 100,
        "duration_min": 75,
        "objective_score": 0,
        "subjective_score": 0,
        "scope_books": [],
        "scope_note": ""
    },
    "class": {
        "name": "",
        "tag": "",
        "teacher": ""
    },
    "work_dir": "",
    "kb": ""
}

MATERIALS_README = """# 本次考试的目录

**这个目录就是你的工作台。** 三份材料放进来，跑完以后报告也在这里。

## 目录内容

| 内容 | 用途 |
|---|---|
| 试题 / 答案 / 学生小分 | 你上传的三份材料，脚本按文件名识别 |
| `run.json` | 本次配置（考试信息、知识库与工程目录位置），自动生成 |
| `诊断仪表盘_*.html` | **先看这个**，双击用浏览器打开 |
| `学生知识点画像_*.xlsx` | 数据报告，跑完出现在这里 |
| `班级诊断分析_*.md` | 讲评建议，跑完出现在这里 |

中间数据（data/）和可读文档（docs/）在同级的工程目录里，平时不用打开：

```
<父目录>/
├── <本目录>/          ← 材料 + 报告
└── _工程_<本目录名>/   ← data/ 与 docs/
```

## 怎么跑

```bash
python "{script}" --project .
```

跑完看本目录下的 html（浏览器打开）、xlsx 和 md，就是全部结论。
"""


def arg(name, default=None):
    """极简参数读取：--name value"""
    argv = sys.argv
    if name in argv:
        i = argv.index(name)
        if i + 1 < len(argv):
            return argv[i + 1]
    return default


def main():
    # 本脚本会 mkdir 并写 run.json / README.md，不能把「缺参数」当「当前目录」
    if "--help" in sys.argv or "-h" in sys.argv:
        print(__doc__)
        return 0
    if not arg("--project"):
        print("❌ 缺少 --project <材料目录>，什么都没做。", file=sys.stderr)
        print("   用法：python3 init_diagnosis.py --help", file=sys.stderr)
        return 2

    materials = Path(arg("--project")).expanduser().resolve()
    if materials.name.startswith(WORK_PREFIX):
        print(f"❌ --project 指向了工程目录：{materials}", file=sys.stderr)
        print("   这里要的是材料目录（放试题/答案/小分的那个），不是 _工程_ 目录。", file=sys.stderr)
        return 2
    kb = resolve_kb(materials, arg("--kb"))

    work_arg = arg("--work")
    work = (Path(work_arg).expanduser().resolve() if work_arg
            else (materials.parent / (WORK_PREFIX + materials.name)).resolve())

    materials.mkdir(parents=True, exist_ok=True)
    (work / "data").mkdir(parents=True, exist_ok=True)
    (work / "docs").mkdir(parents=True, exist_ok=True)

    run_path = materials / "run.json"
    cfg = json.loads(json.dumps(RUN_TMPL))  # 深拷贝
    if run_path.exists():
        with open(run_path, encoding="utf-8") as f:
            cfg = json.load(f)
        print("ℹ️  run.json 已存在，在其基础上更新")

    cfg["exam"]["id"] = arg("--exam-id", cfg["exam"].get("id", ""))
    cfg["exam"]["name"] = arg("--exam-name", cfg["exam"].get("name", ""))
    cfg["exam"]["date"] = arg("--date", cfg["exam"].get("date", ""))
    if arg("--semester"):
        cfg["exam"]["semester_id"] = arg("--semester")
    if arg("--total-score"):
        cfg["exam"]["total_score"] = int(arg("--total-score"))
    cfg["class"]["name"] = arg("--class-name", cfg["class"].get("name", ""))
    cfg["class"]["tag"] = arg("--class-tag", cfg["class"].get("tag", ""))
    cfg["class"]["teacher"] = arg("--teacher", cfg["class"].get("teacher", ""))

    # 用相对路径记录，便于整个目录搬迁
    try:
        cfg["work_dir"] = os.path.relpath(work, materials)
    except ValueError:
        cfg["work_dir"] = str(work)
    try:
        cfg["kb"] = os.path.relpath(kb, materials)
    except ValueError:
        cfg["kb"] = str(kb)

    with open(run_path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)

    readme = materials / "README.md"
    if not readme.exists():
        run_script = Path(__file__).resolve().parents[1] / "scripts" / "run_diagnosis.py"
        try:
            shown = Path(os.path.relpath(run_script, materials)).as_posix()
        except ValueError:
            shown = str(run_script)
        readme.write_text(MATERIALS_README.format(script=shown), encoding="utf-8")

    print(f"✅ 材料目录：{materials}")
    print(f"   工程目录：{work}")
    print(f"   知识库指向：{cfg['kb']}")
    print(f"   配置：{run_path}")
    print()
    print("下一步：把试题/答案/学生小分三份文件直接放进材料目录，然后跑")
    run_script = Path(__file__).resolve().parents[1] / "scripts" / "run_diagnosis.py"
    print(f"   python \"{run_script}\" --project \"{materials}\"")
    return 0


if __name__ == "__main__":
    sys.exit(main())
