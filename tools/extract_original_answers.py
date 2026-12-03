#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
从原卷（模考卷 / 诊断答案 PDF）中原样抽取每道题的答案原文，产出缓存供组卷使用。

原则：只搬运原文，不改写、不概括、不压缩、不补写。
  - 选择题：原卷的【答案】+【解析】/【详解】整块原文。
  - 主观题：原卷的答案整块原文（含分点表述）。

输出：知识库/答案原文/answers.json
  { "<题目id>": {"no": 17, "text": "...", "origin": "原卷/...", "mode": "stamp|inline"} }

用法：
  python tools/extract_original_answers.py            # 全量抽取并写文件
  python tools/extract_original_answers.py --report   # 只报覆盖率与校验，不写文件
"""
import json
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BANK = os.path.join(BASE, "知识库", "question_bank.json")
OUT = os.path.join(BASE, "知识库", "答案原文", "answers.json")

# 诊断考试 -> 答案文件（相对 BASE）
EXAM_ANSWER_FILE = {
    "E2026G3-01": "数据/诊断/一段/高2024级第一次阶段性考试答案.pdf",
    "E2026G3-02": "数据/诊断/蓉城联考/蓉城联考答案.pdf",
    "E2026G3-00": "数据/诊断/零诊/零诊考试答案.pdf",
}

# 题号行首标记。
#   全角「．」「、」：后面跟数字也是题号（如「1．2026年上半年……」）
#   半角「.」：后面是数字则视为小数（如「12.5%」），不算题号
Q_START = re.compile(r"^\s*(\d{1,2})\s*(?:[．、]\s*|\.\s*(?!\d))")
# 行内「题号 + 【答案】」
Q_ANS_INLINE = re.compile(r"(\d{1,2})\s*[.．、]?\s*【答案】")
# 答案区起始标题
ANS_HEADING = re.compile(r"(参考答案|答案与解析|试题解析|答案及解析)")


# ---------------- 文本块读取 ----------------
def blocks_docx(path):
    """docx -> 段落文本列表。只取正文段落：答案详解都在段落里，表格是答案速查表，取了反而污染。"""
    from docx import Document
    d = Document(path)
    return [p.text.strip() for p in d.paragraphs if p.text and p.text.strip()]


def blocks_pdf(path):
    """pdf -> 按行切分的文本列表（仅适用于有文字层的 PDF）。"""
    from pypdf import PdfReader
    r = PdfReader(path)
    text = "\n".join((p.extract_text() or "") for p in r.pages)
    return [ln.strip() for ln in text.splitlines() if ln.strip()]


def read_blocks(path):
    if path.lower().endswith(".pdf"):
        return blocks_pdf(path)
    if path.lower().endswith(".docx"):
        return blocks_docx(path)
    return []


# ---------------- 两种解析模式 ----------------
def parse_stamp(blocks):
    """模式一：靠【答案】标记。

    适用于「答案跟在题后」或「答案区带【答案】」的卷。
    """
    result = {}
    pending_no = None
    cur_no = None
    buf = []

    def flush():
        nonlocal cur_no, buf
        if cur_no is not None and buf:
            text = "\n".join(buf).strip()
            if text and (cur_no not in result or len(text) > len(result[cur_no])):
                result[cur_no] = text
        cur_no, buf = None, []

    for b in blocks:
        m = Q_START.match(b)
        is_new_q = bool(m) and "【答案】" not in b[:20]
        if is_new_q:
            if cur_no is not None and buf and len(buf) > 1:
                flush()
            pending_no = int(m.group(1))

        if "【答案】" in b:
            if cur_no is not None and buf:
                flush()
            mi = Q_ANS_INLINE.search(b)
            if mi:
                cur_no = int(mi.group(1))
            elif pending_no is not None:
                cur_no = pending_no
            else:
                cur_no = None
            if cur_no is not None:
                buf = [b]
            continue

        if cur_no is not None and buf:
            buf.append(b)

    flush()
    return result


def parse_inline(blocks, start_idx=0):
    """模式二：答案直接写在题号行内，没有【答案】标记（如「1．D」「17. ①……」）。"""
    result = {}
    cur_no = None
    buf = []

    def flush():
        nonlocal cur_no, buf
        if cur_no is not None and buf:
            text = "\n".join(buf).strip()
            if text and (cur_no not in result or len(text) > len(result[cur_no])):
                result[cur_no] = text
        cur_no, buf = None, []

    for b in blocks[start_idx:]:
        m = Q_START.match(b)
        if m:
            flush()
            cur_no = int(m.group(1))
            buf = [b]
        elif cur_no is not None:
            buf.append(b)
    flush()
    return result


def find_answer_anchor(blocks):
    """找答案区起始下标；找不到返回 None。"""
    for i, b in enumerate(blocks):
        if ANS_HEADING.search(b) and len(b) < 40:
            return i
    return None


def extract_from_file(path):
    """对一个文件抽取答案，返回 {题号: (原文, 模式)}。

    有【答案】标记的卷：只用标记解析，标记覆盖不到的题号再从答案区锚点补。
    没有标记的卷：从答案区锚点起按「题号 + 答案内容」整段解析；
                 找不到锚点时，仅当文件名本身是答案/解析卷才从文件头解析。
    """
    blocks = read_blocks(path)
    has_stamp = any("【答案】" in b for b in blocks)
    name = os.path.basename(path)
    is_answer_file = any(k in name for k in ("答案", "解析", "详解"))
    anchor = find_answer_anchor(blocks)

    out = {}

    if has_stamp:
        for no, text in parse_stamp(blocks).items():
            out[no] = (text, "stamp")
        # 标记漏掉的题号（如主观题只给答案不给【答案】字样）从锚点补
        if anchor is not None and anchor > 0:
            for no, text in parse_inline(blocks, anchor).items():
                out.setdefault(no, (text, "inline"))
        elif anchor == 0 or is_answer_file:
            # 整份就是答案卷：允许从文件头补，仍以标记结果优先
            for no, text in parse_inline(blocks, 0).items():
                out.setdefault(no, (text, "inline"))
        return out

    # 无【答案】标记
    if anchor is not None:
        start = anchor
    elif is_answer_file:
        start = 0
    else:
        return out  # 纯试题卷且无答案区，放弃
    for no, text in parse_inline(blocks, start).items():
        out[no] = (text, "inline")
    return out


# ---------------- 原卷选择 ----------------
def candidates_for(source_file):
    """给定 source_file，返回优先尝试的文件（解析/答案配套件在前）。"""
    if not source_file:
        return []
    p = os.path.join(BASE, "知识库", "模考", source_file)
    if not os.path.exists(p):
        p = os.path.join(BASE, "知识库", source_file)
    if not os.path.exists(p):
        return []
    stem, ext = os.path.splitext(p)
    out = []
    for suffix in ("_解析", "_答案", "_详解"):
        cand = stem + suffix + ext
        if os.path.exists(cand):
            out.append(cand)
    out.append(p)
    return out


def extract_for_source(source, source_file):
    if not source_file and source in EXAM_ANSWER_FILE:
        p = os.path.join(BASE, EXAM_ANSWER_FILE[source])
        if os.path.exists(p):
            return extract_from_file(p), EXAM_ANSWER_FILE[source]
        return {}, ""

    merged = {}
    used = ""
    for cand in candidates_for(source_file):
        try:
            got = extract_from_file(cand)
        except Exception as e:
            print(f"  [跳过] {os.path.basename(cand)}: {e}", file=sys.stderr)
            continue
        for no, (text, mode) in got.items():
            if no not in merged or len(text) > len(merged[no][0]):
                merged[no] = (text, mode)
                used = used or os.path.relpath(cand, BASE)
    return merged, used


def question_no(qid):
    m = re.search(r"-Q(\d+)$", qid)
    return int(m.group(1)) if m else None


def strip_leading_no(text):
    """去掉答案文本开头的题号标记（「17.」「17．」），只留内容。"""
    return Q_START.sub("", text, count=1).strip()


# 下一行以这些标记开头 -> 视为新条目，不并入上一行
NEW_ITEM = re.compile(
    r"^\s*(?:[①②③④⑤⑥⑦⑧⑨⑩]|【|（\d+）|\(\d+\)|第[一二三四五六]步|A[.．]|B[.．]|C[.．]|D[.．]|\d{1,2}\s*[.．、])"
)


def tidy_pdf_text(text):
    """PDF 抽取的答案按版面折行，需把被折断的句子接回去。

    只对 PDF 来源使用：docx 的段落是真实段落，不能合并。
    """
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    if not lines:
        return text
    out = [lines[0]]
    for ln in lines[1:]:
        if NEW_ITEM.match(ln):
            out.append(ln)
        else:
            out[-1] = out[-1] + ln  # 直接接续，中文无需空格
    return "\n".join(out)


def main():
    report_only = "--report" in sys.argv
    bank = json.load(open(BANK, encoding="utf-8"))["questions"]

    by_source = {}
    for q in bank:
        if not q.get("point_ids"):
            continue
        key = (q.get("source", ""), q.get("source_file", ""))
        by_source.setdefault(key, []).append(q)

    answers = {}
    stat = {"total": 0, "hit": 0, "miss": 0}
    miss_list = []
    src_stat = []

    for (source, source_file), qs in sorted(by_source.items(), key=lambda x: x[0][0]):
        got, used = extract_for_source(source, source_file)
        hit = 0
        for q in qs:
            stat["total"] += 1
            no = question_no(q["id"])
            if no is not None and no in got:
                text, mode = got[no]
                text = strip_leading_no(text)
                if used.lower().endswith(".pdf"):
                    text = tidy_pdf_text(text)
                answers[q["id"]] = {"no": no, "text": text, "origin": used, "mode": mode}
                stat["hit"] += 1
                hit += 1
            else:
                stat["miss"] += 1
                miss_list.append((q["id"], source, source_file))
        label = (source.split("｜")[0] if "｜" in source else source) or "(无source)"
        src_stat.append((label, len(qs), hit))

    print(f"题库题数(挂考点): {stat['total']}  命中原卷答案: {stat['hit']}  缺失: {stat['miss']}")
    print()
    print("按来源：")
    for label, n, h in src_stat:
        flag = "" if h == n else f"  ← 缺 {n-h}"
        print(f"  {label:<14} {h}/{n}{flag}")

    if stat["miss"]:
        print()
        print("缺失明细：")
        for qid, source, sf in miss_list:
            print(f"  {qid}  src={source.split('｜')[0] if '｜' in source else source}  file={sf or '(空)'}")

    # 一致性校验：原卷答案字母 vs 题库 answer
    print()
    print("客观题答案一致性校验：")
    bad, noletter = 0, 0
    for q in bank:
        if q.get("type") != "单选" or q.get("answer") not in ("A", "B", "C", "D"):
            continue
        rec = answers.get(q["id"])
        if not rec:
            continue
        m = re.search(r"【答案】\s*([ABCD])", rec["text"]) or re.match(r"^([ABCD])\b", rec["text"])
        if not m:
            noletter += 1
            continue
        if m.group(1) != q["answer"]:
            bad += 1
            if bad <= 20:
                print(f"  不一致 {q['id']}: 题库={q['answer']} 原卷={m.group(1)}")
    print(f"  不一致：{bad} 条；未能从原文提取到字母：{noletter} 条")

    if report_only:
        print("\n（--report 模式，未写文件）")
        return

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(answers, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"\n已写入 {os.path.relpath(OUT, BASE)}（{len(answers)} 条）")


if __name__ == "__main__":
    main()
