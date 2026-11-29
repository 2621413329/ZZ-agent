#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从原卷抽取每道题的答案原文（skill 版，参数化）。

原则：只搬运原文，不改写、不概括、不压缩、不补写。
  - 选择题：原卷的【答案】+【解析】/【详解】整块原文。
  - 主观题：原卷的答案整块原文（含分点表述）。

输出：知识库/答案原文/answers.json
  { "<题目id>": {"no": 17, "text": "...", "origin": "原卷绝对路径", "mode": "stamp|inline"} }

两种解析模式：
  stamp  —— 答案带【答案】标记的卷（多为 _解析.docx）
  inline —— 答案直接写在题号行内、无标记（如「1．D」「17. ①……」）

诊断题（source 是 exam_id，无 source_file）的答案文件：
  给 --diag-dir <数据/诊断目录> 时，自动遍历其下各材料目录的 run.json，
  按 exam.id 配对、在材料目录里找文件名含「答案」的 pdf/docx。

用法：
  python3 scripts/extract_original_answers.py --kb <知识库目录>
  python3 scripts/extract_original_answers.py --kb ... --diag-dir <数据/诊断目录>
  python3 scripts/extract_original_answers.py --kb ... --report        # 只报覆盖率与校验，不写文件
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

# 路径在 main 里从参数赋值
KB = None
OUT = None
EXAM_ANSWER_FILE = {}   # exam_id -> 答案文件绝对路径

# 题号行首标记。
#   全角「．」「、」：后面跟数字也是题号（如「1．2026年上半年……」）
#   半角「.」：后面是数字则视为小数（如「12.5%」），不算题号
Q_START = re.compile(r"^\s*(\d{1,2})\s*(?:[．、]\s*|\.\s*(?!\d))")
Q_ANS_INLINE = re.compile(r"(\d{1,2})\s*[.．、]?\s*【答案】")
ANS_HEADING = re.compile(r"(参考答案|答案与解析|试题解析|答案及解析)")

# 下一行以这些标记开头 -> 视为新条目，不并入上一行（PDF 折行修复用）
NEW_ITEM = re.compile(
    r"^\s*(?:[①②③④⑤⑥⑦⑧⑨⑩]|【|（\d+）|\(\d+\)|第[一二三四五六]步|A[.．]|B[.．]|C[.．]|D[.．]|\d{1,2}\s*[.．、])"
)


# ---------------- 诊断答案文件自动发现 ----------------
def discover_diag_answers(diag_dir):
    """遍历 <数据/诊断>/ 下各材料目录的 run.json，按 exam.id 配对答案文件。

    跳过 _工程_ 前缀目录（那是工程目录，不是材料目录）。
    在材料目录里找文件名含「答案」且后缀为 pdf/docx 的文件。
    """
    result = {}
    root = Path(diag_dir).expanduser().resolve()
    if not root.is_dir():
        return result
    for sub in sorted(root.iterdir()):
        if not sub.is_dir() or sub.name.startswith("_工程"):
            continue
        rj = sub / "run.json"
        if not rj.exists():
            continue
        try:
            cfg = json.load(open(rj, encoding="utf-8"))
        except Exception:
            continue
        eid = cfg.get("exam", {}).get("id")
        if not eid:
            continue
        # 在材料目录找答案文件（文件名含「答案」，优先 pdf/docx）
        for f in sorted(sub.iterdir()):
            if not f.is_file():
                continue
            if "答案" in f.name and f.suffix.lower() in (".pdf", ".docx"):
                result[eid] = str(f.resolve())
                break
    return result


# ---------------- 文本块读取 ----------------
def blocks_docx(path):
    from docx import Document
    d = Document(path)
    return [p.text.strip() for p in d.paragraphs if p.text and p.text.strip()]


def blocks_pdf(path):
    from pypdf import PdfReader
    r = PdfReader(path)
    text = "\n".join((p.extract_text() or "") for p in r.pages)
    return [ln.strip() for ln in text.splitlines() if ln.strip()]


def read_blocks(path):
    if str(path).lower().endswith(".pdf"):
        return blocks_pdf(path)
    if str(path).lower().endswith(".docx"):
        return blocks_docx(path)
    return []


# ---------------- 两种解析模式 ----------------
def parse_stamp(blocks):
    """模式一：靠【答案】标记。"""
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
    """模式二：答案直接写在题号行内，没有【答案】标记。"""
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
    for i, b in enumerate(blocks):
        if ANS_HEADING.search(b) and len(b) < 40:
            return i
    return None


