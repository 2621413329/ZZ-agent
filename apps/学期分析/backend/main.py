# -*- coding: utf-8 -*-
"""学期分析后端。

考卷分析之后的学期、成绩、考点和学期分析，经这里读写 zz_diagnosis。
连接使用 zz_app，能看什么由数据库的行级限制决定。
"""

from __future__ import annotations

import json
import os
import random
import re
import threading
import urllib.error
import urllib.request
from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import psycopg
from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile
from fastapi.responses import Response, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from psycopg.rows import dict_row
from pydantic import BaseModel, Field

import exam_import
import practice_docx

ROOT = Path(__file__).resolve().parents[1]
ENV_PATH = ROOT / ".env"
POOL_PATH = Path(__file__).with_name("practice_pool.json")
GRADE_SKILL = Path(__file__).resolve().parent / "grade_skill"
_POOL: list | None = None
_PAGES: dict[str, list[int]] | None = None


def load_env() -> None:
    if not ENV_PATH.exists():
        return
    for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


load_env()
DATABASE_URL = os.environ.get("DATABASE_URL", "")

app = FastAPI(title="学期分析")
_origins = [
    item.strip()
    for item in os.environ.get(
        "ALLOW_ORIGINS",
        "http://127.0.0.1:8766,http://localhost:8766,https://zz.lcxxingyu.fun",
    ).split(",")
    if item.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)


def clean(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime):
        return value.isoformat(timespec="seconds")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: clean(item) for key, item in value.items()}
    if isinstance(value, list):
        return [clean(item) for item in value]
    return value


def map_db(exc: psycopg.Error) -> HTTPException:
    message = "数据库没有接受这次操作"
    if exc.diag is not None and exc.diag.message_primary:
        message = exc.diag.message_primary
    if exc.sqlstate == "42501":
        return HTTPException(403, message)
    if exc.sqlstate == "23505":
        return HTTPException(409, message)
    return HTTPException(400, message)


@contextmanager
def db(token: str | None):
    if not DATABASE_URL:
        raise HTTPException(500, "没有配置 DATABASE_URL")
    try:
        conn = psycopg.connect(DATABASE_URL, connect_timeout=5, row_factory=dict_row)
    except psycopg.OperationalError as exc:
        raise HTTPException(503, "数据库连不上") from exc
    try:
        with conn:
            conn.execute("SELECT set_config('app.token', %s, true)", (token or "",))
            yield conn
    except HTTPException:
        raise
    except psycopg.Error as exc:
        raise map_db(exc) from exc
    finally:
        conn.close()


def rows(conn, sql: str, params: tuple = ()):
    return [clean(dict(row)) for row in conn.execute(sql, params).fetchall()]


def one(conn, sql: str, params: tuple = ()):
    row = conn.execute(sql, params).fetchone()
    return clean(dict(row)) if row else None


def token_of(authorization: str | None = Header(default=None)) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "未登录")
    token = authorization.split(" ", 1)[1].strip()
    if not token:
        raise HTTPException(401, "未登录")
    return token


def require_class(conn, tag: str):
    row = one(conn, "SELECT tag, name FROM class WHERE tag = %s", (tag,))
    if row is None:
        raise HTTPException(404, "看不到这个班")
    return row


def require_student(conn, student_id: str):
    row = one(
        conn,
        "SELECT id, name, class_tag, active FROM student WHERE id = %s",
        (student_id,),
    )
    if row is None:
        raise HTTPException(404, "看不到这个学生")
    return row


def require_admin(conn):
    who = one(conn, "SELECT role FROM app_whoami()")
    if who is None:
        raise HTTPException(401, "登录已失效")
    if who["role"] != "admin":
        raise HTTPException(403, "需要管理员")
    return who


class LoginIn(BaseModel):
    login_name: str
    password: str


class SwitchIn(BaseModel):
    class_tag: str


class ClassSaveIn(BaseModel):
    tag: str
    name: str


class TeacherSaveIn(BaseModel):
    login_name: str = ""
    display_name: str
    password: str = ""
    class_tags: list[str]
    current_tag: str


class UserStatusIn(BaseModel):
    status: str


class ImportCreateIn(BaseModel):
    teacher_id: int
    class_tags: list[str]


class ImportFillIn(BaseModel):
    name: str | None = None
    date: str | None = None
    total_score: float | None = None


class SemesterIn(BaseModel):
    id: str
    school_year: str
    term: str
    label: str


class SemesterPatch(BaseModel):
    school_year: str | None = None
    term: str | None = None
    label: str | None = None


class ExamIn(BaseModel):
    exam_id: str
    name: str
    exam_date: date | None = None
    seq: int


class ExamPatch(BaseModel):
    name: str | None = None
    exam_date: date | None = None
    seq: int | None = None


class StudentIn(BaseModel):
    id: str
    name: str
    active: bool = True


class StudentNameIn(BaseModel):
    name: str = Field(min_length=1)


class StudentPatch(BaseModel):
    name: str | None = None
    class_tag: str | None = None
    active: bool | None = None


class SummaryIn(BaseModel):
    student_count: int | None = None
    class_avg: float | None = None
    algo_version: str | None = None


class AnalysisIn(BaseModel):
    title: str = Field(min_length=1)
    body: str


class ScoreIn(BaseModel):
    semester_id: str
    total: float | None = None
    objective_score: float | None = None
    subjective_score: float | None = None
    class_avg: float | None = None
    rank: int | None = None
    absent: bool = False


class PointIn(BaseModel):
    point_name: str
    book: str | None = None
    unit: str | None = None
    section: str | None = None
    avg_rate: float | None = None
    level: int | None = None
    tested_count: int | None = None
    trend: str | None = None


class PointExamIn(BaseModel):
    rate: float | None = None
    level: int | None = None
    level_label: str | None = None
    evidence_type: str | None = None
    question_nos: list[int] = []
    error_types: list[str] = []


class ClassPointIn(BaseModel):
    point_name: str
    book: str | None = None
    unit: str | None = None
    section: str | None = None
    tested: int | None = None
    level0: int | None = None
    level1: int | None = None
    level2: int | None = None
    avg_rate: float | None = None


class PushClass(BaseModel):
    tag: str
    name: str


class PushStudent(BaseModel):
    id: str
    class_tag: str
    name: str


class PushExam(BaseModel):
    semester_id: str
    exam_id: str
    name: str
    exam_date: date | None = None
    seq: int


class PushSummary(BaseModel):
    class_tag: str
    semester_id: str
    student_count: int | None = None
    class_avg: float | None = None
    algo_version: str | None = None


class PushScore(BaseModel):
    student_id: str
    semester_id: str
    exam_id: str
    total: float | None = None
    objective_score: float | None = None
    subjective_score: float | None = None
    class_avg: float | None = None
    rank: int | None = None
    absent: bool = False


class PushPoint(BaseModel):
    student_id: str
    semester_id: str
    point_id: str
    point_name: str
    book: str | None = None
    unit: str | None = None
    section: str | None = None
    avg_rate: float | None = None
    level: int | None = None
    tested_count: int | None = None
    trend: str | None = None


class PushPointExam(BaseModel):
    student_id: str
    semester_id: str
    exam_id: str
    point_id: str
    rate: float | None = None
    level: int | None = None
    level_label: str | None = None
    evidence_type: str | None = None
    question_nos: list[int] = []
    error_types: list[str] = []


class PushClassPoint(BaseModel):
    class_tag: str
    semester_id: str
    point_id: str
    point_name: str
    book: str | None = None
    unit: str | None = None
    section: str | None = None
    tested: int | None = None
    level0: int | None = None
    level1: int | None = None
    level2: int | None = None
    avg_rate: float | None = None


class PushReplace(BaseModel):
    class_tag: str
    semester_id: str
    exam_ids: list[str] = []


class PortraitPush(BaseModel):
    semesters: list[SemesterIn] = []
    exams: list[PushExam] = []
    classes: list[PushClass] = []
    students: list[PushStudent] = []
    class_semesters: list[PushSummary] = []
    scores: list[PushScore] = []
    points: list[PushPoint] = []
    point_exams: list[PushPointExam] = []
    class_points: list[PushClassPoint] = []
    replace: list[PushReplace] = []


@app.get("/api/health")
def health():
    with db(None) as conn:
        conn.execute("SELECT 1")
    return {"ok": True}


@app.post("/api/login")
def login(body: LoginIn):
    with db(None) as conn:
        row = one(conn, "SELECT app_login(%s, %s) AS token", (body.login_name, body.password))
        token = row["token"]
        conn.execute("SELECT set_config('app.token', %s, true)", (token,))
        who = one(
            conn,
            "SELECT user_id, login_name, display_name, role, student_id, class_tag FROM app_whoami()",
        )
    return {"token": token, "user": who}


@app.post("/api/logout")
def logout(token: str = Depends(token_of)):
    with db(token) as conn:
        conn.execute("SELECT app_logout()")
    return {"ok": True}


@app.get("/api/me")
def me(token: str = Depends(token_of)):
    with db(token) as conn:
        who = one(
            conn,
            "SELECT user_id, login_name, display_name, role, student_id, class_tag FROM app_whoami()",
        )
    if who is None:
        raise HTTPException(401, "登录已失效")
    return who


@app.get("/api/my-classes")
def my_classes(token: str = Depends(token_of)):
    with db(token) as conn:
        who = one(conn, "SELECT role FROM app_whoami()")
        if who is None:
            raise HTTPException(401, "登录已失效")
        if who["role"] == "admin":
            return rows(conn, "SELECT tag AS class_tag, name AS class_name, true AS is_current, NULL::date AS started_on, NULL::date AS ended_on FROM class ORDER BY tag")
        if who["role"] == "student":
            return rows(
                conn,
                """
                SELECT c.tag AS class_tag, c.name AS class_name, true AS is_current,
                       NULL::date AS started_on, NULL::date AS ended_on
                FROM class c
                JOIN student s ON s.class_tag = c.tag
                WHERE s.id = (SELECT student_id FROM app_whoami())
                """,
            )
        if who["role"] == "class":
            return rows(
                conn,
                """
                SELECT c.tag AS class_tag, c.name AS class_name, true AS is_current,
                       NULL::date AS started_on, NULL::date AS ended_on
                FROM class c
                WHERE c.tag = (SELECT class_tag FROM app_whoami())
                """,
            )
        owned = rows(
            conn,
            "SELECT class_tag, class_name, is_current, started_on, ended_on FROM app_my_classes()",
        )
        return [item for item in owned if item["ended_on"] is None]


@app.post("/api/switch-class")
def switch_class(body: SwitchIn, token: str = Depends(token_of)):
    with db(token) as conn:
        conn.execute("SELECT app_switch_class(%s)", (body.class_tag,))
        who = one(
            conn,
            "SELECT user_id, login_name, display_name, role, student_id, class_tag FROM app_whoami()",
        )
    return who


@app.get("/api/admin/roles")
def admin_roles(token: str = Depends(token_of)):
    with db(token) as conn:
        require_admin(conn)
        return rows(conn, "SELECT code, name, sort, note FROM app_admin_roles()")


@app.get("/api/admin/classes")
def admin_classes(token: str = Depends(token_of)):
    with db(token) as conn:
        require_admin(conn)
        return rows(
            conn,
            """
            SELECT tag, name, student_count, login_name, login_display, login_status, user_id
            FROM app_admin_classes()
            """,
        )


@app.post("/api/admin/classes")
def admin_save_class(body: ClassSaveIn, token: str = Depends(token_of)):
    with db(token) as conn:
        require_admin(conn)
        conn.execute("SELECT app_save_class(%s, %s)", (body.tag, body.name))
    return {"ok": True}


