# -*- coding: utf-8 -*-
"""BM25 search over RAG chunks (concept lookup ONLY).

WARNING: Do NOT use these hits to mount exam questions onto points.
Mounting must follow scoring-intent / 采分点 via paper-point-link put_links.
For true links use: python 知识库/rag/suggest_points.py --question-id ... | --points ...

Examples:
  python 知识库/rag/search.py "市场调节的局限性" --mode point
  python 知识库/rag/search.py --rebuild-index
"""
from __future__ import annotations

import argparse
import json
import math
import pickle
import re
import sys
from collections import Counter
from pathlib import Path

RAG = Path(__file__).resolve().parent
CHUNKS = RAG / "chunks"
INDEX = RAG / "bm25_index.pkl"
_INDEX_CACHE: dict | None = None
_BM25_CACHE: dict = {}
_GRAPH_CACHE: dict | None = None
_POINT_BY_ID: dict | None = None

TOKEN_RE = re.compile(r"[A-Za-z0-9]+|[\u4e00-\u9fff]")


def tokenize(text: str) -> list[str]:
    parts = TOKEN_RE.findall(text or "")
    out: list[str] = []
    buf: list[str] = []
    for p in parts:
        if re.fullmatch(r"[A-Za-z0-9]+", p):
            if buf:
                out.extend(_zh_grams(buf))
                buf = []
            out.append(p.lower())
        else:
            buf.append(p)
    if buf:
        out.extend(_zh_grams(buf))
    return out


def _zh_grams(chars: list[str]) -> list[str]:
    grams = list(chars)
    for i in range(len(chars) - 1):
        grams.append(chars[i] + chars[i + 1])
    return grams


def load_jsonl(path: Path) -> list[dict]:
    if not path.exists() or path.stat().st_size == 0:
        return []
    rows = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def load_chunks(kinds: set[str] | None = None) -> list[dict]:
    files = {
        "point": CHUNKS / "points.jsonl",
        "page": CHUNKS / "pages.jsonl",
        "question": CHUNKS / "questions.jsonl",
    }
    rows = []
    for kind, path in files.items():
        if kinds is not None and kind not in kinds:
            continue
        for row in load_jsonl(path):
            rows.append(row)
    return rows


