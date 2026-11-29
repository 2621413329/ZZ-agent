# -*- coding: utf-8 -*-
"""按错题涉及的考点，从高考原卷抽题，写成一套试题集合和学生专项练习。"""

from __future__ import annotations

import json
import re
from pathlib import Path

import openpyxl
from docx import Document
from docx.oxml.ns import qn
from practice_set import write_practice

Q_START = re.compile(r"^(\d{1,2})[\.．、]\s*")
BAND = re.compile(r"\[(\d+(?:\.\d+)?)\s*[,，]\s*(\d+(?:\.\d+)?)\)")
PERSON = re.compile(r"([\u4e00-\u9fff·]{2,10})\((\d+(?:\.\d+)?)分\)")
NAME_RE = re.compile(r"^[\u4e00-\u9fff·]{2,10}$")


def parse_scores(path: Path) -> dict:
    workbook = openpyxl.load_workbook(path, data_only=True, read_only=True)
    key = {}
    students = []
    for sheet in workbook.worksheets:
        rows = list(sheet.iter_rows(values_only=True))
        header_at = _header_row(rows)
        if header_at is None:
            continue
        labels = _cells(rows[header_at])
        qcols = [(idx, int(label)) for idx, label in enumerate(labels) if re.fullmatch(r"\d+", label)]
        name_at = labels.index("姓名")
        for row in rows[header_at + 1 :]:
            values = _cells(row)
            if _is_key_row(values, name_at):
                for idx, number in qcols:
                    if idx < len(values) and values[idx]:
                        key[number] = values[idx].upper()
                break
        for row in rows[header_at + 1 :]:
            values = _cells(row)
            if name_at >= len(values):
                continue
            name = values[name_at]
            if not NAME_RE.fullmatch(name):
                continue
            answers = {}
            for idx, number in qcols:
                answers[number] = values[idx].upper() if idx < len(values) else ""
            students.append({"name": name, "answers": answers})
        if students and key:
            break

    subjective = {}
    full_scores = {}
    for sheet in workbook.worksheets:
        rows = list(sheet.iter_rows(values_only=True))
        found = _detail_header(rows)
        if not found:
            continue
        header, start = found
        for row in rows[start:]:
            values = _cells(row)
            number = values[header["题号"]] if header["题号"] < len(values) else ""
            kind = values[header["题型"]] if header["题型"] < len(values) else ""
            if not re.fullmatch(r"\d+", number) or "主观" not in kind:
                continue
            qno = int(number)
            band = values[header["错"]] if header["错"] is not None and header["错"] < len(values) else ""
            matched = BAND.search(band)
            if matched:
                full_scores[qno] = max(full_scores.get(qno, 0), float(matched.group(2)))
            text = values[header["名单"]] if header["名单"] < len(values) else ""
            bucket = subjective.setdefault(qno, {})
            for name, score in PERSON.findall(text):
                bucket[name] = float(score)
        if subjective:
            break
    workbook.close()
    return {
        "key": key,
        "students": students,
        "subjective": subjective,
        "full_scores": full_scores,
    }


def extract_questions(path: Path) -> dict:
    if path.suffix.lower() != ".docx":
        return {}
    document = Document(str(path))
    blocks = []
    for child in document.element.body.iterchildren():
        if child.tag == qn("w:p"):
            text = "".join(node.text or "" for node in child.iter(qn("w:t"))).strip()
            if text:
                blocks.append(text)
        elif child.tag == qn("w:tbl"):
            cells = [node.text.strip() for node in child.iter(qn("w:t")) if node.text and node.text.strip()]
            if cells:
                blocks.append("\n".join(cells))
    questions = {}
    current = None
    for block in blocks:
        matched = Q_START.match(block)
        if matched and 1 <= int(matched.group(1)) <= 40:
            current = int(matched.group(1))
            questions[current] = [block]
            continue
        if current is not None:
            questions[current].append(block)
    return {number: "\n".join(parts).strip() for number, parts in questions.items()}


