# -*- coding: utf-8 -*-
"""把已经印好的补弱练习卷收进练习快照。

只追加标题为「补弱练习」的卷，不动专项练习。答案和考点从题库对齐，不写进学生看得见的页面源码。
"""
from __future__ import annotations

import json
import re
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
QUESTION_RE = re.compile(r"^(\d{1,2})[.．]\s*(.*)$")
LETTER_RE = re.compile(r"^[A-D]+$")


def q(value) -> str:
    if value is None:
        return "NULL"
    text = str(value)
    tag = "q"
    while f"${tag}$" in text:
        tag += "x"
    return f"${tag}${text}${tag}$"


def paragraphs(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as package:
        xml = package.read("word/document.xml")
    root = ET.fromstring(xml)
    lines = []
    for node in root.iter(W_NS + "p"):
        parts = []
        for text in node.iter(W_NS + "t"):
            if text.text:
                parts.append(text.text)
            if text.tail:
                parts.append(text.tail)
        line = "".join(parts).strip()
        if line:
            lines.append(line)
    return lines


def norm(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def load_points() -> dict[str, dict]:
    tree = json.loads((ROOT / "知识库" / "knowledge_tree.json").read_text(encoding="utf-8"))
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
    if LETTER_RE.fullmatch(raw):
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
        bits = []
        for point in item.get("scoring_points") or []:
            if isinstance(point, dict) and point.get("point"):
                bits.append(str(point["point"]))
        body = "\n".join(bits).strip()
    return body[:1500] or None


def split_questions(lines: list[str]) -> list[dict]:
    questions = []
    current = None
    for line in lines:
        if line.startswith("一、") or line.startswith("二、") or line.startswith("高三") or line.startswith("姓名"):
            continue
        if line.startswith("（本卷"):
            continue
        match = QUESTION_RE.match(line)
        if match and 1 <= int(match.group(1)) <= 20:
            if current:
                questions.append(current)
            current = {"no": match.group(1), "parts": [match.group(2)], "source": ""}
            continue
        if current is None:
            continue
        if line.startswith("【来源】"):
            current["source"] = line.replace("【来源】", "", 1).strip()
            continue
        current["parts"].append(line)
    if current:
        questions.append(current)
    return questions


def best_match(stem: str, bank: list[dict]) -> dict | None:
    target = norm(stem)
    if len(target) < 12:
        return None
    probe = target[:48]
    best = None
    best_score = 0
    for item in bank:
        other = norm(item.get("stem") or "")
        if not other:
            continue
        if other.startswith(probe) or target.startswith(other[:48]):
            score = min(len(target), len(other))
            if score > best_score:
                best = item
                best_score = score
    return best


def source_bits(item: dict, fallback: str) -> tuple[str, str, str]:
    raw = str(item.get("source") or fallback or "")
    parts = [part.strip() for part in raw.split("｜")]
    paper = parts[2] if len(parts) >= 3 and parts[2] else (parts[0] or fallback)
    year = parts[1] if len(parts) >= 2 else ""
    return paper, year, ""


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit("用法: py -3 db/import_weak_papers.py 输出.sql")
    out_path = Path(sys.argv[1])
    students = json.loads((ROOT / "数据" / "学生画像" / "students.json").read_text(encoding="utf-8"))["students"]
    by_pair = {(item["class_tag"], item["name"]): item["student_id"] for item in students}
    bank = json.loads((ROOT / "知识库" / "question_bank.json").read_text(encoding="utf-8"))["questions"]
    answers = json.loads((ROOT / "知识库" / "答案原文" / "answers.json").read_text(encoding="utf-8"))
    catalog = load_points()

    lines = [
        "BEGIN;",
        "DELETE FROM practice_question WHERE paper_id IN (SELECT id FROM practice_paper WHERE title = '补弱练习');",
        "DELETE FROM practice_paper WHERE title = '补弱练习';",
    ]
    papers = 0
    questions = 0
    matched = 0
    missed = []
    folder = ROOT / "组卷" / "学生卷"
    files = sorted(path for path in folder.glob("*_补弱练习.docx") if not path.name.startswith(("~$", ".~")))
    for path in files:
        bits = path.stem.split("_")
        if len(bits) < 3:
            missed.append(path.name)
            continue
        class_tag, name = bits[0], "_".join(bits[1:-1])
        student_id = by_pair.get((class_tag, name))
        if not student_id:
            missed.append(f"学生未入册 {path.name}")
            continue
        papers += 1
        lines.append(
            "INSERT INTO practice_paper (student_id, issued, title, file_name, status, reason, source_exam) VALUES ("
            f"{q(student_id)}, DATE '2026-11-30', '补弱练习', {q(path.name)}, 'current', "
            f"{q('针对反复失分的薄弱考点')}, '补弱练习') RETURNING id;"
        )
        # RETURNING 不能和后面的题目插在同一条无变量脚本里。改成用子查询拿刚插入的卷。
        lines.pop()
        lines.append(
            "INSERT INTO practice_paper (student_id, issued, title, file_name, status, reason, source_exam) VALUES ("
            f"{q(student_id)}, DATE '2026-11-30', '补弱练习', {q(path.name)}, 'current', "
            f"{q('针对反复失分的薄弱考点')}, '补弱练习');"
        )
        for seq, question in enumerate(split_questions(paragraphs(path)), start=1):
            questions += 1
            text = "".join(question["parts"])
            item = best_match(text, bank) or {}
            if item:
                matched += 1
            else:
                missed.append(f"{name} 第{question['no']}题")
            if item and item.get("type") == "单选":
                answer = letter_of(item, answers)
            elif item:
                answer = reference_of(item, answers)
            else:
                answer = None
            points = [catalog[pid] for pid in (item.get("point_ids") or []) if pid in catalog]
            options = item.get("options") if isinstance(item.get("options"), dict) else None
            if isinstance(options, dict) and not any(options.values()):
                options = None
            paper_name, year, region = source_bits(item, question["source"]) if item else (question["source"], "", "")
            option_sql = "NULL" if not options else q(json.dumps(options, ensure_ascii=False)) + "::jsonb"
            point_sql = q(json.dumps(points, ensure_ascii=False)) + "::jsonb"
            lines.append(
                "INSERT INTO practice_question "
                "(paper_id, seq, bank_id, source_paper, question_no, year, region, qtype, stem, options, answer, points) "
                "SELECT id, "
                f"{seq}, {q(item.get('id') or None)}, {q(paper_name)}, {q(question['no'])}, "
                f"{q(year or None)}, {q(region or None)}, {q(item.get('type') or None)}, {q(item.get('stem') or text)}, "
                f"{option_sql}, {q(answer)}, {point_sql} "
                f"FROM practice_paper WHERE student_id = {q(student_id)} AND title = '补弱练习' "
                "ORDER BY id DESC LIMIT 1;"
            )
    lines.append("COMMIT;")
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(
        f"papers={papers} questions={questions} matched={matched} missed={len(missed)}",
        file=sys.stderr,
    )
    for item in missed[:12]:
        print(item, file=sys.stderr)


if __name__ == "__main__":
    main()
