#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""个性化补弱组卷（skill 版，参数化）。

按每个学生的薄弱知识点（必修1-4），从题库抽 10 道选择 + 1 道主观，
生成两份 Word：学生卷（纯试题，打印下发）+ 答案卷（纯参考答案，教师批改）。

数据来源：
  - 薄弱考点：学生画像层 classes/<班>/<姓名>/profile.json 的 points（跨考累积层）
  - 题目：知识库/question_bank.json
  - 答案：知识库/答案原文/answers.json（由 extract_original_answers.py 抽取）

口径（详见 references/paper-building.md）：
  - 只出必修 1-4（B1/B2/B3/B4）
  - 薄弱考点优先级：反复未过关(≥2) > 单次未过关 > 班级共性兜底
  - 选择题只取 answer ∈ {A,B,C,D}；主观题排除开放题（短评/提纲等），评析题保留
  - 答案一律印原卷原文，不改写、不压缩；原卷无答案的题不进卷
  - 不印分值；题干 ①②③④ 各自另起一行

用法：
  python3 scripts/build_personal_papers.py --store <学生画像目录> --kb <知识库目录>
  python3 scripts/build_personal_papers.py --store ... --kb ... --out <组卷输出根> --seed 20261129
"""
import argparse
import glob
import json
import math
import os
import random
import re
from collections import Counter, defaultdict
from pathlib import Path

from docx import Document
from docx.shared import Pt, RGBColor, Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.section import WD_SECTION, WD_ORIENT
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

BXS = ("B1", "B2", "B3", "B4")  # 只出必修

# 开放类主观题设问关键词：这类题答案主观、无统一采分点，不适合做补弱练习
OPEN_SUB_PAT = re.compile(
    r"(短评|短文|发言提纲|提纲|发言稿|演讲稿|解说词|倡议书|建议书|写一篇|撰写一篇|拟定|拟一份|小论文|论述文|开放性试题)"
)
# 注意：评析/评述/批驳类是常规题，不在排除范围（老师拍板口径）

CIRCS = "①②③④⑤⑥⑦⑧⑨⑩"

# ---- 版面参数（2026-11-30 改为 A3 横向双栏，行距放宽）----
# 学生卷按「一张 A3 双面印、对折成 A4 册子」的常规卷子印法排版：
# 标题栏单栏跨整幅，题目走两栏；正文 11.5pt / 固定行距 18pt（原 10.5pt / 12pt），
# 答题横线 27pt（原 22pt，约 9.5mm 一行，够高中生写字）。
BODY_FONT = 11.5        # 正文（题干、选项、主观题材料）字号
BODY_LINE = 18.0        # 正文固定行距
SRC_FONT = 9.5          # 【来源】小字
SRC_LINE = 13.0
HEAD_FONT = 13.0        # 「一、选择题」这类大题标题
HEAD_LINE = 20.0
ANSWER_LINE_H = 27.0    # 答题横线行高
COL_GAP_CM = 0.9        # 两栏间距
COL_H_PT = 774.0        # A3 横向四边 1.2/1.5cm 后的每栏净高

# 路径在 main 里从参数赋值（模块级函数引用这些全局）
STORE = None
BANK = None
BANK_ANSWERS = None
KT = None
ANS_DIR = None
STU_DIR = None
META_DIR = None
EXAM_NAMES = {}   # exam_id -> 可读名称，从 <store>/exams.json 读
PID2NAME = None


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description="个性化补弱组卷")
    ap.add_argument("--store", required=True, help="学生画像层目录（数据/学生画像）")
    ap.add_argument("--kb", required=True, help="知识库目录（含 question_bank.json / knowledge_tree.json）")
    ap.add_argument("--out", default=None,
                    help="组卷输出根（默认 <工作区根>/组卷，即 store 上两级下的 组卷/）")
    ap.add_argument("--seed", type=int, default=20261129, help="随机种子（保证可复现）")
    return ap.parse_args(argv)


def load_exam_names(store):
    """从 <store>/exams.json 读 exam_id -> name。文件不存在返回 {}。"""
    p = Path(store) / "exams.json"
    if not p.exists():
        return {}
    try:
        d = json.load(open(p, encoding="utf-8"))
    except Exception:
        return {}
    m = {}
    for e in d.get("exams", []):
        eid = e.get("exam_id")
        if eid and eid not in m:
            m[eid] = e.get("name", eid)
    return m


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


def load_bank():
    d = json.load(open(BANK, encoding="utf-8"))
    return d["questions"]


def load_bank_answers():
    """原卷答案原文缓存：{题目id: {no, text, origin, mode}}。缺文件时报错并提示。"""
    if not os.path.exists(BANK_ANSWERS):
        raise SystemExit(
            f"缺少答案原文缓存：{BANK_ANSWERS}\n"
            f"请先运行：python3 scripts/extract_original_answers.py --kb <知识库目录>"
        )
    return json.load(open(BANK_ANSWERS, encoding="utf-8"))


def is_bx(q):
    """题目是否涉及必修 1-4（任一考点属于 B1-B4）"""
    return any(p and p[:2] in BXS for p in q.get("point_ids", []))


def source_label(q):
    """把题目 source 字段转成可读来源标注。

    - 模考题：source 形如 "MK2503｜2025｜四川绵阳市…政治试卷"，取第三段卷名。
    - 诊断题：source 是 exam_id（如 E2026G3-01），映射到 EXAM_NAMES。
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
    if src in EXAM_NAMES:
        return EXAM_NAMES[src]
    return src


