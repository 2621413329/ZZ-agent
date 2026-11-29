# -*- coding: utf-8 -*-
"""按错题挂上的考点，从已复核的高考原卷抽题。规则同 paper-point-link 与 targeted-practice。"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

from docx import Document
from docx.enum.text import WD_BREAK
from docx.shared import Cm, Pt

DIAG = Path(__file__).resolve().parents[1] / "诊断"
LINK_PATH = Path(__file__).resolve().parents[2] / ".grok" / "skills" / "paper-point-link" / "scripts" / "link_paper.py"
Q_SPLIT = re.compile(r"(?m)^[ \t]*(\d+)\s*[\.．、]\s*")


def _link_paper():
    spec = importlib.util.spec_from_file_location("link_paper", LINK_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _aliases() -> dict:
    found = {}
    root = DIAG.parent / "知识库" / "教材"
    for path in root.glob("*/points.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        for old, new in (data.get("id_aliases") or {}).items():
            if isinstance(old, str) and isinstance(new, str):
                found[old] = new
    return found


def _resolve(point_id: str, aliases: dict, known: dict) -> str:
    seen = set()
    while point_id in aliases and point_id not in seen:
        seen.add(point_id)
        point_id = aliases[point_id]
    return point_id if point_id in known else ""


def _indexes() -> list:
    found = []
    for path in DIAG.rglob("question_index.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and data.get("questions"):
            found.append(data)
    return found


def _match_index(score_key: dict):
    best = None
    best_overlap = 0
    for data in _indexes():
        answer_key = (data.get("meta") or {}).get("answer_key") or {}
        overlap = 0
        agree = 0
        for number, letter in score_key.items():
            other = answer_key.get(str(number))
            if other is None:
                continue
            overlap += 1
            if str(other).strip().upper() == letter:
                agree += 1
        if overlap >= 8 and agree == overlap and overlap > best_overlap:
            best = data
            best_overlap = overlap
    return best


def _points_by_number(index: dict, aliases: dict, known: dict) -> dict:
    mapped = {}
    for question in index.get("questions") or []:
        numbers = []
        raw = question.get("points") or []
        for point_id in raw:
            resolved = _resolve(str(point_id), aliases, known)
            if resolved and resolved not in numbers:
                numbers.append(resolved)
        if question.get("no") is not None and numbers:
            mapped[int(question["no"])] = numbers
    return mapped


def _involved(missed: dict, by_number: dict):
    owners = {}
    sources = {}
    for name, items in missed.items():
        for item in items:
            for point_id in by_number.get(item["no"], []):
                owners.setdefault(point_id, set()).add(name)
                sources.setdefault(point_id, set()).add(item["no"])
    order = sorted(owners, key=lambda point_id: (-len(owners[point_id]), point_id))
    return order, owners, sources


def _pool(link, point_ids: set):
    known = link.point_index()
    fresh = link.fingerprint()
    grouped = {point_id: {"choice": [], "subjective": []} for point_id in point_ids}
    for paper in link.catalog():
        _source, text_path, link_path = link.stem_paths(paper)
        if not link_path.is_file() or not text_path.is_file():
            continue
        data = link.load_json(link_path)
        title = (paper.get("title") or "") + (data.get("title") or "")
        if "解析" in title or "答案" in title:
            continue
        if data.get("status") != "reviewed":
            continue
        if data.get("points_fingerprint") != fresh:
            continue
        for question in data.get("questions") or []:
            if question.get("confidence") == "low":
                continue
            mains = [item for item in (question.get("links") or []) if item.get("role") == "主考"]
            if len(mains) != 1:
                continue
            point_id = mains[0].get("point_id")
            if point_id not in grouped or point_id not in known:
                continue
            number = str(question.get("no") or "")
            kind = "subjective" if re.search(r"[（(]\d+[）)]", number) else "choice"
            grouped[point_id][kind].append(
                {
                    "paper_id": paper.get("id") or "",
                    "year": str(paper.get("year") or ""),
                    "region": str(paper.get("region") or ""),
                    "no": number,
                    "locator": str(question.get("locator") or ""),
                    "text_path": text_path,
                    "kind": kind,
                    "point_id": point_id,
                }
            )
    for slots in grouped.values():
        for kind in slots:
            slots[kind].sort(key=lambda item: (item["year"], item["paper_id"]), reverse=True)
    return grouped


def _chunks(text: str) -> dict:
    matches = list(Q_SPLIT.finditer(text))
    chunks = {}
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        chunks[match.group(1)] = text[match.start() : end].strip()
    return chunks


def _stem_for(item: dict, cache: dict) -> str:
    path = item["text_path"]
    if path not in cache:
        cache[path] = _chunks(path.read_text(encoding="utf-8", errors="replace"))
    number = item["no"]
    part = re.search(r"[（(](\d+)[）)]", number)
    base = re.match(r"\d+", number)
    chunk = cache[path].get(base.group(0) if base else "", "")
    if part:
        marker = part.group(1)
        start = re.search(rf"(?:^|\n)\s*[（(]{marker}[）)]", chunk)
        if not start:
            return ""
        rest = chunk[start.start() :]
        nxt = re.search(rf"\n\s*[（(]{int(marker) + 1}[）)]", rest)
        chunk = rest[: nxt.start()] if nxt else rest
    stem = chunk.strip()
    stem = re.sub(r"^\s*\d+\s*[\.．、]\s*", "", stem)
    stem = "\n".join(line for line in stem.splitlines() if not re.search(r"第\s*\d+\s*页", line)).strip()
    locator = item["locator"]
    if locator and locator not in stem:
        return ""
    if len(stem) < 40 or len(stem) > 2500:
        return ""
    return stem


def _pick(slots: list, excluded: set, cache: dict):
    for item in slots:
        key = (item["paper_id"], item["no"])
        if key in excluded:
            continue
        stem = _stem_for(item, cache)
        if not stem:
            continue
        if item["kind"] == "choice" and "A" not in stem:
            continue
        chosen = dict(item)
        chosen["stem"] = stem
        return chosen
    return None


def _history(record: dict, name: str) -> set:
    found = set()
    for entry in (record.get("students") or {}).get(name) or []:
        for question in entry.get("questions") or []:
            found.add((question.get("paper_id") or "", str(question.get("no") or "")))
    return found


def _load_record(path: Path) -> dict:
    if not path.is_file():
        return {"exam": "", "class": "", "students": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {"exam": "", "class": "", "students": {}}
    if not isinstance(data, dict):
        return {"exam": "", "class": "", "students": {}}
    data.setdefault("students", {})
    return data


def _retire(record: dict, name: str) -> None:
    for entry in record["students"].get(name) or []:
        if entry.get("status") == "current":
            entry["status"] = "replaced"
            entry["reason"] = "按考点重新出卷，换用另一批高考题。"


def _chosen_for(point_ids: list, pool: dict, excluded: set, cache: dict):
    chosen = []
    used = set(excluded)
    gaps = []
    for point_id in point_ids:
        slots = pool.get(point_id) or {"choice": [], "subjective": []}
        choice = _pick(slots["choice"], used, cache)
        subjective = _pick(slots["subjective"], used, cache)
        if choice:
            used.add((choice["paper_id"], choice["no"]))
            chosen.append(choice)
        if subjective:
            used.add((subjective["paper_id"], subjective["no"]))
            chosen.append(subjective)
        if not choice:
            gaps.append((point_id, "choice", "已复核的高考原卷里，没有主考就是这个点、且题干能核对的选择题。"))
        if not subjective:
            gaps.append((point_id, "subjective", "已复核的高考原卷里，没有主考就是这个点、且只含这一问的主观题。"))
    return chosen, gaps


def _api_key() -> str:
    key = os.environ.get("XAI_API_KEY", "").strip()
    if key:
        return key
    env_path = Path(__file__).resolve().parent / ".env"
    if not env_path.is_file():
        return ""
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("XAI_API_KEY="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def _output_text(payload: dict) -> str:
    if isinstance(payload.get("output_text"), str):
        return payload["output_text"]
    parts = []
    for item in payload.get("output") or []:
        if not isinstance(item, dict):
            continue
        for block in item.get("content") or []:
            if isinstance(block, dict) and block.get("text"):
                parts.append(block["text"])
    return "\n".join(parts)


def _grok_text(stdout: str) -> str:
    raw = stdout.strip()
    if not raw:
        return ""
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        start = raw.rfind("\n{")
        if start < 0 and raw.startswith("{"):
            start = 0
        else:
            start = start + 1 if start >= 0 else -1
        if start < 0:
            return raw
        try:
            payload = json.loads(raw[start:])
        except json.JSONDecodeError:
            return raw
    if isinstance(payload, dict):
        text = payload.get("text") or payload.get("result") or ""
        if isinstance(text, str) and text.strip():
            return text.strip()
    return raw


def _call_agent(prompt: str) -> str:
    program = shutil.which("grok") or str(Path.home() / ".grok" / "bin" / "grok.exe")
    if not Path(program).is_file() and not shutil.which("grok"):
        raise ValueError("本机没有找到 grok。")
    prompt_path = Path(os.environ.get("TEMP") or ".") / "diag-compose-prompt.txt"
    prompt_path.write_text(prompt, encoding="utf-8")
    command = [
        program,
        "--prompt-file",
        str(prompt_path),
        "--verbatim",
        "--output-format",
        "json",
        "--max-turns",
        "1",
        "--no-auto-update",
        "--cwd",
        str(DIAG.parent.parent),
        "--disallowed-tools",
        "run_terminal_command,write,search_replace,web_search,web_fetch",
    ]
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            timeout=180,
            check=False,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError("agent 组卷超时，请再试一次。") from exc
    finally:
        if prompt_path.exists():
            prompt_path.unlink()
    if completed.returncode != 0:
        raise ValueError("agent 没有完成组卷。")
    text = _grok_text(completed.stdout)
    if not text:
        raise ValueError("agent 没有返回试卷。")
    return text


def _call_api(prompt: str) -> str:
    key = _api_key()
    if not key:
        raise ValueError("没有可用的 agent，也没有设置 XAI_API_KEY。")
    body = json.dumps({"model": "grok-4.7", "input": prompt}, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        "https://api.x.ai/v1/responses",
        data=body,
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise ValueError("模型没有完成组卷，请稍后再试。") from exc
    except urllib.error.URLError as exc:
        raise ValueError("连不上模型，请检查网络后再试。") from exc
    text = _output_text(payload).strip()
    if not text:
        raise ValueError("模型没有返回试卷。")
    return text


def _call_model(prompt: str) -> str:
    try:
        return _call_agent(prompt)
    except ValueError as agent_error:
        if _api_key():
            return _call_api(prompt)
        raise agent_error


def _parse_model_json(text: str) -> dict:
    raw = text.strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?", "", raw).strip()
        raw = re.sub(r"```$", "", raw).strip()
    start = raw.find("{")
    end = raw.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("模型返回的不是一份试卷。")
    try:
        data = json.loads(raw[start : end + 1])
    except json.JSONDecodeError as exc:
        raise ValueError("模型返回的试卷读不出来，请再生成一次。") from exc
    if not isinstance(data, dict):
        raise ValueError("模型返回的不是一份试卷。")
    return data


def _safe_comment(value) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if not text:
        return ""
    if re.search(r"答案.{0,8}[A-D]", text) or re.search(r"选\s*[A-D]\b", text):
        return "须对照原卷，此处不写选项答案。"
    return text[:120]


def _compose_prompt(questions: list, gaps: list, names: dict) -> str:
    items = []
    for item in questions:
        items.append(
            {
                "point_id": item["point_id"],
                "point_name": names.get(item["point_id"]) or item["point_id"],
                "kind": item["kind"],
                "paper_id": item["paper_id"],
                "year": item["year"],
                "region": item["region"],
                "no": item["no"],
                "locator": item["locator"],
                "stem": item["stem"][:1800],
            }
        )
    missing = [
        {"point_id": point_id, "point_name": names.get(point_id) or point_id, "kind": kind, "reason": reason}
        for point_id, kind, reason in gaps
    ]
    payload = json.dumps({"questions": items, "gaps": missing}, ensure_ascii=False)
    return (
        "你是高中思想政治的组卷教师。下面的题已经按考点从高考原卷选出。\n"
        "请结合这些原题，整理成一份给教师用的试卷。\n"
        "可以做的事：调整顺序，使先出现概念、再出现运用；整理题干里的换行和页码；为每题写一句能从题干看出的「考的判断」，再写一句讲评提示。\n"
        "不可以做的事：新编题目，增删选项，改动材料中的事实，写出正确选项或采分点，使用给定考点以外的知识点。\n"
        "只输出一个 JSON 对象，不要其它文字。格式：\n"
        '{"intro":"给教师的两句话","items":[{"point_id":"","kind":"choice或subjective","paper_id":"","no":"","stem":"整理后的题干","judgment":"考的判断","note":"讲评提示"}]}\n'
        "items 里的 point_id、paper_id、no 必须来自输入，不得新增。\n\n"
        + payload
    )


def compose_questions(questions: list, gaps: list, names: dict):
    if not questions:
        return questions, ""
    data = _parse_model_json(_call_model(_compose_prompt(questions, gaps, names)))
    by_key = {(item["paper_id"], item["no"]): item for item in questions}
    ordered = []
    seen = set()
    for row in data.get("items") or []:
        if not isinstance(row, dict):
            continue
        key = (str(row.get("paper_id") or ""), str(row.get("no") or ""))
        source = by_key.get(key)
        if not source or str(row.get("point_id") or "") != source["point_id"]:
            continue
        if key in seen:
            continue
        stem = str(row.get("stem") or "").strip()
        locator = source["locator"]
        if locator and locator not in stem:
            stem = source["stem"]
        if source["kind"] == "choice" and "A" not in stem:
            stem = source["stem"]
        if len(stem) < 40:
            stem = source["stem"]
        item = dict(source)
        item["stem"] = stem
        item["judgment"] = _safe_comment(row.get("judgment"))
        item["note"] = _safe_comment(row.get("note"))
        ordered.append(item)
        seen.add(key)
    for source in questions:
        key = (source["paper_id"], source["no"])
        if key not in seen:
            ordered.append(source)
    intro = _safe_comment(data.get("intro"))
    return ordered, intro


def _write_docx(path: Path, parsed: dict, title: str, who: str, questions: list, gaps: list, names: dict, sources: dict, intro: str = ""):
    doc = Document()
    for section in doc.sections:
        section.top_margin = Cm(2.0)
        section.bottom_margin = Cm(2.0)
        section.left_margin = Cm(2.2)
        section.right_margin = Cm(2.2)
    minutes = sum(2 if item["kind"] == "choice" else 10 for item in questions)

    def line(text, size=12, bold=False):
        paragraph = doc.add_paragraph()
        run = paragraph.add_run(text)
        run.bold = bold
        run.font.size = Pt(size)
        run.font.name = "宋体"
        return paragraph

    line(title, 18, True)
    line("教师用", 14, True)
    who_line = parsed["class_name"]
    if parsed.get("teacher_name"):
        who_line += " · " + parsed["teacher_name"]
    line(who_line)
    line(who)
    if intro:
        line(intro)
    line("题干来自高考原卷，由模型整理表述和讲评。不新编题目，不写未核对的答案。建议用时 %d 分钟。" % minutes)
    line("一、选择题", 14, True)
    choices = [item for item in questions if item["kind"] == "choice"]
    if not choices:
        line("这一部分没有可印的题。原因见教师页。")
    for index, item in enumerate(choices, 1):
        line("%d.（%s·%s）" % (index, item["year"], item["region"]))
        line(item["stem"])
        if item.get("judgment"):
            line("考的判断：" + item["judgment"])
        if item.get("note"):
            line("讲评：" + item["note"])
    line("二、非选择题", 14, True)
    subjects = [item for item in questions if item["kind"] == "subjective"]
    if not subjects:
        line("这一部分没有可印的题。原因见教师页。")
    for index, item in enumerate(subjects, 1):
        line("%d.（%s·%s）" % (index, item["year"], item["region"]))
        line(item["stem"])
        if item.get("judgment"):
            line("考的判断：" + item["judgment"])
        if item.get("note"):
            line("讲评：" + item["note"])

    doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
    line("教师页", 18, True)
    line("不要发给学生。")
    line("下表说明每道题主考哪一个考点，以及它对应这次考试的哪几道错题。高考卷面答案未经官方核对，不写入，也不能当采分依据。")
    table = doc.add_table(rows=1, cols=4)
    try:
        table.style = "Table Grid"
    except KeyError:
        pass
    for cell, text in zip(table.rows[0].cells, ("考点", "本次错题", "练的题", "说明")):
        cell.text = text
    by_point = {}
    for item in questions:
        by_point.setdefault(item["point_id"], []).append(item)
    seen = []
    for item in questions:
        if item["point_id"] not in seen:
            seen.append(item["point_id"])
    for point_id, _kind, reason in gaps:
        if point_id not in seen:
            seen.append(point_id)
    for point_id in seen:
        items = by_point.get(point_id) or []
        choice_no = "、".join(
            "%s·%s 题%s" % (item["year"], item["region"], item["no"])
            for item in items
            if item["kind"] == "choice"
        )
        subject_no = "、".join(
            "%s·%s 题%s" % (item["year"], item["region"], item["no"])
            for item in items
            if item["kind"] == "subjective"
        )
        practiced = " ".join(part for part in (("选择 " + choice_no) if choice_no else "", ("非选择 " + subject_no) if subject_no else "") if part)
        notes = [reason for pid, _kind, reason in gaps if pid == point_id]
        row = table.add_row().cells
        row[0].text = names.get(point_id) or point_id
        row[1].text = "、".join("第%s题" % number for number in sorted(sources.get(point_id) or []))
        row[2].text = practiced or "—"
        row[3].text = "；".join(notes)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path)


def write_practice(dest: Path, parsed: dict, data: dict, missed: dict) -> list:
    link = _link_paper()
    known = link.point_index()
    index = _match_index(data["key"])
    if not index:
        raise ValueError("这份试卷还没有挂到教材考点。错题要先对上考点，才能从高考原卷出题。")
    by_number = _points_by_number(index, _aliases(), known)
    if not by_number:
        raise ValueError("试卷上的题还没有挂上教材里的考点。")
    order, owners, sources = _involved(missed, by_number)
    if not order:
        raise ValueError("这次错题没有对上教材考点，出不了考题。")
    pool = _pool(link, set(order))
    hidden_record = dest / ".出卷记录.json"
    visible_record = dest / "出卷记录.json"
    record = _load_record(hidden_record if hidden_record.is_file() else visible_record)
    cache = {}
    class_questions, class_gaps = _chosen_for(order, pool, _history(record, "班级"), cache)
    names = {point_id: known[point_id]["name"] for point_id in order if point_id in known}
    class_questions, intro = compose_questions(class_questions, class_gaps, names)

    for old in dest.glob("*_专项练习.docx"):
        old.unlink()
    class_path = dest / "试题集合.docx"
    _write_docx(
        class_path,
        parsed,
        "试题集合",
        "供讲评与组卷。覆盖这次错题所涉及的考点。",
        class_questions,
        class_gaps,
        names,
        sources,
        intro,
    )
    written = [class_path.name]
    today = date.today().isoformat()
    _retire(record, "班级")
    record["exam"] = (index.get("meta") or {}).get("exam_id") or ""
    record["class"] = parsed["class_name"]
    record["students"].setdefault("班级", []).append(
        {
            "issued": today,
            "file": class_path.name,
            "status": "current",
            "reason": "对准全班错题所涉及的考点。",
            "questions": [
                {
                    "paper_id": item["paper_id"],
                    "no": item["no"],
                    "year": item["year"],
                    "region": item["region"],
                    "locator": item["locator"],
                }
                for item in class_questions
            ],
        }
    )

    for old in dest.glob("*_错题卷.html"):
        old.unlink()
    legacy = dest / "全班错题卷.html"
    if legacy.exists():
        legacy.unlink()
    hidden_record.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if visible_record.exists():
        visible_record.unlink()
    return written
