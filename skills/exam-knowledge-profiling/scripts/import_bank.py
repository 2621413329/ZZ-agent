#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
题库导入：把某次诊断的题目抽进知识库题库

用途：每次讲评过的卷子，题目自动进题库，挂在考点上。
累积之后，"薄弱考点 → 推同类题"才有货可用。

用法:
    python3 import_bank.py --project <材料目录>
    python3 import_bank.py --project <材料目录> --kb <知识库目录> --dry-run
"""
import json
import re
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from _paths import get_dirs, load_json

NS = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
# 题号：1. / 1． / 1、
Q_START = re.compile(r"^\s*(\d{1,2})\s*[.．、]\s*")
# 选项行：A. ①②B. ①③C. ②④D. ③④（选项常挤在一行，需逐个切）
OPT_LINE = re.compile(r"([ABCD])\s*[.．、]\s*(.*?)(?=[ABCD]\s*[.．、]|$)")
OPT_A = re.compile(r"A\s*[.．、]")


def read_docx_paragraphs(path: Path):
    z = zipfile.ZipFile(path)
    xml = z.read("word/document.xml").decode("utf-8", "ignore")
    root = ET.fromstring(xml)
    paras = root.findall(".//w:p", NS)
    out = []
    for p in paras:
        txt = "".join(t.text or "" for t in p.findall(".//w:t", NS))
        if txt.strip():
            out.append(txt.strip())
    return out


def split_questions(paras):
    """按题号切分，返回 {题号: [段落...]}"""
    qs, cur_no, buf = {}, None, []
    for line in paras:
        m = Q_START.match(line)
        if m:
            no = int(m.group(1))
            if cur_no is not None and 1 <= cur_no <= 30:
                qs[cur_no] = buf
            cur_no, buf = no, [line[m.end():].strip()]
        elif cur_no is not None:
            buf.append(line)
    if cur_no is not None and 1 <= cur_no <= 30:
        qs[cur_no] = buf
    return qs


def parse_options(lines):
    """从段落里解析 ABCD 选项。选项可能挤在一行，也可能跨行。
    兼容原卷排版缺陷：A 标记漏写（如「①③B. ①④C. ②③D. ②④」）。
    """
    opts, body = {}, []
    for ln in lines:
        if not opts:
            m = OPT_A.search(ln)
            if m:
                for mm in OPT_LINE.finditer(ln[m.start():]):
                    opts[mm.group(1)] = mm.group(2).strip()
                continue
            # 兜底：没找到 A.，但直接出现了 B.
            mb = re.search(r"B\s*[.．、]", ln)
            if mb and ln[:mb.start()].strip():
                opts["A"] = ln[:mb.start()].strip()
                for mm in OPT_LINE.finditer(ln[mb.start():]):
                    opts[mm.group(1)] = mm.group(2).strip()
                continue
            body.append(ln)
        else:
            if re.match(r"^\s*[BCD]\s*[.．、]", ln):
                for mm in OPT_LINE.finditer(ln.strip()):
                    opts[mm.group(1)] = mm.group(2).strip()
            else:
                body.append(ln)
    return opts, body


def find_questions_docx(base: Path):
    """在材料目录找试题 docx；兼容旧结构的 intake/ 子目录。"""
    cands = []
    for sub in (base, base / "intake"):
        if not sub.is_dir():
            continue
        for p in sub.glob("*.docx"):
            if p.name.startswith("~$") or p.name.startswith("."):
                continue
            cands.append(p)
        if cands:
            break
    if not cands:
        return None
    # 优先文件名含"试题/试卷/题目"的
    for p in cands:
        if any(k in p.stem for k in ("试题", "试卷", "题目")):
            return p
    return cands[0]


def main():
    dirs, kb = get_dirs()
    dry = "--dry-run" in sys.argv

    qidx = load_json(dirs.data / "question_index.json", "试卷索引")
    bank_path = kb / "question_bank.json"
    bank = load_json(bank_path, "题库") if bank_path.exists() else {"meta": {}, "questions": []}

    docx = find_questions_docx(dirs.materials)
    if not docx:
        print(f"❌ 材料目录里找不到试题 docx：{dirs.materials}")
        return 1
    print(f"试题文件：{docx.name}")

    paras = read_docx_paragraphs(docx)
    qs = split_questions(paras)
    print(f"识别到题号：{sorted(qs.keys())}")

    exam_id = qidx["meta"].get("exam_id", "UNKNOWN")
    existing = {q.get("stem", "")[:40] for q in bank.get("questions", [])}
    added, skipped = [], []

    for q in qidx.get("questions", []):
        no = q["no"]
        if no not in qs:
            skipped.append((no, "试题文本未找到"))
            continue
        lines = qs[no]
        opts, body = parse_options(lines) if q["type"] == "单选" else ({}, lines)
        stem = " ".join(body).strip()
        if not stem:
            skipped.append((no, "题干为空"))
            continue
        key = stem[:40]
        if key in existing:
            skipped.append((no, "题库已存在"))
            continue

        item = {
            "id": f"{exam_id}-Q{no:02d}",
            "point_ids": q.get("points", []),
            "type": q["type"],
            "stem": stem,
            "options": opts,
            "answer": q.get("answer"),
            "scoring_points": q.get("scoring_points", []),
            "source": exam_id,
            "difficulty": "",
            "trap": q.get("trap", ""),
        }
        # 标记选项残缺，便于人工复核（不假装数据完整）
        if q["type"] == "单选" and len(opts) < 4:
            item["options_incomplete"] = True
        bank.setdefault("questions", []).append(item)
        existing.add(key)
        added.append(no)

    print(f"新增 {len(added)} 题：{added}")
    if skipped:
        print(f"跳过 {len(skipped)} 题：{skipped}")

    bad = [q["id"] for q in bank.get("questions", []) if q.get("options_incomplete")]
    if bad:
        print(f"⚠️  选项解析不全（需人工补录）：{bad}")

    if dry:
        print("\n[dry-run] 未写入文件")
        return 0

    bank.setdefault("meta", {})
    bank["meta"]["version"] = bank["meta"].get("version", "0.1")
    bank["meta"]["updated"] = "2026-11-15"
    bank["meta"]["count"] = len(bank["questions"])

    with open(bank_path, "w", encoding="utf-8") as f:
        json.dump(bank, f, ensure_ascii=False, indent=2)

    print(f"\n✅ 题库已更新：{bank_path}")
    print(f"   总题数：{len(bank['questions'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