@app.get("/api/admin/classes/{tag}/students")
def admin_class_students(tag: str, token: str = Depends(token_of)):
    with db(token) as conn:
        require_admin(conn)
        require_class(conn, tag)
        return rows(
            conn,
            """
            SELECT s.id, s.name, s.class_tag, s.active,
                   u.id AS user_id, u.login_name, u.status AS login_status
            FROM student s
            LEFT JOIN app_user u ON u.student_id = s.id AND u.role = 'student'
            WHERE s.class_tag = %s
            ORDER BY s.name
            """,
            (tag,),
        )


@app.post("/api/admin/classes/{tag}/students")
def admin_create_class_student(tag: str, body: StudentNameIn, token: str = Depends(token_of)):
    name = " ".join(body.name.split())
    if not name:
        raise HTTPException(400, "请填写学生姓名")
    with db(token) as conn:
        require_admin(conn)
        require_class(conn, tag)
        taken = one(
            conn,
            "SELECT id FROM student WHERE class_tag = %s AND name = %s",
            (tag, name),
        )
        if taken:
            raise HTTPException(409, "这个班已经有同名学生")
        created = exam_import._insert_student_accounts(conn, tag, [name])
    return created[0]


@app.get("/api/admin/teachers")
def admin_teachers(token: str = Depends(token_of)):
    with db(token) as conn:
        require_admin(conn)
        listed = rows(
            conn,
            "SELECT user_id, login_name, display_name, status, classes FROM app_admin_teachers()",
        )
    for item in listed:
        classes = item.get("classes")
        if isinstance(classes, str):
            item["classes"] = json.loads(classes)
        elif classes is None:
            item["classes"] = []
    return listed


@app.post("/api/admin/teachers")
def admin_create_teacher(body: TeacherSaveIn, token: str = Depends(token_of)):
    with db(token) as conn:
        require_admin(conn)
        row = one(
            conn,
            "SELECT app_save_teacher(%s, %s, %s, %s, %s, %s) AS user_id",
            (None, body.login_name, body.display_name, body.password, body.class_tags, body.current_tag),
        )
    return {"ok": True, "user_id": row["user_id"]}


@app.post("/api/admin/teachers/{user_id}")
def admin_update_teacher(user_id: int, body: TeacherSaveIn, token: str = Depends(token_of)):
    with db(token) as conn:
        require_admin(conn)
        conn.execute(
            "SELECT app_save_teacher(%s, %s, %s, %s, %s, %s)",
            (user_id, body.login_name, body.display_name, body.password, body.class_tags, body.current_tag),
        )
    return {"ok": True}


@app.post("/api/admin/users/{user_id}/status")
def admin_user_status(user_id: int, body: UserStatusIn, token: str = Depends(token_of)):
    with db(token) as conn:
        require_admin(conn)
        conn.execute("SELECT app_set_user_status(%s, %s)", (user_id, body.status))
    return {"ok": True}


@app.get("/api/classes/{tag}/semesters")
def class_semesters(tag: str, token: str = Depends(token_of)):
    with db(token) as conn:
        require_class(conn, tag)
        return rows(
            conn,
            """
            SELECT s.id, s.school_year, s.term, s.label,
                   cs.student_count, cs.class_avg, cs.algo_version
            FROM semester s
            JOIN class_semester cs ON cs.semester_id = s.id
            WHERE cs.class_tag = %s
            ORDER BY s.school_year, s.term
            """,
            (tag,),
        )


@app.get("/api/classes/{tag}/semesters/{semester_id}")
def class_overview(tag: str, semester_id: str, token: str = Depends(token_of)):
    with db(token) as conn:
        require_class(conn, tag)
        summary = one(
            conn,
            """
            SELECT class_tag, semester_id, student_count, class_avg, algo_version
            FROM class_semester
            WHERE class_tag = %s AND semester_id = %s
            """,
            (tag, semester_id),
        )
        if summary is None:
            raise HTTPException(404, "这个班没有该学期")
        analysis = one(
            conn,
            """
            SELECT class_tag, semester_id, title, body, generated_at
            FROM semester_analysis
            WHERE class_tag = %s AND semester_id = %s
            """,
            (tag, semester_id),
        )
        exams = rows(
            conn,
            """
            SELECT exam_id, name, exam_date, seq
            FROM semester_exam
            WHERE semester_id = %s
            ORDER BY seq, exam_date
            """,
            (semester_id,),
        )
        points = rows(
            conn,
            """
            SELECT point_id, point_name, book, unit, section,
                   tested, level0, level1, level2, avg_rate
            FROM class_point
            WHERE class_tag = %s AND semester_id = %s
            ORDER BY avg_rate NULLS LAST, point_id
            """,
            (tag, semester_id),
        )
    return {"summary": summary, "analysis": analysis, "exams": exams, "points": points}


@app.get("/api/classes/{tag}/students")
def class_students(tag: str, token: str = Depends(token_of)):
    with db(token) as conn:
        require_class(conn, tag)
        return rows(
            conn,
            """
            SELECT s.id, s.name, s.class_tag, s.active,
                   lt.total AS latest_total, lt.rank AS latest_rank,
                   lt.exam_name AS latest_exam
            FROM student s
            LEFT JOIN LATERAL (
                SELECT sc.total, sc.rank, e.name AS exam_name
                FROM student_exam_score sc
                JOIN semester_exam e
                  ON e.semester_id = sc.semester_id AND e.exam_id = sc.exam_id
                WHERE sc.student_id = s.id AND NOT sc.absent
                ORDER BY e.exam_date DESC NULLS LAST, e.seq DESC
                LIMIT 1
            ) lt ON true
            WHERE s.class_tag = %s
            ORDER BY s.name
            """,
            (tag,),
        )


def _avg(values):
    nums = [value for value in values if value is not None]
    if not nums:
        return None
    return round(sum(nums) / len(nums), 2)


def _median(values):
    nums = sorted(value for value in values if value is not None)
    count = len(nums)
    if not count:
        return None
    mid = count // 2
    if count % 2:
        return round(nums[mid], 2)
    return round((nums[mid - 1] + nums[mid]) / 2, 2)


def _short_exam(name: str | None) -> str:
    if not name:
        return ""
    if "零诊" in name:
        return "零诊"
    if "蓉城" in name:
        return "蓉城联考"
    if "第一次阶段性" in name:
        return "一段"
    if "第二次阶段性" in name:
        return "二段"
    return name[:8] if len(name) > 8 else name


def _book_rank(name: str | None) -> int:
    text = name or ""
    order = (
        (r"选择性必修\s*1|选必1", 4),
        (r"选择性必修\s*2|选必2", 5),
        (r"选择性必修\s*3|选必3", 6),
        (r"必修1", 0),
        (r"必修2", 1),
        (r"必修3", 2),
        (r"必修4", 3),
    )
    for pattern, rank in order:
        if re.search(pattern, text):
            return rank
    return 99


def _rate_level(rate: float | None):
    if rate is None:
        return None
    if rate >= 0.8:
        return 2
    if rate >= 0.5:
        return 1
    return 0


def _mean(values):
    nums = [value for value in values if value is not None]
    if not nums:
        return None
    return sum(nums) / len(nums)


def _round1(value):
    if value is None:
        return None
    return round(value, 1)


