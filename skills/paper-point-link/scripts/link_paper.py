# -*- coding: utf-8 -*-
"""抽出试卷文字，校验考点关联，并按考点权重找题。

权重规则在同级技能的 SKILL.md。本脚本不判断某题该挂哪个考点。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from collections import defaultdict
from pathlib import Path

SCRIPT = Path(__file__).resolve()
SKILL = SCRIPT.parents[1]


def find_project_root() -> Path:
    """诊断目录和知识库在一起：同级有 约束.md 与 知识库/高考真题/catalog.json。

    从脚本位置、当前目录、环境变量 CUOTI_PROJECT 向上找。外层若只包着
    12-错题诊断/，则返回里面那一层。整夹搬走后仍按相对位置解析。
    """
    catalog = Path("知识库") / "高考真题" / "catalog.json"
    nested = Path("12-错题诊断") / catalog
    seeds = [SCRIPT, Path.cwd()]
    env = os.environ.get("CUOTI_PROJECT")
    if env:
        seeds.append(Path(env))
    seen: list[Path] = []
    for seed in seeds:
        for parent in [seed, *seed.resolve().parents]:
            if parent in seen:
                continue
            seen.append(parent)
            if (parent / catalog).is_file() and (parent / "约束.md").is_file():
                return parent
            inner = parent / "12-错题诊断"
            if (parent / nested).is_file() and (inner / "约束.md").is_file():
                return inner
    raise SystemExit(
        "找不到诊断目录：需要同级的 约束.md 和 知识库/高考真题/catalog.json。"
        "可设置 CUOTI_PROJECT 指向该目录。"
    )


ROOT = find_project_root()
KB = ROOT / "知识库"
GAOKAO = KB / "高考真题"
CATALOG = GAOKAO / "catalog.json"
SEVEN = SKILL / "vendor" / "7zip" / "7z.exe"
DOC_EXT = {".doc", ".docx", ".wps", ".pdf", ".txt", ".ppt", ".pptx"}


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def catalog() -> list[dict]:
    return load_json(CATALOG).get("papers") or []


def paper_of(paper_id: str) -> dict:
    wanted = paper_id if paper_id.startswith("SJ") else "SJ" + paper_id
    for paper in catalog():
        if paper.get("id") == wanted:
            return paper
    raise SystemExit("清单里没有 " + wanted)


def stem_paths(paper: dict) -> tuple[Path, Path, Path]:
    source = GAOKAO / paper["file"]
    return source, source.with_suffix(".文本.txt"), source.with_suffix(".关联.json")


def iter_points():
    for path in sorted((KB / "教材").glob("*/points.json")):
        doc = load_json(path)
        book = doc.get("book_id") or ""
        for unit in doc.get("units") or []:
            for section in unit.get("sections") or []:
                for point in section.get("points") or []:
                    yield book, point


def point_index() -> dict[str, dict]:
    found = {}
    for book, point in iter_points():
        found[point["id"]] = {
            "book": book,
            "name": point.get("name") or "",
        }
    return found


def fingerprint() -> str:
    rows = [point_id + "\t" + info["name"] for point_id, info in sorted(point_index().items())]
    return hashlib.sha256("\n".join(rows).encode("utf-8")).hexdigest()


def choose_inner(folder: Path) -> tuple[Path | None, str]:
    docs = [path for path in folder.rglob("*") if path.is_file() and path.suffix.lower() in DOC_EXT]
    if not docs:
        return None, "压缩包里没有文档"

    def rank(path: Path) -> tuple:
        name = path.name
        prefer = 0
        if "原卷" in name:
            prefer += 2
        if "解析" in name or "答案" in name:
            prefer -= 1
        return (prefer, path.stat().st_size)

    best = max(docs, key=rank)
    note = ""
    if "解析" in best.name or "答案" in best.name:
        note = "压缩包里用的是解析或答案文件，其中的答案不能当采分依据。"
    return best, note


def docx_text(path: Path) -> str:
    with zipfile.ZipFile(path) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    text = re.sub(r"</w:p>", "\n", xml)
    text = re.sub(r"<[^>]+>", "", text)
    for old, new in (("&lt;", "<"), ("&gt;", ">"), ("&amp;", "&"), ("&quot;", '"')):
        text = text.replace(old, new)
    return cleanup(text)


def utf16_text(data: bytes) -> str:
    chars: list[str] = []
    chunks: list[str] = []
    i = 0
    while i + 1 < len(data):
        code = data[i] | (data[i + 1] << 8)
        ok = code in (9, 10, 13) or 32 <= code < 0xD800 or 0x4E00 <= code <= 0x9FFF
        if ok:
            chars.append("\n" if code in (10, 13) else chr(code))
            i += 2
            continue
        if len(chars) >= 12:
            chunks.append("".join(chars))
        chars = []
        i += 2
    if len(chars) >= 12:
        chunks.append("".join(chars))
    return cleanup("\n".join(chunks))


def cleanup(text: str) -> str:
    text = text.replace("\u0000", "")
    text = re.sub(r"[ \t\u3000]{2,}", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def pptx_text(path: Path) -> str:
    parts = []
    with zipfile.ZipFile(path) as zf:
        slides = sorted(
            name
            for name in zf.namelist()
            if name.startswith("ppt/slides/slide") and name.endswith(".xml")
        )
        for name in slides:
            xml = zf.read(name).decode("utf-8")
            xml = re.sub(r"</a:p>", "\n", xml)
            xml = re.sub(r"<[^>]+>", "", xml)
            parts.append(xml)
    return cleanup("\n".join(parts))


def file_text(path: Path) -> str:
    raw = path.read_bytes()
    if path.suffix.lower() == ".pptx" or (raw[:2] == b"PK" and path.suffix.lower() == ".ppt"):
        try:
            return pptx_text(path)
        except (zipfile.BadZipFile, KeyError):
            pass
    if raw[:2] == b"PK" or path.suffix.lower() == ".docx":
        try:
            return docx_text(path)
        except (zipfile.BadZipFile, KeyError):
            pass
    if path.suffix.lower() == ".txt":
        for encoding in ("utf-8", "gb18030"):
            try:
                return cleanup(raw.decode(encoding))
            except UnicodeDecodeError:
                continue
    return utf16_text(raw)


def extract_paper(paper: dict) -> str:
    source, text_path, _link = stem_paths(paper)
    if not source.is_file():
        return "缺原卷 " + paper["file"]
    if not SEVEN.is_file():
        raise SystemExit("缺少解压程序 " + str(SEVEN))
    with tempfile.TemporaryDirectory(prefix="paper-link-") as tmp:
        folder = Path(tmp)
        proc = subprocess.run(
            [str(SEVEN), "x", "-y", str(source), "-o" + str(folder)],
            capture_output=True,
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or b"").decode("utf-8", "replace")[:300]
            return "解压失败 " + paper["id"] + " " + err
        inner, note = choose_inner(folder)
        if inner is None:
            body = ""
        else:
            try:
                body = file_text(inner)
            except Exception as exc:  # noqa: BLE001 — 单卷失败不中断整批
                body = ""
                note = (note + " " if note else "") + "读文档失败:" + str(exc)
        inner_name = inner.name if inner else ""
    header = [
        "# paper_id: " + paper["id"],
        "# title: " + (paper.get("title") or ""),
        "# source: " + paper["file"],
        "# inner: " + inner_name,
        "# chars: " + str(len(body)),
    ]
    if note:
        header.append("# note: " + note)
    if len(body) < 400:
        header.append("# note: 抽出的文字太少，先不要写 reviewed。")
    text_path.write_text("\n".join(header) + "\n\n" + body + "\n", encoding="utf-8")
    return paper["id"] + " " + str(len(body)) + " " + inner_name


ALLOWED_WEIGHTS = (1.0, 0.7, 0.5, 0.4, 0.3, 0.2, 0.1)


def allowed_weight(value: float) -> bool:
    return any(abs(value - item) < 0.001 for item in ALLOWED_WEIGHTS)


def question_weight(links: list[dict]) -> float:
    return round(sum(float(item["weight"]) for item in links), 4)


def question_stems(text: str) -> list[tuple[str, str]]:
    body = text
    mark = body.find("一、选择题")
    if mark < 0:
        mark = body.find("一、单项选择")
    if mark >= 0:
        body = body[mark:]
    body = re.sub(r"第\s*\d+\s*页\s*/\s*共\s*\d+\s*页", "\n", body)
    parts = re.split(r"(?:^|\n)\s*(\d{1,2})\s*[\.．、]", body)
    found = []
    index = 1
    while index + 1 < len(parts):
        number = parts[index]
        chunk = re.sub(r"\s+", "", parts[index + 1])[:180]
        if chunk:
            found.append((number, chunk))
        index += 2
    return found


def rollup(paper: dict) -> list[str]:
    _source, _text, link_path = stem_paths(paper)
    if not link_path.is_file():
        raise SystemExit("还没有关联文件 " + str(link_path))
    data = load_json(link_path)
    known = point_index()
    problems = []
    totals: dict[str, dict] = defaultdict(lambda: {"weight": 0.0, "questions": []})
    for question in data.get("questions") or []:
        number = str(question.get("no") or "")
        links = question.get("links") or []
        if len(links) > 4:
            problems.append("题 " + number + " 超过 4 个考点")
        confidence = question.get("confidence") or ""
        if confidence not in {"high", "mid", "low"}:
            problems.append("题 " + number + " 缺少 confidence：high、mid 或 low")
        if links:
            total = question_weight(links)
            if abs(total - 1) > 0.02:
                problems.append("题 " + number + " 权重和是 " + format(total, ".3f"))
            roles = [link.get("role") for link in links]
            if "主考" not in roles:
                problems.append("题 " + number + " 没有主考")
        for link in links:
            point_id = link.get("point_id") or ""
            if point_id not in known:
                problems.append("题 " + number + " 没有这个考点 " + point_id)
                continue
            if link.get("role") not in {"主考", "兼考"}:
                problems.append("题 " + number + " 的角色只能是主考或兼考")
            weight = float(link["weight"])
            if not allowed_weight(weight):
                problems.append("题 " + number + " 权重只能是 1、0.7、0.5、0.4、0.3、0.2、0.1")
            totals[point_id]["weight"] += weight
            totals[point_id]["questions"].append(number)
    data["paper_id"] = paper["id"]
    data["source_file"] = paper["file"]
    data["title"] = paper.get("title") or ""
    data["year"] = paper.get("year") or ""
    data["region"] = paper.get("region") or ""
    data["points_fingerprint"] = fingerprint()
    data["points"] = [
        {
            "point_id": point_id,
            "name": known[point_id]["name"],
            "weight": round(info["weight"], 4),
            "questions": info["questions"],
        }
        for point_id, info in sorted(totals.items(), key=lambda item: (-item[1]["weight"], item[0]))
    ]
    data["updated"] = __import__("time").strftime("%Y-%m-%d")
    save_json(link_path, data)
    return problems


def suggest(point_ids: list[str], top: int) -> int:
    known = point_index()
    current = fingerprint()
    wanted = set(point_ids)
    missing = [point_id for point_id in point_ids if point_id not in known]
    if missing:
        print("这些考点不在教材里：" + "、".join(missing))
        return 1
    rows = []
    for paper in catalog():
        _source, _text, link_path = stem_paths(paper)
        if not link_path.is_file():
            continue
        data = load_json(link_path)
        title = (paper.get("title") or "") + (data.get("title") or "")
        if "解析" in title:
            continue
        if data.get("status") != "reviewed":
            continue
        stale = data.get("points_fingerprint") != current
        for question in data.get("questions") or []:
            if question.get("confidence") == "low":
                continue
            for link in question.get("links") or []:
                if link.get("point_id") not in wanted:
                    continue
                rows.append(
                    (
                        0 if link.get("role") == "主考" else 1,
                        -float(link["weight"]),
                        link["point_id"],
                        paper["id"],
                        str(paper.get("year") or ""),
                        str(paper.get("region") or ""),
                        str(question.get("no") or ""),
                        link.get("role") or "",
                        stale,
                    )
                )
    if not rows:
        print("还没有 reviewed 的关联能覆盖这些考点。")
        return 0
    rows.sort(key=lambda item: (item[2], item[0], item[1], item[4], item[3]))
    shown = 0
    last = ""
    for _rank, neg_weight, point_id, paper_id, year, region, number, role, stale in rows:
        if point_id != last:
            print(point_id + " " + known[point_id]["name"])
            last = point_id
            shown = 0
        if shown >= top:
            continue
        mark = " 考点表已变" if stale else ""
        print(f"  {-neg_weight:.1f} {role}  {paper_id}  {year} {region}  题 {number}{mark}")
        shown += 1
    return 0


def cmd_points(book: str) -> None:
    for book_id, point in iter_points():
        if book and book_id != book:
            continue
        print(point["id"] + "\t" + (point.get("name") or ""))


def cmd_pending() -> None:
    counts = {"no_text": 0, "no_link": 0, "reviewed": 0, "other": 0}
    waiting = []
    for paper in catalog():
        _source, text_path, link_path = stem_paths(paper)
        if not text_path.is_file():
            counts["no_text"] += 1
            waiting.append(paper["id"] + " 缺文本 " + (paper.get("title") or ""))
            continue
        if not link_path.is_file():
            counts["no_link"] += 1
            waiting.append(paper["id"] + " 缺关联 " + (paper.get("title") or ""))
            continue
        status = load_json(link_path).get("status") or ""
        if status == "reviewed":
            counts["reviewed"] += 1
        else:
            counts["other"] += 1
            waiting.append(paper["id"] + " " + status + " " + (paper.get("title") or ""))
    print(
        "缺文本 {no_text}，缺关联 {no_link}，reviewed {reviewed}，其他 {other}".format(**counts)
    )
    for line in waiting[:40]:
        print(line)
    if len(waiting) > 40:
        print("还有 " + str(len(waiting) - 40) + " 条")


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)

    extract = sub.add_parser("extract")
    extract.add_argument("--paper")
    extract.add_argument("--missing", action="store_true")

    roll = sub.add_parser("rollup")
    roll.add_argument("--paper", required=True)

    sug = sub.add_parser("suggest")
    sug.add_argument("--point", action="append", required=True)
    sug.add_argument("--top", type=int, default=8)

    pts = sub.add_parser("points")
    pts.add_argument("--book", default="")

    sub.add_parser("pending")
    stems = sub.add_parser("stems")
    stems.add_argument("--paper", required=True)
    args = parser.parse_args()

    if args.cmd == "points":
        cmd_points(args.book)
        return 0
    if args.cmd == "pending":
        cmd_pending()
        return 0
    if args.cmd == "stems":
        _source, text_path, _link = stem_paths(paper_of(args.paper))
        if not text_path.is_file():
            raise SystemExit("还没有文本 " + str(text_path))
        text = text_path.read_text(encoding="utf-8")
        found = question_stems(text)
        print("题干 " + str(len(found)))
        for number, chunk in found:
            print(number + " " + chunk)
        return 0
    if args.cmd == "suggest":
        return suggest(args.point, args.top)
    if args.cmd == "rollup":
        problems = rollup(paper_of(args.paper))
        if problems:
            print("\n".join(problems))
            return 1
        print("已重算 " + args.paper)
        return 0
    papers = []
    if args.paper:
        papers.append(paper_of(args.paper))
    elif args.missing:
        for paper in catalog():
            _source, text_path, _link = stem_paths(paper)
            if not text_path.is_file():
                papers.append(paper)
    else:
        raise SystemExit("extract 需要 --paper 或 --missing")
    for index, paper in enumerate(papers, start=1):
        print(f"[{index}/{len(papers)}] " + extract_paper(paper), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
