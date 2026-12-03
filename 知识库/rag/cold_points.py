# -*- coding: utf-8 -*-
"""List main teaching points with little/no question coverage + bank field gaps."""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

RAG = Path(__file__).resolve().parent
KB = RAG.parent
POINTS = RAG / "chunks" / "points.jsonl"
BANK = KB / "question_bank.json"
OUT = RAG / "cold_points.json"


def load_jsonl(path: Path):
    rows = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def main():
    points = load_jsonl(POINTS)
    bank = json.loads(BANK.read_text(encoding="utf-8"))
    hang = Counter()
    difficulty = Counter()
    missing_diff = 0
    for q in bank.get("questions") or []:
        for pid in q.get("point_ids") or []:
            hang[pid] += 1
        d = (q.get("difficulty") or "").strip()
        if d:
            difficulty[d] += 1
        else:
            missing_diff += 1

    cold_main = []
    cold_any = []
    for row in points:
        pid = row["point_ids"][0]
        meta = row.get("meta") or {}
        n = hang[pid]
        item = {
            "point_id": pid,
            "name": meta.get("name"),
            "book_id": row.get("book_id"),
            "teaching_role": meta.get("teaching_role"),
            "exam_hot": bool(meta.get("exam_hot")),
            "bank_count": n,
            "printed": (row.get("citation") or {}).get("printed"),
        }
        if n == 0:
            cold_any.append(item)
            if meta.get("teaching_role") == "主干":
                cold_main.append(item)

    # sort: main cold first by book
    cold_main.sort(key=lambda x: (x["book_id"], x["point_id"]))
    cold_any.sort(key=lambda x: (x["book_id"], x["point_id"]))

    report = {
        "summary": {
            "points": len(points),
            "questions": len(bank.get("questions") or []),
            "cold_points": len(cold_any),
            "cold_main_points": len(cold_main),
            "questions_missing_difficulty": missing_diff,
            "difficulty_values": dict(difficulty),
        },
        "degrade_policy": [
            "主干且 bank_count=0：讲评可用考点卡+教材页，出练习时降级为同框/prereq/contrast 邻居题，或只给原页阅读任务。",
            "exam_hot=true 但非主干：出题可优先，补弱仍以主干为准。",
            "difficulty 空：检索与出卷暂不按难度过滤，后续入库时补。",
        ],
        "cold_main_points": cold_main,
        "cold_points_all": cold_any,
    }
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("cold_main", len(cold_main), "cold_all", len(cold_any), "missing_difficulty", missing_diff)
    by_book = Counter(x["book_id"] for x in cold_main)
    for b, n in sorted(by_book.items()):
        print(" ", b, n)
    print("wrote", OUT.relative_to(KB))


if __name__ == "__main__":
    main()
