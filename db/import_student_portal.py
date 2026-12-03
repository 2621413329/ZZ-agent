# -*- coding: utf-8 -*-
"""生成学生账号和「错题提升」快照的 SQL。

账号和密码都是姓名首字母加三位序号。同一组首字母从 001 起，按姓名拼音往后排：张三 zs001，下一位 zs 是 zs002。
密码在语句里交给数据库的 app_hash_password，明文不落表。
"""
from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from pathlib import Path

from pypinyin import Style, lazy_pinyin, pinyin

ROOT = Path(__file__).resolve().parents[1]
SURNAME = {
    "曾": "z",
    "单": "s",
    "解": "x",
    "乐": "y",
    "区": "o",
    "查": "z",
    "仇": "q",
    "朴": "p",
    "翟": "z",
    "覃": "q",
    "任": "r",
    "华": "h",
    "纪": "j",
    "沈": "s",
    "盖": "g",
    "缪": "m",
    "万": "w",
}
RECORDS = [
    ROOT / "专项练习" / "出卷记录.json",
    ROOT / "数据" / "诊断" / "一段" / "出卷记录.json",
    ROOT / "数据" / "诊断" / "A04班-吴佳芮" / "出卷记录.json",
]


def initials(name: str) -> str:
    letters = []
    for index, char in enumerate(name):
        if index == 0 and char in SURNAME:
            letters.append(SURNAME[char])
            continue
        letters.append(pinyin(char, style=Style.FIRST_LETTER, heteronym=False)[0][0].lower())
    return "".join(letters)


def q(value) -> str:
    if value is None:
        return "NULL"
    text = str(value)
    tag = "q"
    while f"${tag}$" in text:
        tag += "x"
    return f"${tag}${text}${tag}$"


def paper_title(file_name: str) -> str:
    stem = Path(str(file_name or "")).stem
    parts = stem.split("_")
    if len(parts) >= 2 and parts[-1]:
        return parts[-1]
    return stem or "练习卷"


def load_students() -> list[dict]:
    data = json.loads((ROOT / "数据" / "学生画像" / "students.json").read_text(encoding="utf-8"))
    return data["students"]


PAGE_MARK = re.compile(r"第\s*\d+\s*页\s*/\s*共\s*\d+\s*页")
QUESTION_START = re.compile(r"(?m)^(\d{1,2})[.．]\s*")
SUBPART = re.compile(r"[（(](\d+)[）)]")


def load_paper_texts() -> dict[str, dict[str, str]]:
    """原卷文本按题号切开。题库里没有的高考题、模考题从这里补题干。"""
    found: dict[str, dict[str, str]] = {}
    catalogs = [
        (ROOT / "知识库" / "高考真题" / "catalog.json", ROOT / "知识库" / "高考真题"),
        (ROOT / "知识库" / "模考" / "catalog.json", ROOT / "知识库" / "模考"),
    ]
    for catalog_path, base in catalogs:
        if not catalog_path.is_file():
            continue
        catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
        for paper in catalog.get("papers") or []:
            paper_id = paper.get("id") or ""
            raw_file = paper.get("file") or ""
            if not paper_id or not raw_file:
                continue
            text_path = base / Path(raw_file).with_suffix(".文本.txt")
            if not text_path.is_file():
                continue
            text = PAGE_MARK.sub("\n", text_path.read_text(encoding="utf-8"))
            marks = list(QUESTION_START.finditer(text))
            pieces: dict[str, str] = {}
            for index, mark in enumerate(marks):
                start = mark.end()
                end = marks[index + 1].start() if index + 1 < len(marks) else len(text)
                body = re.sub(r"[ \t]+\n", "\n", text[start:end]).strip()
                body = re.sub(r"\n{3,}", "\n\n", body)
                number = mark.group(1)
                pieces[number] = body
                subs = list(SUBPART.finditer(body))
                for sub_index, sub in enumerate(subs):
                    sub_start = sub.start()
                    sub_end = subs[sub_index + 1].start() if sub_index + 1 < len(subs) else len(body)
                    pieces[f"{number}({sub.group(1)})"] = body[sub_start:sub_end].strip()
            if pieces:
                found[paper_id] = pieces
    return found


def load_bank() -> dict[str, dict]:
    data = json.loads((ROOT / "知识库" / "question_bank.json").read_text(encoding="utf-8"))
    return {item["id"]: item for item in data.get("questions") or []}


def login_of(students: list[dict]) -> dict[str, str]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for student in students:
        groups[initials(student["name"]) or "stu"].append(student)
    assigned = {}
    for ini, group in groups.items():
        group.sort(key=lambda item: lazy_pinyin(item["name"]))
        for index, student in enumerate(group, start=1):
            assigned[student["student_id"]] = f"{ini}{index:03d}"
    return assigned