class BM25:
    def __init__(self, docs_tokens: list[list[str]], k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.b = b
        self.docs_tokens = docs_tokens
        self.N = len(docs_tokens)
        self.doc_len = [len(toks) for toks in docs_tokens]
        self.avgdl = sum(self.doc_len) / self.N if self.N else 0.0
        df: Counter = Counter()
        for toks in docs_tokens:
            df.update(set(toks))
        self.idf = {t: math.log(1 + (self.N - n + 0.5) / (n + 0.5)) for t, n in df.items()}
        self.doc_tf = [Counter(toks) for toks in docs_tokens]

    def score(self, query_tokens: list[str], idx: int) -> float:
        if not query_tokens or self.avgdl == 0:
            return 0.0
        tf = self.doc_tf[idx]
        dl = self.doc_len[idx]
        s = 0.0
        for t in query_tokens:
            if t not in tf:
                continue
            idf = self.idf.get(t, 0.0)
            freq = tf[t]
            s += idf * (freq * (self.k1 + 1)) / (freq + self.k1 * (1 - self.b + self.b * dl / self.avgdl))
        return s


def rebuild_index(kinds: set[str] | None = None) -> dict:
    global _INDEX_CACHE, _BM25_CACHE, _GRAPH_CACHE, _POINT_BY_ID
    chunks = load_chunks(kinds=kinds)
    indexed = []
    for c in chunks:
        if c["kind"] == "page" and not c.get("aligned"):
            continue
        indexed.append(c)
    tokens = [tokenize(c.get("text") or "") for c in indexed]
    payload = {
        "chunks": indexed,
        "tokens": tokens,
        "kinds": sorted({c["kind"] for c in indexed}),
    }
    INDEX.write_bytes(pickle.dumps(payload, protocol=pickle.HIGHEST_PROTOCOL))
    _INDEX_CACHE = payload
    _BM25_CACHE = {}
    _GRAPH_CACHE = None
    _POINT_BY_ID = None
    print("indexed", len(indexed), "kinds", payload["kinds"], "->", INDEX.relative_to(RAG.parent))
    return payload


def load_index(force: bool = False) -> dict:
    global _INDEX_CACHE
    if force or not INDEX.exists():
        return rebuild_index()
    if _INDEX_CACHE is None:
        _INDEX_CACHE = pickle.loads(INDEX.read_bytes())
    return _INDEX_CACHE


def build_point_graph(point_chunks: list[dict]) -> dict[str, dict]:
    graph = {}
    for row in point_chunks:
        pid = row["point_ids"][0]
        meta = row.get("meta") or {}
        graph[pid] = {
            "prereq": list(meta.get("prereq") or []),
            "part_of": list(meta.get("part_of") or []),
            "contrast": list(meta.get("contrast") or []),
            "teaching_role": meta.get("teaching_role"),
            "exam_hot": bool(meta.get("exam_hot")),
            "chunk": row,
        }
    return graph


def point_lookup() -> dict[str, dict]:
    global _POINT_BY_ID, _GRAPH_CACHE
    if _POINT_BY_ID is None:
        rows = load_jsonl(CHUNKS / "points.jsonl")
        _GRAPH_CACHE = build_point_graph(rows)
        _POINT_BY_ID = {pid: node["chunk"] for pid, node in _GRAPH_CACHE.items()}
    return _POINT_BY_ID


def _filtered_views(payload: dict, kinds: set[str], book: str | None, exclude_chunk_ids: set[str] | None):
    chunks, tokens = [], []
    for c, toks in zip(payload["chunks"], payload["tokens"]):
        if c["kind"] not in kinds:
            continue
        if book and c.get("book_id") != book:
            continue
        if exclude_chunk_ids and c.get("chunk_id") in exclude_chunk_ids:
            continue
        chunks.append(c)
        tokens.append(toks)
    return chunks, tokens


def _get_bm25(cache_key, tokens: list[list[str]]) -> BM25:
    bm25 = _BM25_CACHE.get(cache_key)
    if bm25 is None or bm25.N != len(tokens):
        bm25 = BM25(tokens)
        _BM25_CACHE[cache_key] = bm25
    return bm25


def _normalize(scores: dict[str, float]) -> dict[str, float]:
    if not scores:
        return {}
    mx = max(scores.values())
    if mx <= 0:
        return {k: 0.0 for k in scores}
    return {k: v / mx for k, v in scores.items()}


def _point_hit_from_chunk(score: float, chunk: dict, via: str, extra: dict | None = None) -> dict:
    meta = chunk.get("meta") or {}
    row = {
        "point_ids": list(chunk.get("point_ids") or []),
        "score": round(float(score), 4),
        "chunk_id": chunk["chunk_id"],
        "kind": chunk["kind"],
        "book_id": chunk.get("book_id"),
        "citation": chunk.get("citation") or {},
        "via": via,
        "name": meta.get("name") if chunk["kind"] == "point" else None,
        "preview": (chunk.get("text") or "")[:120],
    }
    if extra:
        row.update(extra)
    return row


def score_points(query: str, book: str | None = None, exclude_chunk_ids: set[str] | None = None) -> dict[str, float]:
    payload = load_index()
    kinds = {"point"}
    chunks, tokens = _filtered_views(payload, kinds, book, exclude_chunk_ids)
    if not chunks:
        return {}
    # When excluding chunks (leave-one-out), skip shared cache — lists differ.
    if exclude_chunk_ids:
        bm25 = BM25(tokens)
    else:
        cache_key = ("point", book or "", len(chunks))
        bm25 = _get_bm25(cache_key, tokens)
    qtoks = tokenize(query)
    out: dict[str, float] = {}
    for i, chunk in enumerate(chunks):
        s = bm25.score(qtoks, i)
        if s <= 0:
            continue
        meta = chunk.get("meta") or {}
        boost = 1.15
        if meta.get("teaching_role") == "主干":
            boost += 0.05
        if meta.get("exam_hot"):
            boost += 0.05
        pid = chunk["point_ids"][0]
        out[pid] = max(out.get(pid, 0.0), s * boost)
    return out


def score_bridge(
    query: str,
    book: str | None = None,
    exclude_chunk_ids: set[str] | None = None,
    question_top: int = 12,
) -> tuple[dict[str, float], dict[str, list[str]]]:
    """Question BM25 -> aggregate point scores. Returns scores and evidence qids per point.

    Leave-one-out: score on full question index, then drop excluded chunk_ids when aggregating.
    """
    payload = load_index()
    chunks, tokens = _filtered_views(payload, {"question"}, book, None)
    if not chunks:
        return {}, {}
    cache_key = ("question", book or "", len(chunks))
    bm25 = _get_bm25(cache_key, tokens)
    qtoks = tokenize(query)
    ranked = []
    excl = exclude_chunk_ids or set()
    for i, chunk in enumerate(chunks):
        if chunk.get("chunk_id") in excl:
            continue
        s = bm25.score(qtoks, i)
        if s > 0:
            ranked.append((s, chunk))
    ranked.sort(key=lambda x: -x[0])
    scores: dict[str, float] = {}
    evidence: dict[str, list[str]] = {}
    for s, chunk in ranked[:question_top]:
        qid = (chunk.get("citation") or {}).get("question_id") or chunk["chunk_id"]
        pids = chunk.get("point_ids") or []
        if not pids:
            continue
        # first listed point gets full score; others slight decay (bank order ~ primary)
        for j, pid in enumerate(pids):
            w = 1.0 if j == 0 else max(0.35, 0.7 - 0.1 * j)
            scores[pid] = scores.get(pid, 0.0) + s * w
            evidence.setdefault(pid, []).append(qid)
    return scores, evidence


def score_pages(query: str, book: str | None = None, page_top: int = 6) -> dict[str, float]:
    payload = load_index()
    chunks, tokens = _filtered_views(payload, {"page"}, book, None)
    if not chunks:
        return {}
    cache_key = ("page", book or "", len(chunks))
    bm25 = _get_bm25(cache_key, tokens)
    qtoks = tokenize(query)
    ranked = []
    for i, chunk in enumerate(chunks):
        s = bm25.score(qtoks, i)
        if s > 0 and chunk.get("aligned"):
            ranked.append((s, chunk))
    ranked.sort(key=lambda x: -x[0])
    scores: dict[str, float] = {}
    for s, chunk in ranked[:page_top]:
        for pid in chunk.get("point_ids") or []:
            scores[pid] = scores.get(pid, 0.0) + s * 0.5
    return scores


def expand_scores(seed_scores: dict[str, float], alpha: float = 0.22) -> dict[str, float]:
    global _GRAPH_CACHE
    if _GRAPH_CACHE is None:
        point_lookup()
    graph = _GRAPH_CACHE or {}
    out = dict(seed_scores)
    # expand from top seeds only
    seeds = sorted(seed_scores.items(), key=lambda x: -x[1])[:8]
    for pid, base in seeds:
        node = graph.get(pid) or {}
        for etype, coef in (("contrast", 0.9), ("prereq", 0.55), ("part_of", 0.5)):
            for tid in node.get(etype) or []:
                if tid not in graph:
                    continue
                add = base * alpha * coef
                if graph[tid].get("teaching_role") == "主干":
                    add *= 1.05
                out[tid] = max(out.get(tid, 0.0), add)
    return out


def _pack_results(
    scores: dict[str, float],
    via_map: dict[str, str],
    evidence: dict[str, list[str]] | None,
    top: int,
) -> list[dict]:
    lookup = point_lookup()
    ranked = sorted(scores.items(), key=lambda x: -x[1])[:top]
    hits = []
    for pid, score in ranked:
        chunk = lookup.get(pid)
        if not chunk:
            continue
        extra = {}
        if evidence and evidence.get(pid):
            extra["bridge_questions"] = evidence[pid][:5]
        hits.append(_point_hit_from_chunk(score, chunk, via_map.get(pid, "hit"), extra))
    return hits


def search(
    query: str,
    top: int = 8,
    kinds: set[str] | None = None,
    expand: bool = False,
    book: str | None = None,
    force_reindex: bool = False,
    mode: str = "hybrid",
    exclude_chunk_ids: set[str] | None = None,
    exclude_question_ids: set[str] | None = None,
) -> list[dict]:
    """mode: point | bridge | hybrid

    exclude_question_ids: leave-one-out for fair eval (bank question ids like E2026G3-01-Q01)
    """
    if force_reindex:
        load_index(force=True)
    else:
        load_index(force=False)

    exclude = set(exclude_chunk_ids or [])
    for qid in exclude_question_ids or []:
        exclude.add("question:" + qid)

    # legacy kinds filter: if caller only wants raw chunk listing without fusion
    if kinds and mode == "legacy":
        # kept for compatibility; prefer modes below
        mode = "point"

    point_s = score_points(query, book=book, exclude_chunk_ids=exclude) if mode in ("point", "hybrid") else {}
    bridge_s, evidence = ({}, {})
    if mode in ("bridge", "hybrid"):
        bridge_s, evidence = score_bridge(query, book=book, exclude_chunk_ids=exclude)
    page_s = {}
    if mode == "hybrid" and len(tokenize(query)) >= 8:
        page_s = score_pages(query, book=book)

    via_map: dict[str, str] = {}
    if mode == "point":
        fused = dict(point_s)
        for pid in fused:
            via_map[pid] = "hit"
    elif mode == "bridge":
        fused = dict(bridge_s)
        for pid in fused:
            via_map[pid] = "bridge"
    else:
        # hybrid: length-adaptive weights
        qlen = len(re.sub(r"\s+", "", query or ""))
        # short concept query -> point heavy; long stem -> bridge heavy
        if qlen < 18:
            wp, wb, wpage = 0.7, 0.25, 0.05
        elif qlen < 60:
            wp, wb, wpage = 0.45, 0.45, 0.1
        else:
            wp, wb, wpage = 0.3, 0.6, 0.1
        np_, nb, npage = _normalize(point_s), _normalize(bridge_s), _normalize(page_s)
        keys = set(np_) | set(nb) | set(npage)
        fused = {}
        for pid in keys:
            fused[pid] = wp * np_.get(pid, 0.0) + wb * nb.get(pid, 0.0) + wpage * npage.get(pid, 0.0)
            # via label by dominant channel
            vals = {
                "hit": wp * np_.get(pid, 0.0),
                "bridge": wb * nb.get(pid, 0.0),
                "page": wpage * npage.get(pid, 0.0),
            }
            via_map[pid] = max(vals, key=vals.get)

    if expand and fused:
        before = set(fused)
        fused = expand_scores(fused)
        for pid in fused:
            if pid not in before:
                via_map[pid] = via_map.get(pid, "expand")

    return _pack_results(fused, via_map, evidence if mode != "point" else None, top)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="RAG BM25 search over knowledge chunks")
    ap.add_argument("query", nargs="?", help="查询句子或题干片段")
    ap.add_argument("--top", type=int, default=8)
    ap.add_argument(
        "--mode",
        choices=["point", "bridge", "hybrid"],
        default="point",
        help="概念查找默认 point；bridge/hybrid 仍禁止用于挂题",
    )
    ap.add_argument("--kinds", default="", help="兼容旧参数；请改用 --mode")
    ap.add_argument("--book", default=None, help="限定书，如 B2")
    ap.add_argument("--expand", action="store_true", help="用 prereq/part_of/contrast 扩展")
    ap.add_argument("--rebuild-index", action="store_true")
    ap.add_argument("--json", action="store_true", help="JSON 输出")
    args = ap.parse_args(argv)

    if args.rebuild_index and not args.query:
        rebuild_index()
        return 0
    if not args.query:
        ap.print_help()
        return 2

    mode = args.mode
    if args.kinds and "question" in args.kinds and "point" not in args.kinds:
        mode = "bridge"

    results = search(
        args.query,
        top=args.top,
        expand=args.expand,
        book=args.book,
        force_reindex=args.rebuild_index,
        mode=mode,
    )
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
        return 0
    for i, r in enumerate(results, 1):
        pids = ",".join(r["point_ids"]) or "-"
        name = r.get("name") or r["chunk_id"]
        print(f"{i:2}. {r['score']:7.3f}  [{r['via']}]  {pids}  {name}")
        if r.get("bridge_questions"):
            print(f"    via_questions={r['bridge_questions'][:3]}")
        cit = r.get("citation") or {}
        if cit.get("printed") is not None:
            print(f"    citation printed={cit.get('printed')} image={cit.get('image') or cit.get('image_paths')}")
        elif cit.get("image_paths"):
            print(f"    citation images={cit.get('image_paths')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
