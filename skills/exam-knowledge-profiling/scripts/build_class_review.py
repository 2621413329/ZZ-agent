#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""班级讲评意见（对外简练版）

给老师直接在课上用、或粘进 PPT / 发给学生的版本。
一条结论一行，判定 + 一句理由，不展开论证、不谈命题质量。

不进这份文件的内容（避免外泄）：
  · 区分度、高低分组、废题判断
  · 学生个体名单（分层只给层次人数与主攻方向）
  · 数据推断过程与待核事项

依据：
  · 必讲题 = 关联分值 ×（1−得分率）为主序，错选集中度为次序
  · 共补考点 = 同上，考点级
  · 分层 = 班内总分分位（≥P75 / P25–P75 / <P25），不用绝对分数，跨班可比
  · 老账 = 学生画像层里上一次也考过、且仍未过关的考点

用法:
    python3 build_class_review.py --project <材料目录> [--class A04]
输出:
    <材料目录>/班级讲评意见_<考试ID>_<班级>.md
"""
import json
import sys
from pathlib import Path

from _paths import (class_arg, get_dirs, load_json, profile_file,
                    require_tree, resolve_store, students_file)





def short_name(name: str, limit: int = 16):
    """考点名去括号、截断，避免表格里出现半个括号。"""
    base = name.split("（")[0].split("(")[0].strip()
    return base if len(base) <= limit else base[:limit - 1] + "…"


def point_fix(name: str):
    """按考点名给一句补法（对外表述）。"""
    rules = [
        (("市场调节", "自发性", "盲目性"), "三性各配一个生活实例，只辨差别不背定义"),
        (("宏观调控", "政府经济职能", "财政政策"), "列工具—目标对应表：谁用、对谁、解决什么"),
        (("党的领导", "执政方式"), "主体—职权对照：党做什么、国家机关做什么"),
        (("人大", "人大代表"), "职权与权利分栏，一栏一条"),
        (("基层", "村委会", "居委会", "自治"), "先定性质（自治组织/政权机关），再谈职能"),
        (("收入", "分配", "转移性"), "四类收入各举一例，标注来源环节"),
        (("文化", "哲学", "辩证"), "先定原理，再套材料，一句原理一句材料"),
    ]
    for keys, tip in rules:
        if any(k in name for k in keys):
            return tip
    return "先定位错在哪一步，再做同类辨析，不重讲全章"


def book_short(book: str):
    """'必修1 中国特色社会主义' → '必修1'"""
    return book.split(" ")[0] if book else ""

PASS = 0.5  # 单次考试的过关线（与画像层 weak 阈值一致）
MINOR = 0.8

# trap 关键词 → 讲法（对外表述，不要说"区分度"）
HOW = [
    (("因果", "先后", "前提"), "画因果链，标出先有国情、后有路线的顺序"),
    (("主体", "职权", "权力", "职能"), "做主体—职权对照表，一行一个主体"),
    (("时间", "范围", "已实现", "扩大"), "拉时间轴，把结论钉在对应阶段"),
    (("传导", "中间环节", "链条"), "画传导链，逐一检验每个箭头是否成立"),
    (("对象", "错配", "环节"), "列政策工具表，标明各自作用对象与环节"),
    (("概念", "混", "区别"), "做双栏对比表，只写差别不写定义"),
    (("基层政权", "自治组织", "村委会", "居委会"), "先钉性质（自治组织还是政权机关），再谈它做什么"),
    (("材料", "情境", "数据"), "回到材料原句，逐句对应设问要求"),
    (("空泛", "标签", "术语", "表述"), "示范一句'观点+材料+分析'的完整表述"),
    (("结构", "要点", "格式", "层次"), "给答题骨架，按设问顺序编号作答"),
    (("审题", "设问", "看错"), "圈画设问限制词，先定问什么再答"),
]


def how_to(q):
    text = (q.get("trap") or "") + (q.get("stem_gist") or "")
    if q.get("type") != "单选":
        return "拆标准答案采分点，逐点对照自答缺哪点"
    for keys, tip in HOW:
        if any(k in text for k in keys):
            return tip
    return "拆错项、复述正确路径"


def q_stats(students, qindex):
    """逐题：得分率、错选分布、失分人数"""
    out = {}
    n = len(students)
    for q in qindex["questions"]:
        no = str(q["no"])
        if q["type"] == "单选":
            wrong_opt = {}
            right = 0
            for s in students:
                a = s["answers"].get(no)
                if a == q["answer"]:
                    right += 1
                elif a:
                    wrong_opt[a] = wrong_opt.get(a, 0) + 1
            out[q["no"]] = {
                "rate": right / n, "lost": n - right,
                "top_wrong": max(wrong_opt.items(), key=lambda x: x[1]) if wrong_opt else None,
            }
        else:
            got = [s["subjective"].get(no, 0) for s in students]
            avg = sum(got) / n
            out[q["no"]] = {
                "rate": avg / q["score"],
                "lost": sum(1 for g in got if g < q["score"]),
                "top_wrong": None,
            }
    return out


def point_rows(profile, qindex, stats):
    """考点：关联分值、班级得分率、失分潜力"""
    weight = {}
    for q in qindex["questions"]:
        for pid in q["points"]:
            weight[pid] = weight.get(pid, 0) + q["score"]
    agg = {}
    for p in profile["profiles"]:
        for pt in p["points"]:
            d = agg.setdefault(pt["point_id"], {
                "name": pt["point_name"], "book": pt["book"],
                "rates": [], "q": [], "evidence": set()})
            d["rates"].append(pt["rate"])
            d["q"] += pt.get("questions", [])
            d["evidence"].add(pt.get("evidence_type", ""))
    rows = []
    for pid, d in agg.items():
        rate = sum(d["rates"]) / len(d["rates"])
        w = weight.get(pid, 0)
        rows.append({
            "pid": pid, "name": d["name"], "book": d["book"],
            "rate": rate, "weight": w, "loss": w * (1 - rate),
            "qs": sorted(set(d["q"])),
            "evidence": "、".join(sorted(x for x in d["evidence"] if x)),
        })
    rows.sort(key=lambda r: -r["loss"])
    return rows


def tiers_of(profile):
    """按班内分位分层，返回 [(层名, 人数, 主攻考点列表)]"""
    ps = sorted(profile["profiles"], key=lambda x: -x["total"])
    n = len(ps)
    k = max(1, round(n * 0.25))
    groups = [("上段", ps[:k]), ("中段", ps[k:n - k]), ("下段", ps[n - k:])]
    out = []
    for name, grp in groups:
        agg = {}
        for p in grp:
            for pt in p["points"]:
                agg.setdefault(pt["point_id"], {"name": pt["point_name"], "rates": []})
                agg[pt["point_id"]]["rates"].append(pt["rate"])
        weak = sorted(((sum(v["rates"]) / len(v["rates"]), v["name"])
                       for v in agg.values()), key=lambda x: x[0])[:3]
        out.append((name, len(grp), weak))
    return out


def old_debts(store, tag, exam_id):
    """画像层里：上次考过、本次仍未过关的考点（只统计，不点名）"""
    cdir = store / "classes" / tag
    if not cdir.exists():
        return []
    debt = {}
    for f in cdir.glob("*/profile.json"):
        try:
            p = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        hist = p.get("exam_history", [])
        if len(hist) < 2 or exam_id not in hist:
            continue
        for pid, ent in p.get("points", {}).items():
            h = ent.get("history", [])
            prev = [x for x in h if x["exam_id"] != exam_id]
            cur = [x for x in h if x["exam_id"] == exam_id]
            if prev and cur and min(x["rate"] for x in prev) < PASS and cur[0]["rate"] < PASS:
                debt.setdefault(pid, {"name": ent["point_name"], "n": 0})
                debt[pid]["n"] += 1
    return sorted(debt.values(), key=lambda x: -x["n"])


def main():
    dirs, kb = get_dirs()
    require_tree(kb, hard=False)
    pf = profile_file(dirs.data, class_arg())
    if pf is None:
        print("❌ 找不到画像结果，先跑 analyze_students.py")
        return 1
    prof = load_json(pf, "画像结果")
    meta = prof["meta"]
    tag = meta.get("class_tag", "class")

    sf = students_file(dirs.data, tag)
    if sf is None:
        print(f"❌ 找不到班级 {tag} 的学生数据")
        return 1
    sdata = load_json(sf, "学生数据")
    qindex = load_json(dirs.data / "question_index.json", "试卷索引")

    students = sdata["students"]
    stats = q_stats(students, qindex)
    rows = point_rows(prof, qindex, stats)
    tiers = tiers_of(prof)

    n = len(students)
    avg = sum(s["total"] for s in students) / n
    qs = {q["no"]: q for q in qindex["questions"]}

    # 必讲题：按各题关联考点的失分潜力排序，取前 4
    q_loss = {}
    for q in qindex["questions"]:
        loss = sum(r["loss"] for r in rows if r["pid"] in q["points"])
        q_loss[q["no"]] = loss
    obj = [no for no in q_loss if qs[no]["type"] == "单选"]
    sub = [no for no in q_loss if qs[no]["type"] != "单选"]
    obj.sort(key=lambda x: -q_loss[x])
    sub.sort(key=lambda x: -q_loss[x])
    must = sorted(obj[:2] + sub[:2])

    L = []
    L.append(f"# {meta['class_name']} · 讲评要点")
    L.append("")
    L.append(f"考试：{qindex['meta']['name']}（{qindex['meta']['date']}）　"
             f"总分 {qindex['meta']['total_score']}　班级均分 {avg:.1f}　"
             f"覆盖考点 {len(rows)} 个")
    L.append("")
    L.append("---")
    L.append("")
    L.append(f"## 一、必讲 {len(must)} 题")
    L.append("")
    L.append("| 题号 | 分值 | 班级得分率 | 最集中错选 | 讲什么 | 怎么讲 |")
    L.append("|---|---|---|---|---|---|")
    for no in must:
        q = qs[no]
        st = stats[no]
        tw = st["top_wrong"]
        trap = (q.get("trap") or "").split("；")[0][:26]
        if tw:
            wrong = f"{tw[0]} 选项（{tw[1]} 人，{tw[1]/n:.0%}）"
            what = trap
        else:
            wrong = "—"
            what = (q.get("stem_gist") or "")[:24]
        L.append(f"| {no} | {q['score']} | {st['rate']:.2f} | {wrong} | {what} | {how_to(q)} |")
    L.append("")
    L.append("## 二、全班共补 3 个考点")
    L.append("")
    L.append("| 考点 | 册次 | 关联分值 | 班级得分率 | 补法 |")
    L.append("|---|---|---|---|---|")
    for r in rows[:3]:
        L.append(f"| {short_name(r['name'], 20)} | {book_short(r['book'])} "
                 f"| {r['weight']:.0f} | {r['rate']:.2f} | {point_fix(r['name'])} |")
    L.append("")
    L.append("## 三、分层任务")
    L.append("")
    L.append("| 层次 | 人数 | 主攻考点 | 课后任务 |")
    L.append("|---|---|---|---|")
    task = {"上段": "限时完成 3 道变式，重点在表述完整",
            "中段": "补 2 个考点辨析，各写 3 句完整表述",
            "下段": "回到课本原句，只练识记与判断"}
    for name, cnt, weak in tiers:
        pts = "、".join(short_name(w[1], 12) for w in weak if w[0] < MINOR) or "无明显共性，个别化"
        L.append(f"| {name} | {cnt} | {pts} | {task.get(name, '按错题清单补')} |")
    L.append("")
    L.append("## 四、课堂 40 分钟")
    L.append("")
    L.append("| 时间 | 环节 | 做什么 |")
    L.append("|---|---|---|")
    L.append(f"| 0–3′ | 概览 | 亮出本次 3 个问题：{'、'.join(short_name(r['name'], 12) for r in rows[:3])} |")
    per = 5
    for i, no in enumerate(must):
        a, b = 3 + i * per, 3 + (i + 1) * per
        L.append(f"| {a}–{b}′ | 必讲第 {no} 题 | {how_to(qs[no])} |")
    t = 3 + len(must) * per
    L.append(f"| {t}–{t + 9}′ | 考点辨析 | 上表 3 个考点，只讲差别 |")
    L.append(f"| {t + 9}–37′ | 分层任务 | 各层做对应练习，巡批上下两端 |")
    L.append("| 37–40′ | 当堂检测 | 3 题当堂收，只查本次讲过的点 |")
    L.append("")
    L.append("## 五、当堂检测")
    L.append("")
    bank = {}
    bp = kb / "question_bank.json"
    if bp.exists():
        bank = json.loads(bp.read_text(encoding="utf-8"))
    picked = []
    for r in rows[:3]:
        cand = [q for q in bank.get("questions", [])
                if r["pid"] in q.get("point_ids", [])
                and q.get("source") != meta.get("exam_id")]
        if cand:
            picked.append(f"{cand[0]['id']}（{r['name'][:14]}）")
    if picked:
        L.append("题库变式：" + "；".join(picked))
    else:
        L.append("题库暂无变式，从本卷同考点另选一题，或改设问角度重做。")
    L.append("")

    debts = old_debts(resolve_store(dirs.materials), tag, meta.get("exam_id"))
    if debts:
        L.append("## 六、老账（上次也未过关）")
        L.append("")
        for d in debts[:5]:
            L.append(f"- {d['name'][:24]}：上次薄弱，本次仍未过关（{d['n']} 人）")
        L.append("")

    out = dirs.reports / f"班级讲评意见_{meta['exam_id']}_{tag}.md"
    out.write_text("\n".join(L), encoding="utf-8")
    print(f"✅ 讲评意见（对外简练版）：{out}")
    print(f"   必讲题 {must}，共补考点 {[r['name'][:12] for r in rows[:3]]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
