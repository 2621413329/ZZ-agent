# -*- coding: utf-8 -*-
"""旧按关联出卷入口（兼容）。新流程请用 exam-knowledge-profiling/scripts/build_practice.py --source links。

覆盖画像里全部薄弱和未掌握考点。每个点尽量 1 道主观 + 1 道选择，
主考必须是这个点。学生页和教师页在同一份 docx。答案是自拟判断和自拟细则，
不抄卷内解析，原卷没有答案字母时不猜。
"""
import importlib.util
import json
import re
import sys
from datetime import date
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "专项练习"
LINK = ROOT / "skills" / "paper-point-link" / "scripts" / "link_paper.py"
STORE = ROOT / "数据" / "学生画像" / "classes"
OLD_RECORD = HERE / "出卷记录.json"
OUT = HERE / "按关联"


def load_link():
    spec = importlib.util.spec_from_file_location("link_paper", LINK)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def norm(text):
    return re.sub(r"\s+", "", text or "")


def cjk_ratio(text):
    if not text:
        return 0.0
    return sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff") / len(text)


def clean_chunk(text):
    lines = []
    for line in text.splitlines():
        if "小说阅读器" in line or line.strip() in {"去阅读", "在小说阅读器读本章"}:
            continue
        lines.append(line.rstrip())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def split_questions(text):
    body = re.sub(r"^#.*\n", "", text, flags=re.M)
    parts = re.split(r"(?:^|\n)\s*(\d{1,2})\s*[\.．、]\s*", body)
    found = []
    index = 1
    while index + 1 < len(parts):
        found.append((parts[index], clean_chunk(parts[index + 1])))
        index += 2
    return found


def cut_subask(chunk, number):
    match = re.match(r"(\d+)\(([0-9]+)\)", number)
    if not match:
        return chunk
    ask = match.group(2)
    marks = list(re.finditer(rf"[（(]\s*{ask}\s*[）)]", chunk))
    if not marks:
        return chunk
    start = marks[0].start()
    nxt = re.search(rf"[（(]\s*{int(ask) + 1}\s*[）)]", chunk[marks[0].end():])
    end = marks[0].end() + nxt.start() if nxt else len(chunk)
    return chunk[start:end].strip()


def is_choice(number, chunk):
    if re.search(r"\([0-9]+\)", number):
        return False
    letters = re.findall(r"(?:^|\s)[A-D]\s*[\.．、]", chunk)
    return len(set(letters)) >= 3 or len(letters) >= 3


def task_of(text):
    tail = text[-120:]
    rules = [
        ("评析", ("判断", "理由")),
        ("是否", ("判断", "理由")),
        ("如何", ("原理", "做法")),
        ("怎样", ("原理", "做法")),
        ("原因", ("理论依据", "现实依据")),
        ("为何", ("理论依据", "现实依据")),
        ("意义", ("对象", "好处")),
        ("作用", ("对象", "好处")),
        ("体现", ("原理", "材料对应")),
        ("说明", ("原理", "材料对应")),
        ("阐释", ("原理", "材料对应")),
    ]
    for word, layers in rules:
        if word in tail:
            return word, layers
    return "分析", ("原理", "材料对应")


def student_text(chunk):
    """学生页只留题干。原卷若把答案和解析粘在题后，从标记处切开。"""
    cut = re.split(r"【\s*答案\s*】|【\s*解析\s*】|【\s*详解\s*】|故本题选|故选\s*[A-D]", chunk, maxsplit=1)[0]
    return cut.strip()


def options_ok(chunk):
    body = student_text(chunk)
    return all(re.search(rf"(?:^|\s|\n){letter}\s*[\.．、]", body) for letter in "ABCD")


def answer_letter(chunk):
    match = re.search(r"【\s*答案\s*】\s*([A-D]{1,4})", chunk)
    if match:
        return match.group(1)
    return ""


