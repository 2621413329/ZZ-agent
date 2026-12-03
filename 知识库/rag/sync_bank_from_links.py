# -*- coding: utf-8 -*-
"""Sync question_bank.point_ids from reviewed .关联.json (true source).

Only updates questions whose id matches {paper_id}-Q{no}.
Writes a report of changes. Use --dry-run to preview.
"""
from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

KB = Path(__file__).resolve().parents[1]
BANK = KB / "question_bank.json"
REPORT = Path(__file__).resolve().parent / "bank_sync_report.json"


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def qid_variants(paper_id: str, no: str) -> list[str]:
    """Bank uses Q01; some link files use Q1. Emit both."""
    raw = str(no).strip()
    if not raw:
        return []
    keys = [f"{paper_id}-Q{raw}"]
    if raw.isdigit():
        keys.append(f"{paper_id}-Q{int(raw):02d}")
        keys.append(f"{paper_id}-Q{int(raw)}")
    # unique preserve order
    seen = set()
    out = []
    for k in keys:
        if k not in seen:
            seen.add(k)
            out.append(k)
    return out


def reviewed_map() -> dict[str, list[dict]]:
    """qid -> ordered links [{point_id, weight, role}] (keys include Q1 and Q01)."""
    out = {}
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
            if not no:
                continue
            links = []
            ordered = sorted(
                q.get("links") or [],
                key=lambda x: (0 if x.get("role") == "主考" else 1, -float(x.get("weight") or 0)),
            )
            for link in ordered:
                pid = link.get("point_id")
                if not pid:
                    continue
                links.append(
                    {
                        "point_id": pid,
                        "weight": float(link.get("weight") or 0),
                        "role": link.get("role") or "",
                    }
                )
            if not links:
                continue
            for qid in qid_variants(paper_id, no):
                out[qid] = links
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    bank = load(BANK)
    rev = reviewed_map()
    changes = []
    synced = 0
    unchanged = 0
    no_review = 0

    for q in bank.get("questions") or []:
        qid = q.get("id") or ""
        if qid not in rev:
            no_review += 1
            continue
        new_ids = [x["point_id"] for x in rev[qid]]
        # dedupe keep order
        seen = set()
        ordered = []
        for pid in new_ids:
            if pid not in seen:
                seen.add(pid)
                ordered.append(pid)
        old_ids = list(q.get("point_ids") or [])
        if old_ids == ordered:
            unchanged += 1
            continue
        changes.append(
            {
                "question_id": qid,
                "old": old_ids,
                "new": ordered,
                "links": rev[qid],
            }
        )
        if not args.dry_run:
            q["point_ids"] = ordered
            note = (q.get("note") or "").strip()
            tag = "point_ids 已按 reviewed 关联同步"
            if tag not in note:
                q["note"] = (note + "；" + tag).strip("；") if note else tag
        synced += 1

    report = {
        "updated": str(date.today()),
        "dry_run": bool(args.dry_run),
        "bank_total": len(bank.get("questions") or []),
        "with_reviewed_match": synced + unchanged,
        "synced": synced,
        "unchanged": unchanged,
        "no_reviewed_match": no_review,
        "changes": changes,
        "policy": "真源为 reviewed .关联.json；题库 point_ids 为抄本。",
    }
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if not args.dry_run and changes:
        meta = bank.setdefault("meta", {})
        meta["updated"] = str(date.today())
        note = meta.get("note") or ""
        line = f"{date.today()}：{synced} 道题的 point_ids 已按 reviewed 关联同步（见 rag/bank_sync_report.json）。"
        if line not in note:
            meta["note"] = (note + " " + line).strip()
        BANK.write_text(json.dumps(bank, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(
        f"{'DRY-RUN ' if args.dry_run else ''}synced={synced} unchanged={unchanged} "
        f"no_match={no_review} report={REPORT.relative_to(KB)}"
    )
    for c in changes[:12]:
        print(f"  {c['question_id']}: {c['old']} -> {c['new']}")
    if len(changes) > 12:
        print(f"  ... +{len(changes) - 12}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
