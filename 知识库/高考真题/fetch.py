# -*- coding: utf-8 -*-
"""从第一试卷网政治高考列表拉取免费原卷，写入 catalog.json。

只收集列表页和详情页上公开的本地下载地址。已存在且大小不为 0 的文件跳过。
拉完后运行同目录的 build_index.py。索引文件不要手改。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import ssl
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIST_URL = "https://www.shijuan1.com/a/sjzzgk/"
ORIGIN = "https://www.shijuan1.com"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
)

ITEM_RE = re.compile(
    r"""href=['"](?:https?:)?(?://www\.shijuan1\.com)?(/a/sjzzgk/(\d+)\.html)['"][^>]*>(.*?)</a>""",
    re.I | re.S,
)
PAGE_RE = re.compile(r"""href=['"](list_\d+_\d+\.html)['"]""", re.I)
DOWN_RE = re.compile(
    r"""href=['"]((?:https?:)?(?://www\.shijuan1\.com)?/uploads/[^'"]+)['"]""",
    re.I,
)
META_RE = re.compile(r"<small>(.*?)</small>\s*<span>(.*?)</span>", re.S)
TAG_RE = re.compile(r"<[^>]+>")
YEAR_RE = re.compile(r"(20\d{2}|19\d{2})")
REGION_RE = re.compile(r"[（(]([^）)]+)[）)]")


def decode_html(raw: bytes) -> str:
    for name in ("gb18030", "gbk", "utf-8"):
        try:
            return raw.decode(name)
        except UnicodeDecodeError:
            continue
    return raw.decode("gb18030", errors="replace")


def fetch(url: str, timeout: int, retries: int = 3) -> bytes:
    last = None
    for attempt in range(retries):
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": UA,
                "Referer": LIST_URL,
                "Accept": "*/*",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except (urllib.error.URLError, TimeoutError, ssl.SSLError) as exc:
            last = exc
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"获取失败 {url}: {last}")


def clean_text(value: str) -> str:
    text = TAG_RE.sub("", value)
    return re.sub(r"\s+", " ", text).strip()


def abs_url(href: str) -> str:
    if href.startswith("http"):
        return href
    if href.startswith("//"):
        return "https:" + href
    return ORIGIN + href


def list_pages() -> list[str]:
    first = decode_html(fetch(LIST_URL, 30))
    pages = [LIST_URL]
    seen = set()
    for href in PAGE_RE.findall(first):
        url = abs_url("/a/sjzzgk/" + href)
        if url not in seen:
            seen.add(url)
            pages.append(url)
    pages.sort(key=lambda u: (0 if u == LIST_URL else int(re.search(r"_(\d+)\.html", u).group(1))))
    return pages


def parse_list(html: str) -> list[dict]:
    found = []
    seen = set()
    for href, site_id, title_html in ITEM_RE.findall(html):
        title = clean_text(title_html)
        if not title or site_id in seen:
            continue
        seen.add(site_id)
        found.append(
            {
                "site_id": site_id,
                "title": title,
                "page_url": abs_url(href),
            }
        )
    return found


def parse_detail(html: str) -> dict:
    meta = {}
    for key_html, val_html in META_RE.findall(html):
        key = clean_text(key_html).rstrip("：:")
        meta[key] = clean_text(val_html)
    downs = [abs_url(href) for href in DOWN_RE.findall(html)]
    return {"meta": meta, "download_url": downs[0] if downs else "", "title": paper_h2(html)}