def extract_from_file(path):
    """对一个文件抽取答案，返回 {题号: (原文, 模式)}。

    有【答案】标记：只用标记解析，标记漏的题号从答案区锚点补。
    无标记：从答案区锚点起按题号整段解析；找不到锚点时，
            仅当文件名本身是答案/解析卷才从文件头解析。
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
        if anchor is not None and anchor > 0:
            for no, text in parse_inline(blocks, anchor).items():
                out.setdefault(no, (text, "inline"))
        elif anchor == 0 or is_answer_file:
            for no, text in parse_inline(blocks, 0).items():
                out.setdefault(no, (text, "inline"))
        return out

    if anchor is not None:
        start = anchor
    elif is_answer_file:
        start = 0
    else:
        return out
    for no, text in parse_inline(blocks, start).items():
        out[no] = (text, "inline")
    return out


# ---------------- 原卷选择 ----------------
def candidates_for(source_file):
    """给定 source_file（相对 知识库/模考/），返回优先尝试的文件列表。"""
    if not source_file:
        return []
    p = Path(KB) / "模考" / source_file
    if not p.exists():
        p = Path(KB) / source_file
    if not p.exists():
        return []
    stem, ext = os.path.splitext(str(p))
    out = []
    for suffix in ("_解析", "_答案", "_详解"):
        cand = stem + suffix + ext
        if os.path.exists(cand):
            out.append(cand)
    out.append(str(p))
    return out


def extract_for_source(source, source_file):
    """对一道题的 source/source_file 抽取答案，返回 ({题号:(原文,模式)}, 使用的文件路径)。"""
    # 诊断题：source 是 exam_id，查 EXAM_ANSWER_FILE
    if not source_file and source in EXAM_ANSWER_FILE:
        p = EXAM_ANSWER_FILE[source]
        if os.path.exists(p):
            return extract_from_file(p), p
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
                used = used or cand
    return merged, used


def question_no(qid):
    m = re.search(r"-Q(\d+)$", qid)
    return int(m.group(1)) if m else None


def strip_leading_no(text):
    """去掉答案文本开头的题号标记（「17.」「17．」），只留内容。"""
    return Q_START.sub("", text, count=1).strip()


def tidy_pdf_text(text):
    """PDF 抽取的答案按版面折行，需把被折断的句子接回去。只对 PDF 来源使用。"""
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    if not lines:
        return text
    out = [lines[0]]
    for ln in lines[1:]:
        if NEW_ITEM.match(ln):
            out.append(ln)
        else:
            out[-1] = out[-1] + ln
    return "\n".join(out)


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description="从原卷抽取答案原文")
    ap.add_argument("--kb", required=True, help="知识库目录（含 question_bank.json / 模考/）")
    ap.add_argument("--out", default=None,
                    help="输出 answers.json 路径（默认 <kb>/答案原文/answers.json）")
    ap.add_argument("--diag-dir", default=None,
                    help="诊断材料根目录（数据/诊断），用于自动发现诊断题的答案文件")
    ap.add_argument("--report", action="store_true", help="只报覆盖率与校验，不写文件")
    return ap.parse_args(argv)


def main():
    global KB, OUT, EXAM_ANSWER_FILE
    args = parse_args()

    KB = str(Path(args.kb).expanduser().resolve())
    bank_path = os.path.join(KB, "question_bank.json")
    if not os.path.exists(bank_path):
        print(f"❌ 找不到题库：{bank_path}", file=sys.stderr)
        sys.exit(1)

    if args.diag_dir:
        EXAM_ANSWER_FILE = discover_diag_answers(args.diag_dir)
        if EXAM_ANSWER_FILE:
            print(f"诊断答案文件自动发现 {len(EXAM_ANSWER_FILE)} 个：")
            for eid, p in sorted(EXAM_ANSWER_FILE.items()):
                print(f"  {eid} -> {os.path.basename(p)}")
        else:
            print("⚠️ 未在 --diag-dir 下发现诊断答案文件（run.json 的 exam.id 配对失败或无答案文件）")

    out_path = args.out or os.path.join(KB, "答案原文", "answers.json")

    bank = json.load(open(bank_path, encoding="utf-8"))["questions"]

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

    # 客观题答案一致性校验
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

    if args.report:
        print("\n（--report 模式，未写文件）")
        return

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    json.dump(answers, open(out_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"\n已写入 {out_path}（{len(answers)} 条）")


if __name__ == "__main__":
    main()
