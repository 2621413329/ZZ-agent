# -*- coding: utf-8 -*-
"""按组卷规范把审过的题目写成学生卷和答案卷。

版式跟 skills/exam-knowledge-profiling 的 paper-building 一致：
A4 纵向、单栏、学生卷不印答案、主观题留横线、答案卷只印原卷原文。
两份文档打进一个压缩包，方便一次下载。
"""
from __future__ import annotations

import io
import json
import math
import os
import re
import zipfile
from pathlib import Path

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

CIRCS = "①②③④⑤⑥⑦⑧⑨⑩"
BODY_FONT = 11.5
BODY_LINE = 18.0
SRC_FONT = 9.5
SRC_LINE = 13.0
HEAD_FONT = 13.0
HEAD_LINE = 20.0
ANSWER_LINE_H = 27.0
MIN_ANSWER_LINES = 6
SUB_BLOCK_BUDGET = 700.0
_EST_WIDTH_PT = 482.0 * 0.94
_EST_PAGE_H = 757.0 - 25.0
HEIGHT_BUDGET = 4 * _EST_PAGE_H * 0.98

SENT_END = "。！？；」』】…）).!?"
_QUOTE_END = "”’\"'"
_MATERIAL_RE = re.compile(r"材料[一二三四五六七八九十](?![一二三四五六七八九十])")
_SUBQ_RE = re.compile(r"[（(]\s*[1-9]\s*[)）]")
_FENCE_RE = re.compile(r"【[^】]{1,12}】")
_LEAD_RE = re.compile(
    r"阅读材料[，,]?\s*"
    r"(?:完成下列要求|完成下列问题|完成要求|回答问题|回答下列问题|按要求作答|根据要求作答)"
    r"[。.：:]?\s*(?:[（(][^）)]{1,10}[）)])?"
)
_SCORE_RE = re.compile(r"[（(]\s*(?:共\s*)?\d{1,2}\s*分\s*[）)]")
_ASK_RE = re.compile(
    r"结合材料|结合上述材料|综合所学|综合运用|运用所学|"
    r"运用(?:《|“|相关)|假如你是|请你|请围绕|请运用|"
    r"有观点认为|有人认为|有人主张"
)
_BAD_NAME = re.compile(r'[\\/:*?"<>|]')
_ANSWERS: dict | None = None


def _para_height(paragraph) -> float:
    sizes = [run.font.size.pt for run in paragraph.runs if run.font.size]
    size = max(sizes) if sizes else 10.5
    spacing = paragraph.paragraph_format.line_spacing
    line = (spacing.pt if hasattr(spacing, "pt") else size * 1.3) + 0.5
    after = paragraph.paragraph_format.space_after.pt if paragraph.paragraph_format.space_after is not None else 0.0
    lines = 0
    for seg in paragraph.text.split("\n"):
        width = sum(size * 1.08 if ord(char) > 127 else size * 0.6 for char in seg)
        lines += max(1, math.ceil(width / _EST_WIDTH_PT - 1e-6))
    return lines * line + after


def _est_doc_height(doc) -> float:
    return sum(_para_height(paragraph) for paragraph in doc.paragraphs)


def set_font(run, name="宋体", size=10.5, bold=False, color=None):
    run.font.name = name
    run._element.rPr.rFonts.set(qn("w:eastAsia"), name)
    run.font.size = Pt(size)
    run.font.bold = bold
    if color:
        run.font.color.rgb = color


def add_para(doc, text="", size=10.5, bold=False, align=None, space_after=4, name="宋体", color=None, line=None):
    paragraph = doc.add_paragraph()
    if align is not None:
        paragraph.alignment = align
    paragraph.paragraph_format.space_after = Pt(space_after)
    paragraph.paragraph_format.space_before = Pt(0)
    if line is not None:
        paragraph.paragraph_format.line_spacing = line
    run = paragraph.add_run(text)
    set_font(run, name=name, size=size, bold=bold, color=color)
    return paragraph


def format_stem(stem):
    if not stem:
        return stem
    first = next((index for index, char in enumerate(stem) if char in CIRCS), None)
    if first is None:
        return stem
    head = stem[:first].rstrip(" \t　")
    lines, buf = [], ""
    for char in stem[first:]:
        if char in CIRCS:
            prev = buf.rstrip(" \t　")
            if prev and any(item not in CIRCS for item in prev):
                lines.append(prev)
                buf = char
            else:
                buf = prev + char
        else:
            buf += char
    if buf.strip():
        lines.append(buf.rstrip(" \t　"))
    return head + "\n" + "\n".join(lines)