def match_student(key: str, class_label: str, by_pair: dict, by_name: dict) -> dict | None:
    if key in ("班级", ""):
        return None
    if "_" in key:
        class_tag, name = key.split("_", 1)
        return by_pair.get((class_tag, name))
    found = by_name.get(key) or []
    if len(found) == 1:
        return found[0]
    if class_label and "A04" in class_label:
        hit = [item for item in found if item["class_tag"] == "A04"]
        if len(hit) == 1:
            return hit[0]
    if class_label and "B07" in class_label:
        hit = [item for item in found if item["class_tag"] == "B07"]
        if len(hit) == 1:
            return hit[0]
    return None


def main() -> None:
    students = load_students()
    bank = load_bank()
    paper_texts = load_paper_texts()
    logins = login_of(students)
    by_pair = {(item["class_tag"], item["name"]): item for item in students}
    by_name: dict[str, list] = defaultdict(list)
    for item in students:
        by_name[item["name"]].append(item)

    lines = [
        "BEGIN;",
        "DELETE FROM practice_question;",
        "DELETE FROM practice_paper;",
    ]
    paper_id = 0
    question_id = 0
    matched_questions = 0
    text_hit = 0
    total_questions = 0
    skipped = []
    papers = 0
    for path in RECORDS:
        record = json.loads(path.read_text(encoding="utf-8"))
        source = record.get("exam") or path.parent.name
        for key, issues in (record.get("students") or {}).items():
            student = match_student(key, record.get("class") or "", by_pair, by_name)
            if student is None:
                skipped.append(f"{path.parent.name}:{key}")
                continue
            for issue in issues:
                paper_id += 1
                papers += 1
                lines.append(
                    "INSERT INTO practice_paper (id, student_id, issued, title, file_name, status, reason, source_exam) VALUES ("
                    f"{paper_id}, {q(student['student_id'])}, {q(issue.get('issued'))}::date, "
                    f"{q(paper_title(issue.get('file')))}, {q(issue.get('file'))}, {q(issue.get('status'))}, "
                    f"{q(issue.get('reason'))}, {q(source)});"
                )
                for seq, question in enumerate(issue.get("questions") or [], start=1):
                    question_id += 1
                    total_questions += 1
                    source_paper = str(question.get("paper_id") or "")
                    number = str(question.get("no") or "")
                    bank_id = question.get("bank_id") or (f"{source_paper}-Q{number}" if source_paper and number else "")
                    item = bank.get(bank_id) or {}
                    options = item.get("options") or None
                    if isinstance(options, dict) and not any(options.values()):
                        options = None
                    stem = item.get("stem") or ""
                    if item and stem:
                        matched_questions += 1
                    elif source_paper in paper_texts and number in paper_texts[source_paper]:
                        stem = paper_texts[source_paper][number]
                        text_hit += 1
                    else:
                        stem = question.get("locator") or ""
                    option_sql = "NULL" if not options else q(json.dumps(options, ensure_ascii=False)) + "::jsonb"
                    lines.append(
                        "INSERT INTO practice_question (id, paper_id, seq, bank_id, source_paper, question_no, year, region, qtype, stem, options) VALUES ("
                        f"{question_id}, {paper_id}, {seq}, {q(bank_id)}, {q(source_paper)}, "
                        f"{q(number)}, {q(question.get('year'))}, {q(question.get('region'))}, {q(item.get('type'))}, {q(stem)}, {option_sql});"
                    )
    lines.append(
        "SELECT setval(pg_get_serial_sequence('practice_paper','id'), (SELECT COALESCE(MAX(id), 1) FROM practice_paper));"
    )
    lines.append(
        "SELECT setval(pg_get_serial_sequence('practice_question','id'), (SELECT COALESCE(MAX(id), 1) FROM practice_question));"
    )
    for student in students:
        login = logins[student["student_id"]]
        lines.append(
            "INSERT INTO app_user (login_name, password_hash, display_name, role, student_id) VALUES ("
            f"{q(login)}, app_hash_password({q(login)}), {q(student['name'])}, 'student', {q(student['student_id'])}) "
            "ON CONFLICT (student_id) DO UPDATE SET "
            "login_name = EXCLUDED.login_name, password_hash = EXCLUDED.password_hash, "
            "display_name = EXCLUDED.display_name, role = 'student', status = 'active';"
        )
    lines.append("COMMIT;")
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    payload = "\n".join(lines) + "\n"
    if target:
        target.write_text(payload, encoding="utf-8")
    else:
        sys.stdout.write(payload)
    collisions = [f"{logins[item['student_id']]} {item['class_tag']} {item['name']}" for item in students if not str(logins[item["student_id"]]).endswith("001")]
    print(
        f"papers={papers} questions={total_questions} bank_hit={matched_questions} text_hit={text_hit} skipped={len(skipped)} collisions={collisions}",
        file=sys.stderr,
    )
    if skipped:
        print("skipped " + ", ".join(skipped[:20]), file=sys.stderr)


if __name__ == "__main__":
    main()
