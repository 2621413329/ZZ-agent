# -*- coding: utf-8 -*-
"""Evaluate retrieval modes against question_bank (leave-one-out) and reviewed links."""
from __future__ import annotations

import json
import sys
from pathlib import Path

RAG = Path(__file__).resolve().parent
KB = RAG.parent
sys.path.insert(0, str(RAG))
from search import search  # noqa: E402

BANK = KB / "question_bank.json"
REPORT = RAG / "eval_report.json"


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def gold_from_bank() -> list[dict]:
    bank = load(BANK)
    rows = []
    for q in bank.get("questions") or []:
        pids = [p for p in (q.get("point_ids") or []) if p]
        stem = (q.get("stem") or "").strip()
        qid = q.get("id") or ""
        if not pids or len(stem) < 12 or not qid:
            continue
        rows.append(
            {
                "id": qid,
                "query": stem[:500],
                "gold": pids,
                "primary": pids[0],
                "source": "question_bank",
                "exclude_question_ids": {qid},
            }
        )
    return rows


def gold_from_reviewed(limit_per_paper: int = 20, max_cases: int = 240) -> list[dict]:
    rows = []
    paths = sorted((KB / "模考").rglob("*.关联.json")) + sorted((KB / "高考真题").rglob("*.关联.json"))
    for path in paths:
        if len(rows) >= max_cases:
            break
        try:
            data = load(path)
        except Exception:
            continue
        if data.get("status") != "reviewed":
            continue
        text_path = path.with_name(path.name.replace(".关联.json", ".文本.txt"))
        blob = text_path.read_text(encoding="utf-8", errors="replace") if text_path.exists() else ""
        n = 0
        for q in data.get("questions") or []:
            if len(rows) >= max_cases:
                break
            links = q.get("links") or []
            if not links:
                continue
            primary = None
            gold = []
            for link in sorted(
                links,
                key=lambda x: (0 if x.get("role") == "主考" else 1, -float(x.get("weight") or 0)),
            ):
                pid = link.get("point_id")
                if not pid:
                    continue
                gold.append(pid)
                if primary is None:
                    primary = pid
            if not primary:
                continue
            locator = (q.get("locator") or "").strip()
            query = locator
            if blob and locator:
                idx = blob.find(locator)
                if idx >= 0:
                    query = blob[max(0, idx - 40) : idx + 200]
            if len(query) < 4:
                continue
            rows.append(
                {
                    "id": f"{data.get('paper_id')}-Q{q.get('no')}",
                    "query": query[:500],
                    "gold": gold,
                    "primary": primary,
                    "source": "reviewed_link",
                    "exclude_question_ids": set(),
                }
            )
            n += 1
            if n >= limit_per_paper:
                break
    return rows


def book_of(pid: str) -> str:
    return pid[:2] if pid else ""


def evaluate(cases: list[dict], top: int = 3, mode: str = "point", expand: bool = False) -> dict:
    hit_primary = 0
    recall_sum = 0.0
    cross = 0
    n = 0
    examples_miss = []
    for case in cases:
        results = search(
            case["query"],
            top=top,
            expand=expand,
            mode=mode,
            exclude_question_ids=case.get("exclude_question_ids") or set(),
        )
        ordered = []
        seen = set()
        for r in results:
            for pid in r.get("point_ids") or []:
                if pid not in seen:
                    seen.add(pid)
                    ordered.append(pid)
        gold = case["gold"]
        primary = case["primary"]
        n += 1
        if primary in ordered[:top]:
            hit_primary += 1
        elif len(examples_miss) < 10:
            examples_miss.append(
                {
                    "id": case["id"],
                    "primary": primary,
                    "got": ordered[:top],
                    "query": case["query"][:80],
                }
            )
        inter = len(set(gold) & set(ordered[:top]))
        recall_sum += inter / max(1, len(set(gold)))
        if ordered and book_of(ordered[0]) != book_of(primary):
            cross += 1
    return {
        "n": n,
        "top": top,
        "mode": mode,
        "expand": expand,
        "primary_hit_at_k": round(hit_primary / n, 4) if n else 0.0,
        "recall_at_k": round(recall_sum / n, 4) if n else 0.0,
        "cross_book_top1_rate": round(cross / n, 4) if n else 0.0,
        "miss_examples": examples_miss,
    }


def main():
    bank_cases = gold_from_bank()
    link_cases = gold_from_reviewed()
    modes = ["point", "bridge", "hybrid"]
    report = {
        "question_bank_leave_one_out": {
            m: {
                "plain": evaluate(bank_cases, top=3, mode=m, expand=False),
                "expand": evaluate(bank_cases, top=3, mode=m, expand=True),
            }
            for m in modes
        },
        "reviewed_links": {
            m: {
                "plain": evaluate(link_cases, top=3, mode=m, expand=False),
                "expand": evaluate(link_cases, top=3, mode=m, expand=True),
            }
            for m in modes
        },
        "baseline_previous": {
            "question_bank_point_primary@3": 0.4095,
            "reviewed_point_primary@3": 0.3917,
        },
        "note": (
            "题库评测为 leave-one-out：检索时排除本题 question chunk，避免自泄露。"
            "primary_hit_at_k：主考点是否进 top-k；recall_at_k：金标集合覆盖率；"
            "cross_book_top1_rate：top1 书号与主考点不一致比例。"
        ),
    }
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def show(title, block):
        print(title)
        for m in modes:
            p = block[m]["plain"]
            e = block[m]["expand"]
            print(
                f"  {m:7} plain@3 {p['primary_hit_at_k']:.4f}/{p['recall_at_k']:.4f}  "
                f"expand@3 {e['primary_hit_at_k']:.4f}/{e['recall_at_k']:.4f}  "
                f"cross1 {p['cross_book_top1_rate']:.4f}"
            )

    show(f"question_bank n={len(bank_cases)} (leave-one-out)", report["question_bank_leave_one_out"])
    show(f"reviewed_links n={len(link_cases)}", report["reviewed_links"])
    print("wrote", REPORT.relative_to(KB))


if __name__ == "__main__":
    main()
