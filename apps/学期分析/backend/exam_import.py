# -*- coding: utf-8 -*-
"""管理员导入一场考试：读材料、让模型挂考点、确认后写入学期画像。"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import threading
import uuid
import zipfile
from datetime import date, datetime
from pathlib import Path
from xml.etree import ElementTree as ET

from fastapi import HTTPException
from pypinyin import Style, lazy_pinyin, pinyin

def locate_root() -> Path:
    """本地仓库和线上 /home/dream/zzct 都能找到知识库。"""
    here = Path(__file__).resolve().parent
    for candidate in (here, *here.parents):
        if (candidate / "知识库" / "教材").is_dir():
            return candidate
    return here.parent


REPO = locate_root()
IMPORT_ROOT = Path(__file__).resolve().parents[1] / "data" / "imports"
SURNAME = {
    "曾": "z",
    "单": "s",
    "解": "x",
    "乐": "y",
    "区": "o",
    "查": "z",
    "仇": "q",
    "朴": "p",
    "翟": "z",
    "覃": "q",
    "任": "r",
    "华": "h",
    "纪": "j",
    "沈": "s",
    "盖": "g",
    "缪": "m",
    "万": "w",
}
WEIGHTS = (1, 0.7, 0.5, 0.4, 0.3, 0.2, 0.1)
WEIGHT_PLAN = {1: (1,), 2: (0.7, 0.3), 3: (0.5, 0.3, 0.2), 4: (0.4, 0.3, 0.2, 0.1)}
RUNNING: set[str] = set()
LOCK = threading.Lock()

_CATALOG: dict[str, dict] | None = None


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _job_dir(job_id: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{32}", job_id or ""):
        raise HTTPException(404, "没有这场导入")
    return IMPORT_ROOT / job_id


def _path(job_id: str) -> Path:
    return _job_dir(job_id) / "job.json"


def _load(job_id: str) -> dict:
    path = _path(job_id)
    if not path.is_file():
        raise HTTPException(404, "没有这场导入")
    return json.loads(path.read_text(encoding="utf-8"))


def _save(job: dict) -> None:
    folder = _job_dir(job["id"])
    folder.mkdir(parents=True, exist_ok=True)
    _path(job["id"]).write_text(json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8")


def list_jobs() -> list[dict]:
    if not IMPORT_ROOT.is_dir():
        return []
    found = []
    for folder in IMPORT_ROOT.iterdir():
        path = folder / "job.json"
        if not path.is_file():
            continue
        job = json.loads(path.read_text(encoding="utf-8"))
        found.append(_brief(job))
    found.sort(key=lambda item: item.get("created_at") or "", reverse=True)
    return found


def _brief(job: dict) -> dict:
    extracted = job.get("extracted") or {}
    return {
        "id": job["id"],
        "status": job.get("status") or "draft",
        "created_at": job.get("created_at"),
        "exam_id": job.get("exam_id") or "",
        "name": extracted.get("name") or "",
        "date": extracted.get("date") or "",
        "teacher_name": (job.get("teacher") or {}).get("display_name") or "",
        "classes": [item.get("name") or item.get("tag") for item in job.get("classes") or []],
        "pushed_at": job.get("pushed_at"),
    }


def get_job(job_id: str) -> dict:
    return _public(_load(job_id))


def open_job(conn, job_id: str) -> dict:
    job = _load(job_id)
    changed = _reload_failed_scores(conn, job)
    changed = _sync_empty_class(conn, job) or changed
    if changed:
        _save(job)
    return _public(job)


def create_job(conn, teacher_id: int, class_tags: list[str]) -> dict:
    tags = []
    for tag in class_tags:
        text = str(tag or "").strip()
        if text and text not in tags:
            tags.append(text)
    if not tags:
        raise HTTPException(400, "请选择班级")
    teachers = conn.execute(
        "SELECT user_id, login_name, display_name, status, classes FROM app_admin_teachers()"
    ).fetchall()
    teacher = next((row for row in teachers if int(row["user_id"]) == int(teacher_id)), None)
    if teacher is None:
        raise HTTPException(404, "没有这位教师")
    if teacher["status"] != "active":
        raise HTTPException(400, "这位教师已停用")
    owned_raw = teacher["classes"] or []
    if isinstance(owned_raw, str):
        owned_raw = json.loads(owned_raw)
    owned = {
        item.get("class_tag"): item.get("class_name")
        for item in owned_raw
        if isinstance(item, dict) and item.get("class_tag")
    }
    missing = [tag for tag in tags if tag not in owned]
    if missing:
        raise HTTPException(400, "所选班级不在这位教师名下")
    job = {
        "id": uuid.uuid4().hex,
        "created_at": _now(),
        "status": "draft",
        "teacher": {
            "user_id": int(teacher["user_id"]),
            "login_name": teacher["login_name"],
            "display_name": teacher["display_name"],
        },
        "classes": [{"tag": tag, "name": owned[tag] or tag} for tag in tags],
        "files": {},
        "extracted": {},
        "missing": ["name", "date", "total_score", "questions", "scores"],
        "exam_id": "",
        "questions": [],
        "sheets": {},
        "links": [],
        "logs": [],
        "notes": [],
        "pushed_at": None,
    }
    _save(job)
    return _public(job)


def save_files(job_id: str, files: dict[str, tuple[str, bytes]]) -> dict:
    job = _load(job_id)
    if job.get("status") == "pushed":
        raise HTTPException(400, "这场考试已经推送")
    folder = _job_dir(job_id)
    folder.mkdir(parents=True, exist_ok=True)
    stored = dict(job.get("files") or {})
    for kind, (name, raw) in files.items():
        if kind not in ("questions", "answers", "scores"):
            continue
        if not raw:
            continue
        if len(raw) > 50 * 1024 * 1024:
            raise HTTPException(400, "单个文件不超过 50MB")
        suffix = Path(name).suffix.lower()
        if suffix not in (".docx", ".pdf", ".txt", ".xlsx", ".csv"):
            raise HTTPException(400, "请上传 docx、pdf、txt、xlsx 或 csv")
        safe = re.sub(r"[^\w.\- \u4e00-\u9fff]", "_", Path(name).name)[:80] or kind
        target = folder / f"{kind}-{safe}"
        target.write_bytes(raw)
        stored[kind] = target.name
    if not stored:
        raise HTTPException(400, "请上传材料")
    job["files"] = stored
    job["status"] = "draft"
    _save(job)
    return _public(job)


def read_materials(conn, job_id: str) -> dict:
    job = _load(job_id)
    if job.get("status") == "pushed":
        raise HTTPException(400, "这场考试已经推送")
    folder = _job_dir(job_id)
    texts = {}
    for kind in ("questions", "answers", "scores"):
        name = (job.get("files") or {}).get(kind)
        if not name:
            continue
        texts[kind] = _read_file(folder / name)
    questions = _questions_from(texts.get("questions") or "", texts.get("answers") or "")
    score_rows, answer_row, notes = _score_table(texts.get("scores") or "", questions)
    if answer_row:
        for item in questions:
            letter = answer_row.get(str(item["no"]))
            if letter and not item.get("answer"):
                item["answer"] = letter
    extracted = _extract_meta(
        texts.get("questions") or "",
        texts.get("answers") or "",
        (job.get("files") or {}).get("questions") or "",
        questions,
    )
    previous = job.get("extracted") or {}
    for key in ("name", "date", "total_score"):
        if not extracted.get(key) and previous.get(key):
            extracted[key] = previous[key]
    if (job.get("files") or {}).get("scores") and not score_rows and not notes:
        notes.append("小分表没有读出学生成绩")
    _sync_empty_class(conn, job, score_rows, questions, notes)
    roster = _class_students(conn, [item["tag"] for item in job["classes"]])
    sheets, unmatched = _match_rows(roster, score_rows, questions)
    job["questions"] = questions
    job["sheets"] = sheets
    job["unmatched"] = unmatched
    job["notes"] = notes
    job["extracted"] = extracted
    job["missing"] = _missing(job)
    job["exam_id"] = _assign_exam_id(conn, job)
    job["links"] = []
    job["status"] = "need_fill" if job["missing"] else "read"
    _save(job)
    return _public(job)


def fill_job(conn, job_id: str, name: str | None, exam_date: str | None, total_score: float | None) -> dict:
    job = _load(job_id)
    if job.get("status") == "pushed":
        raise HTTPException(400, "这场考试已经推送")
    extracted = dict(job.get("extracted") or {})
    if name is not None and name.strip():
        extracted["name"] = name.strip()[:80]
    if exam_date:
        parsed = _parse_date(exam_date)
        if parsed is None:
            raise HTTPException(400, "日期无法识别")
        extracted["date"] = parsed.isoformat()
    if total_score is not None:
        if total_score <= 0 or total_score > 300:
            raise HTTPException(400, "满分需要大于 0")
        extracted["total_score"] = round(float(total_score), 1)
    _apply_semester(extracted)
    job["extracted"] = extracted
    job["missing"] = _missing(job)
    job["exam_id"] = _assign_exam_id(conn, job)
    if job.get("status") != "linked":
        job["status"] = "need_fill" if job["missing"] else "read"
    _save(job)
    return _public(job)


def link_stream(job_id: str, only_no: int | None = None):
    job = _load(job_id)
    if job.get("missing"):
        yield _line("error", "还有信息没补全，不能挂靠")
        return
    if not job.get("questions"):
        yield _line("error", "试题还没有拆成题目")
        return
    with LOCK:
        if job_id in RUNNING:
            yield _line("error", "这场考试正在挂靠")
            return
        RUNNING.add(job_id)
    job["status"] = "linking"
    _save(job)
    box: dict = {"lines": [], "texts": [], "error": "", "done": False}
    thread = threading.Thread(target=_link_worker, args=(job, only_no, box), daemon=True)
    thread.start()
    sent = 0
    quiet = 0
    try:
        while not box["done"] or sent < len(box["lines"]):
            while sent < len(box["lines"]):
                yield _line("log", box["lines"][sent])
                sent += 1
                quiet = 0
            if box["done"]:
                break
            thread.join(2)
            quiet += 2
            if thread.is_alive() and quiet >= 8:
                yield _line("log", "挂靠仍在进行")
                quiet = 0
        if box["error"]:
            job = _load(job_id)
            job["status"] = "linked" if job.get("links") else "read"
            _save(job)
            yield _line("error", box["error"])
            return
        fresh = _load(job_id)
        yield _line("job", _public(fresh))
    finally:
        with LOCK:
            RUNNING.discard(job_id)


def push_job(conn, job_id: str) -> dict:
    job = _load(job_id)
    _reload_failed_scores(conn, job)
    _sync_empty_class(conn, job)
    preview = _preview(job)
    if not preview["ready"]:
        raise HTTPException(400, preview["block"] or "还不能推送")
    extracted = job["extracted"]
    semester = _semester_of(extracted["date"])
    exam_id = job["exam_id"]
    occupied = conn.execute(
        "SELECT semester_id FROM semester_exam WHERE exam_id = %s AND semester_id <> %s",
        (exam_id, semester["id"]),
    ).fetchone()
    if occupied:
        raise HTTPException(409, f"考试 {exam_id} 已经在学期 {occupied['semester_id']}")
    seq_row = conn.execute(
        "SELECT COALESCE(MAX(seq), 0) AS seq FROM semester_exam WHERE semester_id = %s AND exam_id <> %s",
        (semester["id"], exam_id),
    ).fetchone()
    seq = int(seq_row["seq"] or 0) + 1
    catalog = load_catalog()
    conn.execute(
        """
        INSERT INTO semester (id, school_year, term, label)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (id) DO UPDATE SET
          school_year = EXCLUDED.school_year,
          term = EXCLUDED.term,
          label = EXCLUDED.label
        """,
        (semester["id"], semester["school_year"], semester["term"], semester["label"]),
    )
    conn.execute(
        """
        INSERT INTO semester_exam (semester_id, exam_id, name, exam_date, seq)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (semester_id, exam_id) DO UPDATE SET
          name = EXCLUDED.name,
          exam_date = EXCLUDED.exam_date,
          seq = EXCLUDED.seq
        """,
        (semester["id"], exam_id, extracted["name"], extracted["date"], seq),
    )
    link_by_no = {int(item["no"]): item for item in job.get("links") or []}
    for class_item in job["classes"]:
        _push_class(conn, job, class_item, semester, exam_id, catalog, link_by_no)
    job["status"] = "pushed"
    job["pushed_at"] = _now()
    _save(job)
    return _public(job)


def _push_class(conn, job, class_item, semester, exam_id, catalog, link_by_no) -> None:
    tag = class_item["tag"]
    sheet = (job.get("sheets") or {}).get(tag) or {}
    rows = sheet.get("rows") or []
    present = {row["student_id"] for row in rows}
    roster = conn.execute(
        "SELECT id, name FROM student WHERE class_tag = %s AND active ORDER BY name",
        (tag,),
    ).fetchall()
    totals = []
    for row in rows:
        if row.get("absent") or row.get("total") is None:
            continue
        totals.append(float(row["total"]))
    class_avg = round(sum(totals) / len(totals), 2) if totals else None
    ranked = sorted(totals, reverse=True)

    def rank_of(total: float) -> int:
        return 1 + sum(1 for value in ranked if value > total)

    conn.execute(
        """
        INSERT INTO class_semester (class_tag, semester_id, student_count, class_avg, algo_version)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (class_tag, semester_id) DO UPDATE SET
          student_count = EXCLUDED.student_count,
          algo_version = EXCLUDED.algo_version
        """,
        (tag, semester["id"], len(roster), class_avg, "import-1"),
    )
    student_ids = [row["id"] for row in roster]
    if not student_ids:
        return
    old_exams = conn.execute(
        """
        SELECT pe.student_id, pe.exam_id, pe.point_id, pe.rate, e.exam_date, e.seq
        FROM student_point_exam pe
        JOIN semester_exam e ON e.semester_id = pe.semester_id AND e.exam_id = pe.exam_id
        WHERE pe.semester_id = %s AND pe.student_id = ANY(%s) AND pe.exam_id <> %s
        """,
        (semester["id"], student_ids, exam_id),
    ).fetchall()
    conn.execute(
        "DELETE FROM student_point_exam WHERE exam_id = %s AND student_id = ANY(%s)",
        (exam_id, student_ids),
    )
    by_student: dict[str, list] = {row["id"]: [] for row in roster}
    for item in old_exams:
        by_student.setdefault(item["student_id"], []).append(item)
    new_points: dict[str, list] = {row["id"]: [] for row in roster}
    score_rows = []
    for row in rows:
        absent = bool(row.get("absent") or row.get("total") is None)
        total = None if absent else round(float(row["total"]), 2)
        score_rows.append((
            row["student_id"], semester["id"], exam_id, total,
            row.get("objective_score"), row.get("subjective_score"),
            class_avg, None if absent else rank_of(float(row["total"])), absent,
        ))
        if absent:
            continue
        for point_id, packed in _student_points(row, job["questions"], link_by_no).items():
            new_points[row["student_id"]].append((point_id, packed))
    for student in roster:
        if student["id"] in present:
            continue
        score_rows.append((
            student["id"], semester["id"], exam_id, None,
            None, None, class_avg, None, True,
        ))
    if score_rows:
        with conn.cursor() as cur:
            cur.executemany(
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
                score_rows,
            )
    point_rows = []
    exam_rows = []
    keep: dict[str, set[str]] = {}
    for student in roster:
        sid = student["id"]
        grouped: dict[str, list[tuple]] = {}
        for item in by_student.get(sid) or []:
            if item["rate"] is None:
                continue
            grouped.setdefault(item["point_id"], []).append(
                (item["exam_date"].isoformat() if item["exam_date"] else "", int(item["seq"] or 0), float(item["rate"]))
            )
        for point_id, packed in new_points.get(sid) or []:
            grouped.setdefault(point_id, []).append(("9999-99-99", 999, packed["rate"]))
        keep[sid] = set(grouped)
        for point_id, series in grouped.items():
            series.sort()
            rates = [item[2] for item in series]
            avg = sum(rates) / len(rates)
            meta = catalog.get(point_id) or {"point_name": point_id, "book": "", "unit": "", "section": ""}
            level = _level(avg)
            point_rows.append((
                sid, semester["id"], point_id, meta["point_name"], meta["book"], meta["unit"], meta["section"],
                round(avg, 4), level, len(rates), _trend(rates),
            ))
        for point_id, packed in new_points.get(sid) or []:
            level = _level(packed["rate"])
            exam_rows.append((
                sid, semester["id"], exam_id, point_id, round(packed["rate"], 4), level,
                {2: "掌握", 1: "薄弱", 0: "未掌握"}[level], packed["evidence"],
                packed["questions"], packed["errors"], packed.get("link_weight"),
            ))
    for sid, point_ids in keep.items():
        conn.execute(
            """
            DELETE FROM student_point
            WHERE student_id = %s AND semester_id = %s
              AND NOT (point_id = ANY(%s))
            """,
            (sid, semester["id"], list(point_ids) or [""]),
        )
    if point_rows:
        with conn.cursor() as cur:
            cur.executemany(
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
                point_rows,
            )
    if exam_rows:
        with conn.cursor() as cur:
            cur.executemany(
                """
                INSERT INTO student_point_exam (
                  student_id, semester_id, exam_id, point_id, rate, level, level_label,
                  evidence_type, question_nos, error_types, link_weight
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (student_id, exam_id, point_id) DO UPDATE SET
                  semester_id = EXCLUDED.semester_id,
                  rate = EXCLUDED.rate,
                  level = EXCLUDED.level,
                  level_label = EXCLUDED.level_label,
                  evidence_type = EXCLUDED.evidence_type,
                  question_nos = EXCLUDED.question_nos,
                  error_types = EXCLUDED.error_types,
                  link_weight = EXCLUDED.link_weight
                """,
                exam_rows,
            )
    _rebuild_class_points(conn, tag, semester["id"])
    if class_avg is not None:
        conn.execute(
            """
            UPDATE class_semester
            SET class_avg = (
              SELECT ROUND(AVG(avg_total)::numeric, 2)
              FROM (
                SELECT AVG(total) AS avg_total
                FROM student_exam_score sc
                JOIN student s ON s.id = sc.student_id
                WHERE s.class_tag = %s AND sc.semester_id = %s AND NOT sc.absent AND sc.total IS NOT NULL
                GROUP BY sc.exam_id
              ) exams
            )
            WHERE class_tag = %s AND semester_id = %s
            """,
            (tag, semester["id"], tag, semester["id"]),
        )


def _rebuild_class_points(conn, tag: str, semester_id: str) -> None:
    conn.execute(
        "DELETE FROM class_point WHERE class_tag = %s AND semester_id = %s",
        (tag, semester_id),
    )
    conn.execute(
        """
        INSERT INTO class_point (
          class_tag, semester_id, point_id, point_name, book, unit, section,
          tested, level0, level1, level2, avg_rate
        )
        SELECT %s, %s, sp.point_id, MAX(sp.point_name), MAX(sp.book), MAX(sp.unit), MAX(sp.section),
               COUNT(*),
               COUNT(*) FILTER (WHERE sp.level = 0),
               COUNT(*) FILTER (WHERE sp.level = 1),
               COUNT(*) FILTER (WHERE sp.level = 2),
               ROUND(AVG(sp.avg_rate)::numeric, 4)
        FROM student_point sp
        JOIN student s ON s.id = sp.student_id
        WHERE s.class_tag = %s AND sp.semester_id = %s
        GROUP BY sp.point_id
        """,
        (tag, semester_id, tag, semester_id),
    )


def _student_points(row: dict, questions: list, link_by_no: dict) -> dict:
    found: dict[str, dict] = {}
    cells = row.get("items") or {}
    for question in questions:
        linked = link_by_no.get(int(question["no"])) or {}
        points = linked.get("points") or []
        if not points:
            continue
        rate = _question_rate(question, cells.get(str(question["no"])) or {})
        if rate is None:
            continue
        kinds = {question.get("type") or "单选"}
        for point in points:
            link_weight = float(point["weight"])
            slot = found.setdefault(point["point_id"], {"weighted": 0.0, "weight": 0.0, "questions": [], "kinds": set(), "errors": [], "miss_weight": 0.0})
            slot["weighted"] += rate * link_weight
            slot["weight"] += link_weight
            slot["questions"].append(int(question["no"]))
            if rate < 1:
                slot["miss_weight"] = max(slot["miss_weight"], link_weight)
            slot["kinds"].update(kinds)
    packed = {}
    for point_id, slot in found.items():
        if slot["weight"] <= 0:
            continue
        kinds = slot["kinds"]
        if kinds == {"单选"}:
            evidence = "客观题"
        elif kinds == {"主观"}:
            evidence = "主观题"
        else:
            evidence = "混合"
        packed[point_id] = {
            "rate": slot["weighted"] / slot["weight"],
            "questions": slot["questions"],
            "evidence": evidence,
            "errors": [],
            "link_weight": slot["miss_weight"] or None,
        }
    return packed


def _question_rate(question: dict, cell: dict):
    key = (question.get("answer") or "").strip().upper()
    full = question.get("score")
    answer = (cell.get("answer") or "").strip().upper()
    score = cell.get("score")
    if key and answer:
        return 1.0 if answer == key else 0.0
    if score is None or not full:
        return None
    try:
        return max(0.0, min(1.0, float(score) / float(full)))
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def _level(rate: float) -> int:
    if rate >= 0.8:
        return 2
    if rate >= 0.5:
        return 1
    return 0


def _trend(rates: list[float]) -> str:
    if len(rates) <= 1:
        return "new"
    prev = sum(rates[:-1]) / (len(rates) - 1)
    diff = rates[-1] - prev
    if abs(diff) < 1e-9:
        return "flat"
    return "up" if diff > 0 else "down"


def _link_worker(job: dict, only_no: int | None, box: dict) -> None:
    try:
        catalog = load_catalog()
        if not catalog:
            raise RuntimeError("知识库里没有考点")
        key = os.environ.get("CURSOR_API_KEY", "").strip()
        if not key:
            raise RuntimeError("服务器没有配置 CURSOR_API_KEY")
        try:
            from cursor_sdk import Agent, AgentOptions, CursorAgentError, LocalAgentOptions
        except ImportError as exc:
            raise RuntimeError("服务器没有安装 cursor-sdk") from exc
        targets = job["questions"]
        if only_no is not None:
            targets = [item for item in targets if int(item["no"]) == int(only_no)]
            if not targets:
                raise RuntimeError("没有这一题")
        prompt = _prompt(job, targets, catalog)
        box["lines"].append("正在阅读试题和知识库")
        model = os.environ.get("CURSOR_MODEL", "composer-2.5")
        try:
            agent_cm = Agent.create(
                AgentOptions(
                    api_key=key,
                    model=model,
                    name="学情挂靠",
                    local=LocalAgentOptions(cwd=str(REPO)),
                )
            )
        except TypeError:
            agent_cm = Agent.create(api_key=key, model=model, name="学情挂靠", local=LocalAgentOptions(cwd=str(REPO)))
        with agent_cm as agent:
            run = agent.send(prompt)
            agent_id = getattr(agent, "agent_id", None) or getattr(agent, "agentId", "")
            if agent_id:
                box["lines"].append("代理已开始 " + str(agent_id))
            for message in run.messages():
                for text in _message_lines(message):
                    box["lines"].append(text)
                    box["texts"].append(text)
            result = run.wait()
        if getattr(result, "status", "") == "error":
            raise RuntimeError("挂靠没有完成")
        final = str(getattr(result, "result", "") or "").strip()
        if final:
            box["texts"].append(final)
            if final not in box["lines"]:
                box["lines"].append(final[:4000])
        parsed = _parse_links("\n".join(box["texts"]))
        if not parsed:
            raise RuntimeError("模型没有返回可用的挂靠结果")
        merged = _normalize_links(parsed, targets, catalog, box["lines"])
        current = {int(item["no"]): item for item in job.get("links") or []}
        for item in merged:
            current[int(item["no"])] = item
        job["links"] = [current[no] for no in sorted(current)]
        box["lines"].append("挂靠结果已保存")
        job["logs"] = (job.get("logs") or []) + box["lines"]
        job["status"] = "linked"
        _save(job)
    except Exception as exc:
        message = getattr(exc, "message", None) or str(exc)
        box["error"] = message or "挂靠没有完成"
        box["lines"].append(box["error"])
        try:
            job["logs"] = (job.get("logs") or []) + box["lines"]
            job["status"] = "linked" if job.get("links") else "read"
            _save(job)
        except Exception:
            pass
    finally:
        box["done"] = True


def _prompt(job: dict, questions: list, catalog: dict) -> str:
    extracted = job.get("extracted") or {}
    lines = []
    for question in questions:
        stem = re.sub(r"\s+", " ", question.get("stem") or "")[:900]
        lines.append(
            f"第{question['no']}题 {question.get('type') or ''} 满分{question.get('score') or '未知'} 答案{question.get('answer') or '无'} {stem}"
        )
    catalog_lines = [
        f"{item['point_id']}\t{item['point_name']}\t{item['section']}"
        for item in catalog.values()
    ]
    return (
        "你是高中思想政治学科的挂靠代理。把下面每一道题挂到教材已有考点上。\n"
        "按采分点或设问立意选考点，不要因为题干里的材料词面相似就挂。\n"
        "考点 id 只能来自知识库。可以打开仓库里的 知识库/教材/*/points.json 核对名称，不要修改任何文件，不要提交，不要开拉取请求。\n"
        "每题最多 4 个考点。权重只能是 1、0.7、0.5、0.4、0.3、0.2、0.1，且和为 1。role 只能是主考或兼考，主考放第一个。\n"
        "没有正好对应的点时，挂最接近的一个，confidence 写 low，并在 note 里说明缺口。\n"
        "先按题写出判断：题号、采分点、选中的考点、为什么。这些话会显示给管理员。\n"
        "最后单独给一个 json 代码块，格式为 "
        '{"questions":[{"no":1,"confidence":"high","note":"","points":[{"point_id":"B2U1S1P4","weight":1,"role":"主考"}]}]}。\n\n'
        f"考试：{extracted.get('name') or ''} {extracted.get('date') or ''}\n\n"
        "题目：\n" + "\n".join(lines) + "\n\n"
        "考点清单（id、名称、框）：\n" + "\n".join(catalog_lines)
    )


def _parse_links(text: str) -> list:
    candidates = re.findall(r"```json\s*(.*?)```", text, flags=re.S)
    start = text.rfind("{")
    if start >= 0:
        candidates.append(text[start:])
    for raw in reversed(candidates):
        piece = raw.strip()
        end = piece.rfind("}")
        if end < 0:
            continue
        try:
            data = json.loads(piece[: end + 1])
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and isinstance(data.get("questions"), list):
            return data["questions"]
    return []


def _normalize_links(raw_questions: list, targets: list, catalog: dict, logs: list) -> list:
    wanted = {int(item["no"]) for item in targets}
    found = []
    seen = set()
    for item in raw_questions:
        try:
            number = int(item.get("no"))
        except (TypeError, ValueError):
            continue
        if number not in wanted or number in seen:
            continue
        seen.add(number)
        points = []
        for point in item.get("points") or []:
            if not isinstance(point, dict):
                continue
            point_id = str(point.get("point_id") or "").strip()
            if point_id not in catalog:
                logs.append(f"第 {number} 题丢弃了知识库里没有的考点 {point_id}")
                continue
            if any(old["point_id"] == point_id for old in points):
                continue
            points.append({
                "point_id": point_id,
                "point_name": catalog[point_id]["point_name"],
                "weight": point.get("weight"),
                "role": "主考" if point.get("role") == "主考" else "兼考",
            })
            if len(points) == 4:
                break
        points = _fix_weights(points)
        if points:
            points[0]["role"] = "主考"
            for point in points[1:]:
                point["role"] = "兼考"
        confidence = item.get("confidence") if item.get("confidence") in ("high", "mid", "low") else "mid"
        found.append({
            "no": number,
            "confidence": confidence,
            "note": str(item.get("note") or "")[:240],
            "points": points,
        })
    return found


def _fix_weights(points: list) -> list:
    if not points:
        return []
    plan = WEIGHT_PLAN[len(points)]
    usable = True
    try:
        values = [float(item["weight"]) for item in points]
    except (TypeError, ValueError):
        usable = False
        values = []
    if usable:
        if abs(sum(values) - 1) > 0.02 or any(not any(abs(value - allowed) < 0.001 for allowed in WEIGHTS) for value in values):
            usable = False
    if not usable:
        values = list(plan)
    for point, weight in zip(points, values):
        point["weight"] = weight
    return points


def _message_lines(message) -> list[str]:
    if message is None:
        return []
    kind = getattr(message, "type", None)
    if kind is None and isinstance(message, dict):
        kind = message.get("type")
    if kind == "thinking":
        text = getattr(message, "text", None)
        if text is None and isinstance(message, dict):
            text = message.get("text")
        return _split_lines([text] if isinstance(text, str) else [])
    if kind == "tool_call":
        name = getattr(message, "name", None)
        status = getattr(message, "status", None)
        if isinstance(message, dict):
            name = name or message.get("name")
            status = status or message.get("status")
        if not name:
            return []
        if status == "running":
            return ["正在查看 " + str(name)]
        if status == "error":
            return [str(name) + " 没有完成"]
        if status == "completed":
            return ["已查看 " + str(name)]
        return []
    if kind == "status":
        status = getattr(message, "status", "") or ""
        text = getattr(message, "message", "") or ""
        if isinstance(message, dict):
            status = status or message.get("status") or ""
            text = text or message.get("message") or ""
        line = " ".join(part for part in (str(status), str(text)) if str(part).strip())
        return _split_lines([line] if line else [])
    if isinstance(message, dict):
        chunks = []
        text = message.get("text") or ""
        if isinstance(text, str) and text.strip():
            chunks.append(text.strip())
        content = message.get("content") or message.get("message")
        if isinstance(content, str) and content.strip():
            chunks.append(content.strip())
        elif isinstance(content, list):
            for block in content:
                chunks.extend(_message_lines(block))
        name = message.get("name") or message.get("tool") or ""
        kind = str(message.get("type") or "")
        if name and kind not in ("text", "assistant"):
            chunks.append("调用 " + str(name))
        return _split_lines(chunks)
    text = getattr(message, "text", None)
    if isinstance(text, str) and text.strip():
        return _split_lines([text.strip()])
    inner = getattr(message, "message", None)
    content = getattr(message, "content", None)
    if content is None and inner is not None:
        return _message_lines(inner)
    chunks = []
    if isinstance(content, str) and content.strip():
        chunks.append(content.strip())
    elif isinstance(content, list):
        for block in content:
            block_text = getattr(block, "text", None)
            if isinstance(block, dict):
                chunks.extend(_message_lines(block))
                continue
            if isinstance(block_text, str) and block_text.strip():
                chunks.append(block_text.strip())
                continue
            name = getattr(block, "name", None)
            if name:
                chunks.append("调用 " + str(name))
    if chunks:
        return _split_lines(chunks)
    rendered = str(message).strip()
    if rendered and not rendered.startswith("<") and "object at" not in rendered:
        return _split_lines([rendered[:1500]])
    return []


def _split_lines(chunks: list[str]) -> list[str]:
    lines = []
    for chunk in chunks:
        for line in str(chunk).splitlines():
            text = line.strip()
            if text:
                lines.append(text[:2000])
    return lines


def load_catalog() -> dict[str, dict]:
    global _CATALOG
    if _CATALOG is not None:
        return _CATALOG
    found: dict[str, dict] = {}
    base = REPO / "知识库" / "教材"
    if base.is_dir():
        for path in sorted(base.glob("*/points.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            book = data.get("name") or ""
            for unit in data.get("units") or []:
                for section in unit.get("sections") or []:
                    for point in section.get("points") or []:
                        point_id = point.get("id")
                        if not point_id:
                            continue
                        found[point_id] = {
                            "point_id": point_id,
                            "point_name": point.get("name") or point_id,
                            "book": book,
                            "unit": unit.get("name") or "",
                            "section": section.get("name") or "",
                        }
    _CATALOG = found
    return found


def _public(job: dict) -> dict:
    preview = _preview(job)
    return {
        "id": job["id"],
        "status": job.get("status"),
        "created_at": job.get("created_at"),
        "pushed_at": job.get("pushed_at"),
        "teacher": job.get("teacher"),
        "classes": job.get("classes"),
        "files": job.get("files") or {},
        "extracted": job.get("extracted") or {},
        "missing": job.get("missing") or [],
        "exam_id": job.get("exam_id") or "",
        "notes": job.get("notes") or [],
        "unmatched": job.get("unmatched") or [],
        "created_students": job.get("created_students") or [],
        "questions": [
            {
                "no": item.get("no"),
                "type": item.get("type"),
                "score": item.get("score"),
                "answer": item.get("answer"),
                "stem": (item.get("stem") or "")[:280],
            }
            for item in job.get("questions") or []
        ],
        "links": job.get("links") or [],
        "logs": (job.get("logs") or [])[-400:],
        "preview": preview,
    }


def _preview(job: dict) -> dict:
    extracted = job.get("extracted") or {}
    questions = job.get("questions") or []
    links = {int(item["no"]): item for item in job.get("links") or []}
    shown = []
    low = []
    missing_points = []
    for question in questions:
        linked = links.get(int(question["no"])) or {}
        points = linked.get("points") or []
        if not points:
            missing_points.append(question["no"])
        if linked.get("confidence") == "low":
            low.append(question["no"])
        shown.append({
            "no": question["no"],
            "type": question.get("type"),
            "score": question.get("score"),
            "answer": question.get("answer"),
            "stem": (question.get("stem") or "")[:180],
            "confidence": linked.get("confidence") or "",
            "note": linked.get("note") or "",
            "points": points,
        })
    classes = []
    scored_total = 0
    for item in job.get("classes") or []:
        sheet = (job.get("sheets") or {}).get(item["tag"]) or {}
        rows = sheet.get("rows") or []
        scored = [row for row in rows if row.get("total") is not None and not row.get("absent")]
        scored_total += len(scored)
        avg = round(sum(float(row["total"]) for row in scored) / len(scored), 2) if scored else None
        classes.append({
            "tag": item["tag"],
            "name": item["name"],
            "roster": sheet.get("roster") or 0,
            "matched": len(rows),
            "scored": len(scored),
            "absent": sheet.get("absent") or [],
            "class_avg": avg,
        })
    block = ""
    if job.get("missing"):
        block = "还有没补全的信息"
    elif not questions:
        block = "试题还没有拆成题目"
    elif missing_points:
        block = "还有题目没有挂上考点"
    elif scored_total <= 0:
        block = "小分里没有对上所选班级的学生"
    return {
        "exam_id": job.get("exam_id") or "",
        "name": extracted.get("name") or "",
        "date": extracted.get("date") or "",
        "total_score": extracted.get("total_score"),
        "semester_id": extracted.get("semester_id") or "",
        "semester_label": extracted.get("semester_label") or "",
        "teacher": (job.get("teacher") or {}).get("display_name") or "",
        "classes": classes,
        "unmatched": (job.get("unmatched") or [])[:40],
        "questions": shown,
        "low": low,
        "ready": not block,
        "block": block,
    }


def _missing(job: dict) -> list[str]:
    extracted = job.get("extracted") or {}
    missing = []
    if not extracted.get("name"):
        missing.append("name")
    if not extracted.get("date"):
        missing.append("date")
    if not extracted.get("total_score"):
        missing.append("total_score")
    if not job.get("questions"):
        missing.append("questions")
    if not (job.get("files") or {}).get("scores"):
        missing.append("scores")
    return missing


def _assign_exam_id(conn, job: dict) -> str:
    extracted = job.get("extracted") or {}
    if job.get("status") == "pushed" and job.get("exam_id"):
        return job["exam_id"]
    parsed = _parse_date(extracted.get("date") or "")
    if parsed is None:
        return job.get("exam_id") or ""
    prefix = f"E{parsed.year}G3-"
    current = job.get("exam_id") or ""
    if current.startswith(prefix) and re.fullmatch(prefix + r"\d{2}", current):
        return current
    taken = set()
    rows = conn.execute("SELECT exam_id FROM semester_exam WHERE exam_id LIKE %s", (prefix + "%",)).fetchall()
    taken.update(row["exam_id"] for row in rows)
    if IMPORT_ROOT.is_dir():
        for folder in IMPORT_ROOT.iterdir():
            path = folder / "job.json"
            if not path.is_file() or folder.name == job["id"]:
                continue
            other = json.loads(path.read_text(encoding="utf-8"))
            if str(other.get("exam_id") or "").startswith(prefix):
                taken.add(other["exam_id"])
    number = 0
    while f"{prefix}{number:02d}" in taken:
        number += 1
    return f"{prefix}{number:02d}"


def initials(name: str) -> str:
    letters = []
    for index, char in enumerate(str(name or "")):
        if index == 0 and char in SURNAME:
            letters.append(SURNAME[char])
            continue
        if re.match(r"[A-Za-z]", char):
            letters.append(char.lower())
            continue
        if not re.match(r"[\u4e00-\u9fff]", char):
            continue
        piece = pinyin(char, style=Style.FIRST_LETTER, heteronym=False)[0][0]
        if piece:
            letters.append(str(piece)[:1].lower())
    return "".join(letters)


def assign_logins(people: list[dict], taken: set[str]) -> dict[str, str]:
    """同一组首字母从 001 递增，已经占用的序号跳过。"""
    groups: dict[str, list[dict]] = {}
    for person in people:
        groups.setdefault(initials(person["name"]) or "stu", []).append(person)
    assigned = {}
    for stem, group in groups.items():
        group.sort(key=lambda item: lazy_pinyin(item["name"]))
        number = 1
        for person in group:
            while f"{stem}{number:03d}" in taken:
                number += 1
            login = f"{stem}{number:03d}"
            taken.add(login)
            assigned[person["id"]] = login
            number += 1
    return assigned


def _sync_empty_class(conn, job, score_rows=None, questions=None, notes=None) -> bool:
    """所选班级里只有一个空班时，按小分建学生和账号，并重新对上成绩。不改已有挂靠。"""
    if job.get("status") == "pushed":
        return False
    tags = []
    for item in job.get("classes") or []:
        tag = item.get("tag")
        if tag and tag not in tags:
            tags.append(tag)
    if not tags:
        return False
    counted = conn.execute(
        "SELECT class_tag, COUNT(*) AS n FROM student WHERE class_tag = ANY(%s) GROUP BY class_tag",
        (tags,),
    ).fetchall()
    counts = {row["class_tag"]: int(row["n"]) for row in counted}
    empty = [tag for tag in tags if counts.get(tag, 0) == 0]
    bucket = notes if notes is not None else job.setdefault("notes", [])
    if len(empty) != 1:
        if len(empty) > 1:
            return _remember_note(bucket, "所选班级都还没有学生，一次只能为一个空班建档")
        return False
    tag = empty[0]
    if score_rows is None:
        score_rows = _load_score_rows(job)
    if questions is None:
        questions = job.get("questions") or []
    roster = _class_students(conn, tags)
    matched = set()
    if any(roster.get(item) for item in tags):
        sheets, _unmatched = _match_rows(roster, score_rows, questions)
        for sheet in sheets.values():
            for row in sheet.get("rows") or []:
                matched.add(_norm_name(row.get("name")))
    pending = []
    seen = set()
    for raw in score_rows:
        name = str(raw.get("name") or "").strip()
        key = _norm_name(name)
        if not key or key in seen or key in matched:
            continue
        if not re.search(r"[\u4e00-\u9fffA-Za-z]", name):
            continue
        seen.add(key)
        pending.append(name)
    if not pending:
        return False
    created = _insert_student_accounts(conn, tag, pending)
    job["created_students"] = list(job.get("created_students") or []) + created
    _remember_note(bucket, "已为学生建档，用户名和密码都是姓名首字母加序号")
    fresh = _class_students(conn, tags)
    sheets, unmatched = _match_rows(fresh, score_rows, questions)
    job["sheets"] = sheets
    job["unmatched"] = unmatched
    return True


def _remember_note(bucket: list, text: str) -> bool:
    if text in bucket:
        return False
    bucket.append(text)
    return True


def _load_score_rows(job: dict) -> list:
    name = (job.get("files") or {}).get("scores")
    if not name:
        return []
    rows, _answer, _notes = _score_table(
        _read_file(_job_dir(job["id"]) / name),
        job.get("questions") or [],
    )
    return rows


def _reload_failed_scores(conn, job: dict) -> bool:
    """先前选错了工作表时，重新读小分。已挂的考点保留。"""
    if job.get("status") == "pushed":
        return False
    if not (job.get("files") or {}).get("scores"):
        return False
    notes = job.setdefault("notes", [])
    stale = "小分表里没有找到姓名列" in notes
    tags = [item.get("tag") for item in job.get("classes") or [] if item.get("tag")]
    stored = job.get("sheets") or {}
    empty_rows = not any((stored.get(tag) or {}).get("rows") for tag in tags)
    if not stale and not empty_rows:
        return False
    score_rows, answer_row, parsed_notes = _score_table(
        _read_file(_job_dir(job["id"]) / job["files"]["scores"]),
        job.get("questions") or [],
    )
    if not score_rows:
        return False
    if answer_row:
        for item in job.get("questions") or []:
            letter = answer_row.get(str(item.get("no")))
            if letter and not item.get("answer"):
                item["answer"] = letter
    while "小分表里没有找到姓名列" in notes:
        notes.remove("小分表里没有找到姓名列")
    for text in parsed_notes:
        _remember_note(notes, text)
    roster = _class_students(conn, tags)
    sheets, unmatched = _match_rows(roster, score_rows, job.get("questions") or [])
    job["sheets"] = sheets
    job["unmatched"] = unmatched
    return True


def _next_student_ids(conn, tag: str, count: int) -> list[str]:
    used = {row["id"] for row in conn.execute("SELECT id FROM student").fetchall()}
    prefix = f"S-{tag}-"
    found = []
    number = 1
    while len(found) < count:
        candidate = f"{prefix}{number:03d}"
        if candidate not in used:
            found.append(candidate)
            used.add(candidate)
        number += 1
        if number > count + len(used) + 1000:
            raise HTTPException(400, "学生编号没有排开")
    return found


def _insert_student_accounts(conn, tag: str, names: list[str]) -> list[dict]:
    people = [
        {"id": sid, "name": name}
        for sid, name in zip(_next_student_ids(conn, tag, len(names)), names)
    ]
    taken = {row["login_name"] for row in conn.execute("SELECT login_name FROM app_user").fetchall()}
    logins = assign_logins(people, taken)
    created = []
    for person in people:
        login = logins[person["id"]]
        conn.execute(
            "SELECT app_create_student_account(%s, %s, %s, %s, %s)",
            (person["id"], tag, person["name"], login, login),
        )
        created.append({"id": person["id"], "name": person["name"], "login": login})
    return created


def _class_students(conn, tags: list[str]) -> dict[str, list[dict]]:
    if not tags:
        return {}
    rows = conn.execute(
        "SELECT id, name, class_tag FROM student WHERE class_tag = ANY(%s) AND active",
        (tags,),
    ).fetchall()
    grouped: dict[str, list[dict]] = {tag: [] for tag in tags}
    for row in rows:
        grouped.setdefault(row["class_tag"], []).append({"id": row["id"], "name": row["name"]})
    return grouped


def _match_rows(roster: dict[str, list[dict]], score_rows: list[dict], questions: list) -> tuple[dict, list]:
    by_name: dict[str, list[tuple[str, dict]]] = {}
    for tag, students in roster.items():
        for student in students:
            by_name.setdefault(_norm_name(student["name"]), []).append((tag, student))
    sheets = {
        tag: {"roster": len(students), "rows": [], "absent": []}
        for tag, students in roster.items()
    }
    seen = {tag: set() for tag in roster}
    unmatched = []
    for raw in score_rows:
        hits = by_name.get(_norm_name(raw["name"]), [])
        if len(hits) != 1:
            unmatched.append(raw["name"])
            continue
        tag, student = hits[0]
        if student["id"] in seen[tag]:
            continue
        seen[tag].add(student["id"])
        objective, subjective, total = _split_total(raw, questions)
        absent = bool(raw.get("absent") or total is None)
        sheets[tag]["rows"].append({
            "student_id": student["id"],
            "name": student["name"],
            "absent": absent,
            "total": None if absent else total,
            "objective_score": objective,
            "subjective_score": subjective,
            "items": raw.get("items") or {},
        })
    for tag, students in roster.items():
        present_ids = {row["student_id"] for row in sheets[tag]["rows"] if not row["absent"]}
        sheets[tag]["absent"] = [student["name"] for student in students if student["id"] not in present_ids]
    return sheets, unmatched


def _split_total(raw: dict, questions: list):
    full = {str(item["no"]): item for item in questions}
    objective = 0.0
    subjective = 0.0
    saw_objective = False
    saw_subjective = False
    for number, cell in (raw.get("items") or {}).items():
        question = full.get(str(number))
        score = cell.get("score")
        if score is None:
            continue
        kind = (question or {}).get("type")
        if kind == "主观":
            subjective += float(score)
            saw_subjective = True
        else:
            objective += float(score)
            saw_objective = True
    summed = None
    if saw_objective or saw_subjective:
        summed = round((objective if saw_objective else 0) + (subjective if saw_subjective else 0), 2)
    if raw.get("total") is not None:
        total = round(float(raw["total"]), 2)
    else:
        total = summed
    if raw.get("absent"):
        return None, None, None
    return (
        round(objective, 2) if saw_objective else None,
        round(subjective, 2) if saw_subjective else None,
        total,
    )


def _extract_meta(question_text: str, answer_text: str, filename: str, questions: list) -> dict:
    blob = "\n".join([filename, question_text[:4000], answer_text[:1500]])
    extracted = {
        "name": _exam_name(question_text, filename),
        "date": "",
        "total_score": _total_score(blob, questions),
        "semester_id": "",
        "semester_label": "",
    }
    parsed = _find_date(blob)
    if parsed:
        extracted["date"] = parsed.isoformat()
        _apply_semester(extracted)
    return extracted


def _apply_semester(extracted: dict) -> None:
    parsed = _parse_date(extracted.get("date") or "")
    if parsed is None:
        extracted["semester_id"] = ""
        extracted["semester_label"] = ""
        return
    semester = _semester_of(parsed.isoformat())
    extracted["semester_id"] = semester["id"]
    extracted["semester_label"] = semester["label"]


def _semester_of(value: str) -> dict:
    parsed = _parse_date(value)
    if parsed is None:
        raise HTTPException(400, "日期无法识别")
    if parsed.month >= 8 or parsed.month == 1:
        start = parsed.year if parsed.month >= 8 else parsed.year - 1
        term, term_no = "上", "1"
    else:
        start = parsed.year - 1
        term, term_no = "下", "2"
    end = start + 1
    return {
        "id": f"{start}-{end}-{term_no}",
        "school_year": f"{start}-{end}",
        "term": term,
        "label": f"{start}-{end}学年{term}期",
    }


def _exam_name(text: str, filename: str) -> str:
    for line in text.splitlines():
        piece = line.strip()
        if 6 <= len(piece) <= 60 and any(word in piece for word in ("考试", "联考", "练习", "检测", "诊断")):
            return piece
    stem = Path(filename).stem
    stem = re.sub(r"^questions-", "", stem)
    stem = re.sub(r"\s+", "", stem)
    if stem and stem not in ("questions", "file"):
        return stem[:60]
    return ""


def _total_score(text: str, questions: list):
    matched = re.search(r"满分\s*[:：]?\s*(\d{2,3})", text)
    if matched:
        return int(matched.group(1))
    scores = [item.get("score") for item in questions if item.get("score")]
    if scores and len(scores) == len(questions) and questions:
        return int(round(sum(scores)))
    return None


def _find_date(text: str) -> date | None:
    matched = re.search(r"(20\d{2})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})", text)
    if matched:
        return _safe_date(int(matched.group(1)), int(matched.group(2)), int(matched.group(3)))
    year = re.search(r"(20\d{2})", text)
    short = re.search(r"(?<!\d)(\d{1,2})\s*[.月]\s*(\d{1,2})(?!\d)", text)
    if year and short:
        return _safe_date(int(year.group(1)), int(short.group(1)), int(short.group(2)))
    return None


def _parse_date(value: str) -> date | None:
    text = str(value or "").strip()
    if not text:
        return None
    found = _find_date(text)
    if found:
        return found
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _questions_from(question_text: str, answer_text: str) -> list:
    pattern = re.compile(r"(?m)^\s*(?:第\s*)?(\d{1,2})\s*(?:题|[\.、．])\s*")
    marks = list(pattern.finditer(question_text))
    chunks = []
    for index, mark in enumerate(marks):
        number = int(mark.group(1))
        if number < 1 or number > 40:
            continue
        end = marks[index + 1].start() if index + 1 < len(marks) else min(len(question_text), mark.end() + 1200)
        stem = question_text[mark.end():end].strip()
        if len(stem) < 4:
            continue
        chunks.append((number, stem[:1200]))
    dedup = []
    seen = set()
    for number, stem in chunks:
        if number in seen:
            continue
        seen.add(number)
        dedup.append((number, stem))
    if len(dedup) < 3:
        return []
    default_choice = 3
    each = re.search(r"每[小题题]\s*(\d+)\s*分", question_text)
    if each:
        default_choice = int(each.group(1))
    answers = {}
    for number, letter in re.findall(r"(?m)^\s*(\d{1,2})\s*[\.、．]?\s*([A-Da-d])\b", answer_text):
        answers[int(number)] = letter.upper()
    questions = []
    for number, stem in dedup:
        score_match = re.search(r"[（(]\s*(\d{1,2})\s*分\s*[）)]", stem[:80])
        answer = answers.get(number)
        stated = int(score_match.group(1)) if score_match else None
        if answer:
            kind = "单选"
            score = stated or default_choice
        elif stated and stated >= 6 or len(stem) >= 360:
            kind = "主观"
            score = stated
        else:
            kind = "单选"
            score = stated or default_choice
        questions.append({
            "no": number,
            "type": kind,
            "score": score,
            "answer": answer,
            "stem": stem,
        })
    return questions


NAME_HEADERS = ("姓名", "学生", "学生姓名", "名字")
ANSWER_LABELS = ("答案", "标准答案", "正确答案", "参考答案", "客观题答案")
TOTAL_LABELS = ("总分", "总成绩", "成绩", "得分", "分数")
PERSON_SCORE = re.compile(r"([\u4e00-\u9fff·]{2,10})[（(](\d+(?:\.\d+)?)分[）)]")
SCORE_BAND = re.compile(r"\[(\d+(?:\.\d+)?)\s*[,，]\s*(\d+(?:\.\d+)?)\)")


def _score_table(text: str, questions: list | None = None) -> tuple[list[dict], dict, list[str]]:
    if not text.startswith("{"):
        return [], {}, []
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return [], {}, []
    sheets = payload.get("sheets") or []
    if not sheets and payload.get("grid"):
        sheets = [{"title": "", "grid": payload.get("grid") or []}]
    sheets = [item for item in sheets if item.get("grid")]
    if not sheets:
        return [], {}, []
    name_grid = _grid_with_header(sheets)
    if name_grid is None:
        return [], {}, ["小分表里没有找到姓名列"]
    rows, answer_row, notes, total_kind = _rows_from_name_grid(name_grid)
    subjective = _subjective_sheets(sheets)
    if subjective:
        _apply_subjective(rows, subjective, questions or [])
        notes.append("主观题得分来自答错学生名单，名单里没有的人按满分计")
    return rows, answer_row, notes


def _grid_with_header(sheets: list[dict]):
    """姓名在哪一页就用哪一页。学生明细往往更长，但不能拿它当成绩表。"""
    for sheet in sheets:
        if _header_at(sheet.get("grid") or []) is not None:
            return sheet["grid"]
    return None


def _header_at(grid: list) -> tuple[int, int] | None:
    for index, row in enumerate(grid[:20]):
        for col, cell in enumerate(row):
            if _norm_name(cell) in NAME_HEADERS:
                return index, col
    return None


def _rows_from_name_grid(grid: list):
    found = _header_at(grid)
    header_at, name_at = found
    header = grid[header_at]
    question_cols = {}
    total_at = None
    total_kind = ""
    for col, cell in enumerate(header):
        if col == name_at:
            continue
        label = _norm_name(cell)
        if label in TOTAL_LABELS or label == "客观分":
            if total_at is None or label in TOTAL_LABELS:
                total_at = col
                total_kind = "total" if label in TOTAL_LABELS else "objective"
            continue
        number = _question_no(str(cell or ""))
        if number is not None:
            question_cols[col] = number
    rows = []
    answer_row = {}
    notes = []
    for row in grid[header_at + 1:]:
        if _row_is_answer(row, name_at):
            for col, number in question_cols.items():
                if col >= len(row):
                    continue
                parsed = _score_cell(row[col])
                if parsed and parsed.get("answer"):
                    answer_row[str(number)] = parsed["answer"]
            continue
        if name_at >= len(row):
            continue
        name = str(row[name_at] or "").strip()
        if not name or _norm_name(name) in ("姓名", "学生", "平均分", "班级", "年级", "得分率", "科目"):
            continue
        items = {}
        for col, number in question_cols.items():
            if col >= len(row):
                continue
            parsed = _score_cell(row[col])
            if parsed:
                items[str(number)] = parsed
        absent = _norm_name(name).find("缺考") >= 0 or (
            not items and (total_at is None or total_at >= len(row) or str(row[total_at] or "").strip() in ("", "缺考", "—", "-"))
        )
        total = None
        if total_at is not None and total_at < len(row):
            total = _number(row[total_at])
        rows.append({
            "name": name,
            "items": items,
            "total": total,
            "absent": absent and total is None and not items,
            "total_kind": total_kind,
        })
    if not question_cols:
        notes.append("小分表没有逐题列，只能使用总分")
    return rows, answer_row, notes, total_kind


def _row_is_answer(row: list, name_at: int) -> bool:
    if name_at < len(row) and _norm_name(row[name_at]) in ANSWER_LABELS:
        return True
    return any(_norm_name(cell) in ANSWER_LABELS for cell in row[:6])


def _subjective_sheets(sheets: list[dict]) -> dict[int, dict]:
    found: dict[int, dict] = {}
    for sheet in sheets:
        grid = sheet.get("grid") or []
        header = None
        start = 0
        for index, row in enumerate(grid[:8]):
            labels = [_norm_name(cell) for cell in row]
            if "题号" in labels and "题型" in labels and any("名单" in label for label in labels):
                header = {
                    "题号": labels.index("题号"),
                    "题型": labels.index("题型"),
                    "名单": next(i for i, label in enumerate(labels) if "名单" in label),
                    "错": labels.index("答错人数") if "答错人数" in labels else None,
                }
                start = index + 1
                break
        if header is None:
            continue
        for row in grid[start:]:
            number = _question_no(row[header["题号"]] if header["题号"] < len(row) else "")
            kind = row[header["题型"]] if header["题型"] < len(row) else ""
            if number is None or "主观" not in str(kind):
                continue
            slot = found.setdefault(number, {"full": 0.0, "scores": {}})
            if header["错"] is not None and header["错"] < len(row):
                band = SCORE_BAND.search(str(row[header["错"]] or ""))
                if band:
                    slot["full"] = max(slot["full"], float(band.group(2)))
            text = row[header["名单"]] if header["名单"] < len(row) else ""
            for name, score in PERSON_SCORE.findall(str(text or "")):
                slot["scores"][_norm_name(name)] = float(score)
        if found:
            break
    return found


def _apply_subjective(rows: list[dict], subjective: dict, questions: list) -> None:
    full_of = {}
    for question in questions:
        try:
            full_of[int(question["no"])] = float(question["score"]) if question.get("score") else None
        except (TypeError, ValueError):
            continue
    for row in rows:
        extra = 0.0
        for number, info in subjective.items():
            full = full_of.get(number) or info.get("full") or None
            score = info["scores"].get(_norm_name(row["name"]))
            if score is None:
                score = full
            if score is None:
                continue
            current = row["items"].get(str(number)) or {}
            if current.get("score") is None:
                row["items"][str(number)] = {"answer": current.get("answer"), "score": score}
                if row.get("total_kind") == "objective":
                    extra += float(score)
        if extra and row.get("total") is not None:
            row["total"] = round(float(row["total"]) + extra, 2)


def _question_no(label: str):
    text = str(label or "").strip()
    if re.fullmatch(r"\d+\.0+", text):
        text = text.split(".", 1)[0]
    if re.fullmatch(r"\d{1,2}", text):
        number = int(text)
        return number if 1 <= number <= 40 else None
    matched = re.fullmatch(r"第?\s*(\d{1,2})\s*题?", text)
    if matched:
        number = int(matched.group(1))
        return number if 1 <= number <= 40 else None
    return None


def _score_cell(value):
    if value is None:
        return None
    text = str(value).strip()
    if not text or text in ("—", "-", "缺考"):
        return None
    if re.fullmatch(r"[A-Da-d]", text):
        return {"answer": text.upper(), "score": None}
    number = _number(text)
    if number is None:
        return None
    return {"answer": None, "score": number}


def _number(value):
    text = str(value or "").strip().replace("%", "")
    if not text:
        return None
    try:
        return round(float(text), 2)
    except ValueError:
        return None


def _norm_name(value: str) -> str:
    return re.sub(r"\s+", "", str(value or "")).strip()


def _read_file(path: Path) -> str:
    if not path.is_file():
        return ""
    suffix = path.suffix.lower()
    if suffix == ".docx":
        return _docx_text(path)
    if suffix == ".pdf":
        return _pdf_text(path)
    if suffix == ".xlsx":
        return _xlsx_text(path)
    if suffix == ".csv":
        return _csv_text(path)
    return path.read_text(encoding="utf-8", errors="ignore")


def _docx_text(path: Path) -> str:
    try:
        with zipfile.ZipFile(path) as package:
            xml = package.read("word/document.xml")
    except (OSError, zipfile.BadZipFile, KeyError):
        return ""
    root = ET.fromstring(xml)
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    lines = []
    for paragraph in root.findall(".//w:p", ns):
        text = "".join(node.text or "" for node in paragraph.findall(".//w:t", ns)).strip()
        if text:
            lines.append(text)
    return "\n".join(lines)


def _pdf_text(path: Path) -> str:
    try:
        from pypdf import PdfReader
    except ImportError:
        return ""
    reader = PdfReader(str(path))
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def _xlsx_text(path: Path) -> str:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise HTTPException(400, "服务器缺少 openpyxl，读不了 xlsx") from exc
    book = load_workbook(path, read_only=True, data_only=True)
    sheets = []
    for sheet in book.worksheets:
        grid = []
        for row in sheet.iter_rows(max_row=400, max_col=80, values_only=True):
            values = ["" if cell is None else str(cell).strip() for cell in row]
            if any(values):
                grid.append(values)
        sheets.append({"title": sheet.title, "grid": grid})
    book.close()
    return json.dumps({"sheets": sheets}, ensure_ascii=False)


def _csv_text(path: Path) -> str:
    raw = path.read_text(encoding="utf-8-sig", errors="ignore")
    grid = []
    for row in csv.reader(io.StringIO(raw)):
        values = [cell.strip() for cell in row]
        if any(values):
            grid.append(values)
    return json.dumps({"grid": grid}, ensure_ascii=False)


def _line(kind: str, payload) -> str:
    if kind == "log":
        body = {"type": "log", "text": payload}
    elif kind == "error":
        body = {"type": "error", "text": payload}
    else:
        body = {"type": "job", "job": payload}
    return json.dumps(body, ensure_ascii=False) + "\n"