def _present_class_board(classroom, students, exam_list, points, semester: str, exam: str):
    """按已保存的成绩和考点算出班级页要显示的数。页面只查询这份结果。"""
    scope = [item for item in exam_list if semester == "all" or item["semester_id"] == semester]
    shown = scope if exam == "all" else [item for item in scope if f"{item['semester_id']}|{item['exam_id']}" == exam]
    if exam != "all" and not shown:
        shown = scope
    shown_keys = {(item["semester_id"], item["exam_id"]) for item in shown}

    profiles = []
    for student in students.values():
        rows = [item for item in student["scores"] if (item["semester_id"], item["exam_id"]) in shown_keys]
        sat = [item for item in rows if not item["absent"] and item["total"] is not None]
        stats = None
        if sat:
            stats = {
                "total": _mean([item["total"] for item in sat]),
                "objective": _mean([item["objective_score"] for item in sat]),
                "subjective": _mean([item["subjective_score"] for item in sat]),
            }
        profiles.append({
            "id": student["id"],
            "name": student["name"],
            "stats": stats,
            "absent": any(item["absent"] for item in rows) and not sat,
        })
    sat_profiles = [item for item in profiles if item["stats"]]
    totals = [item["stats"]["total"] for item in sat_profiles]
    avg_total = _mean(totals)
    avg_objective = _mean([item["stats"]["objective"] for item in sat_profiles])
    avg_subjective = _mean([item["stats"]["subjective"] for item in sat_profiles])
    ordered = sorted(value for value in totals if value is not None)
    if not ordered:
        median = None
    elif len(ordered) % 2:
        median = ordered[len(ordered) // 2]
    else:
        mid = len(ordered) // 2
        median = (ordered[mid - 1] + ordered[mid]) / 2
    pass_rate = None if not sat_profiles else len([item for item in sat_profiles if item["stats"]["total"] >= 60]) / len(sat_profiles)
    good_rate = None if not sat_profiles else len([item for item in sat_profiles if item["stats"]["total"] >= 80]) / len(sat_profiles)

    bands = []
    for name, low, high, color in (
        ("50分以下", None, 50, "#ff6b6b"),
        ("50–59", 50, 60, "#ff9f7a"),
        ("60–69", 60, 70, "#f5a524"),
        ("70–79", 70, 80, "#36cfc9"),
        ("80分及以上", 80, None, "#3dd68c"),
    ):
        count = 0
        for item in sat_profiles:
            total = item["stats"]["total"]
            if low is not None and total < low:
                continue
            if high is not None and total >= high:
                continue
            count += 1
        bands.append({"name": name, "value": count, "color": color})

    view_points = []
    for point in points.values():
        matched = [item for item in point["exams"] if (item["semester_id"], item["exam_id"]) in shown_keys]
        if not matched:
            continue
        tested = sum(item["tested"] or 0 for item in matched)
        weight = sum((item["avg_rate"] or 0) * (item["tested"] or 0) for item in matched)
        avg_rate = weight / tested if tested else None
        view_points.append({
            "point_id": point["point_id"],
            "point_name": point["point_name"],
            "book": point["book"],
            "avg_rate": round(avg_rate, 4) if avg_rate is not None else None,
            "tested": tested,
            "level0": sum(item["level0"] or 0 for item in matched),
            "level1": sum(item["level1"] or 0 for item in matched),
            "level2": sum(item["level2"] or 0 for item in matched),
            "level": _rate_level(avg_rate),
        })
    view_points.sort(key=lambda item: (item["avg_rate"] is None, item["avg_rate"] or 0))
    levels = {"0": 0, "1": 0, "2": 0}
    for point in view_points:
        if point["level"] is not None:
            levels[str(point["level"])] += 1

    books: dict[str, dict] = {}
    for point in view_points:
        name = point["book"] or "未分册"
        group = books.setdefault(name, {"book": name, "weight": 0, "tested": 0, "weak": 0, "points": 0})
        group["points"] += 1
        group["tested"] += point["tested"]
        group["weight"] += (point["avg_rate"] or 0) * point["tested"]
        if point["level"] == 0:
            group["weak"] += 1
    book_list = []
    for group in books.values():
        book_list.append({
            "book": group["book"],
            "points": group["points"],
            "weak": group["weak"],
            "avg_rate": round(group["weight"] / group["tested"], 4) if group["tested"] else None,
        })
    book_list.sort(key=lambda item: (_book_rank(item["book"]), item["book"]))

    absent_count = len([item for item in profiles if item["absent"]])
    head = f"范围内 {len(shown)} 次考试，实考 {len(sat_profiles)} 人"
    if absent_count:
        head += f"，缺考 {absent_count} 人"
    head += "。先算每位学生的实考平均，再对全班取平均。"
    if avg_total is None:
        brief = "这个范围里还没有实考成绩。"
    else:
        parts = [f"综合均分 {_round1(avg_total)} 分，中位数 {_round1(median)} 分"]
        if avg_total < median - 1:
            parts[0] += "，少数低分把均分拉低了"
        elif avg_total > median + 1:
            parts[0] += "，少数高分把均分抬高了"
        else:
            parts[0] += "，中间一段比较集中"
        if pass_rate is not None:
            parts.append(f"60 分及以上占 {round(pass_rate * 100)}%")
        weakest = sorted((item for item in book_list if item["avg_rate"] is not None), key=lambda item: item["avg_rate"])
        if weakest:
            parts.append("模块里最需要回讲的是" + weakest[0]["book"])
        trend = [item for item in scope if item["avg_objective"] is not None and item["avg_subjective"] is not None]
        if len(trend) >= 2:
            prev, last = trend[-2], trend[-1]
            objective_drop = prev["avg_objective"] - last["avg_objective"]
            subjective_drop = prev["avg_subjective"] - last["avg_subjective"]
            last_name = _short_exam(last["exam_name"])
            prev_name = _short_exam(prev["exam_name"])
            if subjective_drop >= 3 and subjective_drop > objective_drop:
                parts.append(f"{last_name}的主观题比{prev_name}低了 {_round1(subjective_drop)} 分，客观题没有同步下降。优先回讲材料题的术语和答题层次")
            elif objective_drop >= 3 and objective_drop > subjective_drop:
                parts.append(f"{last_name}的客观题比{prev_name}低了 {_round1(objective_drop)} 分。先查选择题集中错在哪一模块")
        brief = "。".join(parts) + "。"

    below = []
    if avg_total is not None:
        below = sorted(
            (
                {"id": item["id"], "name": item["name"], "score": _round1(item["stats"]["total"]), "gap": _round1(avg_total - item["stats"]["total"])}
                for item in sat_profiles
                if item["stats"]["total"] < avg_total - 0.05
            ),
            key=lambda item: item["gap"],
            reverse=True,
        )
    drop = []
    scope_keys = [(item["semester_id"], item["exam_id"]) for item in scope]
    if len(scope_keys) >= 2:
        for student in students.values():
            by_key = {
                (item["semester_id"], item["exam_id"]): item
                for item in student["scores"]
                if not item["absent"] and item["total"] is not None and (item["semester_id"], item["exam_id"]) in scope_keys
            }
            ordered_scores = [by_key[key] for key in scope_keys if key in by_key]
            if len(ordered_scores) < 2:
                continue
            prev, last = ordered_scores[-2], ordered_scores[-1]
            gap = prev["total"] - last["total"]
            if gap < 5:
                continue
            drop.append({"id": student["id"], "name": student["name"], "drop": _round1(gap), "last": _round1(last["total"])})
        drop.sort(key=lambda item: item["drop"], reverse=True)
    subjective = []
    if avg_objective is not None and avg_subjective is not None:
        subjective = sorted(
            (
                {"id": item["id"], "name": item["name"], "gap": _round1(avg_subjective - item["stats"]["subjective"])}
                for item in sat_profiles
                if item["stats"]["objective"] is not None
                and item["stats"]["subjective"] is not None
                and item["stats"]["objective"] >= avg_objective
                and item["stats"]["subjective"] <= avg_subjective - 3
            ),
            key=lambda item: item["gap"],
            reverse=True,
        )

    return {
        "class": classroom,
        "semesters": [{"id": item["semester_id"], "label": item["semester_label"]} for item in _unique_semesters(exam_list)],
        "scope_exams": [
            {"semester_id": item["semester_id"], "exam_id": item["exam_id"], "exam_name": item["exam_name"], "key": f"{item['semester_id']}|{item['exam_id']}"}
            for item in scope
        ],
        "chart": [
            {
                "key": f"{item['semester_id']}|{item['exam_id']}",
                "exam_name": item["exam_name"],
                "short": _short_exam(item["exam_name"]),
                "avg_total": item["avg_total"],
                "avg_objective": item["avg_objective"],
                "avg_subjective": item["avg_subjective"],
            }
            for item in scope
        ],
        "head": head,
        "brief": brief,
        "kpi": {
            "avg_total": _round1(avg_total),
            "avg_objective": _round1(avg_objective),
            "avg_subjective": _round1(avg_subjective),
            "median": _round1(median),
            "max": _round1(max(ordered) if ordered else None),
            "min": _round1(min(ordered) if ordered else None),
            "pass_rate": None if pass_rate is None else round(pass_rate, 4),
            "good_rate": None if good_rate is None else round(good_rate, 4),
        },
        "levels": levels,
        "bands": bands,
        "books": book_list,
        "points": view_points,
        "below": below,
        "drop": drop,
        "subjective": subjective,
        "absent": [{"id": item["id"], "name": item["name"]} for item in profiles if item["absent"]],
    }


def _unique_semesters(exam_list):
    seen = []
    found = set()
    for item in exam_list:
        if item["semester_id"] in found:
            continue
        found.add(item["semester_id"])
        seen.append(item)
    return seen


@app.get("/api/classes/{tag}/board")
def class_board(tag: str, semester: str = "all", exam: str = "all", token: str = Depends(token_of)):
    """班级页直接查询的结果。均分、分数段和跟进名单都在这里算完。"""
    with db(token) as conn:
        classroom = require_class(conn, tag)
        score_rows = rows(
            conn,
            """
            SELECT s.id AS student_id, s.name,
                   sc.semester_id, sem.label AS semester_label,
                   sc.exam_id, e.name AS exam_name, e.exam_date, e.seq,
                   sc.total, sc.objective_score, sc.subjective_score,
                   sc.absent, sc.rank
            FROM student s
            LEFT JOIN student_exam_score sc ON sc.student_id = s.id
            LEFT JOIN semester_exam e
              ON e.semester_id = sc.semester_id AND e.exam_id = sc.exam_id
            LEFT JOIN semester sem ON sem.id = sc.semester_id
            WHERE s.class_tag = %s
            ORDER BY e.exam_date NULLS LAST, e.seq, s.name
            """,
            (tag,),
        )
        point_rows = rows(
            conn,
            """
            SELECT h.semester_id, h.exam_id, h.point_id,
                   max(sp.point_name) AS point_name,
                   max(sp.book) AS book,
                   count(*)::int AS tested,
                   avg(h.rate) AS avg_rate,
                   count(*) FILTER (WHERE h.level = 0)::int AS level0,
                   count(*) FILTER (WHERE h.level = 1)::int AS level1,
                   count(*) FILTER (WHERE h.level = 2)::int AS level2
            FROM student_point_exam h
            JOIN student s ON s.id = h.student_id
            JOIN student_point sp
              ON sp.student_id = h.student_id
             AND sp.semester_id = h.semester_id
             AND sp.point_id = h.point_id
            WHERE s.class_tag = %s
            GROUP BY h.semester_id, h.exam_id, h.point_id
            """,
            (tag,),
        )
    students: dict[str, dict] = {}
    exams: dict[tuple, dict] = {}
    semesters: dict[str, str] = {}
    for row in score_rows:
        student = students.setdefault(row["student_id"], {"id": row["student_id"], "name": row["name"], "scores": []})
        if not row["exam_id"]:
            continue
        student["scores"].append({
            "semester_id": row["semester_id"],
            "exam_id": row["exam_id"],
            "total": row["total"],
            "objective_score": row["objective_score"],
            "subjective_score": row["subjective_score"],
            "absent": row["absent"],
            "rank": row["rank"],
        })
        key = (row["semester_id"], row["exam_id"])
        exam = exams.get(key)
        if exam is None:
            exam = {
                "semester_id": row["semester_id"],
                "semester_label": row["semester_label"],
                "exam_id": row["exam_id"],
                "exam_name": row["exam_name"],
                "exam_date": row["exam_date"],
                "seq": row["seq"],
                "_totals": [],
                "_objective": [],
                "_subjective": [],
                "absent": 0,
            }
            exams[key] = exam
        semesters[row["semester_id"]] = row["semester_label"]
        if row["absent"]:
            exam["absent"] += 1
        else:
            exam["_totals"].append(row["total"])
            exam["_objective"].append(row["objective_score"])
            exam["_subjective"].append(row["subjective_score"])
    exam_list = []
    for exam in sorted(exams.values(), key=lambda item: (item["exam_date"] or "", item["seq"] or 0, item["semester_id"])):
        totals = exam.pop("_totals")
        objective = exam.pop("_objective")
        subjective = exam.pop("_subjective")
        exam["sat"] = len(totals)
        exam["avg_total"] = _avg(totals)
        exam["avg_objective"] = _avg(objective)
        exam["avg_subjective"] = _avg(subjective)
        exam["max_total"] = round(max(totals), 2) if totals else None
        exam["min_total"] = round(min(totals), 2) if totals else None
        exam["median_total"] = _median(totals)
        exam_list.append(exam)
    points: dict[str, dict] = {}
    for row in point_rows:
        point = points.setdefault(row["point_id"], {
            "point_id": row["point_id"],
            "point_name": row["point_name"],
            "book": row["book"],
            "exams": [],
        })
        point["exams"].append({
            "semester_id": row["semester_id"],
            "exam_id": row["exam_id"],
            "avg_rate": round(row["avg_rate"], 4) if row["avg_rate"] is not None else None,
            "tested": row["tested"],
            "level0": row["level0"],
            "level1": row["level1"],
            "level2": row["level2"],
        })
    return _present_class_board(classroom, students, exam_list, points, semester, exam)


@app.post("/api/classes/{tag}/students")
def create_student(tag: str, body: StudentIn, token: str = Depends(token_of)):
    with db(token) as conn:
        require_class(conn, tag)
        row = one(
            conn,
            """
            INSERT INTO student (id, class_tag, name, active)
            VALUES (%s, %s, %s, %s)
            RETURNING id, name, class_tag, active
            """,
            (body.id, tag, body.name, body.active),
        )
    return row


@app.patch("/api/students/{student_id}")
def update_student(student_id: str, body: StudentPatch, token: str = Depends(token_of)):
    fields = body.model_dump(exclude_unset=True)
    if not fields:
        raise HTTPException(400, "没有要改的内容")
    sets = ", ".join(f"{key} = %s" for key in fields)
    with db(token) as conn:
        require_student(conn, student_id)
        row = one(
            conn,
            f"UPDATE student SET {sets} WHERE id = %s RETURNING id, name, class_tag, active",
            tuple(fields.values()) + (student_id,),
        )
    if row is None:
        raise HTTPException(404, "看不到这个学生")
    return row


@app.delete("/api/students/{student_id}")
def delete_student(student_id: str, token: str = Depends(token_of)):
    with db(token) as conn:
        require_student(conn, student_id)
        deleted = conn.execute("DELETE FROM student WHERE id = %s", (student_id,)).rowcount
    if not deleted:
        raise HTTPException(404, "看不到这个学生")
    return {"ok": True}


@app.get("/api/students/{student_id}")
def student_detail(student_id: str, semester_id: str, token: str = Depends(token_of)):
    with db(token) as conn:
        student = require_student(conn, student_id)
        scores = rows(
            conn,
            """
            SELECT sc.student_id, sc.semester_id, sc.exam_id, sc.total,
                   sc.objective_score, sc.subjective_score, sc.class_avg,
                   sc.rank, sc.absent, e.name AS exam_name, e.exam_date, e.seq
            FROM student_exam_score sc
            JOIN semester_exam e
              ON e.semester_id = sc.semester_id AND e.exam_id = sc.exam_id
            WHERE sc.student_id = %s AND sc.semester_id = %s
            ORDER BY e.seq, e.exam_date
            """,
            (student_id, semester_id),
        )
        points = rows(
            conn,
            """
            SELECT student_id, semester_id, point_id, point_name, book, unit, section,
                   avg_rate, level, tested_count, trend
            FROM student_point
            WHERE student_id = %s AND semester_id = %s
            ORDER BY avg_rate NULLS LAST, point_id
            """,
            (student_id, semester_id),
        )
        history = rows(
            conn,
            """
            SELECT student_id, semester_id, exam_id, point_id, rate, level,
                   level_label, evidence_type, question_nos, error_types
            FROM student_point_exam
            WHERE student_id = %s AND semester_id = %s
            ORDER BY exam_id, point_id
            """,
            (student_id, semester_id),
        )
    grouped: dict[str, list] = {}
    for item in history:
        grouped.setdefault(item["point_id"], []).append(item)
    for point in points:
        point["exams"] = grouped.get(point["point_id"], [])
    return {"student": student, "scores": scores, "points": points}


def _mean_rate(values):
    nums = [value for value in values if value is not None]
    if not nums:
        return None
    return round(sum(nums) / len(nums), 4)


@app.get("/api/students/{student_id}/board")
def student_board(student_id: str, token: str = Depends(token_of)):
    """一位学生跨学期、跨考试的成绩和考点轨迹。页面按学生画曲线时用这份数据。"""
    with db(token) as conn:
        student = require_student(conn, student_id)
        scores = rows(
            conn,
            """
            SELECT sc.semester_id, sem.label AS semester_label,
                   sc.exam_id, e.name AS exam_name, e.exam_date, e.seq,
                   sc.total, sc.objective_score, sc.subjective_score,
                   sc.class_avg, sc.rank, sc.absent
            FROM student_exam_score sc
            JOIN semester_exam e
              ON e.semester_id = sc.semester_id AND e.exam_id = sc.exam_id
            JOIN semester sem ON sem.id = sc.semester_id
            WHERE sc.student_id = %s
            ORDER BY e.exam_date NULLS LAST, e.seq, sc.semester_id
            """,
            (student_id,),
        )
        snapshots = rows(
            conn,
            """
            SELECT semester_id, point_id, point_name, book, unit, section,
                   avg_rate, level, tested_count, trend
            FROM student_point
            WHERE student_id = %s
            """,
            (student_id,),
        )
        history = rows(
            conn,
            """
            SELECT h.semester_id, sem.label AS semester_label,
                   h.exam_id, e.name AS exam_name, e.exam_date, e.seq,
                   h.point_id, h.rate, h.level
            FROM student_point_exam h
            JOIN semester_exam e
              ON e.semester_id = h.semester_id AND e.exam_id = h.exam_id
            JOIN semester sem ON sem.id = h.semester_id
            WHERE h.student_id = %s
            ORDER BY e.exam_date NULLS LAST, e.seq, h.point_id
            """,
            (student_id,),
        )
    latest = {}
    for row in snapshots:
        prev = latest.get(row["point_id"])
        if prev is None or row["semester_id"] > prev["semester_id"]:
            latest[row["point_id"]] = row
    by_point: dict[str, list] = {}
    for item in history:
        by_point.setdefault(item["point_id"], []).append(item)
    points = []
    for point_id in set(latest) | set(by_point):
        snap = latest.get(point_id, {})
        exams = by_point.get(point_id, [])
        points.append({
            "point_id": point_id,
            "point_name": snap.get("point_name") or point_id,
            "book": snap.get("book"),
            "unit": snap.get("unit"),
            "section": snap.get("section"),
            "level": snap.get("level"),
            "trend": snap.get("trend"),
            "tested_count": len(exams) or snap.get("tested_count") or 0,
            "avg_rate": _mean_rate([item["rate"] for item in exams]),
            "snapshot_rate": snap.get("avg_rate"),
            "snapshot_level": snap.get("level"),
            "snapshot_trend": snap.get("trend"),
            "snapshot_semester": snap.get("semester_id"),
            "pages": point_pages().get(point_id, []),
            "exams": exams,
        })
    points.sort(key=lambda item: (item["avg_rate"] is None, item["avg_rate"] or 0, item["point_name"]))
    semesters = []
    seen = set()
    for score in scores:
        if score["semester_id"] in seen:
            continue
        seen.add(score["semester_id"])
        semesters.append({"id": score["semester_id"], "label": score["semester_label"]})
    return {"student": student, "semesters": semesters, "scores": scores, "points": points}


class PracticeAnswerIn(BaseModel):
    choice: str = ""


class PracticeDraftIn(BaseModel):
    levels: list[str] = Field(default_factory=lambda: ["0", "1"])
    scope: str = "repeat"
    choice_n: int = 10
    subjective_n: int = 0


class PracticeSwapIn(PracticeDraftIn):
    bank_id: str
    keep: list[str] = Field(default_factory=list)


class PracticeIssueIn(BaseModel):
    bank_ids: list[str] = Field(default_factory=list)


def point_pages() -> dict[str, list[int]]:
    """考点 id → 教材印刷页。来自知识库 knowledge_tree.json 的 source.printed。"""
    global _PAGES
    if _PAGES is not None:
        return _PAGES
    found: dict[str, list[int]] = {}
    sidecar = Path(__file__).with_name("point_pages.json")
    path = Path(__file__).resolve().parents[3] / "知识库" / "knowledge_tree.json"
    if not path.is_file():
        path = sidecar
    if path.is_file() and path.suffix == ".json" and path.name == "point_pages.json":
        raw = json.loads(path.read_text(encoding="utf-8"))
        for point_id, pages in raw.items():
            if isinstance(pages, list):
                nums = [item for item in pages if isinstance(item, int)]
                if nums:
                    found[str(point_id)] = nums
        _PAGES = found
        return _PAGES
    if path.is_file():
        tree = json.loads(path.read_text(encoding="utf-8"))

        def walk(node) -> None:
            if isinstance(node, dict):
                source = node.get("source")
                printed = source.get("printed") if isinstance(source, dict) else None
                point_id = node.get("id")
                if isinstance(point_id, str) and isinstance(printed, list):
                    pages = [item for item in printed if isinstance(item, int)]
                    if pages:
                        found[point_id] = pages
                for value in node.values():
                    walk(value)
            elif isinstance(node, list):
                for value in node:
                    walk(value)

        walk(tree)
    _PAGES = found
    return _PAGES


def load_pool() -> list:
    global _POOL
    if _POOL is None:
        if not POOL_PATH.is_file():
            raise HTTPException(500, "题池还没有准备好")
        _POOL = json.loads(POOL_PATH.read_text(encoding="utf-8"))
    return _POOL


PRACTICE_LEVELS = {"0": "未掌握", "1": "薄弱", "drop": "最近下滑"}
PRACTICE_SCOPES = {"latest": "最近一场", "semester": "本学期", "repeat": "反复没过关"}


def _normalize_draft(body: PracticeDraftIn) -> PracticeDraftIn:
    levels = []
    for level in body.levels:
        if level not in levels:
            levels.append(level)
    body.levels = levels
    if not levels or any(level not in PRACTICE_LEVELS for level in levels):
        raise HTTPException(400, "请至少选一个掌握档位")
    if body.scope not in PRACTICE_SCOPES:
        raise HTTPException(400, "出卷条件不完整")
    if body.choice_n < 0 or body.subjective_n < 0 or body.choice_n > 30 or body.subjective_n > 8:
        raise HTTPException(400, "题量超出范围")
    if body.choice_n + body.subjective_n < 1:
        raise HTTPException(400, "请至少出一道题")
    return body


def _book_point(point_id: str) -> bool:
    return str(point_id or "").startswith(("B1", "B2", "B3", "B4"))


def _as_float(value):
    if value is None:
        return None
    return float(value)


def _latest_exam(conn, student_id: str):
    return one(
        conn,
        """
        SELECT e.exam_id, e.name, e.semester_id, s.label AS semester_label
        FROM student_point_exam pe
        JOIN semester_exam e ON e.semester_id = pe.semester_id AND e.exam_id = pe.exam_id
        JOIN semester s ON s.id = e.semester_id
        WHERE pe.student_id = %s
        ORDER BY e.exam_date DESC NULLS LAST, e.seq DESC
        LIMIT 1
        """,
        (student_id,),
    )


def _in_band(item: dict, bands: set[int]) -> bool:
    if not bands or item.get("level") is None:
        return False
    return int(item["level"]) in bands


def _latest_drops(conn, student_id: str, exam_id: str, current: list) -> tuple[list, str]:
    previous = one(
        conn,
        """
        SELECT e.exam_id
        FROM student_point_exam pe
        JOIN semester_exam e ON e.semester_id = pe.semester_id AND e.exam_id = pe.exam_id
        WHERE pe.student_id = %s AND e.exam_id <> %s
        ORDER BY e.exam_date DESC NULLS LAST, e.seq DESC
        LIMIT 1
        """,
        (student_id, exam_id),
    )
    if previous is None:
        return [], "只有一场考试，看不出下滑"
    before = {
        item["point_id"]: _as_float(item["rate"])
        for item in rows(
            conn,
            """
            SELECT point_id, rate FROM student_point_exam
            WHERE student_id = %s AND exam_id = %s
            """,
            (student_id, previous["exam_id"]),
        )
    }
    chosen = []
    for item in current:
        prev = before.get(item["point_id"])
        now = _as_float(item["rate"])
        if prev is None or now is None or now >= prev:
            continue
        chosen.append(item)
    if not chosen:
        return [], "最近一场没有比上一场下滑的考点"
    return chosen, ""


def practice_targets(conn, student_id: str, levels: list[str], scope: str) -> tuple[list[str], str]:
    """按老师选的档位和范围，排出要练的考点。档位可多选，取并集。"""
    bands = {int(item) for item in levels if item in {"0", "1"}}
    latest = _latest_exam(conn, student_id)
    if latest is None:
        raise HTTPException(400, "还没有考试记录，不能出卷")
    scope_label = PRACTICE_SCOPES[scope]
    if scope == "latest":
        scope_label = latest["name"] or "最近一场"
        current = rows(
            conn,
            """
            SELECT point_id, rate, level, link_weight
            FROM student_point_exam
            WHERE student_id = %s AND exam_id = %s
            """,
            (student_id, latest["exam_id"]),
        )
        chosen = [item for item in current if _in_band(item, bands)]
        if "drop" in levels:
            drops, reason = _latest_drops(conn, student_id, latest["exam_id"], current)
            if reason and not bands:
                raise HTTPException(400, reason)
            seen = {item["point_id"] for item in chosen}
            chosen.extend(item for item in drops if item["point_id"] not in seen)
        if not chosen:
            raise HTTPException(400, "最近一场没有符合所选档位的考点")
        chosen.sort(key=lambda item: (-(item.get("link_weight") or 0), _as_float(item.get("rate")) or 0, item["point_id"]))
        point_ids = [item["point_id"] for item in chosen if _book_point(item["point_id"])]
    elif scope == "semester":
        scope_label = latest["semester_label"] or "本学期"
        current = rows(
            conn,
            """
            SELECT point_id, avg_rate, level, trend
            FROM student_point
            WHERE student_id = %s AND semester_id = %s
            """,
            (student_id, latest["semester_id"]),
        )
        chosen = []
        for item in current:
            if _in_band(item, bands) or ("drop" in levels and item.get("trend") == "down"):
                chosen.append(item)
        if not chosen:
            raise HTTPException(400, "本学期没有符合所选档位的考点")
        chosen.sort(key=lambda item: (_as_float(item.get("avg_rate")) is None, _as_float(item.get("avg_rate")) or 0, item["point_id"]))
        point_ids = [item["point_id"] for item in chosen if _book_point(item["point_id"])]
    else:
        missed = rows(
            conn,
            """
            SELECT point_id, COUNT(DISTINCT exam_id) AS times
            FROM student_point_exam
            WHERE student_id = %s AND level < 2
            GROUP BY point_id
            HAVING COUNT(DISTINCT exam_id) >= 2
            ORDER BY COUNT(DISTINCT exam_id) DESC, point_id
            """,
            (student_id,),
        )
        if not missed:
            raise HTTPException(400, "没有反复没过关的考点")
        current = {
            item["point_id"]: item
            for item in rows(
                conn,
                """
                SELECT point_id, level, trend
                FROM student_point
                WHERE student_id = %s AND semester_id = %s
                """,
                (student_id, latest["semester_id"]),
            )
        }
        point_ids = []
        for item in missed:
            point_id = item["point_id"]
            if not _book_point(point_id):
                continue
            snap = current.get(point_id) or {}
            if _in_band(snap, bands) or ("drop" in levels and snap.get("trend") == "down"):
                point_ids.append(point_id)
        if not point_ids:
            raise HTTPException(400, "反复没过关的考点里，没有符合所选档位的")
    if not point_ids:
        raise HTTPException(400, "这个条件下没有可练的必修考点")
    return point_ids, scope_label


def _question_hits(item: dict, kind: str, point_id: str, seen: set[str]) -> bool:
    if item.get("qtype") != kind or item.get("bank_id") in seen:
        return False
    if not point_id:
        return True
    return any(point.get("id") == point_id for point in item.get("points") or [])


def draw_questions(point_ids: list[str], blocked: set[str], choice_n: int, subjective_n: int) -> tuple[list, str]:
    rng = random.SystemRandom()
    pool = [item for item in load_pool() if item.get("bank_id") not in blocked]
    picked: list = []
    seen = set(blocked)
    notes = []
    specs = []
    if choice_n:
        specs.append(("单选", choice_n))
    if subjective_n:
        specs.append(("主观", subjective_n))
    for kind, limit in specs:
        order = list(point_ids)
        rng.shuffle(order)
        stalled = 0
        index = 0
        got = 0
        while got < limit and order and stalled < len(order):
            point_id = order[index % len(order)]
            index += 1
            found = [item for item in pool if _question_hits(item, kind, point_id, seen)]
            if not found:
                stalled += 1
                continue
            choice = rng.choice(found)
            seen.add(choice["bank_id"])
            picked.append(choice)
            got += 1
            stalled = 0
        while got < limit:
            found = [item for item in pool if _question_hits(item, kind, "", seen)]
            if not found:
                break
            choice = rng.choice(found)
            seen.add(choice["bank_id"])
            picked.append(choice)
            got += 1
        if got < limit:
            label = "选择题" if kind == "单选" else "主观题"
            notes.append(label + "只找到 " + str(got) + " 道")
    if not picked:
        raise HTTPException(400, "题池里没有可出的题")
    return picked, "；".join(notes)


def swap_one(point_ids: list[str], blocked: set[str], bank_id: str) -> dict:
    pool = load_pool()
    current = next((item for item in pool if item.get("bank_id") == bank_id), None)
    if current is None:
        raise HTTPException(400, "这道题不在题池里")
    kind = current.get("qtype")
    own = {point.get("id") for point in current.get("points") or []}
    blocked = set(blocked)
    blocked.add(bank_id)
    candidates = [
        item for item in pool
        if item.get("bank_id") not in blocked and item.get("qtype") == kind
    ]
    same = [item for item in candidates if any(point.get("id") in own for point in item.get("points") or [])]
    weak = [item for item in candidates if any(point.get("id") in set(point_ids) for point in item.get("points") or [])]
    found = same or weak or candidates
    if not found:
        raise HTTPException(400, "没有可以替换的题")
    return random.SystemRandom().choice(found)


def choose_round(points: list, used: set[str], ranked: list | None = None) -> list:
    """有导入挂靠时，权重大的考点先练；同一权重里的考点和具体题目随机抽。"""
    rng = random.SystemRandom()

    def ranked_order(items: list) -> list:
        bands: list[list] = []
        last = object()
        for item in items:
            if isinstance(item, dict):
                point_id = item.get("point_id")
                weight = item.get("weight")
            else:
                point_id = item
                weight = None
            if not point_id:
                continue
            if not bands or weight != last:
                bands.append([])
                last = weight
            bands[-1].append(point_id)
        order = []
        for band in bands:
            rng.shuffle(band)
            order.extend(band)
        return order

    ordered = ranked_order(ranked or [])
    if ordered:
        weak = ordered
        keep_order = True
    else:
        keep_order = False
        weak = [
            item["point_id"]
            for item in sorted(points, key=lambda item: (item.get("level") if item.get("level") is not None else 9, item.get("avg_rate") or 0))
            if str(item.get("point_id") or "").startswith(("B1", "B2", "B3", "B4"))
            and (item.get("level") is None or item.get("level") < 2)
        ]
        if len(weak) < 3:
            weak = [
                item["point_id"]
                for item in sorted(points, key=lambda item: (item.get("avg_rate") is None, item.get("avg_rate") or 0))
                if str(item.get("point_id") or "").startswith(("B1", "B2", "B3", "B4"))
            ][:8]
        if not weak:
            weak = [item["point_id"] for item in points[:8]]
    pool = load_pool()
    fresh = [item for item in pool if item.get("bank_id") not in used]
    source = fresh if len([item for item in fresh if item.get("qtype") == "单选"]) >= 4 else pool
    picked = []
    seen = set()

    def matches(item: dict, kind: str, point_id: str) -> bool:
        if item.get("qtype") != kind or item.get("bank_id") in seen:
            return False
        if not point_id:
            return True
        return any(point.get("id") == point_id for point in item.get("points") or [])

    def take(kind: str, limit: int) -> None:
        order = list(weak)
        if not keep_order:
            rng.shuffle(order)
        stalled = 0
        index = 0
        while len([item for item in picked if item.get("qtype") == kind]) < limit and order and stalled < len(order):
            point_id = order[index % len(order)]
            index += 1
            found = [item for item in source if matches(item, kind, point_id)]
            if not found:
                stalled += 1
                continue
            choice = rng.choice(found)
            seen.add(choice["bank_id"])
            picked.append(choice)
            stalled = 0
        while len([item for item in picked if item.get("qtype") == kind]) < limit:
            found = [item for item in source if matches(item, kind, "")]
            if not found:
                break
            choice = rng.choice(found)
            seen.add(choice["bank_id"])
            picked.append(choice)

    take("单选", 10)
    take("主观", 1)
    return picked[:11]


def narrate_practice(name: str, report: dict) -> str:
    """让大模型根据这次作答写学期分析。没有配置模型时，保留结构化结果。"""
    key = os.environ.get("ZZ_LLM_API_KEY", "").strip()
    base = os.environ.get("ZZ_LLM_BASE_URL", "https://api.deepseek.com/v1").rstrip("/")
    model = os.environ.get("ZZ_LLM_MODEL", "deepseek-chat")
    if not key:
        return report.get("summary") or "这次作答已经计入学期掌握。"
    points = []
    for item in report.get("points") or []:
        points.append({
            "考点": item.get("point_name"),
            "练习前": item.get("before"),
            "练习后": item.get("after"),
            "答对": item.get("practice_hit"),
            "题量": item.get("practice_total"),
        })
    reviews = []
    for item in report.get("reviews") or []:
        reviews.append({
            "题号": item.get("question_no"),
            "题型": item.get("kind"),
            "题干": item.get("stem"),
            "学生作答": (item.get("chosen") or "")[:500],
            "参考答案": item.get("answer"),
            "是否正确": item.get("correct"),
            "考点": [point.get("name") for point in item.get("points") or [] if isinstance(point, dict)],
        })
    brief = {
        "学生": name,
        "学期": report.get("semester_label"),
        "选择题答对": report.get("correct"),
        "题量": report.get("total"),
        "考点变化": points,
        "逐题": reviews,
    }
    payload = json.dumps({
        "model": model,
        "temperature": 0.4,
        "messages": [
            {
                "role": "system",
                "content": (
                    "你是高中思想政治老师。根据一次补弱练习写一份学期分析。"
                    "用中文，分成三段：总体判断、考点掌握的升降、下一步怎么补。"
                    "只根据给定作答，不编造没出现的考试。不要用标题符号，三段之间空一行。"
                ),
            },
            {"role": "user", "content": json.dumps(brief, ensure_ascii=False)},
        ],
    }).encode("utf-8")
    request = urllib.request.Request(
        base + "/chat/completions",
        data=payload,
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=50) as response:
            data = json.loads(response.read().decode("utf-8"))
        text = (((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
        return text or (report.get("summary") or "")
    except (urllib.error.URLError, TimeoutError, KeyError, json.JSONDecodeError, ValueError):
        return report.get("summary") or "这次作答已经计入学期掌握。"


def skill_text() -> str:
    parts = []
    for name in ("SKILL.md", "references/task-modes.md", "references/henan-2025-t17.md"):
        path = GRADE_SKILL / name
        if path.is_file():
            parts.append(path.read_text(encoding="utf-8"))
    return "\n\n".join(parts)


def grade_subjective(item: dict) -> str:
    """用 Cursor 云端代理按阅卷技能评一道主观题。不改仓库。"""
    key = os.environ.get("CURSOR_API_KEY", "").strip()
    if not key:
        return "阅卷还没接上：服务器没有配置 CURSOR_API_KEY。"
    guide = skill_text()
    if not guide:
        return "阅卷还没接上：服务器上没有阅卷技能。"
    try:
        from cursor_sdk import Agent, AgentOptions, CloudAgentOptions, CloudRepository, CursorAgentError
    except ImportError:
        return "阅卷还没接上：服务器没有安装 cursor-sdk。"
    points = []
    for point in item.get("points") or []:
        if isinstance(point, dict) and point.get("id"):
            points.append(f"{point.get('id')} {point.get('name') or ''} {point.get('book') or ''}".strip())
    prompt = (
        "你只评这一道高中思想政治主观题。遵守下面的阅卷技能，不要使用技能以外的采分口径。\n"
        "知识范围只能用题目已给出的考点 id。这些 id 来自教材 points.json。不要新造考点。\n"
        "题库里的参考答案没有对照成官方评分细则，细则来源写自拟。\n"
        "河南样例只在设问是「如何」并且材料是并列案例时用来看共性粒度，不要把那一题的分值套过来。\n"
        "只输出技能规定的评阅块，不要解释，不要改任何文件，不要提交，不要开拉取请求。\n\n"
        "题号：" + str(item.get("question_no") or "") + "\n"
        "题干：" + str(item.get("stem") or "") + "\n"
        "已挂考点：\n" + ("\n".join(points) or "没有挂考点") + "\n"
        "学生作答：\n" + str(item.get("chosen") or "")[:4000] + "\n"
        "参考答案：\n" + str(item.get("answer") or "")[:4000] + "\n\n"
        "阅卷技能：\n" + guide
    )
    repo = os.environ.get("CURSOR_REPO_URL", "https://github.com/2621413329/ZZ-agent.git").strip()
    options = AgentOptions(
        api_key=key,
        model=os.environ.get("CURSOR_MODEL", "composer-2.5"),
        name="主观题阅卷",
        cloud=CloudAgentOptions(
            repos=[CloudRepository(url=repo, starting_ref="main")],
            auto_create_pr=False,
            skip_reviewer_request=True,
        ),
    )
    try:
        result = Agent.prompt(prompt, options)
    except CursorAgentError as err:
        return "阅卷没有开始：" + str(err.message or err)
    if getattr(result, "status", "") != "finished":
        return "阅卷没有完成。"
    text = str(getattr(result, "result", "") or "").strip()
    return text[:4000] or "阅卷没有写出结果。"


def save_practice_grades(report: dict, token: str, reviews: list) -> None:
    if not report.get("submission_id"):
        return
    with db(token) as conn:
        one(
            conn,
            "SELECT app_set_practice_grades(%s, %s::jsonb)",
            (report["submission_id"], json.dumps(reviews, ensure_ascii=False)),
        )


def ndjson(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False) + "\n"


def grade_open_reviews(report: dict, token: str):
    """有作答的主观题才调用阅卷。空白题直接记下未作答。调用过程逐行交给页面。"""
    reviews = report.get("reviews") or []
    opens = [item for item in reviews if item.get("kind") == "open"]
    if not opens:
        return
    pending = [item for item in opens if str(item.get("chosen") or "").strip()]
    for item in opens:
        if item not in pending:
            item["grade"] = "这道主观题没有作答。"
    if not pending:
        save_practice_grades(report, token, reviews)
        yield ndjson({"type": "log", "text": "主观题没有作答，不调用阅卷。"})
        return
    for item in pending:
        number = str(item.get("question_no") or "")
        yield ndjson({"type": "log", "text": "第 " + number + " 题已发起阅卷"})
        holder: dict = {}

        def work(target=item, box=holder):
            try:
                box["grade"] = grade_subjective(target)
            except Exception:
                box["grade"] = "这道主观题这次没有评出来。"

        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        while thread.is_alive():
            thread.join(8)
            if thread.is_alive():
                yield ndjson({"type": "log", "text": "第 " + number + " 题仍在阅卷，请稍后"})
        item["grade"] = holder.get("grade") or "阅卷没有写出结果。"
        yield ndjson({"type": "log", "text": "第 " + number + " 题阅卷已返回"})
        text = str(item["grade"]).strip()
        if text:
            yield ndjson({"type": "log", "text": text[:1200]})
    save_practice_grades(report, token, reviews)


@app.get("/api/students/{student_id}/practice")
def student_practice(student_id: str, token: str = Depends(token_of)):
    """补弱练习。专项练习不出现在页面上。正确答案只在交过之后返回。"""
    with db(token) as conn:
        require_student(conn, student_id)
        papers = rows(
            conn,
            """
            SELECT id, student_id, issued, title, file_name, status, reason, source_exam
            FROM practice_paper
            WHERE student_id = %s
              AND position('补弱' in title) > 0
              AND position('专项' in coalesce(title, '')) = 0
              AND position('专项' in coalesce(file_name, '')) = 0
            ORDER BY issued DESC NULLS LAST, id DESC
            """,
            (student_id,),
        )
        submissions = rows(
            conn,
            """
            SELECT id, paper_id, submitted_at, report
            FROM practice_submission
            WHERE student_id = %s
            ORDER BY submitted_at DESC, id DESC
            """,
            (student_id,),
        )
        if not papers:
            return {"papers": [], "report": submissions[0]["report"] if submissions else None}
        questions = rows(
            conn,
            """
            SELECT q.id, q.paper_id, q.seq, q.bank_id, q.source_paper, q.question_no,
                   q.year, q.region, q.qtype, q.stem, q.options, q.points,
                   CASE WHEN q.answer ~ '^[A-Da-d]+$' THEN 'choice' ELSE 'open' END AS kind,
                   a.chosen, a.answered_at
            FROM practice_question q
            LEFT JOIN practice_attempt a ON a.question_id = q.id
            WHERE q.paper_id = ANY(%s)
            ORDER BY q.paper_id, q.seq
            """,
            ([item["id"] for item in papers],),
        )
    grouped: dict[int, list] = {}
    for item in questions:
        grouped.setdefault(item["paper_id"], []).append(item)
    submitted: dict[int, list] = {}
    for item in submissions:
        submitted.setdefault(item["paper_id"], []).append(item)
    for paper in papers:
        paper["questions"] = grouped.get(paper["id"], [])
        paper["submissions"] = submitted.get(paper["id"], [])
    latest = submissions[0]["report"] if submissions else None
    return {"papers": papers, "report": latest}


@app.post("/api/students/{student_id}/practice/{question_id}/answer")
def submit_practice_answer(
    student_id: str,
    question_id: int,
    body: PracticeAnswerIn,
    token: str = Depends(token_of),
):
    """记下这一题的选择。全部补弱题做完后，把掌握变化写回本学期。"""
    with db(token) as conn:
        require_student(conn, student_id)
        owned = one(
            conn,
            """
            SELECT q.id
            FROM practice_question q
            JOIN practice_paper p ON p.id = q.paper_id
            WHERE q.id = %s AND p.student_id = %s
            """,
            (question_id, student_id),
        )
        if owned is None:
            raise HTTPException(404, "没有这道题")
        row = one(
            conn,
            "SELECT app_submit_practice(%s, %s) AS result",
            (question_id, body.choice),
        )
    return row["result"] if row else {}


@app.post("/api/students/{student_id}/practice/{paper_id}/reset")
def reset_practice(student_id: str, paper_id: int, token: str = Depends(token_of)):
    """清空这套卷的本次草稿。已经提交的记录保留。"""
    with db(token) as conn:
        require_student(conn, student_id)
        owned = one(
            conn,
            "SELECT id FROM practice_paper WHERE id = %s AND student_id = %s",
            (paper_id, student_id),
        )
        if owned is None:
            raise HTTPException(404, "没有这套练习")
        one(conn, "SELECT app_reset_practice(%s) AS result", (paper_id,))
    return {"ok": True}


@app.post("/api/students/{student_id}/practice/{paper_id}/delete")
def delete_practice(student_id: str, paper_id: int, token: str = Depends(token_of)):
    """删掉一整套补弱练习，题目、作答和提交记录一起去掉。"""
    with db(token) as conn:
        require_student(conn, student_id)
        owned = one(
            conn,
            "SELECT id FROM practice_paper WHERE id = %s AND student_id = %s",
            (paper_id, student_id),
        )
        if owned is None:
            raise HTTPException(404, "没有这套练习")
        started = one(
            conn,
            """
            SELECT 1 AS hit
            FROM practice_question q
            LEFT JOIN practice_attempt a ON a.question_id = q.id
            WHERE q.paper_id = %s
              AND (
                EXISTS (SELECT 1 FROM practice_submission s WHERE s.paper_id = q.paper_id)
                OR btrim(coalesce(a.chosen, '')) <> ''
              )
            LIMIT 1
            """,
            (paper_id,),
        )
        if started is not None:
            raise HTTPException(400, "这套练习已经作答，不能删除")
        one(conn, "SELECT app_delete_practice(%s) AS result", (paper_id,))
    return {"ok": True}


@app.post("/api/students/{student_id}/practice/{paper_id}/finish")
def finish_practice(student_id: str, paper_id: int, token: str = Depends(token_of)):
    """确认提交。先把掌握写回学期，再请大模型写成报告。"""
    with db(token) as conn:
        student = require_student(conn, student_id)
        owned = one(
            conn,
            "SELECT id FROM practice_paper WHERE id = %s AND student_id = %s",
            (paper_id, student_id),
        )
        if owned is None:
            raise HTTPException(404, "没有这套练习")
        student_name = student["name"]

    def generate():
        try:
            yield ndjson({"type": "log", "text": "正在保存这次作答"})
            with db(token) as conn:
                row = one(conn, "SELECT app_finish_practice(%s) AS result", (paper_id,))
            report = row["result"] if row else {}
            yield ndjson({"type": "log", "text": "正在写学期分析"})
            narrative = narrate_practice(student_name, report)
            report["narrative"] = narrative
            if report.get("submission_id"):
                with db(token) as conn:
                    one(
                        conn,
                        "SELECT app_set_practice_narrative(%s, %s)",
                        (report["submission_id"], narrative),
                    )
            yield from grade_open_reviews(report, token)
            yield ndjson({"type": "report", "report": report})
        except HTTPException as exc:
            detail = exc.detail if isinstance(exc.detail, str) else "提交没有成功"
            yield ndjson({"type": "error", "text": detail})
        except Exception:
            yield ndjson({"type": "error", "text": "这次提交没有完成"})

    return StreamingResponse(
        generate(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _used_bank_ids(conn, student_id: str) -> set[str]:
    return {
        item["bank_id"]
        for item in rows(
            conn,
            """
            SELECT q.bank_id
            FROM practice_question q
            JOIN practice_paper p ON p.id = q.paper_id
            WHERE p.student_id = %s AND q.bank_id IS NOT NULL
            """,
            (student_id,),
        )
    }


def _require_practice_teacher(conn, student_id: str) -> None:
    who = one(conn, "SELECT role FROM app_whoami()")
    if who is None:
        raise HTTPException(401, "登录已失效")
    if who["role"] == "student":
        raise HTTPException(403, "学生不能再出一套")
    require_student(conn, student_id)


def _draft_bundle(conn, student_id: str, body: PracticeDraftIn) -> tuple[list[str], str, set[str]]:
    body = _normalize_draft(body)
    point_ids, scope_label = practice_targets(conn, student_id, body.levels, body.scope)
    level_label = "、".join(PRACTICE_LEVELS[level] for level in body.levels)
    count_label = f"选择题{body.choice_n}道、主观题{body.subjective_n}道"
    summary = " · ".join((level_label, scope_label, count_label))
    return point_ids, summary, _used_bank_ids(conn, student_id)


@app.post("/api/students/{student_id}/practice/draft")
def draft_practice(student_id: str, body: PracticeDraftIn, token: str = Depends(token_of)):
    """按老师选定的条件出一套预览，先不写入学生的练习。"""
    with db(token) as conn:
        _require_practice_teacher(conn, student_id)
        point_ids, summary, used = _draft_bundle(conn, student_id, body)
        questions, note = draw_questions(point_ids, used, body.choice_n, body.subjective_n)
    return {"summary": summary, "note": note, "questions": questions}


@app.post("/api/students/{student_id}/practice/swap")
def swap_practice(student_id: str, body: PracticeSwapIn, token: str = Depends(token_of)):
    """只换预览里的一道题，其余题目保持不动。"""
    with db(token) as conn:
        _require_practice_teacher(conn, student_id)
        point_ids, _summary, used = _draft_bundle(conn, student_id, body)
        question = swap_one(point_ids, used | set(body.keep), body.bank_id)
    return {"question": question}


def _picked_from_bank_ids(bank_ids: list[str]) -> list:
    pool = {item["bank_id"]: item for item in load_pool()}
    picked = []
    seen = set()
    for bank_id in bank_ids:
        item = pool.get(bank_id)
        if item is None or bank_id in seen:
            raise HTTPException(400, "有题目不在题池里")
        seen.add(bank_id)
        picked.append(item)
    if not picked:
        raise HTTPException(400, "题池里没有可出的题")
    return picked


@app.post("/api/students/{student_id}/practice/docx")
def practice_docx_download(student_id: str, body: PracticeIssueIn, token: str = Depends(token_of)):
    """把审过的题目按组卷规范打成学生卷和答案卷，供老师下载。"""
    with db(token) as conn:
        _require_practice_teacher(conn, student_id)
        student = require_student(conn, student_id)
        class_row = one(conn, "SELECT name FROM class WHERE tag = %s", (student["class_tag"],))
        picked = _picked_from_bank_ids(body.bank_ids)
    student = {
        "name": student["name"],
        "class_tag": student["class_tag"],
        "class_name": (class_row or {}).get("name") or student["class_tag"],
    }
    payload, filename = practice_docx.render_zip(student, picked)
    from urllib.parse import quote
    return Response(
        content=payload,
        media_type="application/zip",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )


@app.post("/api/students/{student_id}/practice/issue")
def issue_practice(student_id: str, body: PracticeIssueIn | None = None, token: str = Depends(token_of)):
    """把老师审过的题目发给学生。没带题目时仍按原来的薄弱考点出一套。"""
    with db(token) as conn:
        _require_practice_teacher(conn, student_id)
        bank_ids = body.bank_ids if body else []
        if bank_ids:
            pool = {item["bank_id"]: item for item in load_pool()}
            picked = []
            seen = set()
            for bank_id in bank_ids:
                item = pool.get(bank_id)
                if item is None or bank_id in seen:
                    raise HTTPException(400, "有题目不在题池里")
                seen.add(bank_id)
                picked.append(item)
        else:
            points = rows(
                conn,
                """
                SELECT point_id, avg_rate, level
                FROM student_point
                WHERE student_id = %s
                  AND semester_id = (
                    SELECT semester_id FROM student_point
                    WHERE student_id = %s
                    ORDER BY semester_id DESC
                    LIMIT 1
                  )
                """,
                (student_id, student_id),
            )
            used_rows = rows(
                conn,
                """
                SELECT q.bank_id
                FROM practice_question q
                JOIN practice_paper p ON p.id = q.paper_id
                WHERE p.student_id = %s AND q.bank_id IS NOT NULL
                """,
                (student_id,),
            )
            ranked_rows = rows(
                conn,
                """
                SELECT pe.point_id, pe.link_weight AS weight
                FROM student_point_exam pe
                JOIN semester_exam e ON e.semester_id = pe.semester_id AND e.exam_id = pe.exam_id
                WHERE pe.student_id = %s
                  AND pe.link_weight IS NOT NULL
                  AND pe.rate < 1
                  AND pe.exam_id = (
                    SELECT pe2.exam_id
                    FROM student_point_exam pe2
                    JOIN semester_exam e2
                      ON e2.semester_id = pe2.semester_id AND e2.exam_id = pe2.exam_id
                    WHERE pe2.student_id = %s AND pe2.link_weight IS NOT NULL
                    ORDER BY e2.exam_date DESC NULLS LAST, e2.seq DESC
                    LIMIT 1
                  )
                ORDER BY pe.link_weight DESC, pe.rate ASC, pe.point_id
                """,
                (student_id, student_id),
            )
            picked = choose_round(points, {item["bank_id"] for item in used_rows}, ranked_rows)
        if not picked:
            raise HTTPException(400, "题池里没有可出的题")
        row = one(
            conn,
            "SELECT app_issue_practice(%s, %s::jsonb) AS paper_id",
            (student_id, json.dumps(picked, ensure_ascii=False)),
        )
    return {"paper_id": row["paper_id"] if row else None}


@app.put("/api/students/{student_id}/scores/{exam_id}")
def save_score(student_id: str, exam_id: str, body: ScoreIn, token: str = Depends(token_of)):
    with db(token) as conn:
        require_student(conn, student_id)
        row = one(
            conn,
            """
            INSERT INTO student_exam_score (
              student_id, semester_id, exam_id, total, objective_score,
              subjective_score, class_avg, rank, absent
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (student_id, exam_id) DO UPDATE SET
              semester_id = EXCLUDED.semester_id,
              total = EXCLUDED.total,
              objective_score = EXCLUDED.objective_score,
              subjective_score = EXCLUDED.subjective_score,
              class_avg = EXCLUDED.class_avg,
              rank = EXCLUDED.rank,
              absent = EXCLUDED.absent
            RETURNING student_id, semester_id, exam_id, total, objective_score,
                      subjective_score, class_avg, rank, absent
            """,
            (
                student_id, body.semester_id, exam_id, body.total, body.objective_score,
                body.subjective_score, body.class_avg, body.rank, body.absent,
            ),
        )
    return row


@app.delete("/api/students/{student_id}/scores/{exam_id}")
def delete_score(student_id: str, exam_id: str, token: str = Depends(token_of)):
    with db(token) as conn:
        require_student(conn, student_id)
        deleted = conn.execute(
            "DELETE FROM student_exam_score WHERE student_id = %s AND exam_id = %s",
            (student_id, exam_id),
        ).rowcount
    if not deleted:
        raise HTTPException(404, "没有这场成绩")
    return {"ok": True}


@app.put("/api/students/{student_id}/points/{semester_id}/{point_id}")
def save_point(
    student_id: str, semester_id: str, point_id: str, body: PointIn, token: str = Depends(token_of)
):
    with db(token) as conn:
        require_student(conn, student_id)
        row = one(
            conn,
            """
            INSERT INTO student_point (
              student_id, semester_id, point_id, point_name, book, unit, section,
              avg_rate, level, tested_count, trend
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (student_id, semester_id, point_id) DO UPDATE SET
              point_name = EXCLUDED.point_name,
              book = EXCLUDED.book,
              unit = EXCLUDED.unit,
              section = EXCLUDED.section,
              avg_rate = EXCLUDED.avg_rate,
              level = EXCLUDED.level,
              tested_count = EXCLUDED.tested_count,
              trend = EXCLUDED.trend
            RETURNING student_id, semester_id, point_id, point_name, book, unit, section,
                      avg_rate, level, tested_count, trend
            """,
            (
                student_id, semester_id, point_id, body.point_name, body.book, body.unit,
                body.section, body.avg_rate, body.level, body.tested_count, body.trend,
            ),
        )
    return row


@app.delete("/api/students/{student_id}/points/{semester_id}/{point_id}")
def delete_point(student_id: str, semester_id: str, point_id: str, token: str = Depends(token_of)):
    with db(token) as conn:
        require_student(conn, student_id)
        deleted = conn.execute(
            """
            DELETE FROM student_point
            WHERE student_id = %s AND semester_id = %s AND point_id = %s
            """,
            (student_id, semester_id, point_id),
        ).rowcount
    if not deleted:
        raise HTTPException(404, "没有这个考点")
    return {"ok": True}


@app.put("/api/students/{student_id}/points/{semester_id}/{point_id}/exams/{exam_id}")
def save_point_exam(
    student_id: str,
    semester_id: str,
    point_id: str,
    exam_id: str,
    body: PointExamIn,
    token: str = Depends(token_of),
):
    with db(token) as conn:
        require_student(conn, student_id)
        row = one(
            conn,
            """
            INSERT INTO student_point_exam (
              student_id, semester_id, exam_id, point_id, rate, level, level_label,
              evidence_type, question_nos, error_types
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (student_id, exam_id, point_id) DO UPDATE SET
              semester_id = EXCLUDED.semester_id,
              rate = EXCLUDED.rate,
              level = EXCLUDED.level,
              level_label = EXCLUDED.level_label,
              evidence_type = EXCLUDED.evidence_type,
              question_nos = EXCLUDED.question_nos,
              error_types = EXCLUDED.error_types
            RETURNING student_id, semester_id, exam_id, point_id, rate, level,
                      level_label, evidence_type, question_nos, error_types
            """,
            (
                student_id, semester_id, exam_id, point_id, body.rate, body.level,
                body.level_label, body.evidence_type, body.question_nos, body.error_types,
            ),
        )
    return row


@app.delete("/api/students/{student_id}/points/{semester_id}/{point_id}/exams/{exam_id}")
def delete_point_exam(
    student_id: str, semester_id: str, point_id: str, exam_id: str, token: str = Depends(token_of)
):
    with db(token) as conn:
        require_student(conn, student_id)
        deleted = conn.execute(
            """
            DELETE FROM student_point_exam
            WHERE student_id = %s AND semester_id = %s AND point_id = %s AND exam_id = %s
            """,
            (student_id, semester_id, point_id, exam_id),
        ).rowcount
    if not deleted:
        raise HTTPException(404, "没有这场考点记录")
    return {"ok": True}


@app.put("/api/classes/{tag}/semesters/{semester_id}/summary")
def save_summary(tag: str, semester_id: str, body: SummaryIn, token: str = Depends(token_of)):
    with db(token) as conn:
        require_class(conn, tag)
        row = one(
            conn,
            """
            INSERT INTO class_semester (class_tag, semester_id, student_count, class_avg, algo_version)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (class_tag, semester_id) DO UPDATE SET
              student_count = EXCLUDED.student_count,
              class_avg = EXCLUDED.class_avg,
              algo_version = EXCLUDED.algo_version
            RETURNING class_tag, semester_id, student_count, class_avg, algo_version
            """,
            (tag, semester_id, body.student_count, body.class_avg, body.algo_version),
        )
    return row


@app.put("/api/classes/{tag}/semesters/{semester_id}/analysis")
def save_analysis(tag: str, semester_id: str, body: AnalysisIn, token: str = Depends(token_of)):
    with db(token) as conn:
        require_class(conn, tag)
        row = one(
            conn,
            """
            INSERT INTO semester_analysis (class_tag, semester_id, title, body, generated_at)
            VALUES (%s, %s, %s, %s, now())
            ON CONFLICT (class_tag, semester_id) DO UPDATE SET
              title = EXCLUDED.title,
              body = EXCLUDED.body,
              generated_at = now()
            RETURNING class_tag, semester_id, title, body, generated_at
            """,
            (tag, semester_id, body.title, body.body),
        )
    return row


@app.delete("/api/classes/{tag}/semesters/{semester_id}/analysis")
def delete_analysis(tag: str, semester_id: str, token: str = Depends(token_of)):
    with db(token) as conn:
        require_class(conn, tag)
        deleted = conn.execute(
            "DELETE FROM semester_analysis WHERE class_tag = %s AND semester_id = %s",
            (tag, semester_id),
        ).rowcount
    if not deleted:
        raise HTTPException(404, "没有这份学期分析")
    return {"ok": True}


@app.put("/api/classes/{tag}/semesters/{semester_id}/points/{point_id}")
def save_class_point(
    tag: str, semester_id: str, point_id: str, body: ClassPointIn, token: str = Depends(token_of)
):
    with db(token) as conn:
        require_class(conn, tag)
        row = one(
            conn,
            """
            INSERT INTO class_point (
              class_tag, semester_id, point_id, point_name, book, unit, section,
              tested, level0, level1, level2, avg_rate
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (class_tag, semester_id, point_id) DO UPDATE SET
              point_name = EXCLUDED.point_name,
              book = EXCLUDED.book,
              unit = EXCLUDED.unit,
              section = EXCLUDED.section,
              tested = EXCLUDED.tested,
              level0 = EXCLUDED.level0,
              level1 = EXCLUDED.level1,
              level2 = EXCLUDED.level2,
              avg_rate = EXCLUDED.avg_rate
            RETURNING class_tag, semester_id, point_id, point_name, book, unit, section,
                      tested, level0, level1, level2, avg_rate
            """,
            (
                tag, semester_id, point_id, body.point_name, body.book, body.unit,
                body.section, body.tested, body.level0, body.level1, body.level2, body.avg_rate,
            ),
        )
    return row


@app.delete("/api/classes/{tag}/semesters/{semester_id}/points/{point_id}")
def delete_class_point(tag: str, semester_id: str, point_id: str, token: str = Depends(token_of)):
    with db(token) as conn:
        require_class(conn, tag)
        deleted = conn.execute(
            """
            DELETE FROM class_point
            WHERE class_tag = %s AND semester_id = %s AND point_id = %s
            """,
            (tag, semester_id, point_id),
        ).rowcount
    if not deleted:
        raise HTTPException(404, "没有这个班级考点")
    return {"ok": True}


@app.post("/api/semesters")
def create_semester(body: SemesterIn, token: str = Depends(token_of)):
    with db(token) as conn:
        row = one(
            conn,
            """
            INSERT INTO semester (id, school_year, term, label)
            VALUES (%s, %s, %s, %s)
            RETURNING id, school_year, term, label
            """,
            (body.id, body.school_year, body.term, body.label),
        )
    return row


@app.patch("/api/semesters/{semester_id}")
def update_semester(semester_id: str, body: SemesterPatch, token: str = Depends(token_of)):
    fields = body.model_dump(exclude_unset=True)
    if not fields:
        raise HTTPException(400, "没有要改的内容")
    sets = ", ".join(f"{key} = %s" for key in fields)
    with db(token) as conn:
        row = one(
            conn,
            f"UPDATE semester SET {sets} WHERE id = %s RETURNING id, school_year, term, label",
            tuple(fields.values()) + (semester_id,),
        )
    if row is None:
        raise HTTPException(404, "看不到这个学期")
    return row


@app.delete("/api/semesters/{semester_id}")
def delete_semester(semester_id: str, token: str = Depends(token_of)):
    with db(token) as conn:
        deleted = conn.execute("DELETE FROM semester WHERE id = %s", (semester_id,)).rowcount
    if not deleted:
        raise HTTPException(404, "看不到这个学期")
    return {"ok": True}


@app.post("/api/semesters/{semester_id}/exams")
def create_exam(semester_id: str, body: ExamIn, token: str = Depends(token_of)):
    with db(token) as conn:
        row = one(
            conn,
            """
            INSERT INTO semester_exam (semester_id, exam_id, name, exam_date, seq)
            VALUES (%s, %s, %s, %s, %s)
            RETURNING semester_id, exam_id, name, exam_date, seq
            """,
            (semester_id, body.exam_id, body.name, body.exam_date, body.seq),
        )
    return row


@app.patch("/api/semesters/{semester_id}/exams/{exam_id}")
def update_exam(semester_id: str, exam_id: str, body: ExamPatch, token: str = Depends(token_of)):
    fields = body.model_dump(exclude_unset=True)
    if not fields:
        raise HTTPException(400, "没有要改的内容")
    sets = ", ".join(f"{key} = %s" for key in fields)
    with db(token) as conn:
        row = one(
            conn,
            f"""
            UPDATE semester_exam SET {sets}
            WHERE semester_id = %s AND exam_id = %s
            RETURNING semester_id, exam_id, name, exam_date, seq
            """,
            tuple(fields.values()) + (semester_id, exam_id),
        )
    if row is None:
        raise HTTPException(404, "看不到这场考试")
    return row


@app.delete("/api/semesters/{semester_id}/exams/{exam_id}")
def delete_exam(semester_id: str, exam_id: str, token: str = Depends(token_of)):
    with db(token) as conn:
        deleted = conn.execute(
            "DELETE FROM semester_exam WHERE semester_id = %s AND exam_id = %s",
            (semester_id, exam_id),
        ).rowcount
    if not deleted:
        raise HTTPException(404, "看不到这场考试")
    return {"ok": True}


def _many(conn, sql: str, rows: list[tuple]) -> None:
    if not rows:
        return
    with conn.cursor() as cur:
        cur.executemany(sql, rows)


@app.post("/api/portrait/push")
def push_portrait(body: PortraitPush, token: str = Depends(token_of)):
    """一次写入一个班在若干学期上的画像。同一范围先清再写，重复推送得到同一结果。"""
    if not body.classes:
        raise HTTPException(400, "没有要写入的班级")
    with db(token) as conn:
        admin = one(conn, "SELECT app_is_admin() AS ok")
        if not admin or not admin["ok"]:
            raise HTTPException(403, "只有管理员可以把画像推上来")

        _many(
            conn,
            """
            INSERT INTO semester (id, school_year, term, label)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (id) DO UPDATE SET
              school_year = EXCLUDED.school_year,
              term = EXCLUDED.term,
              label = EXCLUDED.label
            """,
            [(item.id, item.school_year, item.term, item.label) for item in body.semesters],
        )
        for item in body.exams:
            occupied = one(
                conn,
                "SELECT semester_id FROM semester_exam WHERE exam_id = %s AND semester_id <> %s",
                (item.exam_id, item.semester_id),
            )
            if occupied:
                raise HTTPException(
                    409,
                    f"考试 {item.exam_id} 已经在学期 {occupied['semester_id']}",
                )
        _many(
            conn,
            """
            INSERT INTO semester_exam (semester_id, exam_id, name, exam_date, seq)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (semester_id, exam_id) DO UPDATE SET
              name = EXCLUDED.name,
              exam_date = EXCLUDED.exam_date,
              seq = EXCLUDED.seq
            """,
            [
                (item.semester_id, item.exam_id, item.name, item.exam_date, item.seq)
                for item in body.exams
            ],
        )
        _many(
            conn,
            """
            INSERT INTO class (tag, name) VALUES (%s, %s)
            ON CONFLICT (tag) DO UPDATE SET name = EXCLUDED.name
            """,
            [(item.tag, item.name) for item in body.classes],
        )
        _many(
            conn,
            """
            INSERT INTO student (id, class_tag, name) VALUES (%s, %s, %s)
            ON CONFLICT (id) DO UPDATE SET class_tag = EXCLUDED.class_tag, name = EXCLUDED.name
            """,
            [(item.id, item.class_tag, item.name) for item in body.students],
        )
        for scope in body.replace:
            conn.execute(
                """
                DELETE FROM student_point
                WHERE semester_id = %s
                  AND student_id IN (SELECT id FROM student WHERE class_tag = %s)
                """,
                (scope.semester_id, scope.class_tag),
            )
            if scope.exam_ids:
                conn.execute(
                    """
                    DELETE FROM student_exam_score
                    WHERE exam_id = ANY(%s)
                      AND student_id IN (SELECT id FROM student WHERE class_tag = %s)
                    """,
                    (scope.exam_ids, scope.class_tag),
                )
            conn.execute(
                """
                DELETE FROM class_point
                WHERE class_tag = %s AND semester_id = %s
                """,
                (scope.class_tag, scope.semester_id),
            )
        _many(
            conn,
            """
            INSERT INTO class_semester (
              class_tag, semester_id, student_count, class_avg, algo_version
            ) VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (class_tag, semester_id) DO UPDATE SET
              student_count = EXCLUDED.student_count,
              class_avg = EXCLUDED.class_avg,
              algo_version = EXCLUDED.algo_version
            """,
            [
                (item.class_tag, item.semester_id, item.student_count, item.class_avg, item.algo_version)
                for item in body.class_semesters
            ],
        )
        _many(
            conn,
            """
            INSERT INTO student_exam_score (
              student_id, semester_id, exam_id, total, objective_score,
              subjective_score, class_avg, rank, absent
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (student_id, exam_id) DO UPDATE SET
              semester_id = EXCLUDED.semester_id,
              total = EXCLUDED.total,
              objective_score = EXCLUDED.objective_score,
              subjective_score = EXCLUDED.subjective_score,
              class_avg = EXCLUDED.class_avg,
              rank = EXCLUDED.rank,
              absent = EXCLUDED.absent
            """,
            [
                (
                    item.student_id, item.semester_id, item.exam_id, item.total,
                    item.objective_score, item.subjective_score, item.class_avg,
                    item.rank, item.absent,
                )
                for item in body.scores
            ],
        )
        _many(
            conn,
            """
            INSERT INTO student_point (
              student_id, semester_id, point_id, point_name, book, unit, section,
              avg_rate, level, tested_count, trend
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (student_id, semester_id, point_id) DO UPDATE SET
              point_name = EXCLUDED.point_name,
              book = EXCLUDED.book,
              unit = EXCLUDED.unit,
              section = EXCLUDED.section,
              avg_rate = EXCLUDED.avg_rate,
              level = EXCLUDED.level,
              tested_count = EXCLUDED.tested_count,
              trend = EXCLUDED.trend
            """,
            [
                (
                    item.student_id, item.semester_id, item.point_id, item.point_name,
                    item.book, item.unit, item.section, item.avg_rate, item.level,
                    item.tested_count, item.trend,
                )
                for item in body.points
            ],
        )
        _many(
            conn,
            """
            INSERT INTO student_point_exam (
              student_id, semester_id, exam_id, point_id, rate, level, level_label,
              evidence_type, question_nos, error_types
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (student_id, exam_id, point_id) DO UPDATE SET
              semester_id = EXCLUDED.semester_id,
              rate = EXCLUDED.rate,
              level = EXCLUDED.level,
              level_label = EXCLUDED.level_label,
              evidence_type = EXCLUDED.evidence_type,
              question_nos = EXCLUDED.question_nos,
              error_types = EXCLUDED.error_types
            """,
            [
                (
                    item.student_id, item.semester_id, item.exam_id, item.point_id,
                    item.rate, item.level, item.level_label, item.evidence_type,
                    item.question_nos, item.error_types,
                )
                for item in body.point_exams
            ],
        )
        _many(
            conn,
            """
            INSERT INTO class_point (
              class_tag, semester_id, point_id, point_name, book, unit, section,
              tested, level0, level1, level2, avg_rate
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (class_tag, semester_id, point_id) DO UPDATE SET
              point_name = EXCLUDED.point_name,
              book = EXCLUDED.book,
              unit = EXCLUDED.unit,
              section = EXCLUDED.section,
              tested = EXCLUDED.tested,
              level0 = EXCLUDED.level0,
              level1 = EXCLUDED.level1,
              level2 = EXCLUDED.level2,
              avg_rate = EXCLUDED.avg_rate
            """,
            [
                (
                    item.class_tag, item.semester_id, item.point_id, item.point_name,
                    item.book, item.unit, item.section, item.tested, item.level0,
                    item.level1, item.level2, item.avg_rate,
                )
                for item in body.class_points
            ],
        )
    return {
        "ok": True,
        "classes": [item.tag for item in body.classes],
        "students": len(body.students),
        "scores": len(body.scores),
        "points": len(body.points),
        "point_exams": len(body.point_exams),
        "class_points": len(body.class_points),
    }


@app.get("/api/admin/imports")
def admin_imports(token: str = Depends(token_of)):
    with db(token) as conn:
        require_admin(conn)
    return exam_import.list_jobs()


@app.post("/api/admin/imports")
def admin_import_create(body: ImportCreateIn, token: str = Depends(token_of)):
    with db(token) as conn:
        require_admin(conn)
        return exam_import.create_job(conn, body.teacher_id, body.class_tags)


@app.get("/api/admin/imports/{job_id}")
def admin_import_detail(job_id: str, token: str = Depends(token_of)):
    with db(token) as conn:
        require_admin(conn)
        return exam_import.open_job(conn, job_id)


@app.post("/api/admin/imports/{job_id}/files")
async def admin_import_files(
    job_id: str,
    token: str = Depends(token_of),
    questions: UploadFile | None = File(default=None),
    answers: UploadFile | None = File(default=None),
    scores: UploadFile | None = File(default=None),
):
    with db(token) as conn:
        require_admin(conn)
    payload = {}
    for kind, upload in (("questions", questions), ("answers", answers), ("scores", scores)):
        if upload is None:
            continue
        raw = await upload.read()
        if raw:
            payload[kind] = (upload.filename or kind, raw)
    return exam_import.save_files(job_id, payload)


@app.post("/api/admin/imports/{job_id}/read")
def admin_import_read(job_id: str, token: str = Depends(token_of)):
    with db(token) as conn:
        require_admin(conn)
        return exam_import.read_materials(conn, job_id)


@app.post("/api/admin/imports/{job_id}/fill")
def admin_import_fill(job_id: str, body: ImportFillIn, token: str = Depends(token_of)):
    with db(token) as conn:
        require_admin(conn)
        return exam_import.fill_job(conn, job_id, body.name, body.date, body.total_score)


@app.post("/api/admin/imports/{job_id}/link")
def admin_import_link(job_id: str, no: int | None = None, token: str = Depends(token_of)):
    with db(token) as conn:
        require_admin(conn)
    return StreamingResponse(
        exam_import.link_stream(job_id, no),
        media_type="application/x-ndjson",
    )


@app.post("/api/admin/imports/{job_id}/push")
def admin_import_push(job_id: str, token: str = Depends(token_of)):
    with db(token) as conn:
        require_admin(conn)
        return exam_import.push_job(conn, job_id)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8780)
