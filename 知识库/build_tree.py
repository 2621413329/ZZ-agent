# -*- coding: utf-8 -*-
"""Assemble knowledge_tree.json from each textbook's points.json.

Edit points only in 教材/<书>/points.json. This script rewrites
知识库/knowledge_tree.json. Do not hand-edit that file.
"""
import json
import sys
from pathlib import Path

KB = Path(__file__).resolve().parent
TREE_PATH = KB / "knowledge_tree.json"
CATALOG_PATH = KB / "教材" / "catalog.json"


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def dump(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def catalog_books():
    catalog = load(CATALOG_PATH)
    return catalog["books"]


def points_path(book):
    return KB / "教材" / book["dir"] / "points.json"


def split_from_tree():
    """One-time: copy each book out of knowledge_tree.json into points.json."""
    tree = load(TREE_PATH)
    by_id = {b["id"]: b for b in tree["books"]}
    aliases = tree.get("meta", {}).get("id_aliases") or {}
    for book in catalog_books():
        src = by_id.get(book["id"])
        if src is None:
            raise SystemExit("knowledge_tree.json 缺少 " + book["id"])
        status = "skeleton"
        if src.get("points_from") == "教材原文":
            status = "from_textbook"
        elif any(sec.get("points") for unit in src.get("units", []) for sec in unit.get("sections", [])):
            status = "partial"
        payload = {
            "book_id": book["id"],
            "name": src["name"],
            "status": status,
            "updated": src.get("points_updated") or "2026-11-16",
            "source_rule": "本书考点只维护本文件。教材表述以同目录 pages/ 原图为准，text/ 只供检索。改完运行 知识库/build_tree.py。",
            "units": src["units"],
        }
        if src.get("note"):
            payload["note"] = src["note"]
        book_aliases = {old: new for old, new in aliases.items() if old.startswith(book["id"]) or new.startswith(book["id"])}
        if book_aliases:
            payload["id_aliases"] = book_aliases
        dest = points_path(book)
        if dest.exists():
            print("keep", book["id"], dest.name)
            continue
        dump(dest, payload)
        print("split", book["id"], status, dest.name)


def outline_section_ids(book):
    outline_path = KB / "教材" / book["dir"] / "outline.json"
    if not outline_path.exists():
        return set()
    outline = load(outline_path)
    ids = set()
    for unit in outline.get("units", []):
        if unit.get("id"):
            ids.add(unit["id"])
        for sec in unit.get("sections", []):
            if sec.get("id"):
                ids.add(sec["id"])
    return ids


def iter_points(units):
    for unit in units:
        for sec in unit.get("sections", []):
            for point in sec.get("points", []):
                yield unit, sec, point


def load_outline(book):
    outline_path = KB / "教材" / book["dir"] / "outline.json"
    if not outline_path.exists():
        return {}
    return load(outline_path)


def expected_files(printed, offset):
    return [f"{p + offset:03d}.jpg" for p in printed]


def check_from_textbook(book, src, outline, problems):
    if src.get("status") != "from_textbook":
        return
    offset = outline.get("page_offset", 5)
    topics = {}
    for unit in outline.get("units", []):
        for sec in unit.get("sections", []):
            topics[sec["id"]] = [t["name"] for t in sec.get("topics", [])]
    used = {}
    for unit, sec, point in iter_points(src.get("units", [])):
        used.setdefault(sec["id"], set()).add(point.get("topic") or "")
        pid = point["id"]
        if not point.get("summary") or not point.get("topic"):
            problems.append(pid + " 缺少 summary 或 topic")
        source = point.get("source") or {}
        printed = source.get("printed") or []
        files = source.get("files") or []
        if not printed or not files:
            problems.append(pid + " 缺少原页")
            continue
        if files != expected_files(printed, offset):
            problems.append(pid + " 原图与印刷页不对应")
    for sid, names in topics.items():
        have = used.get(sid, set())
        for name in names:
            if name not in have:
                problems.append(book["id"] + " " + sid + " 没有覆盖目：" + name)
        for name in have:
            if name not in names:
                problems.append(book["id"] + " " + sid + " 的 topic 不在大纲：" + name)


def check_point_relations(book_id, units, seen_ids, problems):
    """Optional teaching graph: prereq / part_of / contrast must point to existing ids."""
    allowed_role = {"主干", "延伸"}
    for unit, sec, point in iter_points(units):
        pid = point["id"]
        role = point.get("teaching_role")
        if role is not None and role not in allowed_role:
            problems.append(pid + " teaching_role 只能是 主干 或 延伸")
        if "exam_hot" in point and not isinstance(point.get("exam_hot"), bool):
            problems.append(pid + " exam_hot 必须是布尔值")
        for key in ("prereq", "part_of", "contrast"):
            targets = point.get(key)
            if targets is None:
                continue
            if not isinstance(targets, list):
                problems.append(pid + " " + key + " 必须是数组")
                continue
            for tid in targets:
                if tid not in seen_ids:
                    problems.append(pid + " " + key + " 指向不存在的考点：" + str(tid))
                if tid == pid:
                    problems.append(pid + " " + key + " 不能指向自己")


def collect_edges(books_out):
    edges = []
    for book in books_out:
        for unit, sec, point in iter_points(book.get("units", [])):
            pid = point["id"]
            for key in ("prereq", "part_of", "contrast"):
                for tid in point.get(key) or []:
                    edges.append({"from": pid, "to": tid, "type": key, "book": book["id"]})
    return edges


def page_span(printed):
    if not printed:
        return "—"
    if printed == list(range(printed[0], printed[-1] + 1)):
        if len(printed) == 1:
            return str(printed[0])
        return str(printed[0]) + "–" + str(printed[-1])
    return "、".join(str(p) for p in printed)


def cell(text):
    return str(text).replace("|", "\\|")


def render_index(src, outline):
    offset = outline.get("page_offset", 5)
    units = src.get("units", [])
    n = sum(1 for _ in iter_points(units))
    status = src.get("status", "skeleton")
    lines = [
        "# " + src["name"] + " · 考点索引",
        "",
        "本文件由 `知识库/build_tree.py` 根据本目录的 `points.json` 生成，用来按课、框、页查找考点。它不是另一份真源。改考点只改 `points.json`，再运行该脚本。",
        "",
        "状态：`" + status + "`。考点 " + str(n) + " 个。原图在 `pages/`，印刷页 = 文件页 − " + str(offset) + "。",
        "",
    ]
    if status != "from_textbook":
        lines.append("这本书的考点还没有按原页补全。下面只列出已经写进 `points.json` 的条目，不能直接当教材定论。")
        lines.append("")
    for unit in units:
        lines.append("## " + unit["name"])
        lines.append("")
        for sec in unit.get("sections", []):
            lines.append("### " + sec["name"])
            lines.append("")
            points = list(sec.get("points") or [])
            if not points:
                lines.append("这一框还没有考点。")
                lines.append("")
                continue
            has_role = any(p.get("teaching_role") for p in points)
            if has_role:
                lines.append("| 考点 | 名称 | 目 | 角色 | 印刷页 | 原图 |")
                lines.append("|---|---|---|---|---:|---|")
            else:
                lines.append("| 考点 | 名称 | 目 | 印刷页 | 原图 |")
                lines.append("|---|---|---|---:|---|")
            ordered = list(enumerate(points))
            ordered.sort(key=lambda item: (((item[1].get("source") or {}).get("printed") or [10 ** 9])[0], item[0]))
            for _, point in ordered:
                source = point.get("source") or {}
                files = source.get("files") or []
                file_cell = "、".join("`" + name + "`" for name in files) if files else "—"
                if has_role:
                    role = point.get("teaching_role") or "—"
                    if point.get("exam_hot"):
                        role = role + "·热"
                    lines.append(
                        "| `" + point["id"] + "` | " + cell(point["name"]) + " | " + cell(point.get("topic") or "—")
                        + " | " + cell(role) + " | " + page_span(source.get("printed") or []) + " | " + file_cell + " |"
                    )
                else:
                    lines.append("| `" + point["id"] + "` | " + cell(point["name"]) + " | " + cell(point.get("topic") or "—") + " | " + page_span(source.get("printed") or []) + " | " + file_cell + " |")
            lines.append("")
    inquiries = outline.get("inquiries") or []
    if inquiries:
        lines.append("## 综合探究")
        lines.append("")
        lines.append("综合探究不单建考点。要回看时打开原图。")
        lines.append("")
        lines.append("| 探究 | 印刷页 | 原图 |")
        lines.append("|---|---:|---|")
        for item in inquiries:
            printed = item.get("printed") or []
            files = item.get("files") or []
            if len(printed) == 2 and printed[0] != printed[1]:
                printed_cell = str(printed[0]) + "–" + str(printed[1])
            else:
                printed_cell = page_span(printed)
            if len(files) >= 2:
                file_cell = "`" + files[0] + "`–`" + files[-1] + "`"
            elif files:
                file_cell = "`" + files[0] + "`"
            else:
                file_cell = "—"
            lines.append("| " + cell(item.get("name") or "") + " | " + printed_cell + " | " + file_cell + " |")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def build():
    books_out = []
    aliases = {}
    seen = {}
    problems = []
    indexes = []
    for book in catalog_books():
        path = points_path(book)
        if not path.exists():
            problems.append(book["id"] + " 没有 points.json")
            continue
        src = load(path)
        if src.get("book_id") != book["id"]:
            problems.append(path.name + " 的 book_id 与 catalog 不一致")
        outline = load_outline(book)
        check_from_textbook(book, src, outline, problems)
        indexes.append((KB / "教材" / book["dir"] / "考点索引.md", render_index(src, outline)))
        outline_ids = outline_section_ids(book)
        for unit in src.get("units", []):
            if outline_ids and unit["id"] not in outline_ids:
                problems.append(book["id"] + " 课 id 不在 outline.json：" + unit["id"])
            for sec in unit.get("sections", []):
                if outline_ids and sec["id"] not in outline_ids:
                    problems.append(book["id"] + " 框 id 不在 outline.json：" + sec["id"])
        for unit, sec, point in iter_points(src.get("units", [])):
            pid = point["id"]
            if pid in seen:
                problems.append("考点 id 重复：" + pid)
            seen[pid] = book["id"]
            prefix = book["id"]
            if not pid.startswith(prefix):
                problems.append("考点 id 前缀不是 " + prefix + "：" + pid)
        for old, new in (src.get("id_aliases") or {}).items():
            aliases[old] = new
            if new not in seen and not any(p["id"] == new for _, _, p in iter_points(src.get("units", []))):
                problems.append("别名目标不存在：" + old + " -> " + new)
        item = {
            "id": book["id"],
            "name": src["name"],
            "textbook": "教材/" + book["dir"],
            "points_file": "教材/" + book["dir"] + "/points.json",
            "points_status": src.get("status", "skeleton"),
            "units": src["units"],
        }
        if src.get("note"):
            item["note"] = src["note"]
        if src.get("schema_extra"):
            item["schema_extra"] = src["schema_extra"]
        books_out.append(item)
        n = sum(1 for _ in iter_points(src.get("units", [])))
        print(book["id"], src.get("status"), "points", n)

    for book in books_out:
        check_point_relations(book["id"], book.get("units", []), seen, problems)

    if problems:
        print("\n".join(problems), file=sys.stderr)
        raise SystemExit(1)

    old_meta = {}
    if TREE_PATH.exists():
        old_meta = load(TREE_PATH).get("meta", {})
    legend = old_meta.get("confidence_legend") or {
        "high": "已对照教材原页",
        "mid": "框题或考点名称可能有字差，意思对",
        "low": "未对照教材原图，不能直接作评分依据",
    }
    edges = collect_edges(books_out)
    tree = {
        "meta": {
            "name": "高中政治知识点树",
            "version": "0.4",
            "updated": "2026-12-01",
            "generated": True,
            "generated_from": "教材/*/points.json",
            "do_not_edit": "本文件由 build_tree.py 生成。改考点只改各书 points.json，然后重跑本脚本。",
            "scope_note": "考点的唯一存放处是教材各书目录里的 points.json。本文件和各书的考点索引.md都是拼出来的索引，供查找和现有诊断脚本读取。",
            "confidence_legend": legend,
            "caution": "问答和 skill 以各书 pages/ 原图和 points.json 为准。status 不是 from_textbook 的书，考点尚未按教材补全，low 不能直接作评分依据。",
            "textbook_root": "教材",
            "id_aliases": aliases,
            "relation_types": {
                "prereq": "先修：学本点前应先掌握 to",
                "part_of": "包含：from 从属于 to",
                "contrast": "对照：from 与 to 易混成对",
            },
            "edges": edges,
        },
        "books": books_out,
    }
    dump(TREE_PATH, tree)
    for path, text in indexes:
        path.write_text(text, encoding="utf-8")
        print("wrote", path.parent.name + "/" + path.name)
    print("wrote", TREE_PATH.name, "books", len(books_out), "points", len(seen))


def main():
    missing = [b["id"] for b in catalog_books() if not points_path(b).exists()]
    if missing:
        print("missing points.json, split from knowledge_tree.json:", ", ".join(missing))
        split_from_tree()
    build()


if __name__ == "__main__":
    main()
