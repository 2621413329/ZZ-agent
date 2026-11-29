#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
错题分析工程 · Excel 报告生成器

输入: data/student_profile_*.json + data/question_index.json + data/knowledge_tree.json
输出: reports/学生知识点画像_<考试ID>_<班级>.xlsx

工作表结构:
  1. 班级总览      - 全体学生成绩与薄弱点摘要
  2. 高频错题      - 全班错误率排序
  3. 知识点热力    - 学生 × 考点 掌握度矩阵
  4+. 每人一页     - 错题清单 + 掌握度 + 待补练习占位
"""
import json
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from _paths import class_arg, get_dirs, profile_file

DIRS, KB = get_dirs()
DATA = DIRS.data
REPORTS = DIRS.reports


def load_bank():
    """读知识库题库；没有则返回空。"""
    p = KB / "question_bank.json"
    if not p.exists():
        return {"questions": []}
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def recommend(bank, point_id, exam_id, limit=2):
    """按考点推题。优先其他考试的题（本次已考过的不算新练）。
    返回 (题号列表, 是否只能用本次题)
    """
    same_point = [q for q in bank.get("questions", []) if point_id in q.get("point_ids", [])]
    others = [q for q in same_point if q.get("source") != exam_id]
    if others:
        return [q["id"] for q in others[:limit]], False
    if same_point:
        return [q["id"] for q in same_point[:limit]], True
    return [], False

# 配色（教学场景：红=警示/薄弱，绿=掌握）
C_HEAD = "1F4E79"        # 表头深蓝
C_HEAD_FONT = "FFFFFF"
C_MASTER = "C6EFCE"      # 掌握 浅绿
C_WEAK = "FFEB9C"        # 薄弱 浅黄
C_FAIL = "FFC7CE"        # 未掌握 浅红
C_TITLE = "DDEBF7"       # 标题条 浅蓝
C_GRAY = "F2F2F2"

THIN = Side(style="thin", color="BFBFBF")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


def load(name):
    with open(DATA / name, encoding="utf-8") as f:
        return json.load(f)


def style_header(ws, row, ncol):
    for c in range(1, ncol + 1):
        cell = ws.cell(row=row, column=c)
        cell.fill = PatternFill("solid", fgColor=C_HEAD)
        cell.font = Font(color=C_HEAD_FONT, bold=True, size=10)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER


def level_fill(level):
    return {"2": C_MASTER, "1": C_WEAK, "0": C_FAIL}.get(str(level), C_GRAY)


def build_overview(wb, prof, qidx):
    ws = wb.create_sheet("班级总览")
    ws["A1"] = f"{prof['meta']['class_name']} · 知识点画像总览"
    ws["A1"].font = Font(size=14, bold=True, color=C_HEAD)
    ws.merge_cells("A1:H1")
    ws["A2"] = f"考试：{qidx['meta']['name']}"
    ws["A2"].font = Font(size=10, color="666666")
    ws.merge_cells("A2:H2")

    headers = ["排名", "姓名", "总分", "客观分(48)", "主观分(52)", "薄弱考点数", "最需优先补的考点"]
    ws.append([])
    hr = ws.max_row + 1
    for i, h in enumerate(headers, 1):
        ws.cell(row=hr, column=i, value=h)
    style_header(ws, hr, len(headers))

    rows = sorted(prof["profiles"], key=lambda x: -x["total"])
    for rank, p in enumerate(rows, 1):
        weak = [d for d in p["points"] if d["level"] < 2]
        top3 = [d["point_name"] for d in sorted(weak, key=lambda x: x["rate"])[:3]]
        ws.append([rank, p["name"], p["total"], p["objective_score"], p["subjective_total"],
                   len(weak), "；".join(top3)])
        r = ws.max_row
        for c in range(1, len(headers) + 1):
            cell = ws.cell(row=r, column=c)
            cell.border = BORDER
            cell.font = Font(size=10)
            cell.alignment = Alignment(vertical="center", wrap_text=(c == 7),
                                       horizontal="center" if c in (1, 3, 4, 5, 6) else "left")

    widths = [6, 12, 8, 11, 11, 12, 60]
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = f"A{hr+1}"


def build_hot(wb, prof, qidx):
    ws = wb.create_sheet("高频错题")
    ws["A1"] = "全班高频错题（按错误率排序）"
    ws["A1"].font = Font(size=13, bold=True, color=C_HEAD)
    ws.merge_cells("A1:F1")

    # 统计每题错误人数
    n = len(prof["profiles"])
    stat = {}
    for p in prof["profiles"]:
        for w in p["wrong_list"]:
            stat.setdefault(w["no"], {"wrong": 0, "dist": {}})
            stat[w["no"]]["wrong"] += 1
            if w["student_answer"]:
                stat[w["no"]]["dist"][w["student_answer"]] = stat[w["no"]]["dist"].get(w["student_answer"], 0) + 1

    headers = ["题号", "题型", "分值", "正确答案", "错误人数", "错误率", "主要错误选项分布"]
    ws.append([])
    hr = ws.max_row + 1
    for i, h in enumerate(headers, 1):
        ws.cell(row=hr, column=i, value=h)
    style_header(ws, hr, len(headers))

    qmap = {q["no"]: q for q in qidx["questions"]}
    for no in sorted(stat, key=lambda x: -stat[x]["wrong"]):
        s = stat[no]
        q = qmap.get(no, {})
        dist = "、".join(f"{k}×{v}" for k, v in sorted(s["dist"].items(), key=lambda x: -x[1]))
        ws.append([no, q.get("type", ""), q.get("score", ""),
                   q.get("answer") or "—", s["wrong"], f"{s['wrong']/n:.0%}", dist or "—"])
        r = ws.max_row
        rate = s["wrong"] / n
        fill = C_FAIL if rate >= 0.4 else (C_WEAK if rate >= 0.25 else None)
        for c in range(1, len(headers) + 1):
            cell = ws.cell(row=r, column=c)
            cell.border = BORDER
            cell.font = Font(size=10)
            cell.alignment = Alignment(horizontal="center" if c != 7 else "left", vertical="center")
            if fill and c == 6:
                cell.fill = PatternFill("solid", fgColor=fill)

    for i, w in enumerate([7, 8, 7, 10, 10, 9, 34], 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = f"A{hr+1}"


def build_heatmap(wb, prof):
    ws = wb.create_sheet("知识点热力")
    ws["A1"] = "知识点掌握度矩阵（●掌握 ◐薄弱 ○未掌握｜括号内为掌握度）"
    ws["A1"].font = Font(size=13, bold=True, color=C_HEAD)

    # 以第一个学生的考点顺序为准
    p0 = prof["profiles"][0]
    points = p0["points"]
    names = [d["point_name"] for d in points]

    ws.append([])
    hr = ws.max_row + 1
    ws.cell(row=hr, column=1, value="姓名")
    for j, nm in enumerate(names, 2):
        ws.cell(row=hr, column=j, value=nm)
    style_header(ws, hr, len(names) + 1)

    for p in sorted(prof["profiles"], key=lambda x: -x["total"]):
        row = [p["name"]]
        pm = {d["point_name"]: d for d in p["points"]}
        for nm in names:
            d = pm.get(nm)
            row.append(LEVEL_MARK[d["level"]] if d else "—")
        ws.append(row)
        r = ws.max_row
        for j, nm in enumerate(names, 2):
            d = pm.get(nm)
            cell = ws.cell(row=r, column=j)
            cell.border = BORDER
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.font = Font(size=10)
            if d:
                cell.fill = PatternFill("solid", fgColor=level_fill(d["level"]))
        ws.cell(row=r, column=1).border = BORDER

    ws.column_dimensions["A"].width = 12
    for j in range(2, len(names) + 2):
        ws.column_dimensions[get_column_letter(j)].width = 7
    ws.row_dimensions[hr].height = 70
    ws.freeze_panes = f"B{hr+1}"


LEVEL_MARK = {2: "●", 1: "◐", 0: "○"}


def build_student_sheet(wb, p, qidx, bank=None):
    # 表名限制 31 字符
    title = f"{p['name']}"
    ws = wb.create_sheet(title)

    ws["A1"] = f"{p['name']}　总分 {p['total']}　客观 {p['objective_score']}/48　主观 {p['subjective_total']}/52"
    ws["A1"].font = Font(size=14, bold=True, color=C_HEAD)
    ws.merge_cells("A1:E1")
    ws.row_dimensions[1].height = 26

    weak = [d for d in p["points"] if d["level"] < 2]
    ws["A2"] = f"共 {len(p['points'])} 个考点，其中薄弱/未掌握 {len(weak)} 个，错题 {len(p['wrong_list'])} 道"
    ws["A2"].font = Font(size=10, color="666666")
    ws.merge_cells("A2:E2")

    # 一、知识点掌握度
    ws.append([])
    ws.append(["一、知识点掌握度（按薄弱程度排序）"])
    ws.cell(row=ws.max_row, column=1).font = Font(size=11, bold=True, color=C_HEAD)
    ws.merge_cells(start_row=ws.max_row, start_column=1, end_row=ws.max_row, end_column=6)

    headers = ["考点", "所属框", "掌握度", "状态", "证据来源", "关联题号"]
    ws.append(headers)
    style_header(ws, ws.max_row, len(headers))

    for d in p["points"]:
        ws.append([d["point_name"], f"{d['section']}", f"{d['rate']:.0%}",
                   d["level_label"], d.get("evidence_type", ""),
                   "、".join(str(x) for x in d["questions"])])
        r = ws.max_row
        for c in range(1, len(headers) + 1):
            cell = ws.cell(row=r, column=c)
            cell.border = BORDER
            cell.font = Font(size=10)
            cell.alignment = Alignment(vertical="center", wrap_text=(c in (1, 2)),
                                       horizontal="center" if c in (3, 4, 5, 6) else "left")
        ws.cell(row=r, column=4).fill = PatternFill("solid", fgColor=level_fill(d["level"]))

    # 二、错题清单
    ws.append([])
    ws.append(["二、错题清单"])
    ws.cell(row=ws.max_row, column=1).font = Font(size=11, bold=True, color=C_HEAD)
    ws.merge_cells(start_row=ws.max_row, start_column=1, end_row=ws.max_row, end_column=6)

    headers2 = ["题号", "题型", "正确答案", "本人作答", "得分", "对应考点"]
    ws.append(headers2)
    style_header(ws, ws.max_row, len(headers2))

    qmap = {q["no"]: q for q in qidx["questions"]}
    for w in sorted(p["wrong_list"], key=lambda x: x["no"]):
        q = qmap.get(w["no"], {})
        got = w["got"] if w["type"] == "主观" else "—"
        ans = w["student_answer"] if w["type"] == "单选" else "—"
        pts = "；".join(
            d["point_name"] for d in p["points"] if w["no"] in d["questions"]
        ) or "—"
        ws.append([w["no"], w["type"], w["answer"] or "—", ans,
                   f"{got}/{w['score']}" if w["type"] == "主观" else "错误", pts])
        r = ws.max_row
        for c in range(1, len(headers2) + 1):
            cell = ws.cell(row=r, column=c)
            cell.border = BORDER
            cell.font = Font(size=10)
            cell.alignment = Alignment(vertical="center", wrap_text=(c == 6),
                                       horizontal="center" if c != 6 else "left")

    # 三、待补练习占位
    ws.append([])
    ws.append(["三、针对性补练建议（题库待接入）"])
    ws.cell(row=ws.max_row, column=1).font = Font(size=11, bold=True, color=C_HEAD)
    ws.merge_cells(start_row=ws.max_row, start_column=1, end_row=ws.max_row, end_column=5)

    headers3 = ["优先补的考点", "掌握度", "建议题型", "推荐题目", "备注"]
    ws.append(headers3)
    style_header(ws, ws.max_row, len(headers3))

    bank = bank or {"questions": []}
    exam_id = qidx["meta"].get("exam_id", "")
    for d in sorted(weak, key=lambda x: x["rate"])[:8]:
        picks, is_same = recommend(bank, d["point_id"], exam_id)
        if picks:
            tip = "、".join(x.split("-")[-1].replace("Q", "第") + "题" for x in picks)
            if is_same:
                tip += "（本次卷·复习用）"
        elif bank.get("questions"):
            tip = "题库暂无该考点题"
        else:
            tip = "题库为空"
        ws.append([d["point_name"], f"{d['rate']:.0%}",
                   "选择题 + 主观题" if d["rate"] < 0.4 else "选择题巩固",
                   tip, "、".join(d["error_types"][:2])])
        r = ws.max_row
        for c in range(1, len(headers3) + 1):
            cell = ws.cell(row=r, column=c)
            cell.border = BORDER
            cell.font = Font(size=10, color="808080" if c == 4 else "000000")
            cell.alignment = Alignment(vertical="center", wrap_text=(c in (1, 4, 5)),
                                       horizontal="center" if c in (2, 3) else "left")

    for i, w in enumerate([42, 26, 10, 9, 10, 30], 1):
        ws.column_dimensions[get_column_letter(i)].width = w


def build_teacher_summary(wb, prof, qidx):
    """给教师的班级层面诊断"""
    ws = wb.create_sheet("班级诊断", 2)
    ws["A1"] = "班级知识点诊断（教师用）"
    ws["A1"].font = Font(size=14, bold=True, color=C_HEAD)
    ws.merge_cells("A1:E1")

    # 考点班级掌握率
    agg = {}
    for p in prof["profiles"]:
        for d in p["points"]:
            agg.setdefault(d["point_name"], {"rates": [], "section": d["section"],
                                             "level": d["level"], "book": d["book"],
                                             "evidence": d.get("evidence_type", "")})
            agg[d["point_name"]]["rates"].append(d["rate"])

    ws.append([])
    headers = ["考点", "所属框", "班级平均掌握度", "证据来源", "未掌握人数", "薄弱人数"]
    ws.append(headers)
    style_header(ws, ws.max_row, len(headers))

    n = len(prof["profiles"])
    rows = []
    for name, v in agg.items():
        avg = sum(v["rates"]) / len(v["rates"])
        fail = sum(1 for r in v["rates"] if r < 0.5)
        weak = sum(1 for r in v["rates"] if 0.5 <= r < 0.8)
        rows.append((name, v["section"], avg, v["evidence"], fail, weak))

    for name, sec, avg, ev, fail, weak in sorted(rows, key=lambda x: x[2]):
        ws.append([name, sec, f"{avg:.0%}", ev, fail, weak])
        r = ws.max_row
        fill = C_FAIL if avg < 0.5 else (C_WEAK if avg < 0.8 else C_MASTER)
        for c in range(1, 7):
            cell = ws.cell(row=r, column=c)
            cell.border = BORDER
            cell.font = Font(size=10)
            cell.alignment = Alignment(vertical="center", wrap_text=(c <= 2),
                                       horizontal="center" if c >= 3 else "left")
        ws.cell(row=r, column=3).fill = PatternFill("solid", fgColor=fill)

    for i, w in enumerate([42, 26, 14, 11, 12, 11], 1):
        ws.column_dimensions[get_column_letter(i)].width = w


def pick_profile_file():
    f = profile_file(DATA, class_arg())
    if f is None:
        print("❌ data/ 下找不到画像结果，请先运行 analyze_students.py"
              + ("（指定班级时检查 --class 是否拼错）" if class_arg() else ""))
        raise SystemExit(1)
    return f


def main():
    qidx = load("question_index.json")
    prof = load(pick_profile_file().name)

    REPORTS.mkdir(parents=True, exist_ok=True)

    wb = Workbook()
    wb.remove(wb.active)

    build_overview(wb, prof, qidx)
    build_teacher_summary(wb, prof, qidx)
    build_hot(wb, prof, qidx)
    build_heatmap(wb, prof)
    bank = load_bank()
    for p in sorted(prof["profiles"], key=lambda x: -x["total"]):
        build_student_sheet(wb, p, qidx, bank)

    tag = prof["meta"].get("class_tag", "class")
    out = REPORTS / f"学生知识点画像_{prof['meta']['exam_id']}_{tag}.xlsx"
    wb.save(out)
    print(f"✅ Excel 报告已生成：{out}")
    print(f"   工作表：{len(wb.sheetnames)} 个")
    print(f"   {', '.join(wb.sheetnames[:6])} ...")


if __name__ == "__main__":
    main()
