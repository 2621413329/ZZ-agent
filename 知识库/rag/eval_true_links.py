# -*- coding: utf-8 -*-
"""Evaluate true question↔point associations (not semantic retrieval)."""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path

RAG = Path(__file__).resolve().parent
KB = RAG.parent
BANK = KB / "question_bank.json"
POINTS = RAG / "chunks" / "points.jsonl"
LINKS_Q = RAG / "links" / "question_to_points.jsonl"
LINKS_P = RAG / "links" / "point_to_questions.jsonl"
EDGES = RAG / "links" / "edges.jsonl"
REPORT = RAG / "true_link_eval.json"


def load_jsonl(path: Path):
    if not path.exists():
        return []
    rows = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def main():
    points = {}
    for row in load_jsonl(POINTS):
        pid = (row.get("point_ids") or [None])[0]
        if not pid:
            continue
        meta = row.get("meta") or {}
        points[pid] = {
            "name": meta.get("name"),
            "book_id": row.get("book_id"),
            "teaching_role": meta.get("teaching_role"),
            "exam_hot": bool(meta.get("exam_hot")),
        }

    q2p = {r["question_id"]: r for r in load_jsonl(LINKS_Q)}
    p2q = {r["point_id"]: r for r in load_jsonl(LINKS_P)}
    edges = load_jsonl(EDGES)

    bank = load(BANK) if BANK.exists() else {"questions": []}
    bank_qs = {q["id"]: q for q in bank.get("questions") or [] if q.get("id")}

    # --- coverage ---
    linked_points = set(p2q)
    cold_all = [pid for pid in points if pid not in linked_points]
    cold_main = [pid for pid in cold_all if points[pid].get("teaching_role") == "主干"]
    hot_unlinked = [
        pid for pid, info in points.items() if info.get("exam_hot") and pid not in linked_points
    ]

    by_book_points = Counter(info["book_id"] for info in points.values())
    by_book_linked = Counter(points[pid]["book_id"] for pid in linked_points if pid in points)
    by_book_cold_main = Counter(points[pid]["book_id"] for pid in cold_main)

    # --- edge quality ---
    broken_point = [e for e in edges if e["point_id"] not in points]
    role_c = Counter(e.get("role") or "(空)" for e in edges)
    source_c = Counter(e.get("source") or "?" for e in edges)
    weight_c = Counter(str(e.get("weight")) for e in edges)

    # multi-point questions
    multi = sum(1 for r in q2p.values() if len(r.get("point_ids") or []) > 1)
    single = sum(1 for r in q2p.values() if len(r.get("point_ids") or []) == 1)

    # --- bank JSON vs reviewed .关联.json by shared question_id (e.g. MK2503-Q01) ---
    rev_points = {}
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
            raw = no.strip()
            keys = [f"{paper_id}-Q{raw}"]
            if raw.isdigit():
                keys.append(f"{paper_id}-Q{int(raw):02d}")
                keys.append(f"{paper_id}-Q{int(raw)}")
            links = q.get("links") or []
            ordered = sorted(
                links,
                key=lambda x: (0 if x.get("role") == "主考" else 1, -float(x.get("weight") or 0)),
            )
            pids = [x.get("point_id") for x in ordered if x.get("point_id")]
            for qid in keys:
                rev_points[qid] = pids

    both_ids = []
    exact_set_match = 0
    primary_match = 0
    jaccard_sum = 0.0
    subset_bank_in_rev = 0
    disagree_examples = []
    for qid, q in bank_qs.items():
        if qid not in rev_points:
            continue
        both_ids.append(qid)
        bset = set(q.get("point_ids") or [])
        rlist = rev_points[qid]
        rset = set(rlist)
        inter = len(bset & rset)
        union = len(bset | rset) or 1
        jac = inter / union
        jaccard_sum += jac
        if bset == rset:
            exact_set_match += 1
        if bset and bset <= rset:
            subset_bank_in_rev += 1
        b_pri = (q.get("point_ids") or [None])[0]
        r_pri = rlist[0] if rlist else None
        if b_pri == r_pri:
            primary_match += 1
        elif len(disagree_examples) < 12:
            disagree_examples.append(
                {
                    "question_id": qid,
                    "bank_points": sorted(bset),
                    "reviewed_points": sorted(rset),
                    "bank_primary": b_pri,
                    "reviewed_primary": r_pri,
                    "jaccard": round(jac, 3),
                }
            )

    n_both = len(both_ids)

    # bank questions with empty point_ids
    bank_unmounted = [qid for qid, q in bank_qs.items() if not (q.get("point_ids") or [])]
    bank_broken = []
    for qid, q in bank_qs.items():
        for pid in q.get("point_ids") or []:
            if pid not in points:
                bank_broken.append({"question_id": qid, "point_id": pid})

    # reviewed papers stats
    reviewed_papers = 0
    reviewed_questions = 0
    for path in KB.rglob("*.关联.json"):
        try:
            data = load(path)
        except Exception:
            continue
        if data.get("status") != "reviewed":
            continue
        reviewed_papers += 1
        reviewed_questions += len(data.get("questions") or [])

    # top hung points
    top_points = sorted(
        (
            {
                "point_id": pid,
                "name": points.get(pid, {}).get("name"),
                "book_id": points.get(pid, {}).get("book_id"),
                "question_count": row.get("question_count") or len(row.get("links") or []),
                "teaching_role": points.get(pid, {}).get("teaching_role"),
            }
            for pid, row in p2q.items()
            if pid in points
        ),
        key=lambda x: -x["question_count"],
    )[:20]

    report = {
        "policy": "本报告评估真实挂靠（reviewed 关联 + 题库 point_ids），不评估语义检索。",
        "coverage": {
            "kb_points": len(points),
            "points_with_links": len(linked_points & set(points)),
            "point_coverage_pct": round(100.0 * len(linked_points & set(points)) / max(1, len(points)), 2),
            "questions_in_link_index": len(q2p),
            "edges": len(edges),
            "bank_questions": len(bank_qs),
            "bank_unmounted": len(bank_unmounted),
            "reviewed_papers": reviewed_papers,
            "reviewed_question_rows": reviewed_questions,
            "cold_points": len(cold_all),
            "cold_main_points": len(cold_main),
            "exam_hot_but_unlinked": len(hot_unlinked),
            "by_book": {
                bid: {
                    "points": by_book_points[bid],
                    "linked": by_book_linked.get(bid, 0),
                    "cold_main": by_book_cold_main.get(bid, 0),
                    "linked_pct": round(100.0 * by_book_linked.get(bid, 0) / max(1, by_book_points[bid]), 1),
                }
                for bid in sorted(by_book_points)
            },
        },
        "edge_quality": {
            "broken_point_id_edges": len(broken_point),
            "bank_point_id_broken_refs": bank_broken[:20],
            "bank_broken_count": len(bank_broken),
            "roles": dict(role_c),
            "sources": dict(source_c),
            "weight_histogram": dict(weight_c.most_common(12)),
            "questions_single_point": single,
            "questions_multi_point": multi,
        },
        "bank_vs_reviewed_same_id": {
            "questions_with_both_sources": n_both,
            "exact_point_set_match_rate": round(exact_set_match / n_both, 4) if n_both else None,
            "primary_point_match_rate": round(primary_match / n_both, 4) if n_both else None,
            "bank_subset_of_reviewed_rate": round(subset_bank_in_rev / n_both, 4) if n_both else None,
            "mean_jaccard": round(jaccard_sum / n_both, 4) if n_both else None,
            "note": "只对拍题库 id 与关联文件 {paper_id}-Q{no} 能对上的题（多为 MK*）。诊断卷 E* 通常无同名关联文件。真源以 reviewed 关联为准。",
            "disagree_examples": disagree_examples,
        },
        "top_linked_points": top_points,
        "cold_main_sample": [
            {"point_id": pid, "name": points[pid]["name"], "book_id": points[pid]["book_id"]}
            for pid in sorted(cold_main, key=lambda x: (points[x]["book_id"], x))[:30]
        ],
        "verdict_hints": [],
    }

    # verdict hints
    cov = report["coverage"]["point_coverage_pct"]
    if cov >= 70:
        report["verdict_hints"].append(f"考点覆盖 {cov}%：多数考点已有真实挂题，可支撑按点出练。")
    else:
        report["verdict_hints"].append(f"考点覆盖仅 {cov}%：按点出练会大量碰到冷点，需继续入库挂题。")
    if report["edge_quality"]["broken_point_id_edges"] or report["edge_quality"]["bank_broken_count"]:
        report["verdict_hints"].append("存在指向已删/不存在考点的坏链，需清理。")
    else:
        report["verdict_hints"].append("未发现指向缺失考点的坏链。")
    if not n_both:
        report["verdict_hints"].append(
            "题库与关联文件几乎无同号题可对拍；以 reviewed 为挂题真源，入库须走 import 硬同步。"
        )
    else:
        rate = report["bank_vs_reviewed_same_id"]["exact_point_set_match_rate"]
        pri = report["bank_vs_reviewed_same_id"]["primary_point_match_rate"]
        jac = report["bank_vs_reviewed_same_id"]["mean_jaccard"]
        if rate >= 0.85:
            report["verdict_hints"].append(f"可对拍题集合一致率 {rate:.0%}：题库抄本同步良好。")
        else:
            report["verdict_hints"].append(
                f"可对拍题 {n_both} 道：集合全等 {rate:.0%}、主考点一致 {pri:.0%}、Jaccard {jac:.2f}。"
                "题库与 reviewed 有漂移，出题/画像应以关联文件为准并重跑入库同步。"
            )
    if cov and report["coverage"]["cold_main_points"] > 100:
        report["verdict_hints"].append(
            f"主干冷点 {report['coverage']['cold_main_points']} 个：诊断可讲，自动组卷需降级到同框邻居题。"
        )

    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print("=== 真实挂靠评估（非语义）===")
    print(
        f"考点 {len(points)} | 有挂题 {len(linked_points & set(points))} "
        f"({cov}%) | 边 {len(edges)} | 索引题 {len(q2p)}"
    )
    print(
        f"题库 {len(bank_qs)} | 未挂 {len(bank_unmounted)} | reviewed 卷 {reviewed_papers} "
        f"| 冷点 {len(cold_all)} | 主干冷点 {len(cold_main)}"
    )
    print("分册覆盖(linked/points):")
    for bid, row in report["coverage"]["by_book"].items():
        print(f"  {bid}: {row['linked']}/{row['points']} ({row['linked_pct']}%)  主干冷点 {row['cold_main']}")
    print("边来源:", dict(source_c))
    print("角色:", dict(role_c))
    print("坏链 edges:", len(broken_point), "bank broken refs:", len(bank_broken))
    if n_both:
        bvr = report["bank_vs_reviewed_same_id"]
        print(
            f"同id对拍 n={n_both} exact={bvr['exact_point_set_match_rate']} "
            f"primary={bvr['primary_point_match_rate']} "
            f"subset={bvr['bank_subset_of_reviewed_rate']} "
            f"jaccard={bvr['mean_jaccard']}"
        )
    else:
        print("同id对拍: 无交集")
    print("结论:")
    for h in report["verdict_hints"]:
        print(" -", h)
    print("wrote", REPORT.relative_to(KB))


if __name__ == "__main__":
    main()
