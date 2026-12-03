# -*- coding: utf-8 -*-
"""项目根入口：转发到 skills/exam-knowledge-profiling/scripts/build_practice.py。"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

TOOL = (
    Path(__file__).resolve().parents[1]
    / "skills"
    / "exam-knowledge-profiling"
    / "scripts"
    / "build_practice.py"
)


def main() -> int:
    spec = importlib.util.spec_from_file_location("build_practice", TOOL)
    if spec is None or spec.loader is None:
        raise SystemExit("找不到 " + str(TOOL))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return int(mod.main())


if __name__ == "__main__":
    raise SystemExit(main())