VARIANTS = (
    "含解析版",
    "解析版",
    "原卷版",
    "含答案",
    "参考答案",
    "答案",
    "解析",
    "原卷",
    "word版",
)
PROVINCES = (
    "黑龙江",
    "内蒙古",
    "黑吉辽蒙",
    "陕晋青宁",
    "北京",
    "天津",
    "上海",
    "重庆",
    "河北",
    "山西",
    "辽宁",
    "吉林",
    "江苏",
    "浙江",
    "安徽",
    "福建",
    "江西",
    "山东",
    "河南",
    "湖北",
    "湖南",
    "广东",
    "海南",
    "四川",
    "贵州",
    "云南",
    "陕西",
    "甘肃",
    "青海",
    "广西",
    "西藏",
    "宁夏",
    "新疆",
)
NUMERALS = {
    "1": "Ⅰ",
    "2": "Ⅱ",
    "3": "Ⅲ",
    "i": "Ⅰ",
    "ii": "Ⅱ",
    "iii": "Ⅲ",
    "Ⅰ": "Ⅰ",
    "Ⅱ": "Ⅱ",
    "Ⅲ": "Ⅲ",
    "ⅰ": "Ⅰ",
    "ⅱ": "Ⅱ",
    "ⅲ": "Ⅲ",
    "一": "Ⅰ",
    "二": "Ⅱ",
    "三": "Ⅲ",
    "甲": "甲",
    "乙": "乙",
    "丙": "丙",
}
H2_RE = re.compile(r"<h2>(.*?)</h2>", re.S)


def paper_h2(html: str) -> str:
    found = H2_RE.search(html)
    return clean_text(found.group(1)) if found else ""


def split_variant(title: str) -> tuple[str, str]:
    variant = ""

    def repl(match: re.Match) -> str:
        nonlocal variant
        inner = re.sub(r"\s+", "", match.group(1))
        for name in VARIANTS:
            if name in inner:
                variant = variant or name
                return ""
        return match.group(0)

    body = re.sub(r"[（(]([^）)]*)[）)]?", repl, title)
    return body, variant


def canon_numeral(token: str) -> str:
    compact = re.sub(r"\s+", "", token)
    key = compact.lower() if compact.isascii() else compact
    return NUMERALS.get(key, compact)


def classify_title(title: str) -> tuple[str, str, str]:
    year_m = YEAR_RE.search(title)
    year = year_m.group(1) if year_m else "未知年份"
    body, variant = split_variant(title)
    if not variant:
        flat = re.sub(r"\s+", "", title)
        for name in VARIANTS:
            if name in flat:
                variant = name
                break
    text = re.sub(r"\s+", "", body)

    region = ""
    new = re.search(r"新课标([ⅰⅱⅲⅠⅡⅢiI1-3]+)", text)
    if new:
        region = "新课标" + canon_numeral(new.group(1))
    if not region:
        national = re.search(r"全国([甲乙丙一二三ⅠⅡⅢ])", text)
        if national:
            region = "全国" + canon_numeral(national.group(1))
    if not region and "五省" in text:
        region = "新课标五省"
    if not region:
        for name in PROVINCES:
            if name in text:
                region = name
                break
    if not region and "新课标" in text:
        region = "新课标"
    if not region and "全国" in text:
        region = "全国"
    if not region:
        for word, label in (
            ("海淀", "北京海淀"),
            ("东城", "北京东城"),
            ("西城", "北京西城"),
            ("朝阳区", "北京朝阳"),
            ("长春", "吉林长春"),
            ("苏锡常镇", "苏锡常镇"),
        ):
            if word in text:
                region = label
                break
    if not region and "专题" in text:
        region = "专题"
    if not region and "押题" in text:
        region = "押题"
    if not region and ("一模" in text or "期中" in text):
        region = "区模"
    if not region and "压轴" in text:
        region = "压轴"
    if not region:
        for part in REGION_RE.findall(title):
            part = re.sub(r"\s+", "", part)
            part = re.sub(r"卷$", "", part)
            if not part or any(name in part for name in VARIANTS):
                continue
            if part in {"甲", "乙", "丙"}:
                region = "全国" + part
            else:
                region = part
            break
    if not region:
        region = "未标卷别"

    month = re.search(r"(11月|1月|4月|6月|7月)", text)
    if month and region == "浙江":
        region = "浙江" + month.group(1)
    return year, region, variant


def split_title(title: str) -> tuple[str, str]:
    year, region, _variant = classify_title(title)
    return year, region


def safe_part(text: str) -> str:
    text = re.sub(r'[\\/:*?"<>|]', "_", text)
    text = text.strip(" .")
    return text or "未命名"


