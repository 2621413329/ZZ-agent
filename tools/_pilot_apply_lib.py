# -*- coding: utf-8 -*-
"""Shared helpers for knowledge-point teaching pilot patches."""
from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

KB = Path("知识库")


def load_points(book_dir: str) -> dict:
    path = KB / "教材" / book_dir / "points.json"
    return json.loads(path.read_text(encoding="utf-8")), path


def iter_points(data):
    for unit in data["units"]:
        for sec in unit["sections"]:
            for pt in sec["points"]:
                yield unit, sec, pt


def find_point(data, pid):
    for unit, sec, pt in iter_points(data):
        if pt["id"] == pid:
            return unit, sec, pt
    raise KeyError(pid)


def insert_after(data, after_id: str, new_point: dict):
    _, sec, anchor = find_point(data, after_id)
    idx = sec["points"].index(anchor)
    sec["points"].insert(idx + 1, new_point)


def apply_patch(
    data: dict,
    *,
    renames: dict | None = None,
    errors: dict | None = None,
    role: dict | None = None,
    exam_hot: set | None = None,
    rel: dict | None = None,
    default_role: str = "主干",
    extend_ids: set | None = None,
):
    renames = renames or {}
    errors = errors or {}
    role = role or {}
    exam_hot = exam_hot or set()
    rel = rel or {}
    extend_ids = extend_ids or set()
    ids = {pt["id"] for _, _, pt in iter_points(data)}

    for _, _, pt in iter_points(data):
        pid = pt["id"]
        if pid in renames:
            pt["name"] = renames[pid]
        if pid in errors:
            pt["error_types"] = list(errors[pid])
        elif not (pt.get("error_types") or []):
            # leave empty to force caller completeness check
            pt["error_types"] = pt.get("error_types") or []
        if pid in role:
            pt["teaching_role"] = role[pid]
        elif pid in extend_ids:
            pt["teaching_role"] = "延伸"
        else:
            pt["teaching_role"] = pt.get("teaching_role") or default_role
        pt["exam_hot"] = pid in exam_hot
        r = rel.get(pid) or {}
        for key in ("prereq", "part_of", "contrast"):
            if key in r:
                pt[key] = list(r[key])
            else:
                pt.pop(key, None)

    problems = []
    for _, _, pt in iter_points(data):
        pid = pt["id"]
        if not (pt.get("error_types") or []):
            problems.append(f"{pid} empty error_types")
        for key in ("prereq", "part_of", "contrast"):
            for tid in pt.get(key) or []:
                if tid not in ids:
                    problems.append(f"{pid}.{key} -> missing {tid}")
                if tid == pid:
                    problems.append(f"{pid}.{key} self")
    return problems


def save_points(path: Path, data: dict, note_extra: str):
    data["updated"] = "2026-12-01"
    base_note = data.get("note") or ""
    marker = "2026-12-01 教学试点"
    if marker not in base_note:
        data["note"] = (base_note + " " + note_extra).strip()
    data["schema_extra"] = {
        "teaching_role": "主干 | 延伸。主干是定盘星，补弱和讲评优先。",
        "exam_hot": "题库或关联里近期高频挂靠，不等于一定比主干更重要。",
        "prereq": "应先掌握的考点 id 列表。",
        "part_of": "本点从属的上位考点 id 列表。",
        "contrast": "易混对照考点 id 列表。",
    }
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def soft_section_prereq(data: dict, rel: dict) -> dict:
    """Fill missing prereq with previous point in same section (teaching order)."""
    rel = deepcopy(rel)
    for unit in data["units"]:
        for sec in unit["sections"]:
            prev = None
            for pt in sec["points"]:
                pid = pt["id"]
                entry = rel.setdefault(pid, {})
                if prev and "prereq" not in entry:
                    entry["prereq"] = [prev]
                prev = pid
    return rel
