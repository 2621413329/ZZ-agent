#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
个性化组卷：按每个学生的薄弱知识点（必修1-4），从模考题库抽 10 道选择 + 1 道主观，生成 Word 试卷（附答案）。

数据来源：
  - 薄弱考点：数据/学生画像/classes/<班>/<姓名>/profile.json 的 points（跨考累积层）
  - 题目：知识库/question_bank.json（模考 443 题 + 诊断 21 题）
  - 答案：知识库/答案原文/answers.json（原卷答案原文，由 extract_original_answers.py 抽取）

口径：
  - 只出必修 1-4（B1/B2/B3/B4），排除选择性必修（X1/X2/X3）
  - 薄弱考点优先级：反复未过关(history 中 ≥2 次 level<2) > 单次未过关(current.level<2) > 班级共性薄弱兜底
  - 选择题只取 answer ∈ {A,B,C,D} 的题（排除扫描件无答案题和多选题）
  - 主观题排除开放题（短评/短文/发言提纲/解说词等）；评析类属常规题，保留
  - 答案一律印原卷原文，不改写、不压缩；原卷无答案的题不进卷
  - 不印分值（老师要求"不要分值"）
"""
import json
import os
import glob
import re
import math
import random
from collections import Counter, defaultdict

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STORE = os.path.join(BASE, "数据", "学生画像")
BANK = os.path.join(BASE, "知识库", "question_bank.json")
BANK_ANSWERS = os.path.join(BASE, "知识库", "答案原文", "answers.json")
KT = os.path.join(BASE, "知识库", "knowledge_tree.json")
OUT_DIR = os.path.join(BASE, "组卷", "试卷")        # 详解版（教师用）
STU_DIR = os.path.join(BASE, "组卷", "学生卷")       # 学生版（纯试题，打印下发）
BXS = ("B1", "B2", "B3", "B4")  # 只出必修

# 诊断考试 id -> 可读名称（本校历次阶段考）
EXAM_NAMES = {
    "E2026G3-01": "本校高三上期第一次阶段性考试",
    "E2026G3-02": "本校高三上期第二次阶段性考试（蓉城联考）",
}

# 开放类主观题设问关键词：这类题答案主观、无统一采分点，不适合做补弱练习
OPEN_SUB_PAT = re.compile(
    r"(短评|短文|发言提纲|提纲|发言稿|演讲稿|解说词|倡议书|建议书|写一篇|撰写一篇|拟定|拟一份|小论文|论述文|开放性试题)"
)


def load_pid2name():
    """考点 id -> 中文名。"""
    kt = json.load(open(KT, encoding="utf-8"))
    m = {}
    for b in kt["books"]:
        for u in b.get("units", []):
            for s in u.get("sections", []):
                for p in s.get("points", []):
                    m[p["id"]] = p["name"]
    return m


PID2NAME = None  # 懒加载，避免重复读

# 固定随机种子，保证可复现（同一学生重复跑结果一致）
RNG = random.Random(20261129)


def load_bank():
    d = json.load(open(BANK, encoding="utf-8"))
    return d["questions"]


def load_bank_answers():
    """原卷答案原文缓存：{题目id: {no, text, origin, mode}}。缺文件时返回空（届时会全体缺答案）。"""
    if not os.path.exists(BANK_ANSWERS):
        raise SystemExit(
            f"缺少答案原文缓存：{BANK_ANSWERS}\n"
            f"请先运行：python 组卷/extract_original_answers.py"
        )
    return json.load(open(BANK_ANSWERS, encoding="utf-8"))


def is_bx(q):
    """题目是否涉及必修 1-4（任一考点属于 B1-B4）"""
    return any(p and p[:2] in BXS for p in q.get("point_ids", []))


def source_label(q):
    """把题目 source 字段转成可读来源标注，用于印在题干前。

    - 诊断题：source 形如 "E2026G3-01"，映射到 EXAM_NAMES。
    - 模考题：source 形如 "MK2503｜2025｜四川绵阳市第一中学…政治试卷"，取第三段卷名。
    取不到时回退到原始 source。
    """
    src = q.get("source", "").strip()
    if not src:
        return ""
    if "｜" in src:
        parts = src.split("｜")
        if len(parts) >= 3 and parts[2].strip():
            return parts[2].strip()
        return src
    # 诊断题 id
    if src in EXAM_NAMES:
        return EXAM_NAMES[src]
    return src


def is_open_sub(q):
    """判断主观题是否为开放/提纲类（短评、短文、发言提纲、解说词等），这类题排除。"""
    stem = q.get("stem", "") or ""
    return bool(OPEN_SUB_PAT.search(stem))


def build_bank_index(bank, answers):
    """构建考点 -> 题目的索引，区分客观/主观。只留可用的必修题。

    只有「原卷有答案原文」的题才进索引——答案必须印原卷原文，不自己补写。
    """
    obj_by_point = defaultdict(list)   # point_id -> [单选择题]
    sub_by_point = defaultdict(list)   # point_id -> [主观题]

    for q in bank:
        if not is_bx(q):
            continue
        if q["id"] not in answers:
            continue  # 原卷无答案（扫描件/无答案卷），不进卷
        qtype = q.get("type", "")
        if qtype == "单选":
            if q.get("answer") in ("A", "B", "C", "D"):
                for p in q.get("point_ids", []):
                    obj_by_point[p].append(q)
        elif qtype == "主观" or q.get("scoring_points"):
            if q.get("scoring_points") and not is_open_sub(q):
                for p in q.get("point_ids", []):
                    sub_by_point[p].append(q)
    return obj_by_point, sub_by_point


def load_students():
    """读取所有学生 profile，返回列表。"""
    profiles = sorted(glob.glob(os.path.join(STORE, "classes", "*", "*", "profile.json")))
    students = []
    for p in profiles:
        d = json.load(open(p, encoding="utf-8"))
        meta = d["meta"]
        students.append({
            "name": meta["name"],
            "class_tag": meta.get("class_tag", ""),
            "class_name": meta.get("class_name", ""),
            "points": d.get("points", {}),
        })
    # 按 班级 + 姓名 排序（保持稳定顺序）
    students.sort(key=lambda s: (s["class_tag"], s["name"]))
    return students


def point_level(pid, v):
    """返回该考点的反复未过关次数、单次是否未过关、当前平均得分率。"""
    history = v.get("history", [])
    fail_times = [h for h in history if h.get("level", 1) < 2]  # level 0=未掌握, 1=薄弱
    cur = v.get("current", {})
    return {
        "pid": pid,
        "name": v.get("point_name", pid),
        "book": v.get("book", ""),
        "repeated_fail": len(fail_times),      # 反复未过关次数
        "current_rate": cur.get("avg_rate", 0),
        "current_level": cur.get("level", 1),
        "tested_count": cur.get("tested_count", 0),
    }


def weak_points_bx(student):
    """提取该生的必修薄弱考点，按优先级排序返回 [point dict]。"""
    weak = []
    for pid, v in student["points"].items():
        if pid[:2] not in BXS:
            continue
        pl = point_level(pid, v)
        # 未过关 = 反复未过关(≥2) 或 单次未过关(current level<2)
        if pl["repeated_fail"] >= 2 or pl["current_level"] < 2:
            weak.append(pl)
    # 排序：反复未过关次数降序 > 得分率升序
    weak.sort(key=lambda x: (-x["repeated_fail"], x["current_rate"]))
    return weak


def class_common_weak(all_students, class_tag):
    """班级共性薄弱考点（兜底用）：该班学生薄弱考点出现频率降序。"""
    cnt = Counter()
    for s in all_students:
        if s["class_tag"] != class_tag:
            continue
        for w in weak_points_bx(s):
            cnt[w["pid"]] += 1
    # 取出现频率最高的考点，返回 point dict（用第一个学生的元数据）
    meta_map = {}
    for s in all_students:
        if s["class_tag"] != class_tag:
            continue
        for pid, v in s["points"].items():
            if pid[:2] in BXS and pid not in meta_map:
                meta_map[pid] = point_level(pid, v)
    result = []
    for pid, c in cnt.most_common():
        pl = meta_map.get(pid)
        if pl:
            pl = dict(pl)
            pl["freq"] = c
            result.append(pl)
    return result


def pick_objective(obj_by_point, weak_pids, n=10, used_ids=None):
    """从薄弱考点抽 n 道单选题。优先覆盖更多考点，不足则按得分率最低的考点重复抽。"""
    used_ids = used_ids or set()
    picked = []
    # 逐考点轮询：每个考点尽量先抽 1 题
    for pid in weak_pids:
        if len(picked) >= n:
            break
        cands = [q for q in obj_by_point.get(pid, []) if q["id"] not in used_ids]
        if not cands:
            continue
        q = RNG.choice(cands)
        picked.append(q)
        used_ids.add(q["id"])
    # 若还没凑满，按考点顺序循环补抽（允许同一考点多题）
    if len(picked) < n:
        idx = 0
        while len(picked) < n:
            pid = weak_pids[idx % len(weak_pids)]
            cands = [q for q in obj_by_point.get(pid, []) if q["id"] not in used_ids]
            if cands:
                q = RNG.choice(cands)
                picked.append(q)
                used_ids.add(q["id"])
            idx += 1
            if idx > len(weak_pids) * 5 and not any(
                q for pid in weak_pids for q in obj_by_point.get(pid, []) if q["id"] not in used_ids
            ):
                break
    return picked


def pick_subjective(sub_by_point, weak_pids, used_ids=None):
    """从薄弱考点抽 1 道主观题（取第一个有主观题的考点，选其得分率最低的题）。"""
    used_ids = used_ids or set()
    for pid in weak_pids:
        cands = [q for q in sub_by_point.get(pid, []) if q["id"] not in used_ids]
        if cands:
            return RNG.choice(cands)
    return None


def build_paper(student, weak, obj_by_point, sub_by_point, fallback_weak, answers):
    """为一个学生组装一份卷。返回 {student, weak_points, objective[], subjective, answers, notes}。"""
    notes = []
    weak_pids = [w["pid"] for w in weak]

    # 若薄弱考点太少，用班级共性薄弱补充
    if len(weak_pids) < 3:
        for fw in fallback_weak:
            if fw["pid"] not in weak_pids:
                weak_pids.append(fw["pid"])
            if len(weak_pids) >= 5:
                break
        notes.append("薄弱考点不足，已用班级共性薄弱考点补足")

    used_ids = set()
    obj = pick_objective(obj_by_point, weak_pids, n=10, used_ids=used_ids)
    sub = pick_subjective(sub_by_point, weak_pids, used_ids=used_ids)

    # 记录题库里确实无题的考点（客观、主观都没有可用题）
    for w in weak[:10]:
        pid = w["pid"]
        has_obj = bool(obj_by_point.get(pid))
        has_sub = bool(sub_by_point.get(pid))
        if not has_obj and not has_sub:
            notes.append(f"考点「{w['name']}」题库暂无可用题，未覆盖")

    # 只带上本卷题目的原卷答案原文
    used_answers = {q["id"]: answers[q["id"]] for q in obj + ([sub] if sub else []) if q["id"] in answers}

    return {
        "student": student,
        "weak": weak,
        "objective": obj,
        "subjective": sub,
        "answers": used_answers,
        "notes": notes,
    }


# ============ Word 生成 ============
from docx import Document
from docx.shared import Pt, RGBColor, Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.oxml import OxmlElement


def set_font(run, name="宋体", size=10.5, bold=False, color=None):
    run.font.name = name
    run._element.rPr.rFonts.set(qn("w:eastAsia"), name)
    run.font.size = Pt(size)
    run.font.bold = bold
    if color:
        run.font.color.rgb = color


def add_para(doc, text="", size=10.5, bold=False, align=None, space_after=4, name="宋体", color=None,
             space_before=0, line=None):
    p = doc.add_paragraph()
    if align is not None:
        p.alignment = align
    p.paragraph_format.space_after = Pt(space_after)
    p.paragraph_format.space_before = Pt(space_before)
    if line is not None:
        p.paragraph_format.line_spacing = line
    r = p.add_run(text)
    set_font(r, name=name, size=size, bold=bold, color=color)
    return p


CIRCS = "①②③④⑤⑥⑦⑧⑨⑩"

ANSWER_LINE_H = 22.0  # 答题横线行高


def format_stem(stem):
    """组合选择题的①②③④各自另起一行（题库里抽取时被空格连成一排，读起来糊）。

    规则：从题干中第一个圈号开始，每个圈号前断行；若上一段只有圈号或空白
    （如「①②」连写的组合项），则不断，避免把一个选项拆成两行。
    """
    if not stem:
        return stem
    first = next((i for i, ch in enumerate(stem) if ch in CIRCS), None)
    if first is None:
        return stem
    head = stem[:first].rstrip(" \t　")
    lines, buf = [], ""
    for ch in stem[first:]:
        if ch in CIRCS:
            prev = buf.rstrip(" \t　")
            # 上一段有实质内容（不是纯圈号/纯空白）才断行
            if prev and any(c not in CIRCS for c in prev):
                lines.append(prev)
                buf = ch
            else:
                buf = prev + ch
        else:
            buf += ch
    if buf.strip():
        lines.append(buf.rstrip(" \t　"))
    return head + "\n" + "\n".join(lines)


def pt_names(pids):
    """考点 id 列表 -> 中文名列表。"""
    global PID2NAME
    if PID2NAME is None:
        PID2NAME = load_pid2name()
    return [PID2NAME.get(p, p) for p in pids]


def _new_doc():
    doc = Document()
    # 模板默认是 1.15 倍行距 + 段后 10pt，会在每行每段间撑出大片空白；改回单倍、段后 0
    try:
        dd = doc.styles.element.find(qn("w:docDefaults"))
        sp = dd.find(qn("w:pPrDefault")).find(qn("w:pPr")).find(qn("w:spacing"))
        sp.set(qn("w:after"), "0")
        sp.set(qn("w:before"), "0")
        sp.set(qn("w:line"), "240")
        sp.set(qn("w:lineRule"), "auto")
    except Exception:
        pass
    for sec in doc.sections:
        sec.top_margin = Cm(1.8)
        sec.bottom_margin = Cm(1.8)
        sec.left_margin = Cm(2.0)
        sec.right_margin = Cm(2.0)
    return doc


def _render_header(doc, paper):
    s = paper["student"]
    add_para(doc, "高三政治个性化补弱练习卷", size=15, bold=True,
             align=WD_ALIGN_PARAGRAPH.CENTER, space_after=1, name="黑体", line=Pt(18))
    add_para(doc, f"姓名：{s['name']}　　班级：{s['class_name']}", size=10.5,
             align=WD_ALIGN_PARAGRAPH.CENTER, space_after=1, line=Pt(13))
    add_para(doc, "（本卷针对你反复失分的薄弱考点组题，共 10 道选择 + 1 道主观题）",
             size=9, align=WD_ALIGN_PARAGRAPH.CENTER, space_after=4,
             color=RGBColor(0x88, 0x88, 0x88), line=Pt(11))


def _render_questions(doc, paper, with_source=True, answer_space=0):
    """题目部分。with_source 控制是否印【来源】；answer_space>0 时主观题后留空行供书写。"""
    add_para(doc, "一、选择题（下列各题只有一个选项最符合题意）", size=12, bold=True, space_after=3, name="黑体", line=Pt(16))
    for i, q in enumerate(paper["objective"], 1):
        src = source_label(q)
        add_para(doc, f"{i}. {format_stem(q['stem'])}", size=10.5, space_after=0, line=Pt(12))
        opts = q.get("options", {})
        opt_line = "　".join(f"{k}. {v}" for k, v in opts.items() if k in ("A", "B", "C", "D"))
        add_para(doc, f"　　{opt_line}", size=10.5, space_after=0, line=Pt(12))
        if with_source and src:
            add_para(doc, f"　【来源】{src}", size=8.5, space_after=3,
                     color=RGBColor(0x88, 0x88, 0x88), line=Pt(11))

    add_para(doc, "二、非选择题", size=12, bold=True, space_after=3, name="黑体", line=Pt(16))
    if paper["subjective"]:
        sub = paper["subjective"]
        add_para(doc, f"11. {format_stem(sub['stem'])}", size=10.5, space_after=2, line=Pt(12))
        ssrc = source_label(sub)
        if with_source and ssrc:
            add_para(doc, f"　【来源】{ssrc}", size=8.5, space_after=3,
                     color=RGBColor(0x88, 0x88, 0x88), line=Pt(11))
        # 学生版：留书写空间（带横线的答题区）
        for _ in range(answer_space):
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = Pt(ANSWER_LINE_H)   # 固定行高，横线等距、不被撑开
            pPr = p._p.get_or_add_pPr()
            pBdr = OxmlElement("w:pBdr")
            bottom = OxmlElement("w:bottom")
            bottom.set(qn("w:val"), "single")
            bottom.set(qn("w:sz"), "4")
            bottom.set(qn("w:space"), "1")
            bottom.set(qn("w:color"), "BFBFBF")
            pBdr.append(bottom)
            pPr.append(pBdr)
    else:
        add_para(doc, "（暂无适配主观题）", size=10.5, space_after=6)


def render_paper_docx(paper, path):
    """详解版：题 + 原卷答案原文（另起一页）。"""
    doc = _new_doc()
    _render_header(doc, paper)
    _render_questions(doc, paper)

    # ===== 参考答案（另起一页，用段落属性而不是插入分页符，避免多出一整页空白）=====
    p_title = add_para(doc, "参考答案与解析", size=14, bold=True,
                       align=WD_ALIGN_PARAGRAPH.CENTER, space_after=4, name="黑体", line=Pt(17),
                       space_before=14)
    # 用上边框当分隔线，不插分页符：题目溢出几行也不会白白多出一整页
    _pPr = p_title._p.get_or_add_pPr()
    _bdr = OxmlElement("w:pBdr")
    _top = OxmlElement("w:top")
    _top.set(qn("w:val"), "single")
    _top.set(qn("w:sz"), "6")
    _top.set(qn("w:space"), "6")
    _top.set(qn("w:color"), "999999")
    _bdr.append(_top)
    _pPr.append(_bdr)
    p_title.paragraph_format.keep_with_next = True
    add_para(doc, f"姓名：{paper['student']['name']}", size=10.5,
             align=WD_ALIGN_PARAGRAPH.CENTER, space_after=6, line=Pt(13))

    add_para(doc, "一、选择题", size=12, bold=True, space_after=3, name="黑体", line=Pt(16))
    for i, q in enumerate(paper["objective"], 1):
        rec = paper["answers"].get(q["id"])
        pt = "、".join(pt_names(q.get("point_ids", [])))
        # 首行：题号 + 原卷答案原文的第一行
        lines = [ln for ln in (rec["text"].split("\n") if rec else []) if ln.strip()]
        head = lines[0] if lines else f"【答案】{q.get('answer', '')}"
        add_para(doc, f"{i}. {head}", size=10.5, bold=True, space_after=0, line=Pt(12))
        # 其余行：原卷解析/详解原文，逐行照排
        for ln in lines[1:]:
            add_para(doc, f"　　{ln}", size=9.5, space_after=0, line=Pt(11))
        # 出处与考点
        tail = f"　（考点：{pt}"
        if rec and rec.get("origin"):
            tail += f"｜原卷：{os.path.basename(rec['origin'])}"
        tail += "）"
        add_para(doc, tail, size=8.5, space_after=4, color=RGBColor(0x88, 0x88, 0x88), line=Pt(10))

    add_para(doc, "二、非选择题", size=12, bold=True, space_after=3, name="黑体", line=Pt(16))
    if paper["subjective"]:
        sub = paper["subjective"]
        rec = paper["answers"].get(sub["id"])
        lines = [ln for ln in (rec["text"].split("\n") if rec else []) if ln.strip()]
        head = lines[0] if lines else ""
        add_para(doc, f"11. {head}", size=10.5, bold=True, space_after=0, line=Pt(12))
        for ln in lines[1:]:
            add_para(doc, f"　　{ln}", size=9.5, space_after=0, line=Pt(11))
        pt = "、".join(pt_names(sub.get("point_ids", [])))
        tail = f"　（考点：{pt}"
        if rec and rec.get("origin"):
            tail += f"｜原卷：{os.path.basename(rec['origin'])}"
        tail += "）"
        add_para(doc, tail, size=8.5, space_after=4, color=RGBColor(0x88, 0x88, 0x88), line=Pt(10))

    doc.save(path)


def render_student_docx(paper, path, answer_lines=16):
    """学生版：纯试题、无答案，主观题后留横线答题区，直接打印给学做。"""
    doc = _new_doc()
    _render_header(doc, paper)
    _render_questions(doc, paper, with_source=True, answer_space=answer_lines)
    doc.save(path)


def main():
    bank = load_bank()
    answers = load_bank_answers()
    obj_by_point, sub_by_point = build_bank_index(bank, answers)
    students = load_students()

    os.makedirs(OUT_DIR, exist_ok=True)
    os.makedirs(STU_DIR, exist_ok=True)

    # 班级共性薄弱（兜底）
    class_fallback = {}
    for tag in set(s["class_tag"] for s in students):
        class_fallback[tag] = class_common_weak(students, tag)

    summary = []
    for stu in students:
        weak = weak_points_bx(stu)
        fb = class_fallback.get(stu["class_tag"], [])
        paper = build_paper(stu, weak, obj_by_point, sub_by_point, fb, answers)
        # 文件名
        fname = f"{stu['class_tag']}_{stu['name']}_补弱练习.docx"
        render_paper_docx(paper, os.path.join(OUT_DIR, fname))
        render_student_docx(paper, os.path.join(STU_DIR, fname))
        summary.append({
            "class": stu["class_tag"],
            "name": stu["name"],
            "weak_count": len(weak),
            "obj_count": len(paper["objective"]),
            "sub_count": 1 if paper["subjective"] else 0,
            "notes": paper["notes"],
        })

    # 写汇总
    json.dump(summary, open(os.path.join(OUT_DIR, "_组卷汇总.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    print(f"共生成 {len(summary)} 份试卷")
    # 统计异常
    zero_obj = [x for x in summary if x["obj_count"] < 10]
    no_sub = [x for x in summary if x["sub_count"] == 0]
    print(f"选择题不足10道: {len(zero_obj)} 人")
    for x in zero_obj:
        print(f"  {x['class']} {x['name']}: {x['obj_count']}道, notes={x['notes']}")
    print(f"无主观题: {len(no_sub)} 人")
    for x in no_sub:
        print(f"  {x['class']} {x['name']}: notes={x['notes']}")


if __name__ == "__main__":
    main()
