# -*- coding: utf-8 -*-
"""Build true question↔point link index from reviewed associations + question_bank.

This is the only association source for mounting / practice dispatch.
Semantic BM25 must NOT be used to invent point links.
"""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import date
from pathlib import Path

RAG = Path(__file__).resolve().parent
KB = RAG.parent
BANK = KB / "question_bank.json"
OUT_DIR = RAG / "links"
MANIFEST = RAG / "link_manifest.json"


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def dump_jsonl(path: Path, rows: list[dict]):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def normalize_qid(paper_id: str, no) -> str:
    raw = str(no).strip()
    if raw.isdigit():
        return f"{paper_id}-Q{int(raw):02d}"
    return f"{paper_id}-Q{raw}"


def add_link(store, qid, pid, weight, role, source, paper_id=None, no=None):
    key = (qid, pid)
    prev = store.get(key)
    w = float(weight)
    # keep stronger / more authoritative
    rank = {"reviewed_link": 3, "question_bank": 2, "other": 1}.get(source, 0)
    if prev is None or rank > prev["source_rank"] or (rank == prev["source_rank"] and w > prev["weight"]):
        store[key] = {
            "question_id": qid,
            "point_id": pid,
            "weight": w,
            "role": role or "",
            "source": source,
            "source_rank": rank,
            "paper_id": paper_id,
            "no": no,
        }


def collect_from_bank(store):
    if not BANK.exists():
        return 0
    bank = load(BANK)
    n = 0
    for q in bank.get("questions") or []:
        qid = q.get("id")
        if not qid:
            continue
        pids = q.get("point_ids") or []
        if not pids:
            continue
        # bank has no weights; first = 主考-ish equal split fallback
        if len(pids) == 1:
            weights = [1.0]
            roles = ["主考"]
        else:
            w = round(1.0 / len(pids), 4)
            # fix sum drift on last
            weights = [w] * (len(pids) - 1) + [round(1.0 - w * (len(pids) - 1), 4)]
            roles = ["主考"] + ["兼考"] * (len(pids) - 1)
        for pid, weight, role in zip(pids, weights, roles):
            add_link(store, qid, pid, weight, role, "question_bank", paper_id=q.get("source"), no=None)
            n += 1
    return n


def collect_from_reviewed(store):
    n = 0
    for path in KB.rglob("*.关联.json"):
        try:
            data = load(path)
        except Exception:
            continue
        if data.get("status") != "reviewed":
            continue
        paper_id = data.get("paper_id") or path.stem
        for q in data.get("questions") or []:
            no = str(q.get("no") or "")
            qid = q.get("question_id") or normalize_qid(paper_id, no)
            for link in q.get("links") or []:
                pid = link.get("point_id")
                if not pid:
                    continue
                add_link(
                    store,
                    qid,
                    pid,
                    float(link.get("weight") or 0),
                    link.get("role") or "",
                    "reviewed_link",
                    paper_id=paper_id,
                    no=no,
                )
                n += 1
    return n


def main():
    store = {}
    n_bank = collect_from_bank(store)
    n_rev = collect_from_reviewed(store)
    links = list(store.values())
    for row in links:
        row.pop("source_rank", None)

    # question -> points
    q2p = defaultdict(list)
    p2q = defaultdict(list)
    for row in links:
        q2p[row["question_id"]].append(
            {
                "point_id": row["point_id"],
                "weight": row["weight"],
                "role": row["role"],
                "source": row["source"],
            }
        )
        p2q[row["point_id"]].append(
            {
                "question_id": row["question_id"],
                "weight": row["weight"],
                "role": row["role"],
                "source": row["source"],
                "paper_id": row.get("paper_id"),
                "no": row.get("no"),
            }
        )

    def sort_links(items):
        return sorted(items, key=lambda x: (0 if x.get("role") == "主考" else 1, -float(x.get("weight") or 0)))

    q_rows = [
        {"question_id": qid, "links": sort_links(items), "point_ids": [x["point_id"] for x in sort_links(items)]}
        for qid, items in sorted(q2p.items())
    ]
    p_rows = []
    for pid, items in sorted(p2q.items()):
        items = sort_links(items)
        p_rows.append(
            {
                "point_id": pid,
                "links": items,
                "question_ids": [x["question_id"] for x in items],
                "question_count": len(items),
            }
        )

    dump_jsonl(OUT_DIR / "question_to_points.jsonl", q_rows)
    dump_jsonl(OUT_DIR / "point_to_questions.jsonl", p_rows)
    dump_jsonl(OUT_DIR / "edges.jsonl", sorted(links, key=lambda x: (x["question_id"], x["point_id"])))

    manifest = {
        "updated": str(date.today()),
        "generated": True,
        "do_not_edit": "由 rag/build_link_index.py 生成。真源是 reviewed 的 .关联.json 与 question_bank 的 point_ids。",
        "policy": "挂题/推题只认本索引。禁止用语义 BM25/hybrid 结果写入关联。",
        "counts": {
            "edges": len(links),
            "questions": len(q_rows),
            "points": len(p_rows),
            "from_bank_writes": n_bank,
            "from_reviewed_writes": n_rev,
        },
        "files": {
            "question_to_points": "links/question_to_points.jsonl",
            "point_to_questions": "links/point_to_questions.jsonl",
            "edges": "links/edges.jsonl",
        },
    }
    MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("edges", len(links), "questions", len(q_rows), "points", len(p_rows))
    print("wrote", OUT_DIR.relative_to(KB))


if __name__ == "__main__":
    main()
