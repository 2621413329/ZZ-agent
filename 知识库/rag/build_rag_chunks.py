# -*- coding: utf-8 -*-
"""Build RAG chunk JSONL: point cards, page OCR aligned to points, question cards.

Generated outputs live under 知识库/rag/chunks/. Do not hand-edit them.
True sources remain 教材/*/points.json, pages/, and question_bank.json.
"""
from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

RAG = Path(__file__).resolve().parent
KB = RAG.parent
CATALOG = KB / "教材" / "catalog.json"
BANK = KB / "question_bank.json"
CHUNKS = RAG / "chunks"
MANIFEST = RAG / "manifest.json"
REPORT = RAG / "alignment_report.json"


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def dump_jsonl(path: Path, rows: list[dict]):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def catalog_books():
    return load(CATALOG)["books"]


def join_text(parts: list[str]) -> str:
    return " ".join(p.strip() for p in parts if p and str(p).strip())


def iter_points(units):
    for unit in units:
        for sec in unit.get("sections", []):
            for point in sec.get("points", []):
                yield unit, sec, point


def clean_ocr(text: str) -> str:
    text = text.replace("\u3000", " ")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    return text.strip()


def page_offset(book_dir: str) -> int:
    outline = KB / "教材" / book_dir / "outline.json"
    if not outline.exists():
        return 5
    return int(load(outline).get("page_offset", 5))


def load_book_points():
    """book_id -> list of point dicts with book_dir."""
    out = {}
    for book in catalog_books():
        path = KB / "教材" / book["dir"] / "points.json"
        if not path.exists():
            continue
        src = load(path)
        book_id = src.get("book_id") or book["id"]
        points = []
        for unit, sec, point in iter_points(src.get("units", [])):
            points.append((unit, sec, point))
        out[book_id] = {"book": book, "src": src, "points": points}
    return out


def build_point_chunks(books) -> list[dict]:
    rows = []
    for book_id, pack in books.items():
        book = pack["book"]
        for unit, sec, point in pack["points"]:
            pid = point["id"]
            source = point.get("source") or {}
            keywords = point.get("keywords") or []
            errors = point.get("error_types") or []
            text = join_text(
                [
                    point.get("name") or "",
                    point.get("summary") or "",
                    " ".join(keywords),
                    " ".join(errors),
                ]
            )
            rows.append(
                {
                    "chunk_id": "point:" + pid,
                    "kind": "point",
                    "book_id": book_id,
                    "text": text,
                    "point_ids": [pid],
                    "aligned": True,
                    "citation": {
                        "printed": list(source.get("printed") or []),
                        "files": list(source.get("files") or []),
                        "image_paths": [
                            "教材/" + book["dir"] + "/pages/" + name
                            for name in (source.get("files") or [])
                        ],
                        "points_file": "教材/" + book["dir"] + "/points.json",
                    },
                    "meta": {
                        "name": point.get("name") or "",
                        "summary": point.get("summary") or "",
                        "keywords": keywords,
                        "error_types": errors,
                        "teaching_role": point.get("teaching_role"),
                        "exam_hot": bool(point.get("exam_hot")),
                        "topic": point.get("topic") or "",
                        "unit_id": unit.get("id"),
                        "unit_name": unit.get("name"),
                        "section_id": sec.get("id"),
                        "section_name": sec.get("name"),
                        "confidence": point.get("confidence"),
                        "prereq": list(point.get("prereq") or []),
                        "part_of": list(point.get("part_of") or []),
                        "contrast": list(point.get("contrast") or []),
                    },
                }
            )
    rows.sort(key=lambda r: r["chunk_id"])
    return rows


def build_page_index(pack) -> dict[str, set[str]]:
    """Map image filename (e.g. 020.jpg) and printed page int -> point ids."""
    by_file: dict[str, set[str]] = defaultdict(set)
    by_printed: dict[int, set[str]] = defaultdict(set)
    for _unit, _sec, point in pack["points"]:
        source = point.get("source") or {}
        pid = point["id"]
        for name in source.get("files") or []:
            by_file[name].add(pid)
        for printed in source.get("printed") or []:
            by_printed[int(printed)].add(pid)
    return {"by_file": by_file, "by_printed": by_printed}


