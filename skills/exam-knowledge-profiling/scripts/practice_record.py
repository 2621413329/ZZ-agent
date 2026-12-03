# -*- coding: utf-8 -*-
"""出卷记录：换题硬闸。同一学生已发过的 paper_id+no / bank_id 一律排除。"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any


def load_record(path: Path) -> dict:
    if not path.is_file():
        return {"exam": "", "class": "", "students": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def save_record(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def student_key(class_tag: str, name: str) -> str:
    return f"{class_tag}_{name}" if class_tag else name


def blocked_for(record: dict, class_tag: str, name: str) -> set[tuple[str, str]]:
    """返回已占用的 (paper_id, no)。status=replaced 的题号仍排除，避免又发回去。"""
    banned: set[tuple[str, str]] = set()
    for key in (student_key(class_tag, name), name):
        for item in (record.get("students") or {}).get(key) or []:
            for question in item.get("questions") or []:
                paper_id = str(question.get("paper_id") or "")
                number = str(question.get("no") or "")
                if paper_id and number:
                    banned.add((paper_id, number))
                bank_id = question.get("bank_id") or ""
                match = __import__("re").match(r"(.+)-Q(\d+)$", bank_id)
                if match:
                    banned.add((match.group(1), str(int(match.group(2)))))
    return banned


def question_entry(question: dict) -> dict:
    qid = question.get("id") or ""
    match = __import__("re").match(r"(.+)-Q(\d+)$", qid)
    paper_id = match.group(1) if match else qid
    number = str(int(match.group(2))) if match else ""
    source = question.get("source") or ""
    parts = source.split("｜")
    year = parts[1] if len(parts) >= 2 else ""
    stem = (question.get("stem") or "").replace(" ", "")[:10]
    return {
        "paper_id": paper_id,
        "no": number,
        "year": year,
        "region": "",
        "locator": stem,
        "bank_id": qid,
    }


def append_issue(
    record: dict,
    *,
    class_tag: str,
    name: str,
    file_name: str,
    reason: str,
    questions: list[dict],
    exam: str = "",
    class_name: str = "",
    replace_current: bool = True,
) -> dict:
    if exam:
        record["exam"] = exam
    if class_name:
        record["class"] = class_name
    key = student_key(class_tag, name)
    rows = list((record.get("students") or {}).get(key) or [])
    if replace_current:
        for item in rows:
            if item.get("status") == "current":
                item["status"] = "replaced"
                item["replaced_on"] = date.today().isoformat()
                item["replace_reason"] = reason
    rows.append(
        {
            "issued": date.today().isoformat(),
            "file": file_name,
            "status": "current",
            "reason": reason,
            "questions": [question_entry(q) for q in questions],
        }
    )
    record.setdefault("students", {})[key] = rows
    return record