def sniff(head: bytes) -> str:
    if head.startswith(b"Rar!"):
        return "rar"
    if head.startswith(b"PK\x03\x04"):
        return "zip"
    if head.startswith(b"\xd0\xcf\x11\xe0"):
        return "ole"
    if head.lstrip()[:1] == b"<" or head.lstrip()[:5].lower() == b"<!doc":
        return "html"
    if head.startswith(b"%PDF"):
        return "pdf"
    return "bin"


def download_file(url: str, dest: Path) -> dict:
    raw = fetch(url, 180)
    kind = sniff(raw[:16])
    if kind == "html" or len(raw) < 1024:
        snippet = raw[:180].decode("utf-8", errors="replace").replace("\n", " ")
        return {
            "status": "bad_payload",
            "bytes": len(raw),
            "sha256": "",
            "kind": kind,
            "error": snippet,
        }
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(raw)
    return {
        "status": "ok",
        "bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "kind": kind,
        "error": "",
    }


def make_doc(papers: list[dict]) -> dict:
    ordered = sorted(
        papers,
        key=lambda p: (p.get("year", ""), p.get("region", ""), p.get("site_id", "")),
        reverse=True,
    )
    return {
        "updated": time.strftime("%Y-%m-%d"),
        "source": LIST_URL,
        "source_name": "第一试卷网",
        "subject": "思想政治",
        "note": (
            "政治高考原卷目录。文件来自该站公开的免费本地下载。"
            "只供本校错题诊断检索，不对外分发。"
            "卷面和其中的答案未经官方核对，不能当采分依据，也不能当考点真源。"
            "考点只以教材 points.json 为准。本文件是高考真题的清单真源；索引由 build_index.py 生成，禁止手改。"
        ),
        "count": len(ordered),
        "papers": ordered,
    }


def load_catalog() -> dict:
    path = HERE / "catalog.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def save_catalog(doc: dict) -> None:
    path = HERE / "catalog.json"
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def file_rel(year: str, region: str, variant: str, site_id: str, ext: str) -> str:
    parts = [year, safe_part(region)]
    if variant:
        parts.append(safe_part(variant))
    parts.append(site_id)
    name = "_".join(parts) + ext
    return (Path("原卷") / year / name).as_posix()


