# -*- coding: utf-8 -*-
"""把学生画像按学期写入 zz_diagnosis。

零诊 E2026G3-00 归 2025-2026 学年下期。
一段 E2026G3-01、蓉城联考 E2026G3-02 归 2026-2027 学年上期。
掌握度只在该学期考过的场次上平均，不把高二下的得分率算进高三上。
每场名次和班级均分按该场实考总分重算。

用法：python db/import_portraits.py > portraits.sql
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / "数据" / "学生画像"

SEMESTERS = {
    "2025-2026-2": ("2025-2026", "下", "2025-2026学年下期"),
    "2026-2027-1": ("2026-2027", "上", "2026-2027学年上期"),
}
EXAM_SEMESTER = {
    "E2026G3-00": "2025-2026-2",
    "E2026G3-01": "2026-2027-1",
    "E2026G3-02": "2026-2027-1",
}
ALGO = "v1-avg"


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def level_of(rate: float) -> int:
    if rate >= 0.8:
        return 2
    if rate >= 0.5:
        return 1
    return 0


def trend_of(rates: list[float]) -> str:
    if len(rates) <= 1:
        return "new"
    prev = sum(rates[:-1]) / (len(rates) - 1)
    diff = rates[-1] - prev
    if abs(diff) < 1e-9:
        return "flat"
    return "up" if diff > 0 else "down"


def sql_text(value) -> str:
    if value is None:
        return "NULL"
    return "'" + str(value).replace("'", "''") + "'"


def sql_num(value, digits: int) -> str:
    if value is None:
        return "NULL"
    return f"{round(float(value), digits):.{digits}f}"


def sql_int(value) -> str:
    if value is None:
        return "NULL"
    return str(int(value))


def sql_bool(value: bool) -> str:
    return "true" if value else "false"


def sql_text_array(values) -> str:
    if not values:
        return "ARRAY[]::text[]"
    return "ARRAY[" + ",".join(sql_text(v) for v in values) + "]::text[]"


def sql_int_array(values) -> str:
    if not values:
        return "ARRAY[]::int[]"
    nums = []
    for value in values:
        nums.append(str(int(value)))
    return "ARRAY[" + ",".join(nums) + "]::int[]"


def chunks(rows: list[str], size: int = 200):
    for i in range(0, len(rows), size):
        yield rows[i:i + size]


def main() -> None:
    exams_raw = load(STORE / "exams.json")["exams"]
    exam_info: dict[str, dict] = {}
    class_exams: dict[str, set[str]] = {}
    for item in exams_raw:
        exam_id = item["exam_id"]
        if exam_id not in EXAM_SEMESTER:
            sys.exit(f"未归入学期的考试：{exam_id}")
        info = {
            "name": item["name"],
            "date": item.get("date") or None,
        }
        if exam_id in exam_info and exam_info[exam_id] != info:
            sys.exit(f"同一考试在不同班的名称或日期不一致：{exam_id}")
        exam_info[exam_id] = info
        class_exams.setdefault(item["class_tag"], set()).add(exam_id)

    roster = load(STORE / "students.json")["students"]
    by_id = {}
    classes: dict[str, str] = {}
    for item in roster:
        by_id[item["student_id"]] = {
            "id": item["student_id"],
            "name": item["name"],
            "class_tag": item["class_tag"],
        }

    profiles = {}
    for path in sorted((STORE / "classes").glob("*/*/profile.json")):
        data = load(path)
        meta = data["meta"]
        sid = meta["student_id"]
        class_tag = meta["class_tag"]
        classes.setdefault(class_tag, meta.get("class_name") or "")
        current = by_id.get(sid)
        if current is None:
            by_id[sid] = {
                "id": sid,
                "name": meta["name"],
                "class_tag": class_tag,
            }
        elif current["name"] != meta["name"] or current["class_tag"] != class_tag:
            sys.exit(f"学生注册与画像不一致：{sid} {current} / {meta['name']} {class_tag}")
        for exam_id in data.get("exam_summaries", {}):
            if exam_id not in EXAM_SEMESTER:
                sys.exit(f"{meta['name']} 有未归入学期的考试 {exam_id}")
        profiles[sid] = data

    for tag, name in list(classes.items()):
        portrait = STORE / "classes" / tag / "_班级画像.json"
        if portrait.exists():
            classes[tag] = load(portrait)["meta"]["class_name"]
        elif not name:
            sys.exit(f"班级 {tag} 没有名称")

    for item in by_id.values():
        classes.setdefault(item["class_tag"], "")
    missing = [tag for tag, name in classes.items() if not name]
    if missing:
        sys.exit("这些班没有班级名称：" + "、".join(missing))

    exam_dates = {eid: info["date"] or "9999-99-99" for eid, info in exam_info.items()}

    # 每场、每班：实考总分 → 均分与名次
    totals: dict[tuple[str, str], dict[str, float]] = {}
    for sid, prof in profiles.items():
        tag = by_id[sid]["class_tag"]
        for exam_id, summary in prof.get("exam_summaries", {}).items():
            if summary.get("absent"):
                continue
            totals.setdefault((tag, exam_id), {})[sid] = float(summary["total"])

    stats = {
        "absent": 0,
        "scores": 0,
        "points": 0,
        "point_exams": 0,
    }
    score_rows = []
    point_rows = []
    point_exam_rows = []
    class_point_acc: dict[tuple[str, str, str], dict] = {}

    for sid, stu in sorted(by_id.items()):
        tag = stu["class_tag"]
        prof = profiles.get(sid)
        summaries = prof.get("exam_summaries", {}) if prof else {}
        for exam_id in sorted(class_exams.get(tag, set()), key=lambda eid: exam_dates[eid]):
            summary = summaries.get(exam_id)
            semester_id = EXAM_SEMESTER[exam_id]
            sat = summary is not None and not summary.get("absent")
            if not sat:
                stats["absent"] += 1
                score_rows.append(
                    "(" + ",".join([
                        sql_text(sid), sql_text(semester_id), sql_text(exam_id),
                        "NULL", "NULL", "NULL", "NULL", "NULL", "true",
                    ]) + ")"
                )
                continue
            peer = totals[(tag, exam_id)]
            total = float(summary["total"])
            class_avg = round(sum(peer.values()) / len(peer), 2)
            rank = 1 + sum(1 for value in peer.values() if value > total)
            stats["scores"] += 1
            score_rows.append(
                "(" + ",".join([
                    sql_text(sid), sql_text(semester_id), sql_text(exam_id),
                    sql_num(total, 2),
                    sql_num(summary["objective"], 2),
                    sql_num(summary["subjective"], 2),
                    sql_num(class_avg, 2),
                    sql_int(rank),
                    "false",
                ]) + ")"
            )

        if not prof:
            continue
        by_semester: dict[str, dict[str, dict]] = {}
        for point in prof.get("points", {}).values():
            seen_exams = set()
            for hist in point.get("history", []):
                exam_id = hist["exam_id"]
                if exam_id in seen_exams:
                    continue
                seen_exams.add(exam_id)
                semester_id = EXAM_SEMESTER[exam_id]
                slot = by_semester.setdefault(semester_id, {}).setdefault(point["point_id"], {
                    "point": point,
                    "history": [],
                })
                slot["history"].append(hist)
        for semester_id, points in by_semester.items():
            for point_id, slot in points.items():
                point = slot["point"]
                history = sorted(slot["history"], key=lambda h: exam_dates[h["exam_id"]])
                rates = [float(h["rate"]) for h in history]
                avg = round(sum(rates) / len(rates), 3)
                level = level_of(avg)
                stats["points"] += 1
                point_rows.append(
                    "(" + ",".join([
                        sql_text(sid), sql_text(semester_id), sql_text(point_id),
                        sql_text(point["point_name"]), sql_text(point.get("book")),
                        sql_text(point.get("unit")), sql_text(point.get("section")),
                        sql_num(avg, 3), sql_int(level), sql_int(len(rates)),
                        sql_text(trend_of(rates)),
                    ]) + ")"
                )
                acc = class_point_acc.setdefault((tag, semester_id, point_id), {
                    "point_name": point["point_name"],
                    "book": point.get("book"),
                    "unit": point.get("unit"),
                    "section": point.get("section"),
                    "tested": 0,
                    "levels": [0, 0, 0],
                    "rate_sum": 0.0,
                })
                acc["tested"] += 1
                acc["levels"][level] += 1
                acc["rate_sum"] += avg
                for hist in history:
                    stats["point_exams"] += 1
                    point_exam_rows.append(
                        "(" + ",".join([
                            sql_text(sid), sql_text(semester_id), sql_text(hist["exam_id"]),
                            sql_text(point_id), sql_num(hist["rate"], 4),
                            sql_int(hist["level"]), sql_text(hist.get("level_label")),
                            sql_text(hist.get("evidence_type") or None),
                            sql_int_array(hist.get("questions") or []),
                            sql_text_array(hist.get("error_types") or []),
                        ]) + ")"
                    )

    class_avg_by_semester: dict[tuple[str, str], list[float]] = {}
    for (tag, exam_id), peer in totals.items():
        semester_id = EXAM_SEMESTER[exam_id]
        class_avg_by_semester.setdefault((tag, semester_id), []).append(
            round(sum(peer.values()) / len(peer), 2)
        )

    roster_count: dict[str, int] = {}
    for stu in by_id.values():
        roster_count[stu["class_tag"]] = roster_count.get(stu["class_tag"], 0) + 1

    out = sys.stdout
    out.write("BEGIN;\n")
    out.write("DELETE FROM semester;\n")
    out.write(
        "DELETE FROM student WHERE id NOT IN "
        "(SELECT student_id FROM app_user WHERE student_id IS NOT NULL);\n"
    )
    out.write(
        "DELETE FROM class WHERE tag NOT IN (SELECT class_tag FROM user_class) "
        "AND tag NOT IN (SELECT class_tag FROM student);\n"
    )

    for tag in sorted(classes):
        out.write(
            "INSERT INTO class (tag, name) VALUES ({tag}, {name}) "
            "ON CONFLICT (tag) DO UPDATE SET name = EXCLUDED.name;\n".format(
                tag=sql_text(tag), name=sql_text(classes[tag])
            )
        )
    for stu in sorted(by_id.values(), key=lambda s: s["id"]):
        out.write(
            "INSERT INTO student (id, class_tag, name) VALUES ({id}, {tag}, {name}) "
            "ON CONFLICT (id) DO UPDATE SET class_tag = EXCLUDED.class_tag, name = EXCLUDED.name;\n".format(
                id=sql_text(stu["id"]),
                tag=sql_text(stu["class_tag"]),
                name=sql_text(stu["name"]),
            )
        )

    for sid, (year, term, label) in SEMESTERS.items():
        out.write(
            "INSERT INTO semester (id, school_year, term, label) "
            "VALUES ({id}, {year}, {term}, {label});\n".format(
                id=sql_text(sid), year=sql_text(year),
                term=sql_text(term), label=sql_text(label),
            )
        )

    seq_by_semester: dict[str, int] = {}
    for exam_id in sorted(exam_info, key=lambda eid: (exam_dates[eid], eid)):
        semester_id = EXAM_SEMESTER[exam_id]
        seq_by_semester[semester_id] = seq_by_semester.get(semester_id, 0) + 1
        date_sql = sql_text(exam_info[exam_id]["date"]) if exam_info[exam_id]["date"] else "NULL"
        if exam_info[exam_id]["date"]:
            date_sql = f"DATE {sql_text(exam_info[exam_id]['date'])}"
        out.write(
            "INSERT INTO semester_exam (semester_id, exam_id, name, exam_date, seq) "
            "VALUES ({sem}, {exam}, {name}, {date}, {seq});\n".format(
                sem=sql_text(semester_id),
                exam=sql_text(exam_id),
                name=sql_text(exam_info[exam_id]["name"]),
                date=date_sql,
                seq=seq_by_semester[semester_id],
            )
        )

    for (tag, semester_id), avgs in sorted(class_avg_by_semester.items()):
        avg = round(sum(avgs) / len(avgs), 2)
        out.write(
            "INSERT INTO class_semester (class_tag, semester_id, student_count, class_avg, algo_version) "
            "VALUES ({tag}, {sem}, {n}, {avg}, {algo});\n".format(
                tag=sql_text(tag), sem=sql_text(semester_id),
                n=roster_count[tag], avg=sql_num(avg, 2), algo=sql_text(ALGO),
            )
        )

    def write_values(table: str, columns: str, rows: list[str]) -> None:
        for batch in chunks(rows):
            out.write(f"INSERT INTO {table} ({columns}) VALUES\n")
            out.write(",\n".join(batch))
            out.write(";\n")

    write_values(
        "student_exam_score",
        "student_id, semester_id, exam_id, total, objective_score, subjective_score, class_avg, rank, absent",
        score_rows,
    )
    write_values(
        "student_point",
        "student_id, semester_id, point_id, point_name, book, unit, section, avg_rate, level, tested_count, trend",
        point_rows,
    )
    write_values(
        "student_point_exam",
        "student_id, semester_id, exam_id, point_id, rate, level, level_label, evidence_type, question_nos, error_types",
        point_exam_rows,
    )

    for (tag, semester_id, point_id), acc in sorted(class_point_acc.items()):
        avg = round(acc["rate_sum"] / acc["tested"], 3)
        out.write(
            "INSERT INTO class_point ("
            "class_tag, semester_id, point_id, point_name, book, unit, section, "
            "tested, level0, level1, level2, avg_rate) VALUES ("
            + ",".join([
                sql_text(tag), sql_text(semester_id), sql_text(point_id),
                sql_text(acc["point_name"]), sql_text(acc["book"]),
                sql_text(acc["unit"]), sql_text(acc["section"]),
                str(acc["tested"]), str(acc["levels"][0]), str(acc["levels"][1]),
                str(acc["levels"][2]), sql_num(avg, 3),
            ]) + ");\n"
        )

    out.write("COMMIT;\n")
    print(
        f"-- classes={len(classes)} students={len(by_id)} "
        f"scores={stats['scores']} absent={stats['absent']} "
        f"points={stats['points']} point_exams={stats['point_exams']} "
        f"class_points={len(class_point_acc)}",
        file=sys.stderr,
    )


if __name__ == "__main__":
    main()
