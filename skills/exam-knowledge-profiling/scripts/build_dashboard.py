#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本地可视化仪表盘（单文件 HTML）

把画像结果与试卷索引渲染成一个可离线打开的网页：
  · 班级维度：KPI、考点掌握度、分数段分布、高频错题与错选分布
  · 学生维度：搜索 / 分数段 / 层级 / 考点 四重筛选，点开看个人完整画像
  · 热力视图：学生 × 考点矩阵

无外部依赖、不联网、不发请求——双击就能在浏览器里看。

用法:
    python3 build_dashboard.py --project <材料目录>
输出:
    <材料目录>/诊断仪表盘_<考试ID>_<班级>.html
"""
import json
from datetime import date
from pathlib import Path

from _paths import class_arg, get_dirs, profile_file, students_file

LEVELS = [(0.8, "掌握", 2), (0.5, "薄弱", 1), (0.0, "未掌握", 0)]
TIERS = [(75, "稳固型"), (60, "波动型"), (0, "困难型")]


def load(path: Path, default=None):
    if not path.exists():
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def tier_of(total):
    for cut, name in TIERS:
        if total >= cut:
            return name
    return "困难型"


def build_payload(dirs, kb):
    tag = class_arg()
    f = profile_file(dirs.data, tag)
    if f is None:
        print("❌ 找不到画像结果，请先跑 analyze_students.py")
        raise SystemExit(1)
    prof = load(f)
    qidx = load(dirs.data / "question_index.json", {"meta": {}, "questions": []})
    studs = []
    sf = students_file(dirs.data, tag or prof["meta"].get("class_tag"))
    if sf is not None:
        d = load(sf)
        if d and d.get("students"):
            studs = d["students"]
    bank = load(kb / "question_bank.json", {"questions": []})

    meta = prof["meta"]
    profiles = prof["profiles"]
    n = len(profiles) or 1

    # ---- 学生 ----
    students = []
    for p in sorted(profiles, key=lambda x: -x["total"]):
        pts = [{"id": x["point_id"], "rate": round(x["rate"], 3), "lv": x["level"]}
               for x in p["points"]]
        weak = [x for x in p["points"] if x["level"] < 2]
        students.append({
            "name": p["name"],
            "total": p["total"],
            "obj": p["objective_score"],
            "subj": p["subjective_total"],
            "tier": tier_of(p["total"]),
            "pts": pts,
            "weakN": len(weak),
            "weakNames": [x["point_name"] for x in sorted(weak, key=lambda y: y["rate"])[:2]],
            "weakMore": max(0, len(weak) - 2),
            "wrong": [{"no": w["no"], "type": w["type"], "score": w["score"],
                       "answer": w["answer"], "mine": w["student_answer"],
                       "rate": round(w["rate"], 3), "trap": w["trap"] or ""}
                      for w in p["wrong_list"]],
        })

    # ---- 考点（班级维度） ----
    pmap = {}
    for p in profiles:
        for x in p["points"]:
            k = x["point_id"]
            if k not in pmap:
                pmap[k] = {
                    "id": k, "name": x["point_name"], "book": x["book"],
                    "unit": x["unit"], "section": x["section"],
                    "rates": [], "un": 0, "wk": 0,
                    "evidence": x["evidence_type"], "qs": set(),
                }
            r = pmap[k]
            r["rates"].append(x["rate"])
            r["un"] += 1 if x["level"] == 0 else 0
            r["wk"] += 1 if x["level"] == 1 else 0
            r["qs"].update(x["questions"])
            if "主观" in (x.get("evidence_type") or ""):
                r["evidence"] = x["evidence_type"]
    points = []
    for r in pmap.values():
        points.append({
            "id": r["id"], "name": r["name"], "book": r["book"],
            "unit": r["unit"], "section": r["section"],
            "avg": round(sum(r["rates"]) / len(r["rates"]), 3) if r["rates"] else 0,
            "un": r["un"], "wk": r["wk"],
            "evidence": r["evidence"], "qs": sorted(r["qs"]),
        })
    points.sort(key=lambda x: x["avg"])

    # ---- 题目（班级维度） ----
    qs = []
    for q in qidx["questions"]:
        no = q["no"]
        if q["type"] == "单选":
            wrong_n = sum(1 for s in students if any(w["no"] == no for w in s["wrong"]))
            dist = {}
            for w in (x for s in students for x in s["wrong"] if x["no"] == no):
                if w["mine"]:
                    dist[w["mine"]] = dist.get(w["mine"], 0) + 1
            rate = wrong_n / n
        else:
            dist = {}
            got = 0.0
            for s in students:
                w = next((x for x in s["wrong"] if x["no"] == no), None)
                got += (q["score"] * w["rate"]) if w else q["score"]
            rate = 1 - got / (q["score"] * n)
        qs.append({
            "no": no, "type": q["type"], "score": q["score"],
            "rate": round(rate, 3), "dist": dist,
            "answer": q.get("answer"), "stem": q.get("stem_gist") or "",
            "trap": q.get("trap") or "",
            "scoring": q.get("scoring_points") or [],
            "points": q.get("points") or [],
        })

    # ---- KPI ----
    totals = [s["total"] for s in students]
    objs = [s["obj"] for s in students]
    subjs = [s["subj"] for s in students]
    totals_sorted = sorted(totals)
    mid = len(totals_sorted) // 2
    median = (totals_sorted[mid] if len(totals_sorted) % 2
              else (totals_sorted[mid - 1] + totals_sorted[mid]) / 2)
    bands = [("80+", 80, 999), ("70–79", 70, 80), ("60–69", 60, 70),
             ("50–59", 50, 60), ("50 以下", 0, 50)]
    band_data = [{"label": a, "n": sum(1 for t in totals if b <= t < c),
                  "names": [s["name"] for s in students if b <= s["total"] < c]}
                 for a, b, c in bands]

    exam_meta = qidx.get("meta", {})
    # 题库推荐
    bank_out = {}
    for b in bank.get("questions", []):
        for pid in b.get("point_ids", []):
            bank_out.setdefault(pid, []).append(b.get("id", ""))

    return {
        "exam": {
            "id": meta["exam_id"],
            "name": exam_meta.get("name") or meta.get("exam_name", ""),
            "date": exam_meta.get("date", ""),
            "class_name": meta["class_name"],
            "tag": meta.get("class_tag") or "",
            "total": exam_meta.get("total_score", 100),
            "obj_full": exam_meta.get("objective_score", 48),
            "subj_full": exam_meta.get("subjective_score", 52),
        },
        "kpi": {
            "n": n, "avg": round(sum(totals) / n, 2), "median": median,
            "max": max(totals), "min": min(totals),
            "obj_avg": round(sum(objs) / n, 2),
            "subj_avg": round(sum(subjs) / n, 2),
            "weak_total": sum(s["weakN"] for s in students),
        },
        "bands": band_data,
        "points": points,
        "questions": qs,
        "students": students,
        "bank": bank_out,
        "notes": meta.get("data_quality_notes", []),
        "built": date.today().isoformat(),
    }


def render(payload, out: Path):
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    html = TEMPLATE.replace("__TITLE__", f"诊断仪表盘 · {payload['exam']['class_name']}")
    html = html.replace("__DATA__", data)
    out.write_text(html, encoding="utf-8")
    return out


TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
:root{
  --ink:#1b1b1f; --ink2:#454550; --muted:#7a7a86; --line:#e4e3de;
  --bg:#f6f5f1; --card:#fff; --accent:#2b5c8a; --accent-l:#eaf1f8;
  --bad:#bf3b2b; --mid:#cf8a12; --good:#1f7a56;
  --bad-bg:#fdecea; --mid-bg:#fdf3e0; --good-bg:#e9f5ef;
}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);
  font:14px/1.65 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;
  -webkit-font-smoothing:antialiased}
h1,h2,h3{margin:0;font-weight:600;letter-spacing:-.01em}
button{font:inherit;cursor:pointer}
.wrap{max-width:1240px;margin:0 auto;padding:0 24px 72px}

/* header */
header{background:var(--card);border-bottom:1px solid var(--line);padding:26px 0 0}
.hd{display:flex;justify-content:space-between;align-items:flex-end;gap:24px;flex-wrap:wrap}
.hd h1{font-size:19px;line-height:1.45;max-width:820px}
.hd .sub{color:var(--muted);font-size:13px;margin-top:6px}
.hd .badges{display:flex;gap:8px;flex-wrap:wrap;margin-top:10px}
.badge{background:var(--accent-l);color:var(--accent);border-radius:4px;padding:2px 9px;font-size:12px}
.kpis{display:grid;grid-template-columns:repeat(6,1fr);gap:1px;background:var(--line);
  margin-top:24px;border-top:1px solid var(--line)}
.kpi{background:var(--card);padding:16px 4px 18px;text-align:center}
.kpi .v{font-size:24px;font-weight:600;font-variant-numeric:tabular-nums;letter-spacing:-.02em}
.kpi .k{color:var(--muted);font-size:12px;margin-top:2px}
.kpi .u{font-size:11px;color:var(--muted);font-weight:400;margin-left:1px;position:relative;top:-3px}

/* tabs */
nav{display:flex;gap:2px;margin-top:0;padding-top:14px}
nav button{background:none;border:0;padding:10px 18px;color:var(--muted);font-size:14px;
  border-bottom:2px solid transparent;margin-bottom:-1px}
nav button.on{color:var(--accent);border-bottom-color:var(--accent);font-weight:600}

/* layout */
main{padding-top:26px}
.grid2{display:grid;grid-template-columns:1.45fr 1fr;gap:20px;align-items:start}
.card{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:20px 22px}
.card h2{font-size:15px;margin-bottom:4px}
.card .hint{color:var(--muted);font-size:12px;margin-bottom:16px}
.sec{margin-bottom:20px}

/* point bars */
.prow{display:grid;grid-template-columns:1fr 168px 62px;gap:14px;align-items:center;
  padding:7px 0;border-bottom:1px dotted var(--line)}
.prow:last-child{border-bottom:0}
.pname{font-size:13px;display:flex;align-items:baseline;gap:7px;min-width:0}
.pname .pn{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0}
.pname .qs{flex:0 0 auto}
.pname small{color:var(--muted);font-size:11px;margin-left:6px}
.bar{height:7px;background:#eeede8;border-radius:4px;overflow:hidden}
.bar i{display:block;height:100%;border-radius:4px}
.pnum{font-variant-numeric:tabular-nums;font-size:13px;text-align:right;font-weight:600}
.pcnt{font-size:10.5px;color:var(--muted);text-align:right;white-space:nowrap}

/* bands */
.band{display:flex;align-items:center;gap:12px;padding:6px 0}
.band .lb{width:62px;font-size:12px;color:var(--ink2);font-variant-numeric:tabular-nums}
.band .bw{flex:1;height:20px;background:#f2f1ec;border-radius:3px;position:relative}
.band .bw i{position:absolute;left:0;top:0;bottom:0;background:var(--accent);opacity:.75;border-radius:3px}
.band .nn{width:38px;text-align:right;font-size:12px;font-variant-numeric:tabular-nums;color:var(--ink2)}

/* table */
table{width:100%;border-collapse:collapse;font-size:13px}
#qtable th{white-space:nowrap}
#qtable td.w{white-space:nowrap}
#qtable td.pcols{white-space:normal;min-width:290px;line-height:1.6}
th,td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line)}
th{color:var(--muted);font-weight:500;font-size:12px;background:#fbfaf7;position:sticky;top:0}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}
tr.clk{cursor:pointer}
tr.clk:hover{background:#fbfaf7}
.dist{color:var(--muted);font-size:12px}
.dot{display:inline-block;width:7px;height:7px;border-radius:50%;margin-right:5px;vertical-align:1px}

/* toolbar */
.tools{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-bottom:16px}
.tools input,.tools select{font:inherit;padding:7px 10px;border:1px solid var(--line);
  border-radius:6px;background:var(--card);color:var(--ink);min-width:0}
.tools input{width:180px}
.tools select{max-width:260px}
.seg{display:flex;border:1px solid var(--line);border-radius:6px;overflow:hidden}
.seg button{background:var(--card);border:0;padding:7px 13px;font-size:13px;color:var(--ink2);
  border-right:1px solid var(--line)}
.seg button:last-child{border-right:0}
.seg button.on{background:var(--accent);color:#fff}
.count{color:var(--muted);font-size:12px;margin-left:auto}

/* student cards */
.scards{display:grid;grid-template-columns:repeat(auto-fill,minmax(232px,1fr));gap:12px}
.sc{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:14px 16px;
  cursor:pointer;transition:.12s;text-align:left;width:100%;display:block}
.sc:hover{border-color:var(--accent);box-shadow:0 2px 10px rgba(43,92,138,.09);transform:translateY(-1px)}
.sc .top{display:flex;justify-content:space-between;align-items:baseline}
.sc .nm{font-weight:600;font-size:15px}
.sc .tt{font-size:19px;font-weight:600;font-variant-numeric:tabular-nums}
.sc .tt small{font-size:11px;color:var(--muted);font-weight:400}
.sc .line{display:flex;gap:10px;color:var(--muted);font-size:12px;margin-top:4px}
.sc .wk{margin-top:9px;font-size:12px;color:var(--ink2);line-height:1.5}
.tag{display:inline-block;font-size:11px;padding:1px 7px;border-radius:3px;margin-top:8px}
.t-good{background:var(--good-bg);color:var(--good)}
.t-mid{background:var(--mid-bg);color:var(--mid)}
.t-bad{background:var(--bad-bg);color:var(--bad)}

/* drawer */
.mask{position:fixed;inset:0;background:rgba(20,20,25,.34);opacity:0;pointer-events:none;
  transition:.18s;z-index:40}
.mask.on{opacity:1;pointer-events:auto}
.drawer{position:fixed;top:0;right:0;bottom:0;width:min(620px,94vw);background:var(--bg);
  box-shadow:-8px 0 30px rgba(0,0,0,.12);transform:translateX(101%);transition:.22s;z-index:50;
  display:flex;flex-direction:column}
.drawer.on{transform:none}
.dh{background:var(--card);border-bottom:1px solid var(--line);padding:20px 24px;position:relative}
.dh .x{position:absolute;right:16px;top:14px;background:none;border:0;font-size:22px;
  color:var(--muted);line-height:1}
.dbody{overflow:auto;padding:18px 24px 40px}
.dsec{margin-bottom:22px}
.dsec h3{font-size:13px;color:var(--muted);font-weight:600;letter-spacing:.04em;margin-bottom:10px}
.dstat{display:flex;gap:22px;margin-top:10px}
.dstat div{font-size:12px;color:var(--muted)}
.dstat b{display:block;font-size:19px;color:var(--ink);font-variant-numeric:tabular-nums}
.wlist{border:1px solid var(--line);border-radius:7px;overflow:hidden;background:var(--card)}
.witem{padding:11px 14px;border-bottom:1px solid var(--line);font-size:13px}
.witem:last-child{border-bottom:0}
.witem .h{display:flex;gap:8px;align-items:center;font-weight:500}
.witem .h .no{background:#f1f0eb;border-radius:3px;padding:0 6px;font-size:12px;color:var(--ink2)}
.witem .tr{color:var(--muted);font-size:12px;margin-top:4px;line-height:1.55}
.pt{display:grid;grid-template-columns:1fr 120px 46px;gap:10px;align-items:center;padding:6px 0;
  border-bottom:1px dotted var(--line);font-size:12.5px}
.pt:last-child{border:0}

/* heat */
.heatwrap{overflow:auto;max-height:76vh;border:1px solid var(--line);border-radius:8px;background:var(--card)}
.heat{border-collapse:separate;border-spacing:0;font-size:11.5px}
.heat th{position:sticky;top:0;z-index:3;background:#fbfaf7;white-space:nowrap;font-size:11px;color:var(--ink2);
  padding:7px 6px;border-bottom:1px solid var(--line)}
.heat th.v{writing-mode:vertical-rl;text-orientation:mixed;height:132px;text-align:left;
  vertical-align:bottom;padding:8px 3px;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
.heat td,.heat th.s{position:sticky;left:0;background:var(--card);z-index:2;white-space:nowrap}
.heat th.s{z-index:4;background:#fbfaf7}
.heat td{padding:4px 6px;text-align:center;border-bottom:1px solid #f3f2ee;font-variant-numeric:tabular-nums}
.heat td.c{cursor:default}
.heat .nmc{padding:4px 10px;font-size:12px}
.lg{display:flex;gap:16px;align-items:center;color:var(--muted);font-size:12px;margin-bottom:14px;flex-wrap:wrap}
.lg i{display:inline-block;width:11px;height:11px;border-radius:2px;margin-right:5px;vertical-align:-1px}

.note{background:var(--card);border:1px solid var(--line);border-left:3px solid var(--mid);
  border-radius:6px;padding:14px 18px;font-size:12.5px;color:var(--ink2);line-height:1.75}
.note b{color:var(--ink)}
.note ul{margin:6px 0 0;padding-left:18px}
footer{color:var(--muted);font-size:12px;margin-top:36px;text-align:center}
.hide{display:none!important}
@media(max-width:900px){
  .grid2{grid-template-columns:1fr}
  .kpis{grid-template-columns:repeat(3,1fr)}
  nav{overflow:auto}
}
</style>
</head>
<body>
<header>
  <div class="wrap">
    <div class="hd">
      <div>
        <h1 id="exam-name"></h1>
        <div class="sub" id="exam-sub"></div>
        <div class="badges" id="badges"></div>
      </div>
    </div>
    <div class="kpis" id="kpis"></div>
    <nav id="tabs">
      <button data-v="class" class="on">班级诊断</button>
      <button data-v="student">学生筛选</button>
      <button data-v="heat">知识点热力</button>
      <button data-v="q">逐题分析</button>
    </nav>
  </div>
</header>

<div class="wrap">
<main>
  <section id="v-class">
    <div class="grid2">
      <div class="card">
        <h2>考点掌握度 · 从低到高</h2>
        <div class="hint">条形长度＝班级平均掌握度；右侧两个数字是「未掌握 / 薄弱」人数。排在前面的就是最该讲的。</div>
        <div id="points"></div>
      </div>
      <div>
        <div class="card sec">
          <h2>分数段分布</h2>
          <div class="hint" id="band-hint"></div>
          <div id="bands"></div>
        </div>
        <div class="card">
          <h2>主客观得分对比</h2>
          <div class="hint">选择题拿得住，主观题是失分主战场——这一栏差距越大，越要从答题规范下手。</div>
          <div id="objsubj"></div>
        </div>
      </div>
    </div>
  </section>

  <section id="v-student" class="hide">
    <div class="tools">
      <input id="q-name" placeholder="搜姓名…">
      <select id="f-tier">
        <option value="">全部层级</option>
        <option value="稳固型">稳固型（≥75）</option>
        <option value="波动型">波动型（60–74）</option>
        <option value="困难型">困难型（&lt;60）</option>
      </select>
      <select id="f-point"><option value="">按考点筛：全部</option></select>
      <select id="f-sort">
        <option value="total">按总分排序</option>
        <option value="weak">按薄弱点数量</option>
        <option value="name">按姓名</option>
      </select>
      <span class="count" id="count"></span>
    </div>
    <div class="scards" id="scards"></div>
  </section>

  <section id="v-heat" class="hide">
    <div class="lg">
      <span><i style="background:#1f7a56"></i>掌握 ≥80%</span>
      <span><i style="background:#cf8a12"></i>薄弱 50–80%</span>
      <span><i style="background:#bf3b2b"></i>未掌握 &lt;50%</span>
      <span style="margin-left:auto">行＝学生（按总分降序），列＝考点（按班级掌握度升序）</span>
    </div>
    <div class="heatwrap"><table class="heat" id="heat"></table></div>
  </section>

  <section id="v-q" class="hide">
    <div class="card">
      <h2>逐题得分与错选分布</h2>
      <div class="hint">主观题给的是平均得分率。点任意一行展开该题的陷阱与采分点。</div>
      <table id="qtable"></table>
    </div>
  </section>

  <div class="note" id="notes" style="margin-top:24px"></div>
  <footer id="foot"></footer>
</main>
</div>

<div class="mask" id="mask"></div>
<aside class="drawer" id="drawer">
  <div class="dh">
    <button class="x" id="dx">×</button>
    <h2 id="dname" style="font-size:19px"></h2>
    <div class="dstat" id="dstat"></div>
  </div>
  <div class="dbody">
    <div class="dsec">
      <h3>掌握度（按薄弱程度排序）</h3>
      <div id="dpoints"></div>
    </div>
    <div class="dsec">
      <h3>错题清单</h3>
      <div class="wlist" id="dwrong"></div>
    </div>
    <div class="dsec">
      <h3>补练方向</h3>
      <div id="dbank" style="font-size:13px;line-height:1.8;color:var(--ink2)"></div>
    </div>
  </div>
</aside>

<script id="app-data" type="application/json">__DATA__</script>
<script>
const D = JSON.parse(document.getElementById('app-data').textContent);
const P = {}; D.points.forEach(p => P[p.id] = p);
const $ = s => document.querySelector(s);
const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const pct = x => (x * 100).toFixed(0) + '%';
function tone(r){ return r >= .8 ? 'good' : (r >= .5 ? 'mid' : 'bad'); }
function toneVar(r){ return r >= .8 ? 'var(--good)' : (r >= .5 ? 'var(--mid)' : 'var(--bad)'); }
function toneBg(r){
  const c = r >= .8 ? '31,122,86' : (r >= .5 ? '207,138,18' : '191,59,43');
  const a = r >= .8 ? .12 + (r - .8) * .55 : (r >= .5 ? .10 + (r - .5) * .35 : .10 + r * .45);
  return 'rgba(' + c + ',' + Math.min(.85, a).toFixed(2) + ')';
}

/* ---------- header ---------- */
(function(){
  const e = D.exam, k = D.kpi;
  $('#exam-name').textContent = e.name || (e.class_name + ' 诊断报告');
  $('#exam-sub').textContent = [e.class_name, e.date, e.id].filter(Boolean).join(' · ');
  $('#badges').innerHTML = [
    '实考 ' + k.n + ' 人', '满分 ' + e.total,
    '客观 ' + e.obj_full + ' + 主观 ' + e.subj_full,
    '生成于 ' + D.built
  ].map(t => '<span class="badge">' + esc(t) + '</span>').join('');
  const items = [
    ['平均分', k.avg, ''], ['中位数', k.median, ''], ['最高', k.max, ''],
    ['最低', k.min, ''],
    ['客观均分', k.obj_avg, '<span class="u">/' + e.obj_full + '</span>'],
    ['主观均分', k.subj_avg, '<span class="u">/' + e.subj_full + '</span>'],
  ];
  $('#kpis').innerHTML = items.map(([k2, v, u]) =>
    '<div class="kpi"><div class="v">' + v + u + '</div><div class="k">' + k2 + '</div></div>').join('');
  $('#foot').textContent = '考试诊断 · ' + e.class_name + ' · 数据来自本次考试，仅供教学参考';
})();

/* ---------- tabs ---------- */
$('#tabs').addEventListener('click', ev => {
  const b = ev.target.closest('button'); if (!b) return;
  document.querySelectorAll('#tabs button').forEach(x => x.classList.toggle('on', x === b));
  ['class','student','heat','q'].forEach(v => $('#v-' + v).classList.toggle('hide', v !== b.dataset.v));
});

/* ---------- class view ---------- */
(function(){
  $('#points').innerHTML = D.points.map(p => {
    const c = toneVar(p.avg);
    return '<div class="prow" title="' + esc(p.book + ' ' + p.unit + ' ' + p.section) + '">' +
      '<div class="pname"><span class="pn">' + esc(p.name) + '</span>' +
      '<small class="qs">Q' + p.qs.join('/') + '</small></div>' +
      '<div class="bar"><i style="width:' + Math.max(2, p.avg * 100) + '%;background:' + c + '"></i></div>' +
      '<div><div class="pnum" style="color:' + c + '">' + pct(p.avg) + '</div>' +
      '<div class="pcnt">' + p.un + ' 未 / ' + p.wk + ' 弱</div></div></div>';
  }).join('');

  const maxN = Math.max.apply(null, D.bands.map(b => b.n).concat([1]));
  $('#bands').innerHTML = D.bands.map(b =>
    '<div class="band" title="' + esc(b.names.join('、')) + '"><div class="lb">' + b.label + '</div>' +
    '<div class="bw"><i style="width:' + (b.n / maxN * 100) + '%"></i></div>' +
    '<div class="nn">' + b.n + '人</div></div>').join('');
  const stable = D.students.filter(s => s.tier === '稳固型').length;
  const mid = D.students.filter(s => s.tier === '波动型').length;
  const hard = D.students.filter(s => s.tier === '困难型').length;
  $('#band-hint').textContent = '稳固型 ' + stable + ' 人 / 波动型 ' + mid + ' 人 / 困难型 ' + hard + ' 人';

  const e = D.exam, k = D.kpi;
  const rows = [
    ['客观题', k.obj_avg, e.obj_full], ['主观题', k.subj_avg, e.subj_full]
  ];
  $('#objsubj').innerHTML = rows.map(([nm, v, full]) => {
    const r = v / full;
    return '<div class="prow" style="grid-template-columns:54px 1fr 84px">' +
      '<div class="pname">' + nm + '</div>' +
      '<div class="bar" style="height:12px"><i style="width:' + (r * 100) + '%;background:' + toneVar(r) + '"></i></div>' +
      '<div class="pnum">' + v + '<span class="u" style="font-weight:400;color:var(--muted)">/' + full + '</span></div></div>';
  }).join('') +
  '<div style="margin-top:12px;font-size:12.5px;color:var(--ink2);line-height:1.7">' +
  '得分率差 <b>' + ((k.obj_avg / e.obj_full - k.subj_avg / e.subj_full) * 100).toFixed(1) +
  ' 个百分点</b>。<br>客观题错的多在概念边界，主观题丢的多在采分层不全。</div>';
})();

/* ---------- question table ---------- */
(function(){
  const list = D.questions.slice().sort((a, b) => b.rate - a.rate);
  $('#qtable').innerHTML = '<thead><tr><th class="n">题号</th><th>题型</th><th class="n">分值</th>' +
    '<th class="n">得分率</th><th>答案</th><th>错选分布</th><th>考点</th></tr></thead><tbody>' +
    list.map(q => {
      const dist = Object.entries(q.dist).sort((a, b) => b[1] - a[1])
        .map(([o, n]) => o + '×' + n).join('、') || '—';
      const names = q.points.map(id => P[id] ? P[id].name : id).join('；');
      return '<tr class="clk" data-no="' + q.no + '">' +
        '<td class="n">' + q.no + '</td><td class="w">' + q.type + '</td>' +
        '<td class="n">' + q.score + '</td>' +
        '<td class="n" style="color:' + toneVar(q.rate) + ';font-weight:600">' + pct(q.rate) + '</td>' +
        '<td class="w">' + (q.answer || '—') + '</td>' +
        '<td class="dist w">' + esc(dist) + '</td>' +
        '<td class="dist pcols">' + esc(names) + '</td></tr>' +
        '<tr class="hide" id="qt-' + q.no + '"><td colspan="7" style="background:#fbfaf7">' +
        '<div style="font-size:12.5px;line-height:1.75">' +
        (q.stem ? '<div><b>题干要点：</b>' + esc(q.stem) + '</div>' : '') +
        (q.trap ? '<div><b>陷阱：</b>' + esc(q.trap) + '</div>' : '') +
        (q.scoring && q.scoring.length ? '<div><b>采分点：</b>' +
          q.scoring.map(s => esc(s.point) + '（' + s.score + '分）').join('；') + '</div>' : '') +
        '</div></td></tr>';
    }).join('') + '</tbody>';
  $('#qtable').addEventListener('click', ev => {
    const tr = ev.target.closest('tr.clk'); if (!tr) return;
    const d = document.getElementById('qt-' + tr.dataset.no);
    if (d) d.classList.toggle('hide');
  });
})();

/* ---------- heat ---------- */
(function(){
  const pts = D.points.slice(); // already ascending by avg
  const sts = D.students.slice();
  let h = '<thead><tr><th class="s">学生</th><th class="s" style="z-index:5">总分</th>';
  h += pts.map(p => {
    const sn = (p.name.split('（')[0].split('(')[0] || p.name).trim();
    return '<th class="v" title="' + esc(p.name) + '">' + esc(sn) + '</th>';
  }).join('');
  h += '</tr></thead><tbody>';
  sts.forEach(s => {
    const m = {}; s.pts.forEach(x => m[x.id] = x.rate);
    h += '<tr><td class="nmc s">' + esc(s.name) + '</td><td class="n s">' + s.total + '</td>';
    h += pts.map(p => {
      const r = m[p.id] == null ? 0 : m[p.id];
      return '<td class="c" style="background:' + toneBg(r) + '" title="' +
        esc(s.name + ' · ' + p.name + '：' + pct(r)) + '">' + (r * 100).toFixed(0) + '</td>';
    }).join('');
    h += '</tr>';
  });
  $('#heat').innerHTML = h + '</tbody>';
})();

/* ---------- student cards + filters ---------- */
const state = { name: '', tier: '', point: '', sort: 'total' };

(function(){
  $('#f-point').innerHTML = '<option value="">按考点筛：全部</option>' +
    D.points.map(p => '<option value="' + p.id + '">' + esc(p.name) + '</option>').join('');

  $('#q-name').addEventListener('input', e => { state.name = e.target.value.trim(); draw(); });
  $('#f-tier').addEventListener('change', e => { state.tier = e.target.value; draw(); });
  $('#f-point').addEventListener('change', e => { state.point = e.target.value; draw(); });
  $('#f-sort').addEventListener('change', e => { state.sort = e.target.value; draw(); });
})();

function draw(){
  let list = D.students.filter(s => {
    if (state.name && s.name.indexOf(state.name) < 0) return false;
    if (state.tier && s.tier !== state.tier) return false;
    if (state.point) {
      const x = s.pts.find(p => p.id === state.point);
      if (!x || x.rate >= .8) return false;
    }
    return true;
  });
  if (state.sort === 'total') list.sort((a, b) => b.total - a.total);
  else if (state.sort === 'weak') list.sort((a, b) => b.weakN - a.weakN || a.total - b.total);
  else list.sort((a, b) => a.name.localeCompare(b.name, 'zh'));

  const pn = state.point && P[state.point] ? P[state.point].name : '';
  $('#count').textContent = '共 ' + list.length + ' 人' + (pn ? '（' + pn + ' 未达标）' : '');

  $('#scards').innerHTML = list.length ? list.map(s => {
    const tc = s.tier === '稳固型' ? 't-good' : (s.tier === '波动型' ? 't-mid' : 't-bad');
    let extra = '';
    if (state.point) {
      const x = s.pts.find(p => p.id === state.point);
      extra = '<div class="line" style="margin-top:8px;color:' + toneVar(x.rate) +
        '">该考点 ' + pct(x.rate) + '</div>';
    }
    return '<button class="sc" data-nm="' + esc(s.name) + '">' +
      '<div class="top"><span class="nm">' + esc(s.name) + '</span>' +
      '<span class="tt">' + s.total + '<small>分</small></span></div>' +
      '<div class="line"><span>客观 ' + s.obj + '</span><span>主观 ' + s.subj + '</span>' +
      '<span>薄弱 ' + s.weakN + ' 点</span></div>' +
      '<span class="tag ' + tc + '">' + s.tier + '</span>' + extra +
      '<div class="wk">' + (s.weakNames.length ? '最弱：' + esc(s.weakNames.join('、')) +
        (s.weakMore ? '（共 ' + (s.weakMore + 2) + ' 项）' : '') : '无明显薄弱点') + '</div>' +
      '</button>';
  }).join('') : '<div style="color:var(--muted);padding:20px">没有符合条件的学生</div>';
}

$('#scards').addEventListener('click', ev => {
  const b = ev.target.closest('.sc'); if (b) openStudent(b.dataset.nm);
});

/* ---------- drawer ---------- */
function openStudent(name){
  const s = D.students.find(x => x.name === name); if (!s) return;
  $('#dname').textContent = s.name;
  $('#dstat').innerHTML =
    '<div><b>' + s.total + '</b>总分</div>' +
    '<div><b>' + s.obj + '</b>客观</div>' +
    '<div><b>' + s.subj + '</b>主观</div>' +
    '<div><b>' + s.weakN + '</b>薄弱点</div>' +
    '<div><b>' + s.tier.replace('型', '') + '</b>层级</div>';

  const ps = s.pts.slice().sort((a, b) => a.rate - b.rate || a.id.localeCompare(b.id));
  $('#dpoints').innerHTML = ps.map(x => {
    const p = P[x.id] || { name: x.id, qs: [] };
    return '<div class="pt"><div>' + esc(p.name) +
      '<small style="color:var(--muted);margin-left:6px">Q' + (p.qs || []).join('/') + '</small></div>' +
      '<div class="bar"><i style="width:' + Math.max(2, x.rate * 100) + '%;background:' + toneVar(x.rate) + '"></i></div>' +
      '<div class="pnum" style="color:' + toneVar(x.rate) + ';font-size:12px">' + pct(x.rate) + '</div></div>';
  }).join('');

  $('#dwrong').innerHTML = s.wrong.length ? s.wrong.map(w =>
    '<div class="witem"><div class="h"><span class="no">第' + w.no + '题</span>' +
    '<span>' + w.type + ' · ' + w.score + '分 · 得分率 ' + pct(w.rate) + '</span>' +
    (w.type === '单选' ? '<span style="margin-left:auto;color:var(--bad);font-size:12px">选 ' +
      esc(w.mine || '—') + '，正确 ' + esc(w.answer || '—') + '</span>' : '') +
    '</div>' + (w.trap ? '<div class="tr">陷阱：' + esc(w.trap) + '</div>' : '') + '</div>'
  ).join('') : '<div class="witem" style="color:var(--muted)">全对，无错题</div>';

  const banks = [];
  s.pts.filter(x => x.rate < .8).slice(0, 4).forEach(x => {
    const ids = D.bank[x.id] || [];
    const p = P[x.id] || { name: x.id };
    if (ids.length) {
      const mine = ids.every(id => id.indexOf(D.exam.id + '-') === 0);
      banks.push('<div>· <b>' + esc(p.name) + '</b>：' + ids.length + ' 道同类题（' +
        (mine ? '本次卷·复习用' : '历史卷') + '）</div>');
    } else {
      banks.push('<div>· <b>' + esc(p.name) + '</b>：回扣教材，暂无可推题</div>');
    }
  });
  $('#dbank').innerHTML = banks.join('') || '无';

  $('#mask').classList.add('on');
  $('#drawer').classList.add('on');
  $('#drawer').scrollTop = 0;
  document.querySelector('.dbody').scrollTop = 0;
}
function closeDrawer(){
  $('#mask').classList.remove('on');
  $('#drawer').classList.remove('on');
}
$('#mask').addEventListener('click', closeDrawer);
$('#dx').addEventListener('click', closeDrawer);
document.addEventListener('keydown', e => { if (e.key === 'Escape') closeDrawer(); });

/* ---------- notes ---------- */
(function(){
  const n = D.notes || [];
  let h = '<b>数据说明（看数字前先看这里）</b><ul>';
  h += '<li>所有得分率按<b>实考 ' + D.kpi.n + ' 人</b>计算。若明细表里写的班级得分率与此略有出入，通常是表内按整班人数折算（含缺考）。</li>';
  h += '<li>主观题默认按「平均得分率」呈现，不按「是否满分」计——后者会让每题都显示 100% 未满分，容易误读。</li>';
  h += '<li>掌握度＝该考点关联题得分率的平均；分档 ≥80% 掌握 / 50–80% 薄弱 / &lt;50% 未掌握。由主观题单独支撑的考点天然偏低，不等于学生不会。</li>';
  n.forEach(t => { h += '<li>' + esc(t) + '</li>'; });
  h += '</ul>';
  $('#notes').innerHTML = h;
})();

draw();
</script>
</body>
</html>
"""


def main():
    dirs, kb = get_dirs()
    payload = build_payload(dirs, kb)
    tag = payload["exam"].get("tag") or "班级"
    out = dirs.reports / f"诊断仪表盘_{payload['exam']['id']}_{tag}.html"
    render(payload, out)
    print(f"✅ 仪表盘已生成：{out}")
    print(f"   学生 {payload['kpi']['n']} 人 / 考点 {len(payload['points'])} 个 / 题目 {len(payload['questions'])} 道")
    print("   双击用浏览器打开即可，不联网。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