def build_pool(link):
    names = {pid: info["name"] for pid, info in link.point_index().items()}
    texts = {}
    pool = {}
    for paper in link.papers_in(None):
        _source, text_path, link_path = link.stem_paths(paper)
        if not link_path.is_file() or not text_path.is_file():
            continue
        data = json.loads(link_path.read_text(encoding="utf-8"))
        title = (paper.get("title") or "") + (data.get("title") or "")
        if data.get("status") != "reviewed" or "解析" in title:
            continue
        if text_path not in texts:
            texts[text_path] = split_questions(text_path.read_text(encoding="utf-8"))
        chunks = {no: chunk for no, chunk in texts[text_path]}
        for question in data.get("questions") or []:
            if question.get("confidence") == "low":
                continue
            number = str(question.get("no") or "")
            base = re.match(r"\d+", number)
            chunk = chunks.get(base.group(0) if base else number, "")
            chunk = cut_subask(chunk, number)
            locator = norm(question.get("locator"))
            if locator and locator not in norm(chunk):
                continue
            shown = student_text(chunk)
            if len(shown) < 40 or cjk_ratio(shown) < 0.25:
                continue
            kind = "choice" if is_choice(number, chunk) else "subjective"
            if kind == "choice" and not options_ok(chunk):
                continue
            if kind == "subjective" and is_choice(base.group(0) if base else number, chunks.get(base.group(0) if base else "", "")):
                continue
            for item in question.get("links") or []:
                if item.get("role") != "主考":
                    continue
                pid = item.get("point_id")
                if not pid:
                    continue
                pool.setdefault(pid, {"choice": [], "subjective": []})[kind].append({
                    "paper_id": paper["id"],
                    "no": number,
                    "year": str(paper.get("year") or ""),
                    "region": str(paper.get("region") or ""),
                    "locator": question.get("locator") or "",
                    "text": shown[:1800],
                    "confidence": question.get("confidence") or "",
                    "weight": float(item.get("weight") or 0),
                    "curriculum": data.get("curriculum") or "",
                    "letter": answer_letter(chunk) if kind == "choice" else "",
                })
    for rows in pool.values():
        for kind in rows:
            rows[kind].sort(key=lambda q: (
                0 if q["curriculum"] == "新教材" else 1,
                0 if q["confidence"] == "high" else 1,
                -int(q["year"] or 0),
                -q["weight"],
                q["paper_id"],
                q["no"],
            ))
    return pool, names


def students():
    rows = []
    for path in sorted(STORE.glob("*/*/profile.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        meta = data["meta"]
        weak = []
        for pid, point in data.get("points", {}).items():
            current = point.get("current") or {}
            if current.get("level", 2) >= 2:
                continue
            weak.append({
                "pid": pid,
                "name": point.get("point_name") or pid,
                "rate": current.get("avg_rate", 0),
                "level": current.get("level_label") or "",
            })
        weak.sort(key=lambda item: (item["rate"], item["pid"]))
        rows.append({
            "class_tag": meta.get("class_tag") or path.parts[-3],
            "name": meta["name"],
            "class_name": meta.get("class_name") or "",
            "weak": weak,
        })
    rows.sort(key=lambda item: (item["class_tag"], item["name"]))
    return rows


def blocked_keys():
    if not OLD_RECORD.is_file():
        return {}
    data = json.loads(OLD_RECORD.read_text(encoding="utf-8"))
    found = {}
    for key, sets in (data.get("students") or {}).items():
        banned = set()
        for item in sets:
            if item.get("status") == "current" and "已审关联卷" in (item.get("reason") or ""):
                continue
            for question in item.get("questions") or []:
                if question.get("paper_id") and question.get("no"):
                    banned.add((question["paper_id"], str(question["no"])))
        found[key] = banned
    return found


def pick(rows, banned, used):
    for question in rows:
        key = (question["paper_id"], question["no"])
        if key in banned or key in used:
            continue
        return question
    return None


def set_run_font(run, name, size, bold=False, color=None):
    run.font.name = name
    run._element.rPr.rFonts.set(qn("w:eastAsia"), name)
    run.font.size = Pt(size)
    run.bold = bold
    if color:
        run.font.color.rgb = color


def add(doc, text, size=11, bold=False, center=False, after=4, name="宋体", color=None):
    p = doc.add_paragraph()
    if center:
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(after)
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.line_spacing = Pt(size + 6)
    run = p.add_run(text)
    set_run_font(run, name, size, bold, color)
    return p


def shade_header(cell):
    tc = cell._tc
    tcPr = tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), "F2F2F2")
    tcPr.append(shd)


