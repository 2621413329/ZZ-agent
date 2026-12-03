# -*- coding: utf-8 -*-
"""诊断台的项目根。本目录在 apps/诊断台/，根目录在上两级。"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DIAG = ROOT / "数据" / "诊断"
KB = ROOT / "知识库"
LINK_PATH = ROOT / "skills" / "paper-point-link" / "scripts" / "link_paper.py"
