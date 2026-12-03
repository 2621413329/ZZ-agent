# -*- coding: utf-8 -*-
"""统一出卷（本技能第 6 步）。

参数化：覆盖范围 / 出卷对象 / 选题来源。
成卷与答案：学生卷 + 答案卷，答案只用原卷原文。
换题：出卷记录.json 硬排除。
选题：按 .关联.json 对该考点的权重——主考优先、权重大的靠前（同 paper-point-link suggest）。

硬门禁（任一失败则整次退出，不写半成品）：
  1. 画像、题库、答案原文、出卷记录路径齐备
  2. 目标学生存在
  3. source=links 时卷必须 reviewed（via paper-point-link import_ready）
  4. 选中的每道题必须在答案原文里
  5. 已发过的 paper_id+no / bank_id 一律排除
  6. scope=fixed：选择不足 10 或没有主观 → 拒绝
  7. scope=full：每个目标考点必须有题或明确缺口原因
  8. 先写 出卷记录，再写 Word；记录失败则不发卷
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import random
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]  # …/skills/exam-knowledge-profiling/scripts → 项目根
PROFILING_BUILDER = HERE / "build_personal_papers.py"
LINK_TOOL = ROOT / "skills" / "paper-point-link" / "scripts" / "tool.py"

sys.path.insert(0, str(HERE))
import practice_record as rec  # noqa: E402

BXS_DEFAULT = ("B1", "B2", "B3", "B4")


def load_builder():
    spec = importlib.util.spec_from_file_location("build_personal_papers", PROFILING_BUILDER)
    if spec is None or spec.loader is None:
        raise SystemExit("找不到组卷引擎：" + str(PROFILING_BUILDER))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def parse_args(argv=None):
    ap = argparse.ArgumentParser(
        description="统一出卷（主流程第 6 步）：覆盖范围 / 定位 / 选题来源 三项必选清楚"
    )
    ap.add_argument("--store", required=True, help="学生画像层（数据/学生画像）")
    ap.add_argument("--kb", required=True, help="知识库目录")
    ap.add_argument("--out", default=None, help="输出根（默认 <项目根>/组卷）")
    ap.add_argument("--record", required=True, help="出卷记录.json 路径（硬闸，必填）")

    # —— 三项参数 ——
    cov = ap.add_argument_group("覆盖范围")
    cov.add_argument(
        "--coverage",
        "--scope",
        dest="coverage",
        choices=("fixed", "full"),
        required=True,
        help="fixed=固定题量（默认 10 选+1 主观）；full=尽量覆盖全部薄弱/未掌握考点",
    )
    cov.add_argument("--obj-n", type=int, default=10, help="coverage=fixed 时选择题数量")
    cov.add_argument("--per-point-obj", type=int, default=2, help="coverage=full 时每考点最多选择题")
    cov.add_argument(
        "--max-gap-rate",
        type=float,
        default=0.4,
        help="coverage=full 时，无题考点占比超过该值则整人拒绝（默认 0.4）",
    )

    who = ap.add_argument_group("定位（出给谁；三者必居其一）")
    who.add_argument("--student", action="append", default=[], help="学生姓名，可多次")
    who.add_argument("--class", dest="class_tag", default="", help="只出该班，如 A04")
    who.add_argument(
        "--all",
        action="store_true",
        help="出画像层里全部学生（或配合 --class 出该班全员）。不写则禁止默认全库",
    )

    src = ap.add_argument_group("选题来源")
    src.add_argument(
        "--source",
        choices=("bank", "links"),
        required=True,
        help="bank=题库（须有原卷答案）；links=只抽已挂靠通过的卷对应题",
    )

    ap.add_argument(
        "--books",
        default="B1,B2,B3,B4",
        help="允许的书前缀，逗号分隔；默认必修 1-4",
    )
    ap.add_argument("--label", default="", help="文件名标签；默认随 coverage：补弱练习/专项练习")
    ap.add_argument("--seed", type=int, default=20261129)
    ap.add_argument("--dry-run", action="store_true", help="只跑门禁与选题，不写 Word/记录")
    return ap.parse_args(argv)


def gate(ok: bool, message: str, errors: list[str]) -> None:
    if not ok:
        errors.append(message)


# 门禁失败时的「怎么办」提示（按关键词匹配，可多条）
GATE_TIPS = (
    (
        ("定位未指定", "定位不完整", "定位冲突", "定位失败", "定位结果为空"),
        "定位：写出给谁。一人用 --student 陈忆萌；一班全员用 --class A04 --all；全库用 --all。"
        "只写 --class 不够，必须再加 --all 或姓名。",
    ),
    (
        ("覆盖范围=fixed", "obj-n", "没有可用主观题", "选择题只有"),
        "覆盖范围 fixed：每人要凑够选择题数量（默认 10）和 1 道主观。"
        "题不够时先入库/抽原卷答案，或换 --coverage full，或检查出卷记录是否把题都排除了。",
    ),
    (
        ("覆盖范围=full", "max-gap-rate", "未覆盖考点", "一道题都抽不到", "没有薄弱"),
        "覆盖范围 full：尽量盖住薄弱点，但缺口不能太大（默认超过 40% 会停）。"
        "可先 --source bank 看题库是否够，或暂时提高 --max-gap-rate，或改回 --coverage fixed。",
    ),
    (
        ("答案原文", "没有原卷答案", "extract_original_answers"),
        "选题来源依赖原卷答案：先跑 "
        "python skills/exam-knowledge-profiling/scripts/extract_original_answers.py --kb 知识库",
    ),
    (
        ("source=links", "选题来源=links", "挂靠工具", "reviewed"),
        "选题来源 links：只用已挂靠通过的卷。先用 paper-point-link 把卷挂到 reviewed，"
        "或改成 --source bank。",
    ),
    (
        ("出卷记录", "record"),
        "换题靠出卷记录：--record 指到材料目录里的 出卷记录.json（没有文件会新建，但目录必须能写）。",
    ),
    (
        ("画像", "题库", "组卷引擎"),
        "检查 --store 是否指向 数据/学生画像，--kb 是否指向 知识库。",
    ),
)


def tips_for_errors(errors: list[str]) -> list[str]:
    text = "\n".join(errors)
    tips = []
    for keys, tip in GATE_TIPS:
        if any(key in text for key in keys):
            tips.append(tip)
    if not tips:
        tips.append(
            "请同时指定三项：--coverage fixed|full、定位（--student / --class --all / --all）、"
            "--source bank|links，并带上 --record。"
        )
    return tips


def print_gate_failures(errors: list[str], title: str = "硬门禁未过") -> None:
    print(f"❌ {title}：")
    for item in errors:
        print("  -", item)
    print("提示：")
    for tip in tips_for_errors(errors):
        print("  ·", tip)


def check_dimensions(args, errors: list[str]) -> None:
    """三项参数的硬门禁：覆盖范围 / 定位 / 选题来源。"""
    # 覆盖范围
    if args.coverage == "fixed":
        gate(args.obj_n >= 1, "覆盖范围=fixed 时 --obj-n 至少为 1", errors)
    else:
        gate(args.per_point_obj >= 1, "覆盖范围=full 时 --per-point-obj 至少为 1", errors)
        gate(0 <= args.max_gap_rate <= 1, "覆盖范围=full 时 --max-gap-rate 须在 0～1", errors)

    # 定位：必须明确写 --student / --class / --all 之一
    has_student = bool(args.student)
    has_class = bool(args.class_tag)
    has_all = bool(args.all)
    if not (has_student or has_class or has_all):
        errors.append(
            "定位未指定：请用 --student 姓名，或 --class 班标签，或 --all（全员）。"
            "禁止不写参数就默认出全库。"
        )
    if has_all and has_student:
        errors.append("定位冲突：--all 与 --student 不能同时用")

    # 选题来源（路径级在 main 里再查文件；这里查组合合法性）
    if args.source == "links":
        gate(LINK_TOOL.is_file(), f"source=links 需要挂靠工具：{LINK_TOOL}", errors)


def call_import_ready(paper_id: str) -> dict:
    proc = subprocess.run(
        [
            sys.executable,
            str(LINK_TOOL),
            json.dumps({"action": "import_ready", "paper": paper_id}, ensure_ascii=False),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    try:
        return json.loads(proc.stdout or "{}")
    except json.JSONDecodeError:
        return {"ok": False, "error": proc.stdout or proc.stderr or "工具无 JSON"}


def paper_id_of(question: dict) -> str:
    qid = question.get("id") or ""
    match = re.match(r"(.+)-Q\d+$", qid)
    return match.group(1) if match else ""


def question_no(question: dict) -> str:
    qid = question.get("id") or ""
    match = re.match(r".+-Q(\d+)$", qid)
    return str(int(match.group(1))) if match else ""


def filter_reviewed_bank(bank: list[dict], errors: list[str]) -> list[dict]:
    """source=links：题库题必须能映射到 reviewed 卷。"""
    cache: dict[str, bool] = {}
    kept = []
    for question in bank:
        pid = paper_id_of(question)
        if not pid:
            continue
        if pid not in cache:
            if not LINK_TOOL.is_file():
                errors.append("缺少 paper-point-link 工具：" + str(LINK_TOOL))
                return []
            payload = call_import_ready(pid)
            cache[pid] = bool(payload.get("ok") and payload.get("ready"))
        if cache[pid]:
            kept.append(question)
    if not kept:
        errors.append("source=links 但没有 reviewed 且可入库的题")
    return kept


def weak_points(student: dict, books: tuple[str, ...], bpp, full: bool) -> list[dict]:
    """full：level<2（薄弱+未掌握）；fixed：沿用补弱优先级（反复未过关或 level<2）。"""
    rows = []
    for pid, value in (student.get("points") or {}).items():
        if pid[:2] not in books:
            continue
        pl = bpp.point_level(pid, value)
        if full:
            if pl["current_level"] < 2:
                rows.append(pl)
        else:
            if pl["repeated_fail"] >= 2 or pl["current_level"] < 2:
                rows.append(pl)
    rows.sort(key=lambda item: (-item["repeated_fail"], item["current_rate"], item["pid"]))
    return rows


def is_blocked(question: dict, banned: set[tuple[str, str]]) -> bool:
    return (paper_id_of(question), question_no(question)) in banned


def load_link_weights(kb: Path) -> dict[str, dict[str, dict]]:
    """bank_id -> point_id -> {weight, role}。只读 reviewed 关联，口径同 suggest。"""
    index: dict[str, dict[str, dict]] = defaultdict(dict)
    for lib in ("高考真题", "模考"):
        root = kb / lib / "原卷"
        if not root.is_dir():
            continue
        for path in root.rglob("*.关联.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if (data.get("status") or "") != "reviewed":
                continue
            paper_id = str(data.get("paper_id") or "")
            if not paper_id:
                continue
            for question in data.get("questions") or []:
                if (question.get("confidence") or "") == "low":
                    continue
                number = str(question.get("no") or "")
                if not number:
                    continue
                try:
                    bank_id = f"{paper_id}-Q{int(number):02d}"
                except ValueError:
                    bank_id = f"{paper_id}-Q{number}"
                for link in question.get("links") or []:
                    point_id = link.get("point_id") or ""
                    if not point_id:
                        continue
                    index[bank_id][point_id] = {
                        "weight": float(link.get("weight") or 0),
                        "role": link.get("role") or "",
                    }
    return index


def link_score(question: dict, point_id: str, weights: dict[str, dict[str, dict]]) -> tuple:
    """排序键：主考优先，再按权重降序。无关联时用题库 point_ids 次序作弱代理。"""
    meta = (weights.get(question["id"]) or {}).get(point_id)
    if meta:
        role_rank = 0 if meta.get("role") == "主考" else 1
        return (role_rank, -float(meta.get("weight") or 0), question["id"])
    ids = list(question.get("point_ids") or [])
    if point_id in ids:
        # 未挂关联的诊断题：排在首位的 point_id 当主考 weight=1，其余当兼考 0.3
        if ids[0] == point_id:
            return (0, -1.0, question["id"])
        pos = ids.index(point_id)
        return (1, -max(0.1, 0.5 - 0.1 * pos), question["id"])
    return (2, 0.0, question["id"])


def rank_candidates(
    cands: list[dict],
    point_id: str,
    weights: dict[str, dict[str, dict]],
    rng: random.Random,
    prefer_primary: bool = True,
) -> list[dict]:
    """主考优先、权重大的靠前；同档用 rng 打散，保证可复现。"""
    scored = [(link_score(q, point_id, weights), rng.random(), q) for q in cands]
    scored.sort(key=lambda item: (item[0][0], item[0][1], item[1]))
    ordered = [item[2] for item in scored]
    if not prefer_primary or not ordered:
        return ordered
    primary = [
        q
        for q in ordered
        if link_score(q, point_id, weights)[0] == 0
    ]
    # 有主考时先只用主考；主考抽尽再退回兼考（调用方多次取会再调本函数）
    return primary if primary else ordered


def pick_one(cands, point_id, weights, banned, used, rng):
    pool = [
        q
        for q in cands
        if q["id"] not in used and not is_blocked(q, banned)
    ]
    ranked = rank_candidates(pool, point_id, weights, rng)
    return ranked[0] if ranked else None


def pick_fixed(obj_by_point, sub_by_point, weak_pids, banned, rng, obj_n: int, weights):
    used = set()
    objective = []
    for pid in weak_pids:
        if len(objective) >= obj_n:
            break
        q = pick_one(obj_by_point.get(pid, []), pid, weights, banned, used, rng)
        if not q:
            continue
        objective.append(q)
        used.add(q["id"])
    if len(objective) < obj_n and weak_pids:
        idx = 0
        while len(objective) < obj_n and idx < len(weak_pids) * 8:
            pid = weak_pids[idx % len(weak_pids)]
            q = pick_one(obj_by_point.get(pid, []), pid, weights, banned, used, rng)
            if q:
                objective.append(q)
                used.add(q["id"])
            idx += 1
    subjective = None
    for pid in weak_pids:
        q = pick_one(sub_by_point.get(pid, []), pid, weights, banned, used, rng)
        if q:
            subjective = q
            break
    return objective, subjective


def pick_full(obj_by_point, sub_by_point, weak, banned, rng, per_point_obj: int, weights):
    used = set()
    objective = []
    subjective = []
    coverage = []
    for item in weak:
        pid = item["pid"]
        row = {
            "pid": pid,
            "name": item["name"],
            "obj": [],
            "sub": [],
            "gap": "",
        }
        for _ in range(max(1, per_point_obj)):
            q = pick_one(obj_by_point.get(pid, []), pid, weights, banned, used, rng)
            if not q:
                break
            objective.append(q)
            used.add(q["id"])
            row["obj"].append(q["id"])
        q = pick_one(sub_by_point.get(pid, []), pid, weights, banned, used, rng)
        if q:
            subjective.append(q)
            used.add(q["id"])
            row["sub"].append(q["id"])
        if not row["obj"] and not row["sub"]:
            row["gap"] = "题库无可用原卷答案题，或均已发给该生"
        coverage.append(row)
    # 答案卷/学生卷引擎目前按「多选一主观」渲染；full 模式把主观题列表的第一道作主主观，
    # 其余主观题暂并入选择题之后由 notes 说明——为保持成卷形态与引擎一致，只保留 1 道主观，
    # 其余考点的主观缺口写入 gap（已有选择则不算整点缺口失败）。
    primary_sub = subjective[0] if subjective else None
    if len(subjective) > 1:
        kept = {primary_sub["id"]}
        for row in coverage:
            row["sub"] = [qid for qid in row["sub"] if qid in kept]
            if not row["obj"] and not row["sub"] and not row["gap"]:
                row["gap"] = "本套成卷形态只保留 1 道主观，该点仅用选择题覆盖"
    return objective, primary_sub, coverage


def ensure_answers(questions: list[dict], answers: dict, errors: list[str], who: str) -> dict:
    used = {}
    for q in questions:
        qid = q["id"]
        if qid not in answers:
            errors.append(f"{who}：题目 {qid} 没有原卷答案，不能进卷")
            continue
        used[qid] = answers[qid]
    return used


def describe_target(args) -> str:
    if args.student:
        return "学生：" + "、".join(args.student)
    if args.class_tag and args.all:
        return f"班级 {args.class_tag} 全员"
    if args.class_tag:
        return f"班级 {args.class_tag}（须配合具体学生或 --all）"
    if args.all:
        return "画像层全部学生"
    return "未指定"


def main(argv=None) -> int:
    args = parse_args(argv)
    errors: list[str] = []
    check_dimensions(args, errors)

    store = Path(args.store).expanduser().resolve()
    kb = Path(args.kb).expanduser().resolve()
    record_path = Path(args.record).expanduser().resolve()
    out_root = (
        Path(args.out).expanduser().resolve()
        if args.out
        else store.parent.parent / "组卷"
    )
    books = tuple(x.strip() for x in args.books.split(",") if x.strip()) or BXS_DEFAULT
    label = args.label or ("专项练习" if args.coverage == "full" else "补弱练习")

    print("出卷参数")
    print(f"  覆盖范围：{args.coverage}")
    print(f"  定　　位：{describe_target(args)}")
    print(f"  选题来源：{args.source}")

    gate(store.is_dir(), f"画像目录不存在：{store}", errors)
    gate((kb / "question_bank.json").is_file(), f"缺少题库：{kb / 'question_bank.json'}", errors)
    # 选题来源=bank / links 都依赖原卷答案；没有就不能出
    gate(
        (kb / "答案原文" / "answers.json").is_file(),
        f"缺少答案原文：{kb / '答案原文' / 'answers.json'}（先跑 extract_original_answers.py）",
        errors,
    )
    gate(PROFILING_BUILDER.is_file(), f"缺少组卷引擎：{PROFILING_BUILDER}", errors)
    try:
        record_path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        errors.append(f"无法创建出卷记录目录：{exc}")

    # 定位：只给了 --class 却没 --all / --student → 拦下，避免歧义
    if args.class_tag and not args.student and not args.all:
        errors.append(
            f"定位不完整：已指定 --class {args.class_tag}，请再加 --all（该班全员）"
            "或 --student 姓名"
        )

    if errors:
        print_gate_failures(errors)
        return 1

    bpp = load_builder()
    bpp.STORE = str(store)
    bpp.BANK = str(kb / "question_bank.json")
    bpp.BANK_ANSWERS = str(kb / "答案原文" / "answers.json")
    bpp.KT = str(kb / "knowledge_tree.json")
    bpp.BXS = books
    bpp.EXAM_NAMES = bpp.load_exam_names(store)
    bpp.PID2NAME = bpp.load_pid2name()

    bank = bpp.load_bank()
    answers = bpp.load_bank_answers()
    if args.source == "links":
        bank = filter_reviewed_bank(bank, errors)
        if errors:
            print_gate_failures(errors, "硬门禁未过（选题来源=links）")
            return 1
        if not bank:
            print_gate_failures(
                ["source=links 过滤后题库为空"],
                "硬门禁未过（选题来源=links）",
            )
            return 1

    obj_by_point, sub_by_point = bpp.build_bank_index(bank, answers)
    # 限制索引只含允许书目
    def trim(index):
        return {
            pid: qs
            for pid, qs in index.items()
            if pid[:2] in books
        }

    obj_by_point, sub_by_point = trim(obj_by_point), trim(sub_by_point)
    weights = load_link_weights(kb)
    print(f"关联权重：{len(weights)} 道 reviewed 题已载入")

    students = bpp.load_students()
    if args.class_tag:
        students = [s for s in students if s["class_tag"] == args.class_tag]
        if not students:
            errors.append(f"定位失败：画像里没有班级 {args.class_tag}")
    if args.student:
        wanted = set(args.student)
        students = [s for s in students if s["name"] in wanted]
        missing = wanted - {s["name"] for s in students}
        for name in sorted(missing):
            errors.append(f"定位失败：画像里没有学生 {name}")
    # --all：上面按班滤完后保留全员；未 --all 且未 --student 已在 check_dimensions 拦住

    gate(bool(students), "定位结果为空：没有可出卷的学生", errors)
    if errors:
        print_gate_failures(errors)
        return 1

    record = rec.load_record(record_path)
    rng = random.Random(args.seed)
    stu_dir = out_root / "学生卷"
    ans_dir = out_root / "答案"
    if not args.dry_run:
        stu_dir.mkdir(parents=True, exist_ok=True)
        ans_dir.mkdir(parents=True, exist_ok=True)

    class_fallback = {
        tag: bpp.class_common_weak(students, tag)
        for tag in {s["class_tag"] for s in students}
    }

    summary = []
    planned = []  # (stu, paper, stem, coverage)

    for stu in students:
        banned = rec.blocked_for(record, stu["class_tag"], stu["name"])
        weak = weak_points(stu, books, bpp, full=(args.coverage == "full"))
        notes = []
        coverage = []

        if args.coverage == "fixed":
            weak_pids = [w["pid"] for w in weak]
            if len(weak_pids) < 3:
                for item in class_fallback.get(stu["class_tag"], []):
                    if item["pid"] not in weak_pids and item["pid"][:2] in books:
                        weak_pids.append(item["pid"])
                    if len(weak_pids) >= 5:
                        break
                notes.append("薄弱考点不足，已用班级共性薄弱考点补足")
            if not weak_pids:
                errors.append(f"{stu['class_tag']} {stu['name']}：没有可出的薄弱考点（覆盖范围=fixed）")
                continue
            objective, subjective = pick_fixed(
                obj_by_point, sub_by_point, weak_pids, banned, rng, args.obj_n, weights
            )
            if len(objective) < args.obj_n:
                errors.append(
                    f"{stu['class_tag']} {stu['name']}：选择题只有 {len(objective)} 道，"
                    f"覆盖范围=fixed 要求 {args.obj_n}（已发题或无答案题过多）"
                )
            if not subjective:
                errors.append(
                    f"{stu['class_tag']} {stu['name']}：没有可用主观题（覆盖范围=fixed 硬要求）"
                )
            for w in weak[:10]:
                if not obj_by_point.get(w["pid"]) and not sub_by_point.get(w["pid"]):
                    notes.append(f"考点「{w['name']}」题库暂无可用题")
        else:
            if not weak:
                errors.append(
                    f"{stu['class_tag']} {stu['name']}：没有薄弱/未掌握考点（覆盖范围=full）"
                )
                continue
            objective, subjective, coverage = pick_full(
                obj_by_point, sub_by_point, weak, banned, rng, args.per_point_obj, weights
            )
            gap_n = sum(1 for row in coverage if not row["obj"] and not row["sub"])
            for row in coverage:
                if not row["obj"] and not row["sub"]:
                    if not row["gap"]:
                        row["gap"] = "未覆盖且未说明原因"
                    notes.append(f"缺口 {row['pid']} {row['name']}：{row['gap']}")
            if not objective and not subjective:
                errors.append(
                    f"{stu['class_tag']} {stu['name']}：覆盖范围=full 但一道题都抽不到"
                )
            elif coverage and gap_n / len(coverage) > args.max_gap_rate:
                errors.append(
                    f"{stu['class_tag']} {stu['name']}：未覆盖考点 {gap_n}/{len(coverage)}="
                    f"{gap_n / len(coverage):.0%}，超过 --max-gap-rate {args.max_gap_rate:.0%}"
                )

        chosen = list(objective) + ([subjective] if subjective else [])
        used_answers = ensure_answers(chosen, answers, errors, f"{stu['class_tag']} {stu['name']}")
        paper = {
            "student": stu,
            "weak": weak,
            "objective": [q for q in objective if q["id"] in used_answers],
            "subjective": subjective if subjective and subjective["id"] in used_answers else None,
            "answers": used_answers,
            "notes": notes,
            "coverage": coverage,
            "coverage_mode": args.coverage,
            "source": args.source,
        }
        stem = f"{stu['class_tag']}_{stu['name']}_{label}"
        planned.append((stu, paper, stem, coverage))

    if errors:
        print_gate_failures(errors, "硬门禁未过（未写任何卷/记录）")
        return 1

    if args.dry_run:
        print(
            f"[dry-run] 将为 {len(planned)} 人出卷；"
            f"覆盖={args.coverage} 定位={describe_target(args)} 来源={args.source}"
        )
        for stu, paper, stem, coverage in planned:
            print(
                f"  {stem}: 选{len(paper['objective'])} 主{1 if paper['subjective'] else 0} "
                f"禁题{len(rec.blocked_for(record, stu['class_tag'], stu['name']))}"
            )
        return 0

    # 先更新出卷记录，再渲染；记录写失败则整次失败
    reason = (
        f"coverage={args.coverage};source={args.source};"
        f"target={describe_target(args)};books={','.join(books)}"
    )
    for stu, paper, stem, _coverage in planned:
        questions = list(paper["objective"]) + (
            [paper["subjective"]] if paper["subjective"] else []
        )
        rec.append_issue(
            record,
            class_tag=stu["class_tag"],
            name=stu["name"],
            file_name=f"学生卷/{stem}.docx",
            reason=reason,
            questions=questions,
            exam=record.get("exam") or "跨考薄弱点",
            class_name=stu.get("class_name") or "",
        )
    try:
        rec.save_record(record_path, record)
    except OSError as exc:
        print(f"❌ 出卷记录写入失败，未生成 Word：{exc}")
        return 1

    for stu, paper, stem, _coverage in planned:
        bpp.render_student_docx(paper, str(stu_dir / f"{stem}.docx"))
        bpp.render_answer_docx(paper, str(ans_dir / f"{stem}_答案.docx"))
        summary.append(
            {
                "class": stu["class_tag"],
                "name": stu["name"],
                "file": stem,
                "coverage": args.coverage,
                "source": args.source,
                "obj_count": len(paper["objective"]),
                "sub_count": 1 if paper["subjective"] else 0,
                "notes": paper["notes"],
                "point_coverage": paper.get("coverage") or [],
            }
        )

    meta = out_root / "_组卷汇总.json"
    meta.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"✅ 共生成 {len(summary)} 份（学生卷 → {stu_dir}；答案卷 → {ans_dir}）")
    print(f"   出卷记录 → {record_path}")
    print(
        f"   覆盖={args.coverage} 定位={describe_target(args)} "
        f"来源={args.source} 标签={label}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
