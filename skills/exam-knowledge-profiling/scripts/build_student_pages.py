#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""学生学情画像页（跨考试，单文件 HTML）

读「学生画像」store（students.json / exams.json / classes/<班>/<姓名>/profile.json），
渲染成一个离线可开的网页：左边学生列表，右边该生的成绩轨迹 + 知识点掌握 + 错题。

数据全部来自 store，与某一次考试无关；跑完累积脚本即可生成。
班级隔离：一个班一个文件，只含本班学生。

用法:
    python3 build_student_pages.py --project <材料目录> [--class A04] [--store <学生画像>]
输出:
    <store>/classes/<班>/学生学情画像_<班>.html
"""
import json
import sys
from pathlib import Path

from _paths import class_arg, class_tags, get_dirs, resolve_store





TREND = {"up": "↑", "down": "↓", "flat": "→", "new": "新"}
LEVEL_CLS = {0: "lv0", 1: "lv1", 2: "lv2"}
LEVEL_TXT = {0: "未掌握", 1: "薄弱", 2: "掌握"}


def build_payload(cdir: Path, exams_reg: dict):
    class_profile = cdir / "_班级画像.json"
    meta = {"class_tag": cdir.name, "class_name": cdir.name, "student_count": 0}
    if class_profile.exists():
        cp = json.loads(class_profile.read_text(encoding="utf-8"))
        meta["class_name"] = cp["meta"].get("class_name", cdir.name)
        meta["student_count"] = cp["meta"].get("student_count", 0)
        meta["class_avg"] = cp.get("class_avg")

    exams = []
    students = []
    for sdir in sorted([d for d in cdir.iterdir() if d.is_dir()]):
        pf = sdir / "profile.json"
        if not pf.exists():
            continue
        p = json.loads(pf.read_text(encoding="utf-8"))
        hist = p.get("exam_history", [])
        for eid in hist:
            if eid not in [e["exam_id"] for e in exams]:
                reg = next((x for x in exams_reg.get("exams", []) if x["exam_id"] == eid), {})
                exams.append({"exam_id": eid, "name": reg.get("name", eid),
                              "date": reg.get("date", "")})
        exams.sort(key=lambda x: x.get("date") or x["exam_id"])

        pts = []
        for pid, ent in p.get("points", {}).items():
            cur = ent.get("current", {})
            pts.append({
                "pid": pid, "name": ent["point_name"], "book": ent.get("book", ""),
                "unit": ent.get("unit", ""),
                "avg": cur.get("avg_rate", 0), "level": cur.get("level", 0),
                "tested": cur.get("tested_count", 1), "trend": cur.get("trend", "new"),
                "h": [{"e": h["exam_id"], "r": h["rate"], "err": h.get("error_types", [])}
                      for h in ent.get("history", [])],
            })
        pts.sort(key=lambda x: (x["level"], x["avg"]))

        exams_sum = [{"e": k, **v} for k, v in p.get("exam_summaries", {}).items()]
        latest = hist[-1] if hist else None
        wrong = []
        if latest:
            sl = sdir / "exams" / f"{latest}.json"
            if sl.exists():
                d = json.loads(sl.read_text(encoding="utf-8"))
                for w in d.get("wrong_list", []):
                    wrong.append({
                        "no": w.get("no"), "type": w.get("type"),
                        "score": w.get("score"), "rate": w.get("rate", 0),
                        "stu": w.get("student_answer"), "ans": w.get("answer"),
                        "pts": w.get("points", []), "trap": w.get("trap", ""),
                    })
        weak = [x for x in pts if x["level"] < 2][:6]
        students.append({
            "sid": p["meta"].get("student_id", ""),
            "name": p["meta"]["name"],
            "exams": sorted(exams_sum, key=lambda x: x["e"]),
            "pts": pts,
            "wrong": wrong,
            "weak": [{"name": x["name"], "avg": x["avg"], "tested": x["tested"],
                      "trend": x["trend"]} for x in weak],
            "n_weak": sum(1 for x in pts if x["level"] < 2),
            "latest_total": exams_sum[-1]["total"] if exams_sum else None,
            "latest_rank": exams_sum[-1].get("rank") if exams_sum else None,
        })

    students.sort(key=lambda s: (s["latest_rank"] is None, s["latest_rank"] or 0, s["name"]))
    meta["student_count"] = len(students)
    meta["exam_count"] = len(exams)
    return {"meta": meta, "exams": exams, "students": students}


CSS = """
*{box-sizing:border-box}
body{margin:0;font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;
background:#F7F6F3;color:#2C2C2A;font-size:14px}
header{background:#fff;border-bottom:1px solid #E5E3DD;padding:16px 24px}
h1{margin:0 0 6px;font-size:18px;font-weight:500}
.sub{color:#5F5E5A;font-size:13px}
.wrap{display:flex;height:calc(100vh - 84px)}
aside{width:250px;border-right:1px solid #E5E3DD;background:#fff;overflow-y:auto;flex-shrink:0}
.search{padding:10px 12px;border-bottom:1px solid #EFEDE7;position:sticky;top:0;background:#fff}
.search input{width:100%;padding:7px 10px;border:1px solid #D3D1C7;border-radius:6px;font-size:13px}
.plist{padding:6px}
.pitem{padding:8px 10px;border-radius:6px;cursor:pointer;display:flex;justify-content:space-between;align-items:center}
.pitem:hover{background:#F1EFE8}
.pitem.on{background:#E6F1FB;color:#0C447C}
.pitem .nm{font-weight:400}
.pitem .mt{font-size:12px;color:#888780}
main{flex:1;overflow-y:auto;padding:20px 24px}
.card{background:#fff;border:1px solid #E5E3DD;border-radius:10px;padding:16px 18px;margin-bottom:14px}
.card h2{margin:0 0 12px;font-size:14px;font-weight:500;color:#2C2C2A}
.kpi{display:flex;gap:22px;flex-wrap:wrap}
.kpi div{min-width:88px}
.kpi .v{font-size:20px;font-weight:500}
.kpi .k{font-size:12px;color:#888780;margin-top:2px}
table{width:100%;border-collapse:collapse;font-size:13px}
th{text-align:left;font-weight:500;color:#5F5E5A;border-bottom:1px solid #E5E3DD;padding:6px 8px;font-size:12px}
td{padding:6px 8px;border-bottom:1px solid #F1EFE8;vertical-align:top}
.bar{height:6px;background:#F1EFE8;border-radius:3px;overflow:hidden;margin-top:4px;width:90px}
.bar i{display:block;height:100%}
.lv0 i{background:#E24B4A}.lv1 i{background:#EF9F27}.lv2 i{background:#639922}
.pill{display:inline-block;font-size:11px;padding:1px 6px;border-radius:3px}
.pill.lv0{background:#FCEBEB;color:#A32D2D}
.pill.lv1{background:#FAEEDA;color:#854F0B}
.pill.lv2{background:#EAF3DE;color:#3B6D11}
.trend{font-size:12px;color:#888780}
.wrong li{margin-bottom:8px;line-height:1.5}
.wrong b{font-weight:500}
.tag{font-size:11px;color:#888780}
.empty{color:#888780;padding:20px}
.hint{font-size:12px;color:#888780;margin-top:8px}
"""

JS = """
const D = PAYLOAD;
let cur = 0;
function esc(s){return String(s==null?'':s).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]))}
function renderList(q){
  const box = document.getElementById('plist');
  box.innerHTML = D.students.map((s,i)=>{
    if(q && s.name.indexOf(q)<0) return '';
    const t = s.latest_total==null?'—':s.latest_total;
    return `<div class="pitem ${i===cur?'on':''}" onclick="pick(${i})">
      <span class="nm">${esc(s.name)}</span><span class="mt">${t} 分 · 弱${s.n_weak}</span></div>`;
  }).join('');
}
function pick(i){cur=i;renderList(document.getElementById('q').value.trim());renderDetail();}
function bar(v,lv){return `<div class="bar lv${lv}"><i style="width:${Math.round(v*100)}%"></i></div>`}
function renderDetail(){
  const s = D.students[cur]; if(!s){document.getElementById('detail').innerHTML='<div class="empty">无数据</div>';return}
  const ex = s.exams.map(e=>`<tr><td>${esc(e.e)}</td><td>${e.total}</td><td>${e.rank||'—'}</td>
    <td>${e.class_avg==null?'—':e.class_avg}</td><td>${e.objective==null?'—':e.objective}</td>
    <td>${e.subjective==null?'—':e.subjective}</td></tr>`).join('');
  const pts = s.pts.map(p=>`<tr>
    <td>${esc(p.name)}<div class="tag">${esc(p.book)}</div></td>
    <td class="lv${p.level}">${bar(p.avg,p.level)}<span class="tag">${Math.round(p.avg*100)}%</span></td>
    <td><span class="pill lv${p.level}">${['未掌握','薄弱','掌握'][p.level]}</span></td>
    <td>${p.tested} 次 <span class="trend">${TREND[p.trend]||''}</span></td>
    <td class="tag">${p.h.map(h=>h.e.slice(-2)+':'+Math.round(h.r*100)+'%').join(' · ')}</td></tr>`).join('');
  const wr = s.wrong.length? s.wrong.map(w=>`<li><b>第${w.no}题</b>（${w.type}，${w.score}分）
    ${w.type==='单选'?`你选 ${esc(w.stu||'—')}，正确 ${esc(w.ans||'—')}，`:''}
    <span class="tag">${esc(w.trap||'')}</span></li>`).join(''):'<li class="tag">本次无错题</li>';
  const wk = s.weak.length? s.weak.map(x=>`<li>${esc(x.name)}
    <span class="tag">${Math.round(x.avg*100)}%（${x.tested}次 ${TREND[x.trend]||''}）</span></li>`).join(''):'<li class="tag">无明显薄弱点</li>';
  document.getElementById('detail').innerHTML = `
    <div class="card"><h2>${esc(s.name)} · ${esc(D.meta.class_name)}</h2>
      <div class="kpi">
        <div><div class="v">${s.latest_total==null?'—':s.latest_total}</div><div class="k">最近总分</div></div>
        <div><div class="v">${s.latest_rank||'—'}</div><div class="k">班级排名</div></div>
        <div><div class="v">${s.exams.length}</div><div class="k">已考次数</div></div>
        <div><div class="v">${s.n_weak}</div><div class="k">薄弱+未掌握考点</div></div>
      </div></div>
    <div class="card"><h2>成绩轨迹</h2>
      <table><thead><tr><th>考试</th><th>总分</th><th>班级排名</th><th>班级均分</th><th>客观</th><th>主观</th></tr></thead>
      <tbody>${ex}</tbody></table>
      <div class="hint">掌握度口径：知识点取历次实测得分率的算术平均；客观题对=100%、错=0%，主观题=得分÷满分。</div></div>
    <div class="card"><h2>知识点掌握（按薄弱优先排序）</h2>
      <table><thead><tr><th>考点</th><th>平均掌握率</th><th>等级</th><th>考过</th><th>历次</th></tr></thead>
      <tbody>${pts}</tbody></table></div>
    <div class="card"><h2>优先补练</h2><ul>${wk}</ul></div>
    <div class="card"><h2>最近一次错题</h2><ul class="wrong">${wr}</ul></div>`;
}
renderList('');
renderDetail();
"""


def render(payload, out: Path):
    html = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>{payload['meta']['class_name']} · 学生学情画像</title>
<style>{CSS}</style></head><body>
<header>
  <h1>{payload['meta']['class_name']} · 学生学情画像</h1>
  <div class="sub">共 {payload['meta']['student_count']} 人　已累计 {payload['meta']['exam_count']} 次考试　
  点击左侧学生查看；数据源为学生画像层（跨考试累积）</div>
</header>
<div class="wrap">
  <aside>
    <div class="search"><input id="q" placeholder="搜索姓名" oninput="renderList(this.value.trim())"></div>
    <div class="plist" id="plist"></div>
  </aside>
  <main id="detail"></main>
</div>
<script>
const TREND = {json.dumps(TREND, ensure_ascii=False)};
const PAYLOAD = {json.dumps(payload, ensure_ascii=False)};
{JS}
</script></body></html>"""
    out.write_text(html, encoding="utf-8")


def main():
    dirs, kb = get_dirs()
    store = resolve_store(dirs.materials)
    classes = store / "classes"
    if not classes.exists():
        print(f"❌ 找不到学生画像层：{classes}\n   先跑 accumulate_student_profiles.py 累积数据")
        return 1
    exams_reg = {}
    ep = store / "exams.json"
    if ep.exists():
        exams_reg = json.loads(ep.read_text(encoding="utf-8"))

    tag = class_arg()
    targets = [classes / tag] if tag else [d for d in sorted(classes.iterdir()) if d.is_dir()]
    if not targets:
        print(f"❌ {classes} 下没有班级目录")
        return 1

    for cdir in targets:
        payload = build_payload(cdir, exams_reg)
        if not payload["students"]:
            print(f"⚠️  {cdir.name} 无学生数据，跳过")
            continue
        out = cdir / f"学生学情画像_{cdir.name}.html"
        render(payload, out)
        print(f"✅ 学生画像页：{out}（{payload['meta']['student_count']} 人 / "
              f"{payload['meta']['exam_count']} 次考试）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
