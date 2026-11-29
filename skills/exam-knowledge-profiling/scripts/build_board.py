#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""总入口看板（班级 → 考试 → 讲评 + 向量图，单文件 HTML）

一次考试 = 一次分析的产物，散在各处。这个脚本把「所有班级 × 所有考过试的考试」
汇成一个入口页，双击 `看板/index.html` 就能：
  选班级 → 选考试 → 看本次 KPI / 考点掌握向量 / 逐题四象限 / 班级讲评内容，
  并一键打开讲评原文、仪表盘、学生画像页、Excel。

同时产出 `看板/manifest.json`（接口约定 exam-board/v1），供以后的页面/小程序直接读，
不用再解析散落的产物文件。

目录分层：本脚本把「人看」的产物统一导出到 看板/，原始数据仍在 数据/ 下。
看板是导出层，可整目录拷走（不含 json 明细），每次运行覆盖重建。

用法:
    python3 build_board.py --project <材料目录> [--board <看板目录>]
"""
import json
import re
import shutil
import statistics as st
import sys
from datetime import date
from pathlib import Path

from _paths import get_dirs, resolve_board, resolve_store

SCHEMA = "exam-board/v1"


# ────────────────────────── 数据收集 ──────────────────────────

def short(name: str, limit: int = 0) -> str:
    base = (name or "").split("（")[0].split("(")[0].strip()
    return base if not limit or len(base) <= limit else base[:limit - 1] + "…"


def book_short(book: str) -> str:
    return (book or "").split(" ")[0]


def level_of(rate: float) -> int:
    return 2 if rate >= 0.8 else (1 if rate >= 0.5 else 0)


def load(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


def collect(proj_root: Path):
    """扫 数据/诊断/ 下所有工程目录，收齐每场考试每班的数据文件。"""
    got = {}
    for sf in proj_root.rglob("students_*.json"):
        if sf.name.startswith("_") or "template" in sf.name.lower():
            continue
        d = load(sf) or {}
        meta = d.get("meta") or {}
        exam_id = meta.get("exam_id") or sf.stem.rsplit("_", 2)[-2]
        tag = meta.get("class_tag") or sf.stem.rsplit("_", 1)[-1]
        if not exam_id or not tag:
            continue
        key = (exam_id, tag)
        if key in got:
            continue
        qidx = sf.parent / "question_index.json"
        prof = sorted(sf.parent.glob(f"student_profile_{exam_id}_{tag}.json"))
        got[key] = {
            "students": sf,
            "qidx": qidx if qidx.exists() else None,
            "profile": prof[0] if prof else None,
            "class_name": meta.get("class_name") or tag,
        }
    return got


def find_artifacts(proj_root: Path):
    """扫材料目录里的证据/产物：讲评 md、仪表盘 html、xlsx。"""
    art = {"review": {}, "dashboard": {}, "xlsx": {}}
    pats = [("review", "班级讲评意见_*.md"), ("dashboard", "诊断仪表盘_*.html"),
            ("xlsx", "学生知识点画像_*.xlsx")]
    for kind, pat in pats:
        for f in proj_root.rglob(pat):
            m = re.match(rf"^{pat.split('_*')[0]}_(.+)_([A-Za-z0-9]+)\.\w+$", f.name)
            if not m:
                continue
            art[kind][(m.group(1), m.group(2))] = f
    return art


# ────────────────────────── 指标计算 ──────────────────────────

def pct(x):
    return round(x * 100, 1)


def compute_kpi(studs, qmeta):
    totals = [s.get("total", 0) for s in studs]
    n = len(totals) or 1
    obj_full = qmeta.get("objective_score") or 0
    sub_full = qmeta.get("subjective_score") or 0
    obj = []
    sub = []
    for s in studs:
        o = s.get("objective_score")
        sb = sum((s.get("subjective") or {}).values()) if s.get("subjective") else None
        if o is not None and obj_full:
            obj.append(o / obj_full)
        if sb is not None and sub_full:
            sub.append(sb / sub_full)
    return {
        "count": len(studs),
        "avg": round(st.mean(totals), 1) if totals else 0,
        "max": max(totals) if totals else 0,
        "min": min(totals) if totals else 0,
        "median": st.median(totals) if totals else 0,
        "pass_rate": pct(sum(1 for t in totals if t >= 60) / n),
        "excellent_rate": pct(sum(1 for t in totals if t >= 80) / n),
        "obj_rate": pct(st.mean(obj)) if obj else None,
        "sub_rate": pct(st.mean(sub)) if sub else None,
    }


def compute_points(profile_doc, qidx, students):
    """单场考试的班级考点向量：每个考点全班平均得分率 + 关联分值。"""
    pt_score = {}
    for q in (qidx or {}).get("questions", []):
        for pid in q.get("points") or []:
            pt_score[pid] = pt_score.get(pid, 0) + q.get("score", 0)
    agg = {}
    for p in (profile_doc or {}).get("profiles", []):
        for pt in p.get("points", []):
            pid = pt.get("point_id")
            e = agg.setdefault(pid, {"id": pid, "name": pt.get("point_name", pid),
                                     "book": book_short(pt.get("book", "")),
                                     "unit": pt.get("unit", ""), "rates": [], "score": 0,
                                     "lv": [0, 0, 0]})
            e["rates"].append(pt.get("rate", 0))
            e["lv"][min(2, max(0, int(pt.get("level", 0))))] += 1
    out = []
    for pid, e in agg.items():
        if not e["rates"]:
            continue
        rate = st.mean(e["rates"])
        out.append({
            "id": pid, "name": short(e["name"], 30), "full": e["name"],
            "book": e["book"], "unit": e["unit"],
            "rate": round(rate, 3), "level": level_of(rate),
            "score": pt_score.get(pid, 0),
            "loss": round(pt_score.get(pid, 0) * (1 - rate), 1),
            "lv_count": {"0": e["lv"][0], "1": e["lv"][1], "2": e["lv"][2]},
        })
    out.sort(key=lambda x: (x["book"], -x["loss"]))
    return out


def compute_abilities(students, qidx):
    """能力维度得分率（识记/理解/分析/综合运用…）。"""
    qs = (qidx or {}).get("questions", [])
    acc = {}
    for q in qs:
        ab = q.get("ability") or "未标注"
        e = acc.setdefault(ab, {"got": 0.0, "full": 0.0})
        for s in students:
            if q.get("type") == "单选":
                ok = (s.get("answers") or {}).get(str(q["no"])) == q.get("answer")
                e["got"] += q.get("score", 0) if ok else 0
            else:
                e["got"] += (s.get("subjective") or {}).get(str(q["no"]), 0) or 0
            e["full"] += q.get("score", 0)
    return [{"name": k, "rate": round(v["got"] / v["full"], 3) if v["full"] else 0,
             "score": v["full"]} for k, v in acc.items()]


def compute_questions(students, qidx):
    """逐题：得分率、区分度、最强干扰项。区分度=高分组−低分组（各取 27%）。"""
    qs = (qidx or {}).get("questions", [])
    n = len(students)
    if not n:
        return []
    k = max(3, round(n * 0.27))
    ranked = sorted(students, key=lambda s: s.get("total", 0))
    low = {s.get("name") for s in ranked[:k]}
    high = {s.get("name") for s in ranked[-k:]}

    out = []
    for q in qs:
        no = str(q["no"])
        full = q.get("score", 0) or 1
        vals = {}
        if q.get("type") == "单选":
            for s in students:
                vals[s.get("name")] = full if (s.get("answers") or {}).get(no) == q.get("answer") else 0
            wrong = {}
            for s in students:
                a = (s.get("answers") or {}).get(no)
                if a and a != q.get("answer"):
                    wrong[a] = wrong.get(a, 0) + 1
            top = max(wrong.items(), key=lambda x: x[1]) if wrong else (None, 0)
            dist = wrong
        else:
            for s in students:
                vals[s.get("name")] = (s.get("subjective") or {}).get(no, 0) or 0
            top = (None, 0)
            dist = {}
        rate = st.mean(vals.values()) / full
        hr = st.mean([vals[s.get("name")] for s in students if s.get("name") in high]) / full
        lr = st.mean([vals[s.get("name")] for s in students if s.get("name") in low]) / full
        out.append({
            "no": q["no"], "type": q.get("type"), "score": q.get("score"),
            "rate": round(rate, 3), "disc": round(hr - lr, 2),
            "answer": q.get("answer"), "ability": q.get("ability"),
            "top_wrong": top[0], "top_wrong_n": top[1],
            "top_wrong_pct": pct(top[1] / n) if top[1] else 0,
            "trap": short(q.get("trap", ""), 40),
            "dist": dist,
        })
    return out


def student_flags(students, kpi):
    """主客观失衡名单——只用于内部判断，不进讲评正文。"""
    obj_full = 48 if not kpi.get("obj_rate") else None
    rows = []
    for s in students:
        o = s.get("objective_score")
        sb = sum((s.get("subjective") or {}).values()) if s.get("subjective") else None
        if o is None or sb is None:
            continue
        rows.append({"name": s.get("name"), "obj": round(o / 48, 2), "sub": round(sb / 52, 2),
                     "gap": round(sb / 52 - o / 48, 2)})
    rows.sort(key=lambda x: x["gap"])
    return {"sub_strong": rows[-3:][::-1], "obj_strong": rows[:3]}


# ────────────────────────── Markdown → HTML ──────────────────────────

def _inline(t: str) -> str:
    t = (t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"`(.+?)`", r"<code>\1</code>", t)
    return t


def _cells(line: str):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def md_to_html(text: str) -> str:
    lines = text.split("\n")
    out, ul, ol, i = [], False, False, 0

    def close():
        nonlocal ul, ol
        if ul:
            out.append("</ul>")
            ul = False
        if ol:
            out.append("</ol>")
            ol = False

    while i < len(lines):
        ln = lines[i].rstrip()
        if not ln.strip():
            close()
            i += 1
            continue
        if ln.lstrip().startswith("|") and i + 1 < len(lines) and \
                re.match(r"^\s*\|[\s:|\-]+\|\s*$", lines[i + 1]):
            close()
            head = _cells(ln)
            i += 2
            body = []
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                body.append(_cells(lines[i]))
                i += 1
            out.append("<table><thead><tr>" +
                       "".join(f"<th>{_inline(c)}</th>" for c in head) +
                       "</tr></thead><tbody>")
            for r in body:
                out.append("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in r) + "</tr>")
            out.append("</tbody></table>")
            continue
        m = re.match(r"^(#{1,4})\s+(.*)", ln)
        if m:
            close()
            n = len(m.group(1))
            out.append(f"<h{n}>{_inline(m.group(2))}</h{n}>")
            i += 1
            continue
        if re.match(r"^\s*[-*]\s+", ln):
            if not ul:
                close()
                out.append("<ul>")
                ul = True
            out.append(f"<li>{_inline(re.sub(r'^\s*[-*]\s+', '', ln))}</li>")
            i += 1
            continue
        if re.match(r"^\s*\d+[.)]\s+", ln):
            if not ol:
                close()
                out.append("<ol>")
                ol = True
            out.append(f"<li>{_inline(re.sub(r'^\s*\d+[.)]\s+', '', ln))}</li>")
            i += 1
            continue
        if set(ln.strip()) <= set("-—*") and len(ln.strip()) >= 3:
            close()
            out.append("<hr>")
            i += 1
            continue
        close()
        out.append(f"<p>{_inline(ln)}</p>")
        i += 1
    close()
    return "\n".join(out)


# ────────────────────────── 组装 ──────────────────────────

def build(proj_root: Path, store: Path):
    data = collect(proj_root)
    art = find_artifacts(proj_root)
    exams_reg = load(store / "exams.json", {"exams": []}) or {"exams": []}

    classes = {}
    for (exam_id, tag), src in sorted(data.items()):
        sdoc = load(src["students"]) or {}
        studs = sdoc.get("students") or []
        if not studs:
            continue
        qidx_path = src["qidx"]
        qdoc = load(qidx_path, {}) or {}
        qmeta = qdoc.get("meta") or {}
        pdoc = load(src["profile"], {}) if src["profile"] else {}
        reg = next((x for x in exams_reg.get("exams", [])
                    if x.get("exam_id") == exam_id and x.get("class_tag") in (None, tag)), {})
        kpi = compute_kpi(studs, qmeta)
        rev = art["review"].get((exam_id, tag))
        cls = classes.setdefault(tag, {
            "tag": tag, "name": src["class_name"], "student_count": len(studs), "exams": [],
        })
        cls["student_count"] = max(cls["student_count"], len(studs))
        cls["exams"].append({
            "exam_id": exam_id,
            "name": reg.get("name") or qmeta.get("name") or exam_id,
            "date": reg.get("date") or qmeta.get("date") or "",
            "total_score": qmeta.get("total_score") or 100,
            "kpi": kpi,
            "points": compute_points(pdoc, qdoc, studs),
            "abilities": compute_abilities(studs, qdoc),
            "questions": compute_questions(studs, qdoc),
            "flags": student_flags(studs, kpi),
            "notes": reg.get("data_quality_notes") or [],
            "review_md": rev.read_text(encoding="utf-8") if rev else "",
            "links": {
                "review": f"{tag}/班级讲评_{exam_id}_{tag}.md" if rev else None,
                "dashboard": f"{tag}/仪表盘_{exam_id}_{tag}.html"
                             if (exam_id, tag) in art["dashboard"] else None,
                "xlsx": f"{tag}/学生知识点画像_{exam_id}_{tag}.xlsx"
                        if (exam_id, tag) in art["xlsx"] else None,
                "students": f"{tag}/学生画像_{tag}.html"
                            if (store / "classes" / tag / f"学生学情画像_{tag}.html").exists() else None,
            },
        })

    for cls in classes.values():
        cls["exams"].sort(key=lambda e: (e["date"] or "", e["exam_id"]), reverse=True)

    return {
        "meta": {
            "schema": SCHEMA,
            "generated_at": date.today().isoformat(),
            "class_count": len(classes),
            "exam_count": sum(len(c["exams"]) for c in classes.values()),
            "source": "数据/ 下的单考画像与数据；本文件是「人看」导出层的接口",
        },
        "classes": sorted(classes.values(), key=lambda c: c["tag"]),
    }


README = """# 看板（人看的那一层）

