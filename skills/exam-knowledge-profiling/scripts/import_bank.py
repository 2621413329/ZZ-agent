#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
题库导入：把某次诊断的题目抽进知识库题库

用途：每次讲评过的卷子，题目进题库。
入库前必须先走 paper-point-link 工具挂到 reviewed（见该技能「入库硬同步」）。
point_ids 优先从该卷 .关联.json 的 links 抄；没有 --paper 时退回 question_index.points，
但必须与已挂关联一致。

用法:
    python3 import_bank.py --project <材料目录> --paper <卷编号>
    python3 import_bank.py --project <材料目录> --paper <卷编号> --kb <知识库目录> --dry-run
"""
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from _paths import get_dirs, load_json

LINK_TOOL = (
    Path(__file__).resolve().parents[2]
    / "paper-point-link"
    / "scripts"
    / "tool.py"
)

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


def arg_value(name: str):
    if name in sys.argv:
        i = sys.argv.index(name)
        if i + 1 < len(sys.argv):
            return sys.argv[i + 1]
    return None


def require_link_tool(paper_id: str, lib: str | None = None) -> dict:
    """调用 paper-point-link 工具的 import_ready；未通过则不允许入库。"""
    if not LINK_TOOL.is_file():
        raise SystemExit(f"找不到挂靠工具：{LINK_TOOL}")
    req = {"action": "import_ready", "paper": paper_id}
    if lib:
        req["lib"] = lib
    proc = subprocess.run(
        [sys.executable, str(LINK_TOOL), json.dumps(req, ensure_ascii=False)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    try:
        payload = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise SystemExit(
            "挂靠工具没有返回 JSON：\n"
            + (proc.stdout or "")
            + (proc.stderr or "")
            + f"\n{exc}"
        ) from exc
    if not payload.get("ok") or not payload.get("ready"):
        reasons = payload.get("reasons") or [payload.get("error") or "未就绪"]
        detail = "；".join(str(r) for r in reasons)
        raise SystemExit(
            f"入库被拦下：卷 {paper_id} 还没通过 paper-point-link。{detail}\n"
            "先调用工具：pending → extract → stems/points → put_links(status=reviewed) → import_ready。"
        )
    return payload


def main():
    dirs, kb = get_dirs()
    dry = "--dry-run" in sys.argv
    paper_id = arg_value("--paper")
    lib = arg_value("--lib")

    if not paper_id:
        print("❌ 入库必须带 --paper <卷编号>。")
        print("   主工作流第 5 步：先用 paper-point-link 工具挂到 reviewed，再跑本脚本。")
        print("   示例：python import_bank.py --project <材料目录> --paper MK2612")
        return 1

    link = require_link_tool(paper_id, lib)
    linked_points = {
        str(no): list(ids) for no, ids in (link.get("point_ids") or {}).items()
    }
    print(f"挂靠已通过：{paper_id}（{link.get('question_count')} 题）")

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
    mismatched = []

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

        # 真源是 .关联.json 的 links；question_index.points 必须与之相同。
        from_link = linked_points.get(str(no)) or linked_points.get(f"{no}") or []
        from_index = list(q.get("points") or [])
        if from_link and from_index and from_link != from_index:
            mismatched.append((no, from_index, from_link))
            continue
        point_ids = from_link or from_index
        if not point_ids:
            skipped.append((no, "关联与索引都没有 point_ids"))
            continue

        item = {
            "id": f"{exam_id}-Q{no:02d}",
            "point_ids": point_ids,
            "type": q["type"],
            "stem": stem,
            "options": opts,
            "answer": q.get("answer"),
            "scoring_points": q.get("scoring_points", []),
            "source": exam_id,
            "difficulty": "",
            "trap": q.get("trap", ""),
            "paper_id": paper_id,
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
    if mismatched:
        print("❌ question_index.points 与 .关联.json links 不一致，未写入：")
        for no, index_ids, link_ids in mismatched:
            print(f"  题 {no}: 索引={index_ids} 关联={link_ids}")
        print("先改 question_index 或重新 put_links，使两边 point_ids 相同。")
        return 1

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
