#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""路径与配置解析（三层分离的枢纽）

三层：
  引擎   <- skill 目录，脚本在这里，唯一一份
  知识库 <- 外部目录，knowledge_tree.json 唯一主版本
  诊断   <- 每次考试一组，分「材料目录」与「工程目录」

一次考试拆成两处，各自职责单一：

  材料目录 --project 给定，老师上传试题/答案/小分的地方
      材料（docx/pdf/xlsx） + run.json + **全部最终产物**
      老师只打开这一个目录就够了。

  工程目录 work_dir，与材料目录同级，默认名字 `_工程_<材料目录名>`
      data/  中间数据（试卷索引、学生数据、画像结果）
      docs/  可读文档（知识点索引、学生画像 md）
      这些是过程文件，老师平时不用看。

解析规则：
  work_dir 优先取 run.json 的 work_dir 字段（相对材料目录）
  否则默认 <材料目录的父目录>/_工程_<材料目录名>
"""
import argparse
import json
import os
import sys
from pathlib import Path

WORK_PREFIX = "_工程_"

# 产物文件名前缀：产物与原始材料放在同一目录，靠前缀区分
REPORT_PREFIX = "报告_"

# 材料目录里出现这些名称的文件，一律视为产物，不当材料扫描
_OUTPUT_HINTS = ("报告_", "仪表盘", "学生知识点画像", "知识点骨架",
                 "试卷知识点索引", "班级诊断分析", "讲评意见", "学情画像")


def is_output_file(p: Path) -> bool:
    """判断一个文件是不是本工具生成的产物（不是老师上传的原始材料）。"""
    name = p.name
    return any(name.startswith(h) or h in name for h in _OUTPUT_HINTS)


def _read_run_json(root: Path):
    p = root / "run.json"
    if not p.exists():
        return {}
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def resolve_work(root: Path, cfg=None) -> Path:
    """定位工程目录（data/、docs/ 所在）。

    优先级：run.json 的 work_dir → 默认 `_工程_<材料目录名>` → 同级唯一的 `_工程_*`
    （材料目录改过名时靠这一条兜底，否则会新建一个空的工程目录）。
    """
    cfg = cfg if cfg is not None else _read_run_json(root)
    w = cfg.get("work_dir")
    if w:
        p = Path(w).expanduser()
        return p.resolve() if p.is_absolute() else (root / p).resolve()
    default = (root.parent / (WORK_PREFIX + root.name)).resolve()
    if default.exists():
        return default
    cands = [p for p in root.parent.glob(WORK_PREFIX + "*")
             if p.is_dir() and (p / "data" / "question_index.json").exists()]
    if len(cands) == 1:
        return cands[0].resolve()
    return default


def resolve_kb(root: Path, kb_arg=None) -> Path:
    """定位知识库目录。"""
    if kb_arg:
        return Path(kb_arg).expanduser().resolve()

    cfg = _read_run_json(root)
    k = cfg.get("kb")
    if k:
        p = Path(k).expanduser()
        return p.resolve() if p.is_absolute() else (root / p).resolve()

    # 兜底：材料目录的兄弟目录「知识库」；再向上找两级
    # （目录分层后材料在 <根>/数据/诊断/<材料>，知识库仍留在 <根>/知识库）
    for up in (root.parent, root.parent.parent, root.parent.parent.parent):
        guess = up / "知识库"
        if (guess / "knowledge_tree.json").exists():
            return guess
    return root.parent / "知识库"


def resolve_store(materials: Path, argv=None) -> Path:
    """定位学生画像层（学生中心，跨考试累积）。

    默认 <材料目录上两级>/学生画像 —— 目录分层前是 <根>/学生画像，
    分层后材料在 <根>/数据/诊断/<材料>，推出来是 <根>/数据/学生画像，同样成立。
    可用 --store 覆盖。
    """
    argv = sys.argv if argv is None else argv
    if "--store" in argv:
        return Path(argv[argv.index("--store") + 1]).expanduser().resolve()
    return (materials.parent.parent / "学生画像").resolve()


def resolve_board(materials: Path, argv=None) -> Path:
    """定位「看板」目录（人看的那一层），默认与「数据」层平级。

    目录分层约定：<根>/数据/{诊断,学生画像} 与 <根>/看板 并列。
    所以从材料目录向上找到名为「数据」的那一层，看板放在它的同级。
    """
    argv = sys.argv if argv is None else argv
    if "--board" in argv:
        return Path(argv[argv.index("--board") + 1]).expanduser().resolve()
    for up in (materials.parent, materials.parent.parent, materials.parent.parent.parent):
        if up.name == "数据":
            return (up.parent / "看板").resolve()
    return (materials.parent.parent / "看板").resolve()


class Dirs:
    """一次诊断的全部位置。"""

    def __init__(self, materials: Path, work: Path):
        self.materials = materials      # 材料 + 产物
        self.work = work                # 工程中间物
        self.data = work / "data"
        self.docs = work / "docs"
        self.reports = materials        # 产物直接落在材料目录

    def ensure(self):
        self.data.mkdir(parents=True, exist_ok=True)
        self.docs.mkdir(parents=True, exist_ok=True)
        self.reports.mkdir(parents=True, exist_ok=True)
        return self

    def __repr__(self):
        return f"Dirs(materials={self.materials}, work={self.work})"


def _parse(argv=None):
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument("--project", default=".", help="材料目录（放试题/答案/小分的那一个）")
    ap.add_argument("--kb", default=None, help="知识库目录")
    ap.add_argument("--class", dest="class_tag", default=None,
                    help="班级 tag（多班时指定处理哪个班，如 A04）")
    args, _ = ap.parse_known_args(argv)
    root = Path(args.project).expanduser().resolve()
    return root, args.kb, args.class_tag


def class_arg(argv=None):
    """解析 --class：返回班级 tag 或 None（单班时不用给）。"""
    return _parse(argv)[2]


def class_tags(data_dir):
    """扫描 data/ 下所有学生数据文件，列出班级 tag（按文件名尾部）。"""
    tags = []
    for f in sorted(Path(data_dir).glob("students_*.json")):
        if f.name.startswith("_") or "template" in f.name.lower():
            continue
        tag = f.stem.rsplit("_", 1)[-1]
        if tag and tag not in tags:
            tags.append(tag)
    return tags


def students_file(data_dir, tag=None):
    """按班级 tag 取学生数据文件；不给 tag 时取最新（单班兼容）。"""
    cands = [f for f in Path(data_dir).glob("students_*.json")
             if not f.name.startswith("_") and "template" not in f.name.lower()]
    if tag:
        cands = [f for f in cands if f.stem.rsplit("_", 1)[-1] == tag]
    if not cands:
        return None
    cands.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return cands[0]


def profile_file(data_dir, tag=None):
    """按班级 tag 取画像结果文件；不给 tag 时取最新。"""
    cands = [f for f in Path(data_dir).glob("student_profile_*.json")
             if not f.name.startswith("_") and "template" not in f.name.lower()]
    if tag:
        cands = [f for f in cands if f.stem.endswith("_" + tag)]
    if not cands:
        return None
    cands.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return cands[0]


def get_dirs(argv=None):
    """返回 (Dirs, 知识库目录)。"""
    root, kb_arg, _tag = _parse(argv)
    kb = resolve_kb(root, kb_arg)
    return Dirs(root, resolve_work(root)), kb


def get_context(argv=None):
    """返回 (材料目录, 知识库目录)。兼容旧脚本。"""
    dirs, kb = get_dirs(argv)
    return dirs.materials, kb


def get_project(argv=None):
    """兼容旧脚本：只返回材料目录。"""
    return get_context(argv)[0]


def require_tree(kb: Path, hard=True):
    """确认知识库里有树；缺了给出明确指引。"""
    p = kb / "knowledge_tree.json"
    if p.exists():
        return p
    msg = (
        f"❌ 找不到知识点树：{p}\n"
        f"   知识库目录应为：{kb}\n"
        f"   修复方式：python3 scripts/init_kb.py --kb <知识库目录>\n"
        f"   或在本次诊断的 run.json 里设置 \"kb\" 指向正确路径"
    )
    if hard:
        print(msg)
        sys.exit(1)
    print(msg)
    return None


def load_json(path: Path, desc=""):
    if not path.exists():
        print(f"❌ 缺少文件：{path}" + (f"（{desc}）" if desc else ""))
        sys.exit(1)
    with open(path, encoding="utf-8") as f:
        return json.load(f)