def is_open_sub(q):
    """判断主观题是否为开放/提纲类（短评、短文、发言提纲、解说词等），这类题排除。"""
    stem = q.get("stem", "") or ""
    return bool(OPEN_SUB_PAT.search(stem))


def build_bank_index(bank, answers):
    """构建考点 -> 题目的索引。只有「原卷有答案原文」的题才进索引。"""
    obj_by_point = defaultdict(list)
    sub_by_point = defaultdict(list)

    for q in bank:
        if not is_bx(q):
            continue
        if q["id"] not in answers:
            continue  # 原卷无答案，不进卷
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
    students.sort(key=lambda s: (s["class_tag"], s["name"]))
    return students


def point_level(pid, v):
    history = v.get("history", [])
    fail_times = [h for h in history if h.get("level", 1) < 2]
    cur = v.get("current", {})
    return {
        "pid": pid,
        "name": v.get("point_name", pid),
        "book": v.get("book", ""),
        "repeated_fail": len(fail_times),
        "current_rate": cur.get("avg_rate", 0),
        "current_level": cur.get("level", 1),
        "tested_count": cur.get("tested_count", 0),
    }


def weak_points_bx(student):
    """提取该生的必修薄弱考点，按优先级排序返回。"""
    weak = []
    for pid, v in student["points"].items():
        if pid[:2] not in BXS:
            continue
        pl = point_level(pid, v)
        if pl["repeated_fail"] >= 2 or pl["current_level"] < 2:
            weak.append(pl)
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


def pick_objective(obj_by_point, weak_pids, rng, n=10, used_ids=None):
    """从薄弱考点抽 n 道单选题。优先覆盖更多考点，不足则按考点顺序循环补抽。"""
    used_ids = used_ids or set()
    picked = []
    for pid in weak_pids:
        if len(picked) >= n:
            break
        cands = [q for q in obj_by_point.get(pid, []) if q["id"] not in used_ids]
        if not cands:
            continue
        q = rng.choice(cands)
        picked.append(q)
        used_ids.add(q["id"])
    if len(picked) < n:
        idx = 0
        while len(picked) < n:
            pid = weak_pids[idx % len(weak_pids)]
            cands = [q for q in obj_by_point.get(pid, []) if q["id"] not in used_ids]
            if cands:
                q = rng.choice(cands)
                picked.append(q)
                used_ids.add(q["id"])
            idx += 1
            if idx > len(weak_pids) * 5 and not any(
                q for pid in weak_pids for q in obj_by_point.get(pid, []) if q["id"] not in used_ids
            ):
                break
    return picked


def pick_subjective(sub_by_point, weak_pids, rng, used_ids=None):
    """从薄弱考点抽 1 道主观题（取第一个有主观题的考点）。"""
    used_ids = used_ids or set()
    for pid in weak_pids:
        cands = [q for q in sub_by_point.get(pid, []) if q["id"] not in used_ids]
        if cands:
            return rng.choice(cands)
    return None


