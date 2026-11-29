#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
考试材料完整性体检（Intake Gate）

这是整个流程的第一道硬关卡：三道材料不齐或不可解析，不进入分析。

用法:
    python3 check_intake.py --project <材料目录>

材料直接放在 --project 指定的目录里（与产物同处），也可以沿用旧结构的 intake/ 子目录。

输出:
    控制台可读报告 + <工程目录>/data/intake_report.json
退出码:
    0 = 通过（可继续）
    1 = 阻塞（缺件或不可读，必须补齐）
"""
import json
import sys
from pathlib import Path

from _paths import get_dirs, is_output_file

KIND_HINTS = {
    "questions": ("题目", "试题", "试卷", "卷", "exam", "question"),
    "answers": ("答案", "解析", "answer", "key"),
    "scores": ("明细", "小分", "答题", "成绩", "得分", "score", "detail"),
}

SUPPORTED = {".docx", ".doc", ".pdf", ".xlsx", ".xls", ".csv"}


def classify(name: str, ext: str) -> str:
    low = name.lower()
    for kind, keys in KIND_HINTS.items():
        if any(k in low for k in keys):
            return kind
    # 兜底：按扩展名猜（最不可靠，会在报告里标注）
    if ext in (".xlsx", ".xls", ".csv"):
        return "scores"
    if ext in (".docx", ".doc"):
        return "questions"
    return "unknown"


def probe_docx(path: Path):
    import zipfile
    from xml.etree import ElementTree as ET
    z = zipfile.ZipFile(path)
    names = z.namelist()
    xml = z.read("word/document.xml").decode("utf-8", "ignore")
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    root = ET.fromstring(xml)
    paras = root.findall(".//w:p", ns)
    texts = ["".join(t.text or "" for t in p.findall(".//w:t", ns)) for p in paras]
    texts = [t for t in texts if t.strip()]
    images = [n for n in names if n.startswith("word/media/")]
    tables = root.findall(".//w:tbl", ns)
    return {
        "ok": True,
        "paragraphs": len(texts),
        "chars": sum(len(t) for t in texts),
        "images": len(images),
        "tables": len(tables),
        "head": texts[:3],
    }


def probe_pdf(path: Path):
    try:
        from pypdf import PdfReader
    except ImportError:
        return {"ok": False, "error": "缺少 pypdf，请先 pip install pypdf"}
    r = PdfReader(str(path))
    texts = []
    for pg in r.pages:
        texts.append(pg.extract_text() or "")
    full = "\n".join(texts)
    return {
        "ok": True,
        "pages": len(r.pages),
        "chars": len(full),
        "text_extractable": len(full.strip()) > 50,
        "head": full.strip()[:120].replace("\n", " "),
    }


def probe_xlsx(path: Path):
    try:
        from openpyxl import load_workbook
    except ImportError:
        return {"ok": False, "error": "缺少 openpyxl，请先 pip install openpyxl"}
    wb = load_workbook(str(path), read_only=True, data_only=True)
    sheets = []
    for ws in wb.worksheets:
        head_rows = []
        for i, row in enumerate(ws.iter_rows(max_row=4, values_only=True)):
            head_rows.append([str(c)[:20] if c is not None else "" for c in row[:12]])
        sheets.append({
            "name": ws.title,
            "rows": ws.max_row,
            "cols": ws.max_column,
            "preview": head_rows,
        })
    wb.close()
    return {"ok": True, "sheet_count": len(sheets), "sheets": sheets}


def scan_materials(dirs):
    """材料目录优先取 --project 根目录；若根目录没有材料，兼容旧的 intake/ 子目录。
    产物文件（报告、画像等）与配置文件一律跳过，不当作材料。"""
    def pick(base):
        out = []
        for p in sorted(base.iterdir()):
            if not p.is_file() or p.name.startswith("."):
                continue
            if is_output_file(p):
                continue
            if p.suffix.lower() not in SUPPORTED:
                continue
            out.append(p)
        return out

    got = pick(dirs.materials)
    if got:
        return dirs.materials, got
    legacy = dirs.materials / "intake"
    if legacy.is_dir():
        got = pick(legacy)
        if got:
            return legacy, got
    return dirs.materials, []


def main():
    dirs, _ = get_dirs()
    dirs.ensure()
    root = dirs.materials
    intake, files = scan_materials(dirs)

    report = {
        "project": str(root),
        "work_dir": str(dirs.work),
        "intake_dir": str(intake),
        "file_count": len(files),
        "files": [],
        "by_kind": {"questions": [], "answers": [], "scores": [], "unknown": []},
        "blocking": [],
        "warnings": [],
    }

    if not files:
        report["blocking"].append(
            f"{intake} 里没有可用材料——请把试题、答案、学生小分三份文件直接放进该目录")
        emit(report, dirs)
        return 1

    for p in sorted(files):
        ext = p.suffix.lower()
        info = {
            "name": p.name,
            "ext": ext,
            "size_kb": round(p.stat().st_size / 1024, 1),
            "kind": classify(p.stem, ext),
        }
        if ext not in SUPPORTED:
            info["error"] = f"不支持的格式 {ext}"
            report["blocking"].append(f"{p.name}：不支持的格式，请转成 docx/pdf/xlsx")
        else:
            try:
                if ext in (".docx", ".doc"):
                    info.update(probe_docx(p))
                elif ext == ".pdf":
                    info.update(probe_pdf(p))
                elif ext in (".xlsx", ".xls", ".csv"):
                    info.update(probe_xlsx(p))
            except Exception as e:
                info["ok"] = False
                info["error"] = f"{type(e).__name__}: {e}"
                report["blocking"].append(f"{p.name}：解析失败（{info['error']}）")

        # 单文件质量告警
        if info.get("ok"):
            if ext == ".pdf" and not info.get("text_extractable", True):
                report["blocking"].append(
                    f"{p.name}：PDF 提取不出文字（可能是扫描件/图片），需要 OCR 或提供电子版")
            if ext == ".docx" and info.get("chars", 0) < 200:
                report["warnings"].append(f"{p.name}：正文仅 {info.get('chars',0)} 字，确认是否完整")
            if ext in (".xlsx", ".xls"):
                max_rows = max((s["rows"] for s in info.get("sheets", [])), default=0)
                if max_rows < 2:
                    report["warnings"].append(f"{p.name}：最大学表仅 {max_rows} 行，确认是否为空表")

        report["files"].append(info)
        report["by_kind"][info["kind"]].append(p.name)

    # 三类材料齐备性
    kind_zh = {"questions": "考试题目", "answers": "答案", "scores": "学生小分/答题明细"}
    for kind, zh in kind_zh.items():
        if not report["by_kind"][kind]:
            report["blocking"].append(f"缺少【{zh}】——未在 intake 中找到对应文件")
    if report["by_kind"]["unknown"]:
        report["warnings"].append(
            "以下文件类型无法自动识别，需人工指定：" + "、".join(report["by_kind"]["unknown"]))

    emit(report, dirs)
    return 1 if report["blocking"] else 0


def emit(report, dirs):
    out = dirs.data / "intake_report.json"
    with open(out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    print("=" * 62)
    print("考试材料完整性体检")
    print("=" * 62)
    print(f"材料目录：{report['project']}")
    print(f"工程目录：{report['work_dir']}")
    print(f"文件数量：{report['file_count']}")
    print()

    for f in report["files"]:
        flag = "✓" if f.get("ok") else "✗"
        print(f"{flag} {f['name']}  [{f['kind']}]  {f['size_kb']}KB")
        if f.get("error"):
            print(f"    错误：{f['error']}")
        if "paragraphs" in f:
            print(f"    段落 {f['paragraphs']} / 字符 {f['chars']} / 图片 {f['images']} / 表格 {f['tables']}")
        if "pages" in f:
            print(f"    页数 {f['pages']} / 字符 {f['chars']} / 可提取文字: {f.get('text_extractable')}")
        if "sheet_count" in f:
            print(f"    工作表 {f['sheet_count']} 个")
            for s in f["sheets"]:
                print(f"      · {s['name']}  {s['rows']}行×{s['cols']}列")
        if f.get("head") and isinstance(f.get("head"), list):
            for h in f["head"]:
                if h.strip():
                    print(f"      | {h[:60]}")
        elif f.get("head"):
            print(f"      | {f['head'][:60]}")

    print()
    if report["warnings"]:
        print("⚠️  警告（不阻塞，但请确认）：")
        for w in report["warnings"]:
            print(f"   - {w}")
        print()

    if report["blocking"]:
        print("❌ 阻塞问题（必须解决后才能继续）：")
        for b in report["blocking"]:
            print(f"   - {b}")
        print()
        print("→ 请补齐材料后重新运行检查。")
    else:
        print("✅ 材料齐备且可解析，可以进入下一步：知识点挂载。")
    print()
    print(f"体检报告：{out}")


if __name__ == "__main__":
    sys.exit(main())