def build_page_chunks(books) -> tuple[list[dict], dict]:
    rows = []
    stats = {
        "pages_total": 0,
        "pages_aligned": 0,
        "pages_unaligned": 0,
        "by_book": {},
        "chars_aligned": 0,
        "chars_unaligned": 0,
    }
    for book_id, pack in books.items():
        book = pack["book"]
        text_dir = KB / "教材" / book["dir"] / "text"
        offset = page_offset(book["dir"])
        index = build_page_index(pack)
        book_stat = {"total": 0, "aligned": 0, "unaligned": 0, "offset": offset}
        if not text_dir.is_dir():
            stats["by_book"][book_id] = book_stat
            continue
        for path in sorted(text_dir.glob("*.txt")):
            try:
                file_page = int(path.stem)
            except ValueError:
                continue
            raw = path.read_text(encoding="utf-8", errors="replace")
            text = clean_ocr(raw)
            if not text:
                continue
            printed = file_page - offset
            file_name = f"{file_page:03d}.jpg"
            point_ids = set(index["by_file"].get(file_name) or [])
            if printed > 0:
                point_ids |= set(index["by_printed"].get(printed) or [])
            point_ids = sorted(point_ids)
            aligned = bool(point_ids)
            image_rel = "教材/" + book["dir"] + "/pages/" + file_name
            image_exists = (KB / "教材" / book["dir"] / "pages" / file_name).exists()
            rows.append(
                {
                    "chunk_id": f"page:{book_id}:{file_page:03d}",
                    "kind": "page",
                    "book_id": book_id,
                    "text": text,
                    "point_ids": point_ids,
                    "aligned": aligned,
                    "citation": {
                        "file_page": file_page,
                        "printed": printed if printed > 0 else None,
                        "image": image_rel if image_exists else None,
                        "text_file": "教材/" + book["dir"] + "/text/" + path.name,
                    },
                    "meta": {
                        "char_count": len(text),
                        "page_offset": offset,
                    },
                }
            )
            book_stat["total"] += 1
            stats["pages_total"] += 1
            if aligned:
                book_stat["aligned"] += 1
                stats["pages_aligned"] += 1
                stats["chars_aligned"] += len(text)
            else:
                book_stat["unaligned"] += 1
                stats["pages_unaligned"] += 1
                stats["chars_unaligned"] += len(text)
        stats["by_book"][book_id] = book_stat
    rows.sort(key=lambda r: r["chunk_id"])
    return rows, stats


def build_question_chunks(valid_point_ids: set[str]) -> list[dict]:
    if not BANK.exists():
        return []
    bank = load(BANK)
    rows = []
    for q in bank.get("questions") or []:
        qid = q.get("id") or ""
        if not qid:
            continue
        options = q.get("options") or {}
        opt_text = " ".join(f"{k}.{v}" for k, v in options.items() if v)
        text = join_text([q.get("stem") or "", opt_text])
        raw_ids = list(q.get("point_ids") or [])
        point_ids = [pid for pid in raw_ids if pid in valid_point_ids]
        rows.append(
            {
                "chunk_id": "question:" + qid,
                "kind": "question",
                "book_id": (point_ids[0][:2] if point_ids else None),
                "text": text,
                "point_ids": point_ids,
                "aligned": bool(point_ids),
                "citation": {
                    "question_id": qid,
                    "source": q.get("source") or "",
                },
                "meta": {
                    "type": q.get("type") or "",
                    "difficulty": q.get("difficulty") or "",
                    "source": q.get("source") or "",
                    "raw_point_ids": raw_ids,
                },
            }
        )
    rows.sort(key=lambda r: r["chunk_id"])
    return rows


def main():
    books = load_book_points()
    points = build_point_chunks(books)
    pages, align_stats = build_page_chunks(books)
    valid_ids = {r["point_ids"][0] for r in points}
    questions = build_question_chunks(valid_ids)

    dump_jsonl(CHUNKS / "points.jsonl", points)
    dump_jsonl(CHUNKS / "pages.jsonl", pages)
    dump_jsonl(CHUNKS / "questions.jsonl", questions)

    by_book = {}
    for row in points:
        by_book[row["book_id"]] = by_book.get(row["book_id"], 0) + 1

    rate = 0.0
    if align_stats["pages_total"]:
        rate = round(100.0 * align_stats["pages_aligned"] / align_stats["pages_total"], 2)

    align_stats["aligned_rate_pct"] = rate
    REPORT.write_text(json.dumps(align_stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    manifest = {
        "updated": str(date.today()),
        "generated": True,
        "do_not_edit": "由 rag/build_rag_chunks.py 生成。改考点只改各书 points.json，再重跑本脚本。",
        "schema": "rag/schema.md",
        "steps_done": ["point_cards", "page_alignment", "question_cards"],
        "counts": {
            "points": len(points),
            "pages": len(pages),
            "pages_aligned": align_stats["pages_aligned"],
            "pages_unaligned": align_stats["pages_unaligned"],
            "page_aligned_rate_pct": rate,
            "questions": len(questions),
            "questions_aligned": sum(1 for q in questions if q["aligned"]),
            "by_book": by_book,
        },
        "files": {
            "points": "chunks/points.jsonl",
            "pages": "chunks/pages.jsonl",
            "questions": "chunks/questions.jsonl",
            "alignment_report": "alignment_report.json",
        },
    }
    MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print("points", len(points))
    print("pages", len(pages), "aligned", align_stats["pages_aligned"], f"({rate}%)")
    print("questions", len(questions))
    print("wrote", REPORT.relative_to(KB))
    print("wrote", MANIFEST.relative_to(KB))


if __name__ == "__main__":
    main()