def _prev_sig(text, index):
    cursor = index - 1
    while cursor >= 0 and text[cursor] in " \t\xa0　\n":
        cursor -= 1
    return (text[cursor], cursor) if cursor >= 0 else ("", -1)


def _is_sent_end(text, index):
    if index < 0 or index >= len(text):
        return False
    char = text[index]
    if char in SENT_END:
        return True
    if char in _QUOTE_END:
        _, previous = _prev_sig(text, index)
        return previous >= 0 and text[previous] in "。！？；.!?"
    return False


def format_sub_stem(stem):
    if not stem:
        return stem
    text = format_stem(stem)
    cuts = set()
    for pattern in (_MATERIAL_RE, _FENCE_RE, _SUBQ_RE):
        for match in pattern.finditer(text):
            char, index = _prev_sig(text, match.start())
            if char == "" or _is_sent_end(text, index):
                cuts.add(match.start())
    lead = _LEAD_RE.search(text)
    if lead and lead.end() < len(text) and text[lead.end():].strip():
        cuts.add(lead.end())
    last = None
    for match in _SCORE_RE.finditer(text):
        last = match
    if last:
        for index in reversed([item for item in range(last.start()) if _is_sent_end(text, item)]):
            if 8 < last.start() - index <= 80:
                cuts.add(index + 1)
                break
    sub_ends = [match.end() for match in _SUBQ_RE.finditer(text)]
    for match in _ASK_RE.finditer(text):
        char, index = _prev_sig(text, match.start())
        if char == "" or _is_sent_end(text, index):
            if any(0 <= match.start() - end <= 3 and not text[end:match.start()].strip() for end in sub_ends):
                continue
            cuts.add(match.start())
    out = text
    for index in sorted(cuts, reverse=True):
        if 0 < index < len(out) and out[index - 1] != "\n":
            out = out[:index] + "\n" + out[index:]
    lines = [line.strip(" \t\xa0　") for line in out.split("\n")]
    lines = [line for line in lines if line]
    if lines and len(lines[-1]) > 180:
        tail = lines[-1]
        ends = [index for index, char in enumerate(tail) if char in "。？！"]
        if len(ends) >= 2:
            cut = ends[-2] + 1
            ask_tail = tail[cut:]
            if len(ask_tail) <= 160 and re.search(
                r"运用|结合|分析|说明|阐述|评析|指出|谈谈|概括|如何|为什么|意义|理由|措施",
                ask_tail,
            ):
                lines = lines[:-1] + [tail[:cut], ask_tail.strip(" \t\xa0　")]
    return "\n".join(lines)


def _fix_doc_defaults(doc):
    try:
        defaults = doc.styles.element.find(qn("w:docDefaults"))
        spacing = defaults.find(qn("w:pPrDefault")).find(qn("w:pPr")).find(qn("w:spacing"))
        spacing.set(qn("w:after"), "0")
        spacing.set(qn("w:before"), "0")
        spacing.set(qn("w:line"), "240")
        spacing.set(qn("w:lineRule"), "auto")
    except Exception:
        pass


def _new_doc():
    doc = Document()
    _fix_doc_defaults(doc)
    for section in doc.sections:
        section.orientation = WD_ORIENT.PORTRAIT
        section.page_width = Cm(21.0)
        section.page_height = Cm(29.7)
        section.top_margin = Cm(1.5)
        section.bottom_margin = Cm(1.5)
        section.left_margin = Cm(2.0)
        section.right_margin = Cm(2.0)
    return doc


def _add_footer(section, text_before, text_after=""):
    section.footer.is_linked_to_previous = False
    paragraph = section.footer.paragraphs[0]
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = paragraph.add_run(text_before)
    set_font(run, name="宋体", size=8.5, color=RGBColor(0x80, 0x80, 0x80))
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), " PAGE ")
    inner = OxmlElement("w:r")
    props = OxmlElement("w:rPr")
    size = OxmlElement("w:sz")
    size.set(qn("w:val"), "17")
    props.append(size)
    color = OxmlElement("w:color")
    color.set(qn("w:val"), "808080")
    props.append(color)
    inner.append(props)
    shown = OxmlElement("w:t")
    shown.text = "1"
    inner.append(shown)
    field.append(inner)
    paragraph._p.append(field)
    if text_after:
        tail = paragraph.add_run(text_after)
        set_font(tail, name="宋体", size=8.5, color=RGBColor(0x80, 0x80, 0x80))