def tidy() -> None:
    doc = load_catalog()
    papers = doc.get("papers", [])
    for index, paper in enumerate(papers, start=1):
        title = paper.get("title") or ""
        try:
            html = decode_html(fetch(paper["page_url"], 30))
            detail = parse_detail(html)
            if detail.get("title"):
                title = detail["title"]
                paper["title"] = title
        except Exception as exc:  # noqa: BLE001 — 单条标题失败仍用原标题整理
            paper["error"] = (paper.get("error") or "") + f" 标题未刷新:{exc}"
            print(f"[{index}/{len(papers)}] 标题失败 {paper.get('site_id')}: {exc}", flush=True)
        year, region, variant = classify_title(title)
        paper["year"] = year
        paper["region"] = region
        paper["variant"] = variant
        old_rel = paper.get("file") or ""
        ext = Path(old_rel).suffix.lower()
        if not ext and paper.get("download_url"):
            ext = Path(paper["download_url"].split("?")[0]).suffix.lower()
        new_rel = file_rel(year, region, variant, str(paper.get("site_id")), ext or ".bin")
        old_path = HERE / old_rel if old_rel else None
        new_path = HERE / new_rel
        if old_path and old_path.is_file():
            if old_path.resolve() != new_path.resolve():
                new_path.parent.mkdir(parents=True, exist_ok=True)
                if new_path.exists():
                    new_path.unlink()
                old_path.rename(new_path)
            paper["file"] = new_rel
        if index % 20 == 0:
            print(f"[{index}/{len(papers)}] {year} {region} {variant} {title}", flush=True)
        time.sleep(0.12)
    root = HERE / "原卷"
    for folder in sorted(root.rglob("*"), reverse=True):
        if folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()
    save_catalog(make_doc(papers))
    print(f"已整理 {len(papers)} 条", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0, help="只处理前 N 条，0 表示全部")
    parser.add_argument("--tidy", action="store_true", help="只刷新标题和卷别，并按新卷别改文件名")
    args = parser.parse_args()
    if args.tidy:
        tidy()
        return

    pages = list_pages()
    print(f"列表页 {len(pages)}", flush=True)
    items = []
    seen = set()
    for url in pages:
        batch = parse_list(decode_html(fetch(url, 30)))
        for item in batch:
            if item["site_id"] in seen:
                continue
            seen.add(item["site_id"])
            items.append(item)
        print(f"  {url} -> 累计 {len(items)}", flush=True)
        time.sleep(0.2)

    if args.limit:
        items = items[: args.limit]

    previous = {p["site_id"]: p for p in load_catalog().get("papers", [])}
    papers = []
    for index, item in enumerate(items, start=1):
        old = previous.get(item["site_id"])
        year, region = split_title(item["title"])
        if old and old.get("status") == "ok" and old.get("file"):
            dest = HERE / old["file"]
            if dest.exists() and dest.stat().st_size > 1024:
                papers.append(old)
                print(f"[{index}/{len(items)}] 跳过 {item['title']}", flush=True)
                continue
        try:
            detail = parse_detail(decode_html(fetch(item["page_url"], 30)))
        except Exception as exc:  # noqa: BLE001 — 单条失败不中断整表
            papers.append(
                {
                    **item,
                    "year": year,
                    "region": region,
                    "status": "detail_failed",
                    "error": str(exc),
                }
            )
            print(f"[{index}/{len(items)}] 详情失败 {item['title']}: {exc}", flush=True)
            continue

        download_url = detail["download_url"]
        meta = detail["meta"]
        ext = Path(download_url.split("?")[0]).suffix.lower() if download_url else ""
        if ext not in {".rar", ".zip", ".doc", ".docx", ".pdf", ".wps"}:
            ext = ext or ".bin"
        rel = Path("原卷") / year / f"{year}_{safe_part(region)}_{item['site_id']}{ext}"
        record = {
            "id": f"SJ{item['site_id']}",
            "site_id": item["site_id"],
            "year": year,
            "region": region,
            "title": item["title"],
            "page_url": item["page_url"],
            "download_url": download_url,
            "listed_ext": meta.get("文件类型", ""),
            "listed_size": meta.get("资源大小", ""),
            "published": meta.get("发布时间", ""),
            "edition": meta.get("教材版本", ""),
            "license": meta.get("授权方式", ""),
            "file": rel.as_posix(),
            "bytes": 0,
            "sha256": "",
            "kind": "",
            "status": "no_url",
            "error": "",
        }
        if not download_url:
            papers.append(record)
            print(f"[{index}/{len(items)}] 无下载地址 {item['title']}", flush=True)
            continue
        try:
            got = download_file(download_url, HERE / rel)
        except Exception as exc:  # noqa: BLE001
            record["status"] = "download_failed"
            record["error"] = str(exc)
            papers.append(record)
            print(f"[{index}/{len(items)}] 下载失败 {item['title']}: {exc}", flush=True)
            continue
        record.update(
            {
                "bytes": got["bytes"],
                "sha256": got["sha256"],
                "kind": got["kind"],
                "status": got["status"],
                "error": got["error"],
            }
        )
        papers.append(record)
        print(f"[{index}/{len(items)}] {got['status']} {item['title']} {got['bytes']}", flush=True)
        if index % 10 == 0:
            save_catalog(make_doc(papers))
        time.sleep(0.15)

    doc = make_doc(papers)
    save_catalog(doc)
    ok = sum(1 for p in papers if p.get("status") == "ok")
    print(f"完成 {ok}/{len(papers)} 写入 catalog.json", flush=True)
    print("新卷还没有考点关联。用技能 paper-point-link 抽出文本并写同名 .关联.json。", flush=True)


if __name__ == "__main__":
    main()