def wrong_items(data: dict) -> dict:
    """name -> list of wrong questions, objective first by number."""
    missed = {}

    def add(name: str, item: dict) -> None:
        missed.setdefault(name, []).append(item)

    for student in data["students"]:
        missed.setdefault(student["name"], [])
        for number, answer in sorted(data["key"].items()):
            got = student["answers"].get(number, "")
            if got != answer:
                add(student["name"], {"no": number, "kind": "客观", "got": got or "未涂"})
    for number, people in data["subjective"].items():
        full = data["full_scores"].get(number)
        for name, score in people.items():
            if full is not None and score >= full:
                continue
            add(
                name,
                {
                    "no": number,
                    "kind": "主观",
                    "score": score,
                    "full": full,
                },
            )
    for name, items in missed.items():
        items.sort(key=lambda item: (item["no"], item["kind"]))
        deduped = []
        seen = set()
        for item in items:
            mark = (item["no"], item["kind"])
            if mark in seen:
                continue
            seen.add(mark)
            deduped.append(item)
        missed[name] = deduped
    return missed


def generate(dest: Path, parsed: dict, materials: dict) -> dict:
    score_path = dest / materials["scores"]
    data = parse_scores(score_path)
    if not data["students"] or not data["key"]:
        raise ValueError("小分表中未见姓名与客观题答案。请保留「客观题答案」一行。")
    missed = wrong_items(data)
    written = write_practice(dest, parsed, data, missed)
    for old in list(dest.glob("*_错题卷.html")) + ([dest / "全班错题卷.html"] if (dest / "全班错题卷.html").exists() else []):
        old.unlink()

    task_path = dest / "生成任务.json"
    saved_at = ""
    if task_path.is_file():
        try:
            task = json.loads(task_path.read_text(encoding="utf-8"))
            saved_at = str(task.get("saved_at") or "")
        except json.JSONDecodeError:
            saved_at = ""
    message = "试题集合已由模型组卷。题目仍来自高考原卷，讲评写在教师卷里。"
    marker = {
        "status": "done",
        "message": message,
        "saved_at": saved_at,
        "files": written,
        "student_count": 0,
        "question_count": 1,
    }
    marker_path = dest / "生成完成.json"
    marker_path.write_text(json.dumps(marker, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    stamp = task_path.stat().st_mtime + 1 if task_path.is_file() else None
    if stamp:
        for name in written + ["生成完成.json"]:
            target = dest / name
            if target.is_file():
                os_utime(target, stamp)
    return marker


def os_utime(path: Path, stamp: float) -> None:
    import os

    os.utime(path, (stamp, stamp))


def _class_numbers(missed: dict) -> list:
    numbers = set()
    for items in missed.values():
        for item in items:
            numbers.add(item["no"])
    return sorted(numbers)


def render_class(parsed, materials, data, missed, stems, stem_note) -> str:
    numbers = _class_numbers(missed)
    blocks = []
    for number in numbers:
        people = []
        kind = "客观" if number in data["key"] else "主观"
        for name, items in missed.items():
            for item in items:
                if item["no"] != number:
                    continue
                kind = item["kind"]
                if item["kind"] == "客观":
                    people.append("%s（涂了%s）" % (name, item.get("got") or "空"))
                else:
                    full = item.get("full")
                    score = item.get("score")
                    if full:
                        people.append("%s（%s/%s分）" % (name, _num(score), _num(full)))
                    else:
                        people.append("%s（%s分）" % (name, _num(score)))
        key_line = ""
        if number in data["key"]:
            key_line = "<p class='key'>客观题答案 %s。这一行只给教师看。</p>" % esc(data["key"][number])
        blocks.append(
            "<section id='q%s'><h2>第 %s 题 · %s · %d 人</h2>%s<div class='stem'>%s</div>%s<p class='who'>%s</p></section>"
            % (
                number,
                number,
                kind,
                len(people),
                key_line,
                esc(stems.get(number) or ("题干见上传的试题，第 %s 题。" % number)),
                "",
                "、".join(people) if people else "没有记到姓名",
            )
        )
    note = "<p class='note'>%s</p>" % esc(stem_note) if stem_note else ""
    answer_name = materials.get("answers") or ""
    return _page(
        "全班错题卷 · %s" % parsed["class_name"],
        "全班错题卷",
        "<p class='teacher'>教师用。含客观题答案，不要整份发给学生。</p>"
        "<p>%s · %s</p>" % (esc(parsed["class_name"]), esc(parsed["teacher_name"]))
        + note
        + "<p class='note'>主观题解析不抄进卷面。答案文件已保存在本目录：%s。</p>" % esc(answer_name)
        + "<p>共 %d 道班里出现过的错题，%d 名学生。</p>" % (len(numbers), len(missed))
        + "".join(blocks),
    )


def render_student(parsed, name, items, stems, stem_note) -> str:
    if not items:
        body = "<p>这次没有需要重做的错题。</p>"
    else:
        parts = []
        for item in items:
            extra = ""
            if item["kind"] == "客观":
                extra = "<p class='mine'>你的涂卡：%s</p>" % esc(item.get("got") or "空")
            elif item.get("score") is not None:
                extra = "<p class='mine'>你的得分：%s分</p>" % esc(_num(item.get("score")))
            parts.append(
                "<section><h2>第 %s 题 · %s</h2><div class='stem'>%s</div>%s</section>"
                % (
                    item["no"],
                    item["kind"],
                    esc(stems.get(item["no"]) or ("题干见试题原卷，第 %s 题。" % item["no"])),
                    extra,
                )
            )
        body = "".join(parts)
    note = "<p class='note'>%s</p>" % esc(stem_note) if stem_note else ""
    return _page(
        "%s的错题卷" % name,
        "%s的错题卷" % name,
        "<p>%s · %s</p>" % (esc(parsed["class_name"]), esc(parsed["teacher_name"]))
        + "<p>只收录这次做错的题，共 %d 道。卷上没有正确答案。</p>" % len(items)
        + note
        + body,
    )


def _page(title: str, heading: str, body: str) -> str:
    return """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>%s</title>
<style>
body{margin:0;background:#f6f5f1;color:#1b1b1f;font:15px/1.7 "PingFang SC","Microsoft YaHei",sans-serif}
main{max-width:820px;margin:0 auto;padding:32px 20px 64px}
h1{font-size:22px;margin:0 0 8px}
h2{font-size:16px;margin:28px 0 8px}
.teacher{color:#bf3b2b}
.note{color:#7a7a86;font-size:13px}
.stem{white-space:pre-wrap;background:#fff;border:1px solid #e4e3de;border-radius:8px;padding:14px 16px}
.key{color:#2b5c8a}
.who,.mine{color:#454550}
</style>
</head>
<body>
<main>
<h1>%s</h1>
%s
</main>
</body>
</html>
""" % (esc(title), esc(heading), body)


def esc(text) -> str:
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _num(value) -> str:
    if value is None:
        return ""
    number = float(value)
    if number.is_integer():
        return str(int(number))
    return str(number)


def _cells(row) -> list:
    return ["" if cell is None else str(cell).strip() for cell in row]


def _header_row(rows) -> int | None:
    for index, row in enumerate(rows[:12]):
        labels = _cells(row)
        if "姓名" in labels and any(re.fullmatch(r"\d+", label) for label in labels):
            return index
    return None


def _is_key_row(values: list, name_at: int) -> bool:
    if not values:
        return False
    if values[0] == "客观题答案":
        return True
    return name_at < len(values) and values[name_at] == "客观题答案"


def _detail_header(rows):
    for index, row in enumerate(rows[:8]):
        labels = _cells(row)
        if "题号" in labels and "题型" in labels and any("名单" in label for label in labels):
            return (
                {
                    "题号": labels.index("题号"),
                    "题型": labels.index("题型"),
                    "名单": next(i for i, label in enumerate(labels) if "名单" in label),
                    "错": labels.index("答错人数") if "答错人数" in labels else None,
                },
                index + 1,
            )
    return None
