# -*- coding: utf-8 -*-
"""paper-point-link 的模型调用入口。

读 JSON（参数或 stdin），写 JSON 到 stdout。不判断某题该挂哪个考点；
那一步由模型读题后填进 put_links。

用法：
  python tool.py '{"action":"pending","lib":"模考"}'
  python tool.py --file req.json
  echo {...} | python tool.py
"""
from __future__ import annotations

import argparse
import io
import json
import sys
from pathlib import Path
from typing import Any

# Windows 控制台默认编码常不是 utf-8；工具约定全程 utf-8 JSON。
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

SCRIPT = Path(__file__).resolve()
sys.path.insert(0, str(SCRIPT.parent))
import link_paper as lp  # noqa: E402

ACTIONS = (
    "pending",
    "extract",
    "points",
    "stems",
    "suggest",
    "put_links",
    "import_ready",
)


def ok(data: dict[str, Any] | None = None, **extra: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"ok": True}
    if data:
        out.update(data)
    out.update(extra)
    return out


def fail(message: str, **extra: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"ok": False, "error": message}
    out.update(extra)
    return out


def _lib(req: dict) -> str | None:
    return lp.normalize_lib(req.get("lib") or None)


def action_pending(req: dict) -> dict:
    chosen = _lib(req)
    names = (chosen,) if chosen else lp.LIBS
    libraries = []
    for name in names:
        counts = {"no_text": 0, "no_link": 0, "reviewed": 0, "other": 0}
        waiting = []
        for paper in lp.papers_in(name):
            _source, text_path, link_path = lp.stem_paths(paper)
            if not text_path.is_file():
                counts["no_text"] += 1
                waiting.append({"paper_id": paper["id"], "reason": "缺文本", "title": paper.get("title") or ""})
                continue
            if not link_path.is_file():
                counts["no_link"] += 1
                waiting.append({"paper_id": paper["id"], "reason": "缺关联", "title": paper.get("title") or ""})
                continue
            status = lp.load_json(link_path).get("status") or ""
            if status == "reviewed":
                counts["reviewed"] += 1
            else:
                counts["other"] += 1
                waiting.append(
                    {
                        "paper_id": paper["id"],
                        "reason": status or "未复核",
                        "title": paper.get("title") or "",
                    }
                )
        libraries.append({"lib": name, "counts": counts, "waiting": waiting})
    return ok(libraries=libraries)


def action_extract(req: dict) -> dict:
    lib = _lib(req)
    papers = []
    if req.get("paper"):
        papers.append(lp.paper_of(str(req["paper"]), lib))
    elif req.get("missing"):
        for paper in lp.papers_in(lib):
            _source, text_path, _link = lp.stem_paths(paper)
            if not text_path.is_file():
                papers.append(paper)
    else:
        return fail("extract 需要 paper 或 missing=true")
    results = []
    for paper in papers:
        message = lp.extract_paper(paper)
        _source, text_path, _link = lp.stem_paths(paper)
        results.append(
            {
                "paper_id": paper["id"],
                "message": message,
                "text_path": str(text_path) if text_path.is_file() else "",
                "chars": text_path.read_text(encoding="utf-8").count("\n") if text_path.is_file() else 0,
            }
        )
    return ok(results=results)


def action_points(req: dict) -> dict:
    book = (req.get("book") or "").strip()
    rows = []
    for book_id, point in lp.iter_points():
        if book and book_id != book:
            continue
        rows.append({"book": book_id, "point_id": point["id"], "name": point.get("name") or ""})
    return ok(book=book or None, points=rows)


def action_stems(req: dict) -> dict:
    if not req.get("paper"):
        return fail("stems 需要 paper")
    paper = lp.paper_of(str(req["paper"]), _lib(req))
    _source, text_path, _link = lp.stem_paths(paper)
    if not text_path.is_file():
        return fail("还没有文本", paper_id=paper["id"], text_path=str(text_path))
    text = text_path.read_text(encoding="utf-8")
    found = [{"no": number, "stem": chunk} for number, chunk in lp.question_stems(text)]
    return ok(paper_id=paper["id"], text_path=str(text_path), stems=found)