def build_paper(student, weak, obj_by_point, sub_by_point, fallback_weak, answers, rng):
    """为一个学生组装一份卷。"""
    notes = []
    weak_pids = [w["pid"] for w in weak]

    if len(weak_pids) < 3:
        for fw in fallback_weak:
            if fw["pid"] not in weak_pids:
                weak_pids.append(fw["pid"])
            if len(weak_pids) >= 5:
                break
        notes.append("薄弱考点不足，已用班级共性薄弱考点补足")

    used_ids = set()
    obj = pick_objective(obj_by_point, weak_pids, rng, n=10, used_ids=used_ids)
    sub = pick_subjective(sub_by_point, weak_pids, rng, used_ids=used_ids)

    for w in weak[:10]:
        pid = w["pid"]
        has_obj = bool(obj_by_point.get(pid))
        has_sub = bool(sub_by_point.get(pid))
        if not has_obj and not has_sub:
            notes.append(f"考点「{w['name']}」题库暂无可用题，未覆盖")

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


def format_stem(stem):
    """组合选择题的①②③④各自另起一行。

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


# ===== 主观题题干断行 =====
# 题库抽取时把原卷的段落结构全压平了（主观题几乎无一含换行），材料、小问、
# 设问挤成一整段。这里按「原卷本来就有分行」的位置还原，不做任何改写。
SENT_END = "。！？；」』】…）).!?"
_QUOTE_END = "”’\"'"          # 引号：只有前面也是句末时才算收尾（「…方式。”」），
                              # 否则「分析“沙盒监管”」这种句中引号会被误当断点

_MATERIAL_RE = re.compile(r"材料[一二三四五六七八九十](?![一二三四五六七八九十])")
_SUBQ_RE = re.compile(r"[（(]\s*[1-9]\s*[)）]")
_FENCE_RE = re.compile(r"【[^】]{1,12}】")
# 引导语五种变体：完成下列要求/完成下列问题/回答问题/回答下列问题/按要求作答（可带分值括号）
_LEAD_RE = re.compile(
    r"阅读材料[，,]?\s*"
    r"(?:完成下列要求|完成下列问题|完成要求|回答问题|回答下列问题|按要求作答|根据要求作答)"
    r"[。.：:]?\s*(?:[（(][^）)]{1,10}[）)])?"
)
_SCORE_RE = re.compile(r"[（(]\s*(?:共\s*)?\d{1,2}\s*分\s*[）)]")
# 设问起头（无分值标注或分值紧贴句尾的题靠这个定位设问）
_ASK_RE = re.compile(
    r"结合材料|结合上述材料|综合所学|综合运用|运用所学|"
    r"运用(?:《|“|相关)|假如你是|请你|请围绕|请运用|"
    r"有观点认为|有人认为|有人主张"
)


def _prev_sig(s, i):
    """i 之前最近的非空白字符（换行视同空白）；返回 (字符, 下标)，无则 ('', -1)。"""
    j = i - 1
    while j >= 0 and s[j] in " \t\xa0　\n":
        j -= 1
    return (s[j], j) if j >= 0 else ("", -1)


def _is_sent_end(s, i):
    """下标 i 处是否句末（可在此后断行）。引号需前面也是句末才算收尾。"""
    if i < 0 or i >= len(s):
        return False
    c = s[i]
    if c in SENT_END:
        return True
    if c in _QUOTE_END:
        _, j = _prev_sig(s, i)
        return j >= 0 and s[j] in "。！？；.!?"
    return False


def format_sub_stem(stem):
    """主观题题干断行：材料一/二、小问（1）（2）、【提示】、引导语、末段设问各自另起一行。

    只在原卷本来分段处断，判断依据是「锚点前一个非空白字符是句末标点」，
    这样「结合材料一」「根据材料二」这类句中引用不会被误断。
    """
    if not stem:
        return stem
    s = format_stem(stem)          # 先还原 ①②③ 论断的分行
    cuts = set()

    # 1) 材料一/二/三、【新闻背景】、【案情】、（1）（2）小问 —— 前面是句末才断
    for rx in (_MATERIAL_RE, _FENCE_RE, _SUBQ_RE):
        for m in rx.finditer(s):
            ch, j = _prev_sig(s, m.start())
            if ch == "" or _is_sent_end(s, j):
                cuts.add(m.start())

    # 2) 「阅读材料，完成下列要求。（N分）」之后另起一行
    m = _LEAD_RE.search(s)
    if m and m.end() < len(s) and s[m.end():].strip():
        cuts.add(m.end())

    # 3) 末段设问独立成行：从最后一个分值括号向前，找第一个「间距 >8 字」的句末标点
    #    （跳过紧贴分值的设问句尾，避免把「（10分）」单独拆到下一行）
    last = None
    for m in _SCORE_RE.finditer(s):
        last = m
    if last:
        for idx in reversed([i for i in range(last.start()) if _is_sent_end(s, i)]):
            if 8 < last.start() - idx <= 80:
                cuts.add(idx + 1)
                break

    # 4) 无分值标注的题：设问以「结合材料」「有观点认为」起头时，从这里断
    subq_ends = [m.end() for m in _SUBQ_RE.finditer(s)]
    for m in _ASK_RE.finditer(s):
        ch, j = _prev_sig(s, m.start())
        if ch == "" or _is_sent_end(s, j):
            # 「（1）结合材料…」：小问号已被第 1 步断到行首，这里不再重复断，
            # 否则「（1）」会孤零零占一行
            if any(0 <= m.start() - e <= 3 and not s[e:m.start()].strip() for e in subq_ends):
                continue
            cuts.add(m.start())

    out = s
    for i in sorted(cuts, reverse=True):
        if 0 < i < len(out) and out[i - 1] != "\n":
            out = out[:i] + "\n" + out[i:]

    lines = [ln.strip(" \t\xa0　") for ln in out.split("\n")]
    lines = [ln for ln in lines if ln]

    # 5) 兜底：最后一行仍很长（设问没有任何标记、与材料黏在一起），在倒数第二个
    #    句号后断开；断出的后半段须含设问用语，避免把材料正文切成两半
    if lines and len(lines[-1]) > 180:
        tail = lines[-1]
        ends = [i for i, c in enumerate(tail) if c in "。？！"]
        if len(ends) >= 2:
            cut = ends[-2] + 1
            ask_tail = tail[cut:]
            if len(ask_tail) <= 160 and re.search(
                    r"运用|结合|分析|说明|阐述|评析|指出|谈谈|概括|如何|为什么|意义|理由|措施", ask_tail):
                lines = lines[:-1] + [tail[:cut], ask_tail.strip(" \t\xa0　")]
    return "\n".join(lines)


def pt_names(pids):
    global PID2NAME
    if PID2NAME is None:
        PID2NAME = load_pid2name()
    return [PID2NAME.get(p, p) for p in pids]


def _fix_doc_defaults(doc):
    """模板默认 1.15 倍行距 + 段后 10pt，会在每行每段间撑出大片空白；改回单倍、段后 0。"""
    try:
        dd = doc.styles.element.find(qn("w:docDefaults"))
        sp = dd.find(qn("w:pPrDefault")).find(qn("w:pPr")).find(qn("w:spacing"))
        sp.set(qn("w:after"), "0")
        sp.set(qn("w:before"), "0")
        sp.set(qn("w:line"), "240")
        sp.set(qn("w:lineRule"), "auto")
    except Exception:
        pass


def _new_doc():
    """A4 纵向（答案卷用）。python-docx 默认模板是 Letter，这里钉死 A4。"""
    doc = Document()
    _fix_doc_defaults(doc)
    for sec in doc.sections:
        sec.orientation = WD_ORIENT.PORTRAIT
        sec.page_width = Cm(21.0)
        sec.page_height = Cm(29.7)
        sec.top_margin = Cm(1.8)
        sec.bottom_margin = Cm(1.8)
        sec.left_margin = Cm(2.0)
        sec.right_margin = Cm(2.0)
    return doc


def _set_page_a3(sec):
    """A3 横向：42 × 29.7cm，四边 1.5/1.2cm，打印机都吃得下。"""
    sec.orientation = WD_ORIENT.LANDSCAPE
    sec.page_width = Cm(42.0)
    sec.page_height = Cm(29.7)
    sec.top_margin = Cm(1.2)
    sec.bottom_margin = Cm(1.2)
    sec.left_margin = Cm(1.5)
    sec.right_margin = Cm(1.5)
    sec.header_distance = Cm(0.6)
    sec.footer_distance = Cm(0.6)


def _set_columns(sec, num=2, gap_cm=COL_GAP_CM):
    """给某一节设分栏。w:cols 必须排在 w:docGrid 之前，否则 Word/WPS 报格式错误。"""
    sectPr = sec._sectPr
    cols = sectPr.find(qn("w:cols"))
    if cols is None:
        cols = OxmlElement("w:cols")
        docGrid = sectPr.find(qn("w:docGrid"))
        if docGrid is not None:
            docGrid.addprevious(cols)
        else:
            sectPr.append(cols)
    cols.set(qn("w:num"), str(num))
    cols.set(qn("w:space"), str(int(round(gap_cm * 567))))   # 1cm = 567 twips
    cols.set(qn("w:equalWidth"), "1")


def _new_doc_a3():
    """A3 横向两栏（学生卷用）。返回时只有单栏的标题节，题目节由 _start_question_section 接。"""
    doc = Document()
    _fix_doc_defaults(doc)
    _set_page_a3(doc.sections[0])
    return doc


def _start_question_section(doc):
    """标题之后接一节连续分节符，题目从这里起走两栏。"""
    n_before = len(doc.paragraphs)
    sec = doc.add_section(WD_SECTION.CONTINUOUS)
    _set_page_a3(sec)          # add_section 会继承上一节属性，这里再钉一遍防遗漏
    _set_columns(sec, 2)
    # 承载分节符的是个空段，会白占一整行；压到 2pt，标题与正文之间不留空档
    if len(doc.paragraphs) > n_before:
        brk = doc.paragraphs[-1]
        if not brk.text.strip():
            brk.paragraph_format.space_before = Pt(0)
            brk.paragraph_format.space_after = Pt(0)
            brk.paragraph_format.line_spacing = Pt(2)
    return sec


def _add_footer(sec, text_before, text_after=""):
    """页脚：班级 姓名 + 第 X 页，78 份卷子摞一起时好认领、好排序。"""
    sec.footer.is_linked_to_previous = False
    p = sec.footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run(text_before)
    set_font(r, name="宋体", size=8.5, color=RGBColor(0x80, 0x80, 0x80))
    fld = OxmlElement("w:fldSimple")
    fld.set(qn("w:instr"), " PAGE ")
    inner = OxmlElement("w:r")
    rPr = OxmlElement("w:rPr")
    sz = OxmlElement("w:sz")
    sz.set(qn("w:val"), "17")           # 8.5pt = 17 half-points
    rPr.append(sz)
    color = OxmlElement("w:color")
    color.set(qn("w:val"), "808080")
    rPr.append(color)
    inner.append(rPr)
    t = OxmlElement("w:t")
    t.text = "1"
    inner.append(t)
    fld.append(inner)
    p._p.append(fld)
    if text_after:
        r2 = p.add_run(text_after)
        set_font(r2, name="宋体", size=8.5, color=RGBColor(0x80, 0x80, 0x80))


def _est_text_lines(text, font_size=BODY_FONT, width_pt=540.0):
    """粗估一段文本在栏宽内的折行数（全角按 1em、半角按 0.5em 计）。"""
    total = 0
    for seg in text.split("\n"):
        wsum = sum(font_size if ord(c) > 127 else font_size * 0.5 for c in seg)
        total += max(1, math.ceil(wsum / width_pt - 1e-6))
    return total


def fit_answer_lines(stem_text, has_source=True, want=16, budget=COL_H_PT - 24):
    """按题干长度定答题行数，保证「题干+答题区」完整落在一栏内。

    材料长的主观题，题干自己就吃掉半栏，硬留 16 行会把答题区撕到下一栏；
    这里退到最少 10 行，宁可少几行也不让横线被分栏切断。
    """
    used = _est_text_lines(stem_text) * BODY_LINE + 4
    if has_source:
        used += SRC_LINE + 6
    fit = int((budget - used - 10) // ANSWER_LINE_H)
    return max(10, min(want, fit))


def _render_header(doc, paper):
    s = paper["student"]
    add_para(doc, "高三政治个性化补弱练习卷", size=18, bold=True,
             align=WD_ALIGN_PARAGRAPH.CENTER, space_after=2, name="黑体", line=Pt(24))
    add_para(doc, f"姓名：{s['name']}　　班级：{s['class_name']}", size=11,
             align=WD_ALIGN_PARAGRAPH.CENTER, space_after=1, line=Pt(16))
    add_para(doc, "（本卷针对你反复失分的薄弱考点组题，共 10 道选择 + 1 道主观题）",
             size=9.5, align=WD_ALIGN_PARAGRAPH.CENTER, space_after=6,
             color=RGBColor(0x88, 0x88, 0x88), line=Pt(13))


def _render_questions(doc, paper, with_source=True, answer_space=0):
    """题目部分。with_source 控制是否印【来源】；answer_space>0 时主观题后留空行供书写。"""
    h = add_para(doc, "一、选择题（下列各题只有一个选项最符合题意）", size=HEAD_FONT, bold=True,
                 space_after=4, name="黑体", line=Pt(HEAD_LINE))
    h.paragraph_format.keep_with_next = True
    for i, q in enumerate(paper["objective"], 1):
        src = source_label(q)
        # 题干、选项、来源连成一块，避免一道题被分栏切成两半
        p = add_para(doc, f"{i}. {format_stem(q['stem'])}", size=BODY_FONT, space_after=0,
                     line=Pt(BODY_LINE))
        p.paragraph_format.keep_with_next = True
        opts = q.get("options", {})
        opt_line = "　".join(f"{k}. {v}" for k, v in opts.items() if k in ("A", "B", "C", "D"))
        p = add_para(doc, f"　　{opt_line}", size=BODY_FONT, space_after=0, line=Pt(BODY_LINE))
        p.paragraph_format.keep_with_next = bool(with_source and src)
        if with_source and src:
            add_para(doc, f"　【来源】{src}", size=SRC_FONT, space_after=8,
                     color=RGBColor(0x88, 0x88, 0x88), line=Pt(SRC_LINE))

    h = add_para(doc, "二、非选择题", size=HEAD_FONT, bold=True, space_after=4, name="黑体",
                 line=Pt(HEAD_LINE))
    h.paragraph_format.keep_with_next = True
    if paper["subjective"]:
        sub = paper["subjective"]
        stem_txt = f"11. {format_sub_stem(sub['stem'])}"
        p = add_para(doc, stem_txt, size=BODY_FONT, space_after=4, line=Pt(BODY_LINE))
        p.paragraph_format.keep_with_next = True
        ssrc = source_label(sub)
        has_src = bool(with_source and ssrc)
        if has_src:
            p = add_para(doc, f"　【来源】{ssrc}", size=SRC_FONT, space_after=6,
                         color=RGBColor(0x88, 0x88, 0x88), line=Pt(SRC_LINE))
            p.paragraph_format.keep_with_next = answer_space > 0
        n_lines = fit_answer_lines(stem_txt, has_src, want=answer_space) if answer_space else 0
        # 学生版：留书写空间（带横线的答题区）。整块 keep_with_next，
        # 排不下时整体挪到下一栏/下一面，不让答题区被切开。
        for k in range(n_lines):
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = Pt(ANSWER_LINE_H)   # 固定行高，横线等距、不被撑开
            if k < n_lines - 1:
                p.paragraph_format.keep_with_next = True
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
        add_para(doc, "（暂无适配主观题）", size=BODY_FONT, space_after=6)


def render_answer_docx(paper, path):
    """答案卷：只印原卷答案原文，不含题目。"""
    doc = _new_doc()
    s = paper["student"]
    add_para(doc, "高三政治个性化补弱练习·参考答案与解析", size=14, bold=True,
             align=WD_ALIGN_PARAGRAPH.CENTER, space_after=2, name="黑体", line=Pt(18))
    add_para(doc, f"{s['class_name']}　{s['name']}", size=10.5,
             align=WD_ALIGN_PARAGRAPH.CENTER, space_after=1, line=Pt(13))
    add_para(doc, f"（对应学生卷：{s['class_tag']}_{s['name']}_补弱练习.docx）", size=8.5,
             align=WD_ALIGN_PARAGRAPH.CENTER, space_after=8,
             color=RGBColor(0x88, 0x88, 0x88), line=Pt(11))

    add_para(doc, "一、选择题", size=12, bold=True, space_after=3, name="黑体", line=Pt(16))
    for i, q in enumerate(paper["objective"], 1):
        rec = paper["answers"].get(q["id"])
        pt = "、".join(pt_names(q.get("point_ids", [])))
        lines = [ln for ln in (rec["text"].split("\n") if rec else []) if ln.strip()]
        head = lines[0] if lines else f"【答案】{q.get('answer', '')}"
        add_para(doc, f"{i}. {head}", size=10.5, bold=True, space_after=0, line=Pt(12))
        for ln in lines[1:]:
            add_para(doc, f"　　{ln}", size=9.5, space_after=0, line=Pt(11))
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
    """学生版：A3 横向双栏、纯试题，主观题后留横线答题区，一张纸双面印、对折即卷。"""
    doc = _new_doc_a3()
    _render_header(doc, paper)          # 标题栏：单栏跨整幅
    _start_question_section(doc)        # 此后题目走两栏
    _render_questions(doc, paper, with_source=True, answer_space=answer_lines)
    s = paper["student"]
    _add_footer(doc.sections[0],
                f"{s['class_name']}　{s['name']}　个性化补弱练习　·　第 ",
                " 页")
    doc.save(path)


def main():
    global STORE, BANK, BANK_ANSWERS, KT, ANS_DIR, STU_DIR, META_DIR, EXAM_NAMES
    args = parse_args()

    store = Path(args.store).expanduser().resolve()
    kb = Path(args.kb).expanduser().resolve()
    if args.out:
        out_root = Path(args.out).expanduser().resolve()
    else:
        # 默认 <工作区根>/组卷：store 在 <根>/数据/学生画像，故 <根> = store.parent.parent
        out_root = store.parent.parent / "组卷"

    STORE = str(store)
    BANK = str(kb / "question_bank.json")
    BANK_ANSWERS = str(kb / "答案原文" / "answers.json")
    KT = str(kb / "knowledge_tree.json")
    ANS_DIR = str(out_root / "答案")
    STU_DIR = str(out_root / "学生卷")
    META_DIR = str(out_root)
    EXAM_NAMES = load_exam_names(store)

    rng = random.Random(args.seed)

    bank = load_bank()
    answers = load_bank_answers()
    obj_by_point, sub_by_point = build_bank_index(bank, answers)
    students = load_students()

    os.makedirs(ANS_DIR, exist_ok=True)
    os.makedirs(STU_DIR, exist_ok=True)

    class_fallback = {}
    for tag in set(s["class_tag"] for s in students):
        class_fallback[tag] = class_common_weak(students, tag)

    summary = []
    for stu in students:
        weak = weak_points_bx(stu)
        fb = class_fallback.get(stu["class_tag"], [])
        paper = build_paper(stu, weak, obj_by_point, sub_by_point, fb, answers, rng)
        stem = f"{stu['class_tag']}_{stu['name']}_补弱练习"
        render_student_docx(paper, os.path.join(STU_DIR, f"{stem}.docx"))
        render_answer_docx(paper, os.path.join(ANS_DIR, f"{stem}_答案.docx"))
        summary.append({
            "class": stu["class_tag"],
            "name": stu["name"],
            "weak_count": len(weak),
            "obj_count": len(paper["objective"]),
            "sub_count": 1 if paper["subjective"] else 0,
            "notes": paper["notes"],
        })

    json.dump(summary, open(os.path.join(META_DIR, "_组卷汇总.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    print(f"共生成 {len(summary)} 份试卷（学生卷 → {STU_DIR}；答案卷 → {ANS_DIR}）")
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