双击 `index.html` → 先选班级 → 再选考试。整目录可以拷走发人，不含 json 明细。

| 文件 | 用途 |
|---|---|
| `index.html` | 总入口：班级/考试切换、KPI、掌握向量、逐题四象限、讲评正文 |
| `manifest.json` | 页面数据接口（schema `exam-board/v1`），给以后的页面/小程序直接读 |
| `<班级>/班级讲评_*.md` | 讲评意见原文，可直接粘贴或打印 |
| `<班级>/仪表盘_*.html` | 单场考试的详细仪表盘（可筛学生、看逐题） |
| `<班级>/学生画像_*.html` | 该班学生跨考试画像 |
| `<班级>/学生知识点画像_*.xlsx` | Excel 清单 |

**注意**：本目录每次分析后自动覆盖重建，不要手改。
真源在同级的 `数据/`（诊断材料、工程 data、学生画像 json）。
区分度、主客观失衡名单是内部指标，不要放进学生材料。
"""


def export_files(payload, proj_root: Path, store: Path, board: Path):
    """把「人看」的产物复制到 看板/<班级>/，单一来源仍在 数据/ 下。"""
    board.mkdir(parents=True, exist_ok=True)
    art = find_artifacts(proj_root)
    copied = 0
    for cls in payload["classes"]:
        tag = cls["tag"]
        out = board / tag
        out.mkdir(parents=True, exist_ok=True)
        for e in cls["exams"]:
            eid = e["exam_id"]
            pairs = [
                (art["review"].get((eid, tag)), f"班级讲评_{eid}_{tag}.md"),
                (art["dashboard"].get((eid, tag)), f"仪表盘_{eid}_{tag}.html"),
                (art["xlsx"].get((eid, tag)), f"学生知识点画像_{eid}_{tag}.xlsx"),
            ]
            sp = store / "classes" / tag / f"学生学情画像_{tag}.html"
            pairs.append((sp if sp.exists() else None, f"学生画像_{tag}.html"))
            for src, name in pairs:
                if src and src.exists():
                    shutil.copyfile(src, out / name)
                    copied += 1
    return copied


# ────────────────────────── 页面 ──────────────────────────

CSS = """
*{box-sizing:border-box}
body{margin:0;font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;
background:#F7F6F3;color:#2C2C2A;font-size:14px;line-height:1.6}
header{background:#fff;border-bottom:1px solid #E5E3DD;padding:16px 28px}
header h1{margin:0 0 4px;font-size:19px;font-weight:500}
.sub{color:#5F5E5A;font-size:12.5px}
.sel{background:#fff;border-bottom:1px solid #E5E3DD;padding:12px 28px;display:flex;
gap:10px;align-items:center;flex-wrap:wrap;position:sticky;top:0;z-index:9}
.sel .lbl{font-size:12px;color:#888780;margin-right:2px}
.chip{border:1px solid #D3D1C7;background:#fff;border-radius:16px;padding:5px 14px;
font-size:13px;cursor:pointer;color:#2C2C2A;transition:.15s}
.chip:hover{background:#F1EFE8}
.chip.on{background:#2C2C2A;color:#fff;border-color:#2C2C2A}
.chip .n{font-size:11px;opacity:.65;margin-left:4px}
.sep{width:1px;height:22px;background:#E5E3DD;margin:0 6px}
main{padding:20px 28px 60px;max-width:1180px}
.kpi{display:grid;grid-template-columns:repeat(7,1fr);gap:10px;margin-bottom:16px}
.kpi div{background:#fff;border:1px solid #E5E3DD;border-radius:8px;padding:10px 12px}
.kpi .v{font-size:20px;font-weight:500;line-height:1.2}
.kpi .k{font-size:11.5px;color:#888780;margin-top:2px}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin-bottom:14px}
.card{background:#fff;border:1px solid #E5E3DD;border-radius:10px;padding:16px 18px}
.card h2{margin:0 0 4px;font-size:14px;font-weight:500;display:flex;
justify-content:space-between;align-items:baseline}
.card h2 small{font-size:11.5px;color:#888780;font-weight:400}
.vec{display:flex;flex-direction:column;gap:5px;max-height:340px;overflow-y:auto;padding-right:4px}
.row{display:grid;grid-template-columns:152px 1fr 42px;gap:8px;align-items:center;font-size:12px}
.row .nm{color:#3A3A38;line-height:1.3;max-height:2.6em;overflow:hidden}
.track{height:9px;background:#F1EFE8;border-radius:5px;overflow:hidden}
.track i{display:block;height:100%;border-radius:5px}
.lv0 i{background:#E24B4A}.lv1 i{background:#EF9F27}.lv2 i{background:#639922}
.row .v{text-align:right;font-size:12px;color:#5F5E5A;font-variant-numeric:tabular-nums}
svg text{font-family:inherit}
.mini{display:inline-block;font-size:11.5px;padding:1px 9px;border-radius:11px;
border:1px solid #D3D1C7;cursor:pointer;margin-left:6px;color:#5F5E5A;font-weight:400}
.mini:hover{background:#F1EFE8}
.mini.on{background:#2C2C2A;color:#fff;border-color:#2C2C2A}
.legend{font-size:11.5px;color:#888780;margin-top:8px;display:flex;gap:14px;flex-wrap:wrap}
.legend i{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:4px}
.btn{display:inline-block;border:1px solid #D3D1C7;border-radius:7px;padding:6px 13px;
font-size:12.5px;color:#2C2C2A;text-decoration:none;margin:0 8px 8px 0;background:#fff}
.btn:hover{background:#F1EFE8}
.btn.off{opacity:.4;pointer-events:none}
.review{background:#fff;border:1px solid #E5E3DD;border-radius:10px;padding:20px 24px}
.review h2{font-size:15px;margin:18px 0 8px;font-weight:500;border-left:3px solid #2C2C2A;padding-left:8px}
.review h3{font-size:13.5px;margin:14px 0 6px;font-weight:500;color:#444}
.review h1{display:none}
.review table{width:100%;border-collapse:collapse;font-size:12.5px;margin:8px 0}
.review th{text-align:left;font-weight:500;color:#5F5E5A;border-bottom:1px solid #D3D1C7;
padding:6px 8px;font-size:12px;background:#FAFAF8}
.review td{padding:6px 8px;border-bottom:1px solid #F1EFE8;vertical-align:top}
.review ul,.review ol{margin:6px 0;padding-left:22px}
.review li{margin:3px 0}
.review hr{border:none;border-top:1px solid #EFEDE7;margin:16px 0}
.review b{font-weight:500}
.review p{margin:6px 0}
.note{background:#FBF8EF;border:1px solid #EDE3C8;border-radius:8px;padding:10px 14px;
font-size:12.5px;color:#6B5A2E;margin-bottom:14px}
.empty{color:#888780;padding:24px;text-align:center}
footer{color:#888780;font-size:11.5px;padding:0 28px 30px;max-width:1180px}
"""

JS = r"""
const D = PAYLOAD;
let ci = 0, ei = 0, vecMode = 'point';
const LV = ['未掌握','薄弱','掌握'];
const TREND = {up:'↑',down:'↓',flat:'→',new:'新'};

function esc(s){return String(s==null?'':s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}

function classBar(){
  document.getElementById('cbar').innerHTML = D.classes.map((c,i)=>
    `<button class="chip ${i===ci?'on':''}" onclick="pickClass(${i})">${esc(c.tag)}
     <span class="n">${c.student_count}人</span></button>`).join('');
}
function examBar(){
  const c = D.classes[ci];
  document.getElementById('ebar').innerHTML = c.exams.map((e,i)=>
    `<button class="chip ${i===ei?'on':''}" onclick="pickExam(${i})">
     ${esc(e.exam_id)}<span class="n">${esc(e.date||'')}</span></button>`).join('');
}
function abilityRows(abs){
  if(!abs || !abs.length) return '<div class="empty">本场没有能力维度数据</div>';
  return abs.map(a=>{
    const lv = a.rate>=0.8?2:(a.rate>=0.5?1:0);
    return `<div class="row" title="${esc(a.name)}｜关联 ${a.score} 分">
      <span class="nm">${esc(a.name)}</span>
      <span class="track lv${lv}"><i style="width:${Math.max(2,Math.round(a.rate*100))}%"></i></span>
      <span class="v">${Math.round(a.rate*100)}%</span></div>`}).join('');
}
function abilityNote(e){
  if(!e.abilities || !e.abilities.length) return '';
  const ab = e.abilities.slice().sort((a,b)=>a.rate-b.rate)[0];
  const qs = (e.questions||[]).filter(q=>q.ability===ab.name)
             .sort((a,b)=>a.rate-b.rate).slice(0,2);
  const qtxt = qs.length ? `对应第 ${qs.map(q=>q.no).join('、')} 题（得分率 ${qs.map(q=>Math.round(q.rate*100)+'%').join('、')}）` : '';
  return `<div class="note" style="margin:10px 0 0;font-size:12px">
    最弱能力：<b>${esc(ab.name)}</b> ${Math.round(ab.rate*100)}%　${qtxt}</div>`;
}
function switchVec(m){vecMode=m;render();}
function pickClass(i){ci=i;ei=0;classBar();examBar();render();}
function pickExam(i){ei=i;examBar();render();}

function vecRows(pts){
  if(!pts.length) return '<div class="empty">本场没有可用的考点数据</div>';
  return pts.map(p=>`<div class="row" title="${esc(p.full)}｜关联 ${p.score} 分｜未掌握${p.lv_count['0']}/薄弱${p.lv_count['1']}/掌握${p.lv_count['2']} 人">
    <span class="nm">${esc(p.name)}</span>
    <span class="track lv${p.level}"><i style="width:${Math.max(2,Math.round(p.rate*100))}%"></i></span>
    <span class="v">${Math.round(p.rate*100)}%</span></div>`).join('');
}

function scatter(qs){
  if(!qs.length) return '<div class="empty">本场没有逐题数据</div>';
  const W=460,H=330,pad={l:42,r:14,t:16,b:42};
  const dmin=Math.min(-0.05, Math.min(...qs.map(q=>q.disc))-0.03);
  const dmax=Math.max(0.45, Math.max(...qs.map(q=>q.disc))+0.06);
  const x=v=>pad.l+Math.max(0,Math.min(1,v))*(W-pad.l-pad.r);
  const y=v=>pad.t+(dmax-Math.max(dmin,Math.min(dmax,v)))/(dmax-dmin)*(H-pad.t-pad.b);
  let g=`<svg viewBox="0 0 ${W} ${H}" width="100%" height="300">`;
  [0,0.3].forEach(v=>{ if(v>dmin&&v<dmax)
    g+=`<line x1="${pad.l}" y1="${y(v)}" x2="${W-pad.r}" y2="${y(v)}" stroke="${v===0?'#C9C7BF':'#EDEBE4'}" stroke-dasharray="${v===0?'4 3':'2 4'}"/>`;
  });
  [0,0.5,1].forEach(v=>{
    g+=`<line x1="${x(v)}" y1="${pad.t}" x2="${x(v)}" y2="${H-pad.b}" stroke="#F1EFE8"/>`;
    g+=`<text x="${x(v)}" y="${H-pad.b+16}" font-size="9.5" fill="#A8A69E" text-anchor="middle">${v*100}%</text>`;
  });
  g+=`<line x1="${x(0.8)}" y1="${pad.t}" x2="${x(0.8)}" y2="${H-pad.b}" stroke="#B9D3A8" stroke-dasharray="3 3"/>`;
  g+=`<text x="${x(0.8)+3}" y="${pad.t+9}" font-size="9" fill="#7BA05B">80% 掌握线</text>`;
  g+=`<text x="${W-pad.r}" y="${H-6}" font-size="10" fill="#888780" text-anchor="end">得分率 →</text>`;
  g+=`<text x="8" y="${pad.t+8}" font-size="10" fill="#888780">区分度</text>`;
  g+=`<text x="${pad.l-6}" y="${y(0)+3}" font-size="9.5" fill="#A8A69E" text-anchor="end">0</text>`;
  g+=`<text x="${pad.l-6}" y="${y(0.3)+3}" font-size="9.5" fill="#C0BEB6" text-anchor="end">.3</text>`;
  qs.forEach(q=>{
    const cx=x(q.rate), cy=y(q.disc);
    const sub=q.type!=='单选';
    const col=sub?'#EF9F27':(q.disc>=0.3?'#185FA5':(q.disc<=0.1?'#D64545':'#7A7870'));
    g+=`<circle cx="${cx}" cy="${cy}" r="5.5" fill="${col}" fill-opacity=".88" stroke="#fff" stroke-width="1.5"><title>第${q.no}题 ${esc(q.type)}｜得分率 ${Math.round(q.rate*100)}%｜区分度 ${q.disc}${q.top_wrong?`｜最多错选 ${q.top_wrong}(${q.top_wrong_n}人,${q.top_wrong_pct}%)`:''}${q.trap?`｜${esc(q.trap)}`:''}</title></circle>`;
    g+=`<text x="${cx+7}" y="${cy-6}" font-size="9.5" fill="#5F5E5A">${q.no}</text>`;
  });
  g+='</svg>';
  return g+`<div class="legend">
    <span><i style="background:#185FA5"></i>客观·区分好(≥0.3)</span>
    <span><i style="background:#D64545"></i>客观·区分差(≤0.1，讲了不涨分)</span>
    <span><i style="background:#EF9F27"></i>主观题</span>
    <span>0 线以下＝高分组反而不如低分组</span></div>`;
}

function render(){
  const c = D.classes[ci]; if(!c) return;
  const e = c.exams[ei]; if(!e){document.getElementById('main').innerHTML='<div class="empty">该班暂无考试数据</div>';return}
  const k = e.kpi;
  const kpi = `<div class="kpi">
    <div><div class="v">${k.count}</div><div class="k">实考人数</div></div>
    <div><div class="v">${k.avg}</div><div class="k">平均分</div></div>
    <div><div class="v">${k.max}</div><div class="k">最高</div></div>
    <div><div class="v">${k.min}</div><div class="k">最低</div></div>
    <div><div class="v">${k.pass_rate}%</div><div class="k">及格率(≥60)</div></div>
    <div><div class="v">${k.obj_rate==null?'—':k.obj_rate+'%'}</div><div class="k">客观得分率</div></div>
    <div><div class="v">${k.sub_rate==null?'—':k.sub_rate+'%'}</div><div class="k">主观得分率</div></div>
  </div>`;

  const notes = (e.notes||[]).length
    ? `<div class="note"><b>数据说明：</b>${e.notes.map(esc).join('；')}</div>` : '';

  const links = `<div class="card" style="margin-bottom:14px"><h2>配套文件 <small>来自 看板/${c.tag}/</small></h2>
    <a class="btn ${e.links.review?'':'off'}" href="${e.links.review||'#'}" target="_blank">讲评意见原文（md）</a>
    <a class="btn ${e.links.dashboard?'':'off'}" href="${e.links.dashboard||'#'}" target="_blank">诊断仪表盘（可筛选学生）</a>
    <a class="btn ${e.links.students?'':'off'}" href="${e.links.students||'#'}" target="_blank">学生学情画像（跨考试）</a>
    <a class="btn ${e.links.xlsx?'':'off'}" href="${e.links.xlsx||'#'}" target="_blank">学生知识点画像（Excel）</a>
    <div class="legend" style="margin-top:6px">打不开 md 的用浏览器另存为 txt；Excel 需本机 Office/WPS</div></div>`;

  const review = e.review_md
    ? `<div class="review">${e.review_html}</div>`
    : `<div class="card"><div class="empty">本场还没有班级讲评意见<br>
       <span style="font-size:12px">可单独运行：build_class_review.py --project &lt;材料目录&gt; --class ${c.tag}</span></div></div>`;

  document.getElementById('main').innerHTML = kpi + notes +
    `<div class="grid">
       <div class="card"><h2>掌握向量 <small>
           <span class="mini ${vecMode==='point'?'on':''}" onclick="switchVec('point')">按考点</span>
           <span class="mini ${vecMode==='ability'?'on':''}" onclick="switchVec('ability')">按能力</span>
         </small></h2>
         <div class="vec">${vecMode==='point'?vecRows(e.points):abilityRows(e.abilities)}</div>
         ${vecMode==='ability'?abilityNote(e):''}
         <div class="legend"><span>${vecMode==='point'?e.points.length+' 个考点':e.abilities.length+' 类能力'} · 全班平均得分率${vecMode==='point'?'（列表可滚动）':''}</span>
           <span><i style="background:#E24B4A"></i>&lt;50%</span>
           <span><i style="background:#EF9F27"></i>50–79%</span>
           <span><i style="background:#639922"></i>≥80%</span></div></div>
       <div class="card"><h2>逐题四象限 <small>得分率 × 区分度（内部指标）</small></h2>
         ${scatter(e.questions)}
         <div class="legend">落在「低得分率 + 低区分度」＝全班一起错，属于教学盲区，优先补</div></div>
     </div>` + links + review;
}

classBar();examBar();render();
"""


def render_html(payload, out: Path):
    data = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    html = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>考试诊断看板</title>
<style>{CSS}</style></head><body>
<header>
  <h1>考试诊断看板</h1>
  <div class="sub">{payload['meta']['class_count']} 个班级 · {payload['meta']['exam_count']} 场考试 ·
  生成于 {payload['meta']['generated_at']}　｜　先选班级，再选考试</div>
</header>
<div class="sel">
  <span class="lbl">班级</span><span id="cbar"></span>
  <span class="sep"></span>
  <span class="lbl">考试</span><span id="ebar"></span>
</div>
<main id="main"></main>
<footer>数据源：单场考试画像 + 学生画像层累积数据。区分度与主客观失衡名单属内部指标，不要放进学生材料。
<br>本页是「看板」导出层，每次分析后自动重建；原始数据在 数据/ 下，勿在此目录手改任何文件。</footer>
<script>
const PAYLOAD = {data};
{JS}
</script></body></html>"""
    out.write_text(html, encoding="utf-8")


def main():
    dirs, _kb = get_dirs()
    store = resolve_store(dirs.materials)
    board = resolve_board(dirs.materials)
    proj_root = dirs.materials.parent          # 数据/诊断
    if not proj_root.exists():
        proj_root = dirs.materials

    payload = build(proj_root, store)
    if not payload["classes"]:
        print(f"❌ 在 {proj_root} 下没找到任何 students_<考试>_<班级>.json，无法建看板")
        return 1
    # 预渲染讲评 md，前端不再解析
    for cls in payload["classes"]:
        for e in cls["exams"]:
            e["review_html"] = md_to_html(e["review_md"]) if e["review_md"] else ""

    copied = export_files(payload, proj_root, store, board)
    board.mkdir(parents=True, exist_ok=True)
    (board / "manifest.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    render_html(payload, board / "index.html")
    (board / "_说明.md").write_text(README, encoding="utf-8")

    n_cls = payload["meta"]["class_count"]
    n_exam = payload["meta"]["exam_count"]
    print(f"✅ 看板：{board / 'index.html'}")
    print(f"   {n_cls} 个班级 / {n_exam} 场考试 / 导出 {copied} 个文件")
    for c in payload["classes"]:
        print(f"   · {c['tag']}（{c['student_count']} 人）："
              f"{'、'.join(e['exam_id'] for e in c['exams'])}"
              f"{'，含讲评' if any(e['review_md'] for e in c['exams']) else '，缺讲评'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
