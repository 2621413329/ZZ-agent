#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
初始化知识库目录（只需做一次）

用法:
    python3 init_kb.py --kb <知识库目录> [--force]
"""
import json
import shutil
import sys
from pathlib import Path

from _paths import get_context

SKILL_ROOT = Path(__file__).resolve().parent.parent
ASSETS = SKILL_ROOT / "assets"

BANK_TMPL = '''{
  "meta": {
    "name": "高中政治题库",
    "version": "0.1",
    "updated": "",
    "note": "每道题挂在 knowledge_tree.json 的考点 id 上，用于按薄弱考点推同类题",
    "schema": {
      "id": "题目唯一编号",
      "point_ids": ["关联考点 id，可多个"],
      "type": "单选 / 主观",
      "stem": "题干全文",
      "options": {"A": "", "B": "", "C": "", "D": ""},
      "answer": "单选答案字母；主观填 null",
      "scoring_points": [{"point": "", "score": 0}],
      "source": "来源",
      "difficulty": "易 / 中 / 难"
    }
  },
  "questions": []
}
'''

README = """# 知识库

跨考试累积的唯一知识源。引擎和每次诊断都引用这里，不复制。

## 文件

| 文件 | 内容 |
|---|---|
| `knowledge_tree.json` | 知识点树：模块→课→框→考点，带教材术语与常见错法 |
| `question_bank.json` | 题库：题目挂在考点 id 上，用于按薄弱点推同类题 |

## 维护

改完跑校验：

```bash
python3 ~/.workbuddy/skills/exam-knowledge-profiling/scripts/check_kb.py --kb .
```

**务必核对 `confidence: low` 的项**——那是 AI 凭记忆写的，不是照抄教材。核对后改成 `high` 并删掉 `verify`。
"""


def main():
    _, kb = get_context()
    force = "--force" in sys.argv
    kb.mkdir(parents=True, exist_ok=True)

    tree_dst = kb / "knowledge_tree.json"
    tree_src = ASSETS / "knowledge_tree.json"
    if tree_dst.exists() and not force:
        print(f"ℹ️  知识点树已存在，保留现有版本：{tree_dst}")
    else:
        if not tree_src.exists():
            print(f"❌ 找不到出厂模板：{tree_src}")
            return 1
        shutil.copy2(tree_src, tree_dst)
        with open(tree_dst, encoding="utf-8") as f:
            t = json.load(f)
        n = sum(len(s.get("points", [])) for b in t["books"]
                for u in b.get("units", []) for s in u.get("sections", []))
        print(f"✅ 知识点树已就位：{n} 个考点")

    bank = kb / "question_bank.json"
    if not bank.exists() or force:
        bank.write_text(BANK_TMPL, encoding="utf-8")
        print("✅ 题库占位已建")

    readme = kb / "README.md"
    if not readme.exists() or force:
        readme.write_text(README, encoding="utf-8")
        print("✅ 说明已生成")

    print(f"\n知识库就绪：{kb}")
    print(f"校验：python3 check_kb.py --kb {kb}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