def write_doc(student, rows, names):
    doc = Document()
    section = doc.sections[0]
    section.page_width = Cm(21)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(1.6)
    section.bottom_margin = Cm(1.6)
    section.left_margin = Cm(1.8)
    section.right_margin = Cm(1.8)
    choices = [row for row in rows if row["kind"] == "choice" and row.get("q")]
    subs = [row for row in rows if row["kind"] == "subjective" and row.get("q")]
    gaps = [row for row in rows if row.get("only_gap")]
    minutes = len(choices) * 2 + len(subs) * 10
    add(doc, "高三政治专项练习", 18, True, True, 2, "黑体")
    add(doc, f"{student['class_name']}　{student['name']}", 12, False, True, 2)
    add(doc, f"建议用时约 {minutes} 分钟。选择题在前，非选择题在后。", 10.5, False, True, 8, color=RGBColor(0x66, 0x66, 0x66))
    add(doc, "一、选择题", 14, True, False, 6, "黑体")
    if not choices:
        add(doc, "（没有可核对的选择题。缺的考点见教师页。）", 11)
    for index, row in enumerate(choices, 1):
        add(doc, f"{index}. {row['q']['text']}", 11, after=8)
    add(doc, "二、非选择题", 14, True, False, 6, "黑体")
    if not subs:
        add(doc, "（没有可核对的非选择题。缺的考点见教师页。）", 11)
    for index, row in enumerate(subs, 1):
        add(doc, f"{index}. {row['q']['text']}", 11, after=10)

    doc.add_page_break()
    add(doc, "教师页　不要发给学生", 16, True, True, 4, "黑体", RGBColor(0xC0, 0x00, 0x00))
    add(doc, "细则均为自拟，不是官方评分标准。卷内解析不抄进细则。", 10.5, False, True, 8, color=RGBColor(0x66, 0x66, 0x66))
    add(doc, "考点覆盖", 14, True, False, 4, "黑体")
    table = doc.add_table(rows=1, cols=4)
    table.style = "Table Grid"
    for cell, title in zip(table.rows[0].cells, ("考点", "掌握", "选择题", "非选择题")):
        cell.text = title
        shade_header(cell)
    choice_no = {id(row): i for i, row in enumerate(choices, 1)}
    sub_no = {id(row): i for i, row in enumerate(subs, 1)}
    order = []
    for row in rows:
        if row["pid"] not in order:
            order.append(row["pid"])
    for pid in order:
        point_rows = [row for row in rows if row["pid"] == pid]
        info = point_rows[0]
        cells = table.add_row().cells
        cells[0].text = info["point"]
        cells[1].text = info["level"]
        cells[2].text = "、".join(str(choice_no[id(row)]) for row in point_rows if row in choices) or info.get("choice_gap") or "缺"
        cells[3].text = "、".join(str(sub_no[id(row)]) for row in point_rows if row in subs) or info.get("sub_gap") or "缺"

    add(doc, "选择题", 14, True, False, 4, "黑体")
    for index, row in enumerate(choices, 1):
        q = row["q"]
        add(doc, f"{index}. {q['paper_id']} 题{q['no']}　{q['year']} {q['region']}　主考 {row['pid']} {row['point']}", 11, True, after=2)
        if q["letter"]:
            add(doc, f"自拟答案字母：{q['letter']}（文本里带有答案标记）", 11)
        else:
            add(doc, "原卷未附答案字母，不猜。", 11)
        add(doc, f"判断：正确项要落在「{row['point']}」上，把主体、条件或相近概念说错的是干扰项。", 11, after=6)

    add(doc, "非选择题　自拟细则", 14, True, False, 4, "黑体")
    for index, row in enumerate(subs, 1):
        q = row["q"]
        verb, layers = task_of(q["text"])
        add(doc, f"{index}. {q['paper_id']} 题{q['no']}　{q['year']} {q['region']}　主考 {row['pid']} {row['point']}", 11, True, after=2)
        add(doc, f"任务：{verb}。知识范围：{row['pid']} {row['point']}。细则来源：自拟。约 2 分一个采分点，分值是估计。", 11)
        for layer in layers:
            add(doc, f"{layer}　约2分　同义：扣住「{row['point']}」写出这一层 / 换一种说法但还是这个点", 11)
        add(doc, f"参考表述：围绕「{row['point']}」先写出原理，再对应材料里的事实。命中同义即可。", 11, after=6)
    return doc


