# -*- coding: utf-8 -*-
"""把可出的补弱题收成一份题池，供线上再出一套时使用。"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "apps" / "学期分析" / "backend" / "practice_pool.json"
LETTER = re.compile(r"^[A-D]+$")


def points_of(tree: dict) -> dict:
    found = {}
    for book in tree.get("books") or []:
        for unit in book.get("units") or []:
            for section in unit.get("sections") or []:
                for point in section.get("points") or []:
                    found[point["id"]] = {
                        "id": point["id"],
                        "name": point.get("name") or point["id"],
                        "book": book.get("name") or "",
                        "unit": unit.get("name") or "",
                        "section": section.get("name") or "",
                    }
    return found


def letter_of(item: dict, answers: dict) -> str | None:
    raw = str(item.get("answer") or "").strip().upper()
    if LETTER.fullmatch(raw):
        return raw
    text = (answers.get(item["id"]) or {}).get("text") or ""
    match = re.search(r"【答案】\s*([A-D]+)", text)
    return match.group(1) if match else None


def reference_of(item: dict, answers: dict) -> str | None:
    text = (answers.get(item["id"]) or {}).get("text") or ""
    match = re.search(r"【答案】\s*", text)
    body = text[match.end():] if match else text
    cut = re.search(r"【(?:解析|详解)】", body)
    if cut:
        body = body[: cut.start()]
    body = body.strip()
    if not body:
        bits = [
            str(point.get("point"))
            for point in item.get("scoring_points") or []
            if isinstance(point, dict) and point.get("point")
        ]
        body = "\n".join(bits).strip()
    return body[:1200] or None


def main() -> None:
    bank = json.loads((ROOT / "知识库" / "question_bank.json").read_text(encoding="utf-8"))["questions"]
    answers = json.loads((ROOT / "知识库" / "答案原文" / "answers.json").read_text(encoding="utf-8"))
    catalog = points_of(json.loads((ROOT / "知识库" / "knowledge_tree.json").read_text(encoding="utf-8")))
    pool = []
    for item in bank:
        pids = [pid for pid in item.get("point_ids") or [] if str(pid).startswith(("B1", "B2", "B3", "B4"))]
        if not pids or "单招" in str(item.get("source") or ""):
            continue
        kind = item.get("type") or ""
        if kind == "单选":
            answer = letter_of(item, answers)
            if not answer:
                continue
        else:
            answer = reference_of(item, answers)
            if not answer:
                continue
        options = item.get("options") if isinstance(item.get("options"), dict) else None
        if isinstance(options, dict) and not any(options.values()):
            options = None
        source = str(item.get("source") or "")
        parts = [part.strip() for part in source.split("｜")]
        pool.append({
            "bank_id": item["id"],
            "qtype": kind or ("单选" if options else "主观"),
            "stem": item.get("stem") or "",
            "options": options,
            "answer": answer,
            "source_paper": parts[2] if len(parts) >= 3 and parts[2] else source,
            "year": parts[1] if len(parts) >= 2 else "",
            "points": [catalog[pid] for pid in pids if pid in catalog],
        })
    OUT.write_text(json.dumps(pool, ensure_ascii=False), encoding="utf-8")
    print(f"pool={len(pool)} choice={sum(1 for item in pool if item['qtype']=='单选')} -> {OUT}", file=sys.stderr)


if __name__ == "__main__":
    main()