def load_original_answers() -> dict:
    global _ANSWERS
    if _ANSWERS is not None:
        return _ANSWERS
    paths = [
        Path(__file__).with_name("original_answers.json"),
        Path(__file__).resolve().parents[3] / "知识库" / "答案原文" / "answers.json",
    ]
    for path in paths:
        if path.is_file():
            _ANSWERS = json.loads(path.read_text(encoding="utf-8"))
            return _ANSWERS
    _ANSWERS = {}
    return _ANSWERS


def _safe(text: str) -> str:
    cleaned = _BAD_NAME.sub("", text or "").strip()
    return cleaned or "学生"


def _point_names(question: dict) -> str:
    names = []
    for point in question.get("points") or []:
        name = point.get("name") or point.get("id")
        if name and name not in names:
            names.append(name)
    return "、".join(names)


def _source_label(question: dict) -> str:
    paper = str(question.get("source_paper") or "").strip()
    year = str(question.get("year") or "").strip()
    if paper and year and year not in paper:
        return year + " " + paper
    return paper


def _option_line(options) -> str:
    if not isinstance(options, dict):
        return ""
    parts = []
    for key in ("A", "B", "C", "D"):
        text = options.get(key)
        if text:
            parts.append(f"{key}. {str(text).strip()}")
    return "　".join(parts)


def _answer_lines(question: dict, answers: dict) -> list[str]:
    record = answers.get(question.get("bank_id")) or {}
    text = str(record.get("text") or "").strip()
    if not text:
        fallback = str(question.get("answer") or "").strip()
        text = f"【答案】{fallback}" if fallback else "【答案】"
    return [line.strip() for line in text.split("\n") if line.strip()]


def _origin_name(question: dict, answers: dict) -> str:
    record = answers.get(question.get("bank_id")) or {}
    origin = record.get("origin") or ""
    if origin:
        return os.path.basename(str(origin))
    return _source_label(question)


def _subtitle(choice_n: int, subjective_n: int) -> str:
    if choice_n and subjective_n:
        body = f"共 {choice_n} 道选择 + {subjective_n} 道主观题"
    elif subjective_n:
        body = f"共 {subjective_n} 道主观题"
    else:
        body = f"共 {choice_n} 道选择题"
    return f"（本卷针对你反复失分的薄弱考点组题，{body}）"


def _answer_rule(paragraph):
    paragraph.paragraph_format.space_before = Pt(0)
    paragraph.paragraph_format.space_after = Pt(0)
    paragraph.paragraph_format.line_spacing = Pt(ANSWER_LINE_H)
    props = paragraph._p.get_or_add_pPr()
    border = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "4")
    bottom.set(qn("w:space"), "1")
    bottom.set(qn("w:color"), "BFBFBF")
    border.append(bottom)
    props.append(border)


def _bind(paragraphs):
    for paragraph in paragraphs[:-1]:
        paragraph.paragraph_format.keep_with_next = True


def _render_student(student: dict, objective: list, subjective: list) -> bytes:
    doc = _new_doc()
    add_para(doc, "高三政治个性化补弱练习卷", size=18, bold=True,
             align=WD_ALIGN_PARAGRAPH.CENTER, space_after=2, name="黑体", line=Pt(24))
    add_para(
        doc,
        f"姓名：{student['name']}　　班级：{student['class_name']}",
        size=11, align=WD_ALIGN_PARAGRAPH.CENTER, space_after=1, line=Pt(16),
    )
    add_para(
        doc, _subtitle(len(objective), len(subjective)),
        size=9.5, align=WD_ALIGN_PARAGRAPH.CENTER, space_after=6,
        color=RGBColor(0x88, 0x88, 0x88), line=Pt(13),
    )
    answer_groups = []
    number = 1
    if objective:
        heading = add_para(doc, "一、选择题（下列各题只有一个选项最符合题意）", size=HEAD_FONT, bold=True,
                           space_after=4, name="黑体", line=Pt(HEAD_LINE))
        heading.paragraph_format.keep_with_next = True
        for question in objective:
            stem = add_para(doc, f"{number}. {format_stem(question.get('stem') or '')}", size=BODY_FONT,
                            space_after=0, line=Pt(BODY_LINE))
            stem.paragraph_format.keep_with_next = True
            options = add_para(doc, f"　　{_option_line(question.get('options'))}", size=BODY_FONT,
                               space_after=0, line=Pt(BODY_LINE))
            source = _source_label(question)
            options.paragraph_format.keep_with_next = bool(source)
            if source:
                add_para(doc, f"　【来源】{source}", size=SRC_FONT, space_after=8,
                         color=RGBColor(0x88, 0x88, 0x88), line=Pt(SRC_LINE))
            number += 1
    if subjective:
        title = "二、非选择题" if objective else "一、非选择题"
        heading = add_para(doc, title, size=HEAD_FONT, bold=True, space_after=4, name="黑体", line=Pt(HEAD_LINE))
        heading.paragraph_format.keep_with_next = True
        for question in subjective:
            block = []
            stem = add_para(doc, f"{number}. {format_sub_stem(question.get('stem') or '')}", size=BODY_FONT,
                            space_after=4, line=Pt(BODY_LINE))
            block.append(stem)
            source = _source_label(question)
            if source:
                block.append(add_para(doc, f"　【来源】{source}", size=SRC_FONT, space_after=6,
                                      color=RGBColor(0x88, 0x88, 0x88), line=Pt(SRC_LINE)))
            lines = []
            for _ in range(16):
                paragraph = doc.add_paragraph()
                _answer_rule(paragraph)
                lines.append(paragraph)
            _bind(block + lines)
            answer_groups.append({"head": block, "lines": lines})
            number += 1
        while _over_budget(doc, answer_groups):
            target = next((group for group in reversed(answer_groups) if len(group["lines"]) > MIN_ANSWER_LINES), None)
            if target is None:
                break
            paragraph = target["lines"].pop()
            parent = paragraph._element.getparent()
            if parent is not None:
                parent.remove(paragraph._element)
    _add_footer(doc.sections[0], f"{student['class_name']}　{student['name']}　个性化补弱练习　·　第 ", " 页")
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


