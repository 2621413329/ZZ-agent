# -*- coding: utf-8 -*-
"""由 catalog.json 生成 index.json 和 索引.md。

catalog.json 和 原卷/ 是模考清单真源。这两个索引禁止手改。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
CATALOG = HERE / "catalog.json"
INDEX_JSON = HERE / "index.json"
INDEX_MD = HERE / "索引.md"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_catalog() -> dict:
    return json.loads(CATALOG.read_text(encoding="utf-8"))


def check_papers(doc: dict) -> list[str]:
    problems = []
    seen = set()
    for paper in doc.get("papers", []):
        site_id = str(paper.get("site_id", ""))
        title = paper.get("title") or site_id
        if site_id in seen:
            problems.append(f"重复 site_id {site_id} {title}")
        seen.add(site_id)
        rel = paper.get("file") or ""
        if paper.get("status") != "ok":
            problems.append(f"{title} 状态是 {paper.get('status') or '空'}：{paper.get('error') or ''}".rstrip())
            continue
        if not rel:
            problems.append(f"{title} 没有 file")
            continue
        path = HERE / rel
        if not path.is_file():
            problems.append(f"缺文件 {rel}")
            continue
        size = path.stat().st_size
        expected = int(paper.get("bytes") or 0)
        if expected and size != expected:
            problems.append(f"大小不符 {rel} 磁盘 {size} 清单 {expected}")
    return problems


def build_payload(doc: dict) -> dict:
    papers = list(doc.get("papers", []))
    by_year = defaultdict(int)
    by_region = defaultdict(int)
    ok = 0
    for paper in papers:
        by_year[str(paper.get("year") or "未知年份")] += 1
        by_region[str(paper.get("region") or "未标卷别")] += 1
        if paper.get("status") == "ok":
            ok += 1
    return {
        "generated_from": "catalog.json",
        "catalog_sha256": digest(CATALOG),
        "source": doc.get("source", ""),
        "updated": doc.get("updated", ""),
        "count": len(papers),
        "ok": ok,
        "by_year": dict(sorted(by_year.items(), reverse=True)),
        "by_region": dict(sorted(by_region.items())),
        "papers": papers,
    }


def mb(n: int) -> str:
    if not n:
        return ""
    return f"{n / 1048576:.2f} MB"


def write_md(payload: dict) -> None:
    lines = [
        "# 政治模考索引",
        "",
        "这个文件由 `build_index.py` 生成，禁止手改。清单真源是同目录的 `catalog.json`，原卷在 `原卷/`。",
        "",
        "用法：按年份和卷别找模考、联考、押题。引用时写年份、卷别和文件名。卷内答案未经官方核对，不能当采分依据。考点只用教材 `points.json` 的 id。",
        "",
        f"共 {payload['count']} 份，已落地 {payload['ok']} 份。清单日期 {payload['updated']}。来源 {payload['source']}",
        "",
        "## 按年份",
        "",
    ]
    grouped = defaultdict(list)
    for paper in payload["papers"]:
        grouped[str(paper.get("year") or "未知年份")].append(paper)
    for year in sorted(grouped, reverse=True):
        rows = sorted(
            grouped[year],
            key=lambda p: (str(p.get("region")), str(p.get("variant")), str(p.get("site_id"))),
        )
        lines.append(f"### {year}（{len(rows)}）")
        lines.append("")
        lines.append("| 卷别 | 版本 | 标题 | 文件 | 大小 | 状态 |")
        lines.append("|---|---|---|---|---|---|")
        for paper in rows:
            lines.append(
                "| {region} | {variant} | {title} | `{file}` | {size} | {status} |".format(
                    region=paper.get("region") or "",
                    variant=paper.get("variant") or "",
                    title=paper.get("title") or "",
                    file=paper.get("file") or "",
                    size=mb(int(paper.get("bytes") or 0)) or (paper.get("listed_size") or ""),
                    status=paper.get("status") or "",
                )
            )
        lines.append("")

    lines.append("## 按卷别")
    lines.append("")
    lines.append("| 卷别 | 份数 | 年份 |")
    lines.append("|---|---|---|")
    region_years = defaultdict(list)
    for paper in payload["papers"]:
        region_years[str(paper.get("region") or "未标卷别")].append(str(paper.get("year") or ""))
    for region in sorted(region_years):
        years = sorted(set(region_years[region]), reverse=True)
        lines.append(f"| {region} | {len(region_years[region])} | {'、'.join(years)} |")
    lines.append("")
    INDEX_MD.write_text("\n".join(lines), encoding="utf-8")


def write_outputs(doc: dict) -> dict:
    payload = build_payload(doc)
    INDEX_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_md(payload)
    return payload


def check_index(doc: dict) -> list[str]:
    problems = check_papers(doc)
    if not INDEX_JSON.is_file():
        problems.append("缺少 index.json，运行 build_index.py")
        return problems
    payload = json.loads(INDEX_JSON.read_text(encoding="utf-8"))
    current = digest(CATALOG)
    if payload.get("catalog_sha256") != current:
        problems.append("index.json 与 catalog.json 不一致，运行 build_index.py")
    if not INDEX_MD.is_file():
        problems.append("缺少 索引.md，运行 build_index.py")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="只检查，不写索引")
    args = parser.parse_args()
    if not CATALOG.is_file():
        print("缺少 catalog.json", file=sys.stderr)
        return 1
    doc = load_catalog()
    if args.check:
        problems = check_index(doc)
        if problems:
            print("\n".join(problems))
            return 1
        print(f"索引与清单一致，{len(doc.get('papers', []))} 份")
        return 0
    problems = check_papers(doc)
    payload = write_outputs(doc)
    print(f"已写 index.json 和 索引.md，{payload['count']} 份，落地 {payload['ok']} 份")
    if problems:
        print("清单里还有这些问题：", file=sys.stderr)
        print("\n".join(problems), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
