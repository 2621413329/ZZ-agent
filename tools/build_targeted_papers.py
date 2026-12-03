# -*- coding: utf-8 -*-
"""旧批量入口（兼容）。新流程请用 exam-knowledge-profiling/scripts/build_practice.py。

版式、题量、排除规则与 exam-knowledge-profiling 第 6 步相同
（10 道选择 + 1 道主观，必修 1-4，原卷答案，排除单招和开放主观题）。
每人避开「组卷/学生卷」里已经发过的题。产物只写在项目根的「专项练习/」。
"""
import importlib.util
import json
import re
import zipfile
from datetime import date
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "专项练习"
BUILDER = ROOT / "tools" / "build_personal_papers.py"
OLD_STU = ROOT / "组卷" / "学生卷"
STU_DIR = HERE / "学生卷"
ANS_DIR = HERE / "答案"
NS = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}


def load_builder():
    spec = importlib.util.spec_from_file_location("build_personal_papers", BUILDER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def doc_text(path):
    xml = zipfile.ZipFile(path).read("word/document.xml")
    root = ET.fromstring(xml)
    return "".join(t.text or "" for t in root.findall(".//w:t", NS))


def norm(text):
    return re.sub(r"\s+", "", text or "")


def issued_ids(class_tag, name, bank):
    path = OLD_STU / f"{class_tag}_{name}_补弱练习.docx"
    if not path.is_file():
        return set()
    body = norm(doc_text(path))
    found = set()
    for question in bank:
        stem = norm(question.get("stem"))
        key = stem[:24]
        if len(key) >= 16 and key in body:
            found.add(question["id"])
    return found


def retitle(path):
    with zipfile.ZipFile(path) as zf:
        blobs = {name: zf.read(name) for name in zf.namelist()}
    for name, blob in list(blobs.items()):
        if not name.endswith(".xml"):
            continue
        blob = blob.replace("高三政治个性化补弱练习卷".encode("utf-8"), "高三政治专项练习卷".encode("utf-8"))
        blob = blob.replace("高三政治个性化补弱练习·参考答案与解析".encode("utf-8"), "高三政治专项练习·参考答案与解析".encode("utf-8"))
        blob = blob.replace("个性化补弱练习".encode("utf-8"), "专项练习".encode("utf-8"))
        blob = blob.replace("_补弱练习.docx".encode("utf-8"), "_专项练习.docx".encode("utf-8"))
        blobs[name] = blob
    with zipfile.ZipFile(path, "w") as zf:
        for name, blob in blobs.items():
            zf.writestr(name, blob)


def question_record(question):
    qid = question["id"]
    match = re.match(r"(.+)-Q(\d+)$", qid)
    paper_id = match.group(1) if match else qid
    number = str(int(match.group(2))) if match else ""
    source = question.get("source") or ""
    parts = source.split("｜")
    year = parts[1] if len(parts) >= 2 else ""
    return {
        "paper_id": paper_id,
        "no": number,
        "year": year,
        "region": "",
        "locator": norm(question.get("stem"))[:10],
        "bank_id": qid,
    }


def main():
    bpp = load_builder()
    bank = bpp.load_bank()
    answers = bpp.load_bank_answers()
    obj_by_point, sub_by_point = bpp.build_bank_index(bank, answers)
    students = bpp.load_students()
    fallback = {tag: bpp.class_common_weak(students, tag) for tag in {s["class_tag"] for s in students}}

    STU_DIR.mkdir(parents=True, exist_ok=True)
    ANS_DIR.mkdir(parents=True, exist_ok=True)

    summary = []
    record = {"exam": "跨考薄弱点", "issued": date.today().isoformat(), "students": {}}
    overlap = []
    for stu in students:
        blocked = issued_ids(stu["class_tag"], stu["name"], bank)
        weak = bpp.weak_points_bx(stu)
        weak_pids = [w["pid"] for w in weak]
        notes = []
        if len(weak_pids) < 3:
            for item in fallback.get(stu["class_tag"], []):
                if item["pid"] not in weak_pids:
                    weak_pids.append(item["pid"])
                if len(weak_pids) >= 5:
                    break
            notes.append("薄弱考点不足，已用班级共性薄弱考点补足")
        used = set(blocked)
        objective = bpp.pick_objective(obj_by_point, weak_pids, n=10, used_ids=used)
        subjective = bpp.pick_subjective(sub_by_point, weak_pids, used_ids=used)
        for item in weak[:10]:
            pid = item["pid"]
            if not obj_by_point.get(pid) and not sub_by_point.get(pid):
                notes.append(f"考点「{item['name']}」题库暂无可用题，未覆盖")
        chosen = objective + ([subjective] if subjective else [])
        hit = [q["id"] for q in chosen if q["id"] in blocked]
        if hit:
            overlap.append((stu["class_tag"], stu["name"], hit))
        paper = {
            "student": stu,
            "weak": weak,
            "objective": objective,
            "subjective": subjective,
            "answers": {q["id"]: answers[q["id"]] for q in chosen if q["id"] in answers},
            "notes": notes,
        }
        stem = f"{stu['class_tag']}_{stu['name']}_专项练习"
        stu_path = STU_DIR / f"{stem}.docx"
        ans_path = ANS_DIR / f"{stem}_答案.docx"
        bpp.render_student_docx(paper, str(stu_path))
        bpp.render_answer_docx(paper, str(ans_path))
        retitle(stu_path)
        retitle(ans_path)
        summary.append({
            "class": stu["class_tag"],
            "name": stu["name"],
            "blocked": len(blocked),
            "obj_count": len(objective),
            "sub_count": 1 if subjective else 0,
            "notes": notes,
            "questions": [q["id"] for q in chosen],
        })
        record["students"][f"{stu['class_tag']}_{stu['name']}"] = [{
            "issued": record["issued"],
            "file": f"学生卷/{stem}.docx",
            "status": "current",
            "reason": "避开已发补弱卷，仍按跨考必修薄弱考点组题",
            "questions": [question_record(q) for q in chosen],
        }]

    (HERE / "_组卷汇总.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    (HERE / "出卷记录.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    short = [x for x in summary if x["obj_count"] < 10 or x["sub_count"] == 0]
    print(f"共生成 {len(summary)} 份")
    print(f"题量不足 {len(short)} 人")
    for item in short:
        print(f"  {item['class']} {item['name']}: 选择{item['obj_count']} 主观{item['sub_count']} 已排除{item['blocked']}")
    print(f"与补弱卷撞题 {len(overlap)} 人")


if __name__ == "__main__":
    main()