def _para_height_sum(paragraphs) -> float:
    return sum(_para_height(paragraph) for paragraph in paragraphs)


def _over_budget(doc, groups) -> bool:
    if _est_doc_height(doc) > HEIGHT_BUDGET:
        return True
    for group in groups:
        if _para_height_sum(group["head"] + group["lines"]) > SUB_BLOCK_BUDGET:
            return True
    return False


def _render_answer(student: dict, objective: list, subjective: list, stem: str, answers: dict) -> bytes:
    doc = _new_doc()
    add_para(doc, "高三政治个性化补弱练习·参考答案与解析", size=14, bold=True,
             align=WD_ALIGN_PARAGRAPH.CENTER, space_after=2, name="黑体", line=Pt(18))
    add_para(doc, f"{student['class_name']}　{student['name']}", size=10.5,
             align=WD_ALIGN_PARAGRAPH.CENTER, space_after=1, line=Pt(13))
    add_para(doc, f"（对应学生卷：{stem}.docx）", size=8.5,
             align=WD_ALIGN_PARAGRAPH.CENTER, space_after=8,
             color=RGBColor(0x88, 0x88, 0x88), line=Pt(11))
    number = 1
    if objective:
        add_para(doc, "一、选择题", size=12, bold=True, space_after=3, name="黑体", line=Pt(16))
        for question in objective:
            _write_answer(doc, number, question, answers)
            number += 1
    if subjective:
        add_para(doc, "二、非选择题" if objective else "一、非选择题", size=12, bold=True,
                 space_after=3, name="黑体", line=Pt(16))
        for question in subjective:
            _write_answer(doc, number, question, answers)
            number += 1
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


def _write_answer(doc, number: int, question: dict, answers: dict):
    lines = _answer_lines(question, answers)
    head = lines[0] if lines else "【答案】"
    add_para(doc, f"{number}. {head}", size=10.5, bold=True, space_after=0, line=Pt(12))
    for line in lines[1:]:
        add_para(doc, f"　　{line}", size=9.5, space_after=0, line=Pt(11))
    tail = f"　（考点：{_point_names(question)}"
    origin = _origin_name(question, answers)
    if origin:
        tail += f"｜原卷：{origin}"
    tail += "）"
    add_para(doc, tail, size=8.5, space_after=4, color=RGBColor(0x88, 0x88, 0x88), line=Pt(10))


def render_zip(student: dict, questions: list) -> tuple[bytes, str]:
    """学生卷 + 答案卷，返回压缩包字节和下载文件名。"""
    objective = [item for item in questions if item.get("qtype") == "单选"]
    subjective = [item for item in questions if item.get("qtype") != "单选"]
    tag = _safe(student.get("class_tag") or "")
    name = _safe(student.get("name") or "")
    stem = f"{tag}_{name}_补弱练习"
    answers = load_original_answers()
    student_doc = _render_student(student, objective, subjective)
    answer_doc = _render_answer(student, objective, subjective, stem, answers)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(f"{stem}.docx", student_doc)
        archive.writestr(f"{stem}_答案.docx", answer_doc)
    return buffer.getvalue(), f"{stem}.zip"