def action_suggest(req: dict) -> dict:
    points = req.get("points") or req.get("point") or []
    if isinstance(points, str):
        points = [points]
    if not points:
        return fail("suggest 需要 points（考点 id 列表）")
    known = lp.point_index()
    current = lp.fingerprint()
    missing = [pid for pid in points if pid not in known]
    if missing:
        return fail("这些考点不在教材里", missing=missing)
    wanted = set(points)
    top = int(req.get("top") or 8)
    lib = _lib(req)
    rows = []
    for paper in lp.papers_in(lib):
        title = paper.get("title") or ""
        if "解析" in title:
            continue
        _source, _text, link_path = lp.stem_paths(paper)
        if not link_path.is_file():
            continue
        data = lp.load_json(link_path)
        if data.get("status") != "reviewed":
            continue
        stale = (data.get("points_fingerprint") or "") != current
        for question in data.get("questions") or []:
            if (question.get("confidence") or "") == "low":
                continue
            for link in question.get("links") or []:
                point_id = link.get("point_id") or ""
                if point_id not in wanted:
                    continue
                rows.append(
                    {
                        "point_id": point_id,
                        "point_name": known[point_id]["name"],
                        "weight": float(link["weight"]),
                        "role": link.get("role") or "",
                        "paper_id": paper["id"],
                        "year": str(paper.get("year") or ""),
                        "region": str(paper.get("region") or ""),
                        "no": str(question.get("no") or ""),
                        "stale": stale,
                    }
                )
    rows.sort(key=lambda item: (item["point_id"], 0 if item["role"] == "主考" else 1, -item["weight"], item["paper_id"]))
    by_point: dict[str, list] = {}
    for row in rows:
        bucket = by_point.setdefault(row["point_id"], [])
        if len(bucket) >= top:
            continue
        bucket.append(row)
    return ok(suggestions=by_point)


def _normalize_question(raw: dict) -> dict:
    question = {
        "no": str(raw.get("no") or ""),
        "locator": (raw.get("locator") or "")[:20],
        "confidence": raw.get("confidence") or "",
        "links": [],
    }
    if raw.get("gap"):
        question["gap"] = raw["gap"]
    for link in raw.get("links") or []:
        question["links"].append(
            {
                "point_id": link.get("point_id") or "",
                "weight": float(link["weight"]),
                "role": link.get("role") or "",
            }
        )
    return question


def action_put_links(req: dict) -> dict:
    if not req.get("paper"):
        return fail("put_links 需要 paper")
    questions = req.get("questions")
    if not isinstance(questions, list) or not questions:
        return fail("put_links 需要 questions 数组；模型读题后填 links，工具只落盘和校验")
    status = req.get("status") or "draft"
    if status not in {"draft", "reviewed", "no_text"}:
        return fail("status 只能是 draft、reviewed 或 no_text")

    paper = lp.paper_of(str(req["paper"]), _lib(req))
    _source, text_path, link_path = lp.stem_paths(paper)
    if status == "reviewed" and (not text_path.is_file() or "抽出的文字太少" in text_path.read_text(encoding="utf-8")[:400]):
        return fail("文本不足，不能写成 reviewed", paper_id=paper["id"], text_path=str(text_path))

    data: dict[str, Any] = {}
    if link_path.is_file():
        data = lp.load_json(link_path)
    data["paper_id"] = paper["id"]
    data["source_file"] = paper["file"]
    data["title"] = paper.get("title") or ""
    data["year"] = paper.get("year") or ""
    data["region"] = paper.get("region") or ""
    if req.get("curriculum"):
        data["curriculum"] = req["curriculum"]
    data["status"] = status
    if status == "no_text":
        data["questions"] = []
    else:
        data["questions"] = [_normalize_question(item) for item in questions]

    lp.save_json(link_path, data)
    problems = lp.rollup(paper)
    if problems:
        # rollup 仍会写出 points；失败时把 status 退回 draft，避免半成品进派题。
        fresh = lp.load_json(link_path)
        if status == "reviewed":
            fresh["status"] = "draft"
            lp.save_json(link_path, fresh)
        return fail(
            "rollup 未通过",
            paper_id=paper["id"],
            link_path=str(link_path),
            problems=problems,
            status=fresh.get("status"),
        )
    fresh = lp.load_json(link_path)
    point_ids = {
        str(q.get("no") or ""): [link["point_id"] for link in (q.get("links") or [])]
        for q in fresh.get("questions") or []
    }
    return ok(
        paper_id=paper["id"],
        link_path=str(link_path),
        status=fresh.get("status"),
        question_count=len(fresh.get("questions") or []),
        point_ids=point_ids,
        points_fingerprint=fresh.get("points_fingerprint"),
    )