def main():
    wanted = sys.argv[1] if len(sys.argv) > 1 else ""
    link = load_link()
    pool, names = build_pool(link)
    banned_all = blocked_keys()
    OUT.mkdir(parents=True, exist_ok=True)
    record = {"exam": "跨考薄弱点", "class": "A04、B07", "students": {}}
    if OLD_RECORD.is_file():
        old = json.loads(OLD_RECORD.read_text(encoding="utf-8"))
        record["students"] = old.get("students") or {}
    summary = []
    for student in students():
        if wanted and student["name"] != wanted:
            continue
        key = f"{student['class_tag']}_{student['name']}"
        banned = set(banned_all.get(key, set()))
        used = set()
        rows = []
        for point in student["weak"]:
            pid = point["pid"]
            bucket = pool.get(pid) or {"choice": [], "subjective": []}
            sub = pick(bucket["subjective"], banned, used)
            choice = pick(bucket["choice"], banned, used)
            base = {
                "pid": pid,
                "point": point["name"],
                "level": point["level"],
                "choice_gap": "" if choice or bucket["choice"] else "库里没有这个点的合格选择题",
                "sub_gap": "" if sub or bucket["subjective"] else "库里没有这个点的合格主观题",
            }
            if not sub and bucket["subjective"]:
                base["sub_gap"] = "合格主观题都已出过"
            if not choice and bucket["choice"]:
                base["choice_gap"] = "合格选择题都已出过"
            if sub:
                used.add((sub["paper_id"], sub["no"]))
                rows.append({**base, "kind": "subjective", "q": sub})
            if choice:
                used.add((choice["paper_id"], choice["no"]))
                rows.append({**base, "kind": "choice", "q": choice})
            if not sub and not choice:
                rows.append({**base, "kind": "gap", "only_gap": True, "q": None})
        real = [row for row in rows if row.get("q")]
        gaps = [row for row in rows if row.get("only_gap")]
        doc = write_doc(student, real + gaps, names)
        folder = OUT / student["class_tag"]
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{student['name']}_专项练习.docx"
        doc.save(path)
        questions = [{
            "paper_id": row["q"]["paper_id"],
            "no": row["q"]["no"],
            "year": row["q"]["year"],
            "region": row["q"]["region"],
            "locator": row["q"]["locator"],
        } for row in real]
        kept = []
        for item in record["students"].get(key, []):
            if item.get("status") == "current" and "已审关联卷" in (item.get("reason") or ""):
                continue
            if item.get("status") == "current":
                item["status"] = "replaced"
                item["reason"] = "改按已审关联卷覆盖全部薄弱点，换下题库抽的 10+1"
            kept.append(item)
        record["students"][key] = kept
        record["students"].setdefault(key, [])
        record["students"][key].append({
            "issued": date.today().isoformat(),
            "file": str(path.relative_to(HERE)),
            "status": "current",
            "reason": "覆盖跨考全部薄弱和未掌握考点，题从已审关联卷的主考题里取",
            "questions": questions,
        })
        summary.append({
            "class": student["class_tag"],
            "name": student["name"],
            "weak": len(student["weak"]),
            "choice": sum(1 for row in real if row["kind"] == "choice"),
            "subjective": sum(1 for row in real if row["kind"] == "subjective"),
            "gaps": len(gaps),
        })
    (HERE / "出卷记录.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "_汇总.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("students", len(summary))
    print("choice", sum(x["choice"] for x in summary), "subjective", sum(x["subjective"] for x in summary), "gaps", sum(x["gaps"] for x in summary))
    print("weak avg", round(sum(x["weak"] for x in summary) / len(summary), 1))
    print("pool points", len(pool))


if __name__ == "__main__":
    main()
