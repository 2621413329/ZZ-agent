# -*- coding: utf-8 -*-
"""True-link lookup for mounting / practice. NO semantic stem→point guessing.

Policy (see mounting-rules.md):
  挂题看采分点与设问立意，由人工/模型读题后 put_links。
  本脚本只查询「已经挂好的」真实关联，不按题干语义猜考点。

Usage:
  # 已知题号 → 真正考点
  python 知识库/rag/suggest_points.py --question-id E2026G3-01-Q05

  # 已知考点 → 真正挂过的题（出练习）
  python 知识库/rag/suggest_points.py --points B2U2S2P1,B2U2S1P1 --top 10

  # 仅给题干：拒绝语义联想，提示走 paper-point-link
  python 知识库/rag/suggest_points.py "一段题干..."
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

RAG = Path(__file__).resolve().parent
LINKS = RAG / "links"
POINTS = RAG / "chunks" / "points.jsonl"


def load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def point_names() -> dict[str, str]:
    out = {}
    for row in load_jsonl(POINTS):
        pid = (row.get("point_ids") or [None])[0]
        if pid:
            out[pid] = (row.get("meta") or {}).get("name") or pid
    return out


def load_q2p() -> dict[str, dict]:
    return {r["question_id"]: r for r in load_jsonl(LINKS / "question_to_points.jsonl")}


def load_p2q() -> dict[str, dict]:
    return {r["point_id"]: r for r in load_jsonl(LINKS / "point_to_questions.jsonl")}


def by_question(qid: str) -> dict:
    names = point_names()
    q2p = load_q2p()
    row = q2p.get(qid)
    if not row:
        # try alternate forms
        alts = [qid, qid.replace("_", "-"), qid.replace("-Q", "-Q")]
        for a in alts:
            if a in q2p:
                row = q2p[a]
                qid = a
                break
    if not row:
        return {
            "ok": False,
            "mode": "true_link",
            "error": f"索引中没有题目 {qid} 的真实挂靠。请确认已 reviewed 入库，或先 put_links。",
            "question_id": qid,
            "links": [],
        }
    links = []
    for item in row.get("links") or []:
        links.append(
            {
                "point_id": item["point_id"],
                "weight": item.get("weight"),
                "role": item.get("role"),
                "source": item.get("source"),
                "name": names.get(item["point_id"], ""),
            }
        )
    return {
        "ok": True,
        "mode": "true_link",
        "policy": "来自 reviewed 关联 / 题库 point_ids，非语义猜测。",
        "question_id": qid,
        "links": links,
        "point_ids": [x["point_id"] for x in links],
    }


def by_points(point_ids: list[str], top: int = 10) -> dict:
    names = point_names()
    p2q = load_p2q()
    # aggregate questions by max weight across requested points
    scored = {}
    for pid in point_ids:
        row = p2q.get(pid) or {}
        for item in row.get("links") or []:
            qid = item["question_id"]
            w = float(item.get("weight") or 0)
            role = item.get("role") or ""
            prev = scored.get(qid)
            score = w + (0.05 if role == "主考" else 0)
            if prev is None or score > prev["score"]:
                scored[qid] = {
                    "question_id": qid,
                    "score": score,
                    "weight": w,
                    "role": role,
                    "via_point": pid,
                    "via_point_name": names.get(pid, ""),
                    "source": item.get("source"),
                    "paper_id": item.get("paper_id"),
                }
    ranked = sorted(scored.values(), key=lambda x: -x["score"])[:top]
    missing = [pid for pid in point_ids if pid not in p2q or not (p2q[pid].get("links"))]
    return {
        "ok": True,
        "mode": "true_link",
        "policy": "只返回已经真实挂到这些考点上的题，不按题干语义找题。",
        "points": [{"point_id": pid, "name": names.get(pid, "")} for pid in point_ids],
        "missing_or_cold": missing,
        "questions": ranked,
    }


def refuse_semantic(stem: str) -> dict:
    return {
        "ok": False,
        "mode": "refused_semantic",
        "policy": "禁止按题干语义猜测考点。挂题必须按采分点/设问立意，经 paper-point-link put_links 写入。",
        "stem_preview": stem[:120],
        "do_instead": [
            "读题干、选项/设问与答案采分点，确定真正考查的教材判断",
            "调用 paper-point-link：points / stems → put_links(status=reviewed)",
            "入库后用本脚本 --question-id 核对真实挂靠",
            "出练习用 --points <考点id>，只推已挂题",
        ],
        "links": [],
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="True question↔point links only (no semantic mounting)")
    ap.add_argument("stem", nargs="?", help="若只给题干：将拒绝语义联想")
    ap.add_argument("--question-id", help="查该题已挂的真实考点")
    ap.add_argument("--points", help="逗号分隔考点 id，列出真实挂过的题")
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--rebuild-index", action="store_true", help="先重建真实关联索引")
    args = ap.parse_args(argv)

    if args.rebuild_index:
        from build_link_index import main as build_main

        build_main()

    if not (LINKS / "question_to_points.jsonl").exists():
        print("缺少 links 索引，先运行: python 知识库/rag/build_link_index.py", file=sys.stderr)
        return 2

    if args.question_id:
        out = by_question(args.question_id.strip())
    elif args.points:
        pids = [p.strip() for p in args.points.split(",") if p.strip()]
        out = by_points(pids, top=args.top)
    elif args.stem:
        out = refuse_semantic(args.stem.strip())
    else:
        ap.print_help()
        return 2

    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if out.get("ok", True) or out.get("mode") == "refused_semantic" else 1

    if out.get("mode") == "refused_semantic":
        print(out["policy"])
        for step in out.get("do_instead") or []:
            print(" -", step)
        return 0

    if not out.get("ok"):
        print(out.get("error") or out)
        return 1

    if args.question_id:
        print(f"题目 {out['question_id']} 真实考点（{out['policy']}）:")
        for i, link in enumerate(out["links"], 1):
            print(
                f"  {i}. {link['point_id']}  w={link['weight']}  {link['role']}  "
                f"[{link['source']}]  {link.get('name')}"
            )
    else:
        print(out["policy"])
        if out.get("missing_or_cold"):
            print("冷点/无挂题:", ", ".join(out["missing_or_cold"]))
        for i, q in enumerate(out.get("questions") or [], 1):
            print(
                f"  {i}. {q['question_id']}  via {q['via_point']}  "
                f"w={q['weight']} {q['role']}  [{q['source']}]"
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