def action_import_ready(req: dict) -> dict:
    """入库硬闸：只有 reviewed 且 fingerprint 未过期才放行。"""
    if not req.get("paper"):
        return fail("import_ready 需要 paper")
    paper = lp.paper_of(str(req["paper"]), _lib(req))
    _source, text_path, link_path = lp.stem_paths(paper)
    reasons = []
    if not text_path.is_file():
        reasons.append("缺文本")
    if not link_path.is_file():
        reasons.append("缺关联")
        return fail("不能入库", paper_id=paper["id"], ready=False, reasons=reasons)

    data = lp.load_json(link_path)
    status = data.get("status") or ""
    if status != "reviewed":
        reasons.append("status 不是 reviewed：" + (status or "空"))
    current = lp.fingerprint()
    if (data.get("points_fingerprint") or "") != current:
        reasons.append("points_fingerprint 已过期，对照新考点表改完再 rollup")
    if not data.get("questions"):
        reasons.append("questions 为空")
    point_ids = {
        str(q.get("no") or ""): [link["point_id"] for link in (q.get("links") or [])]
        for q in data.get("questions") or []
    }
    if reasons:
        return fail(
            "不能入库",
            paper_id=paper["id"],
            ready=False,
            reasons=reasons,
            status=status,
            link_path=str(link_path),
            point_ids=point_ids,
        )
    return ok(
        paper_id=paper["id"],
        ready=True,
        status=status,
        link_path=str(link_path),
        point_ids=point_ids,
        question_count=len(data.get("questions") or []),
    )


HANDLERS = {
    "pending": action_pending,
    "extract": action_extract,
    "points": action_points,
    "stems": action_stems,
    "suggest": action_suggest,
    "put_links": action_put_links,
    "import_ready": action_import_ready,
}


def dispatch(req: dict) -> dict:
    action = (req.get("action") or "").strip()
    if action not in HANDLERS:
        return fail("未知 action", action=action, allowed=list(ACTIONS))
    try:
        return HANDLERS[action](req)
    except SystemExit as exc:
        return fail(str(exc) or "已中止")
    except Exception as exc:  # noqa: BLE001 — 工具边界统一 JSON
        return fail(type(exc).__name__ + ": " + str(exc))


def read_request(argv: list[str]) -> dict:
    parser = argparse.ArgumentParser(description="paper-point-link 模型工具")
    parser.add_argument("json", nargs="?", help="一整段 JSON 请求")
    parser.add_argument("--file", "-f", help="从文件读 JSON 请求")
    args = parser.parse_args(argv)
    if args.file:
        return json.loads(Path(args.file).read_text(encoding="utf-8"))
    if args.json:
        return json.loads(args.json)
    raw = sys.stdin.read().strip()
    if not raw:
        raise SystemExit('缺少请求。示例：python tool.py \'{"action":"pending"}\'')
    return json.loads(raw)


def main(argv: list[str] | None = None) -> int:
    try:
        req = read_request(argv if argv is not None else sys.argv[1:])
    except (json.JSONDecodeError, SystemExit) as exc:
        payload = fail(str(exc))
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 1
    payload = dispatch(req)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if payload.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
