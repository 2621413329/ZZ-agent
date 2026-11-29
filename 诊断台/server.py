# -*- coding: utf-8 -*-
"""本地诊断台。

校验「班级-教师姓名」目录，保存三份材料，并按错题涉及的考点从高考原卷出题。
只监听 127.0.0.1。
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
import threading
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import papers

ROOT = Path(__file__).resolve().parents[1]
DIAG = ROOT / "诊断"
KB = ROOT / "知识库"
HOST = "127.0.0.1"
PORT = 8765
MAX_FILE = 32 * 1024 * 1024
MAX_BODY = 80 * 1024 * 1024

CLASS = r"[\u4e00-\u9fffA-Za-z0-9]{2,30}班"
TEACHER = r"[\u4e00-\u9fff·]{2,10}"
CLASS_RE = re.compile(rf"^{CLASS}$")
TEACHER_RE = re.compile(rf"^{TEACHER}$")
FOLDER_RE = re.compile(rf"^(?P<cls>{CLASS})-(?P<teacher>{TEACHER})$")
EXAMPLE = "高2024级思想政治A04班-吴佳芮"

ROLES = {
    "questions": {"label": "试题", "ext": {".docx", ".doc", ".pdf"}},
    "answers": {"label": "答案", "ext": {".pdf", ".docx", ".doc"}},
    "scores": {"label": "学生小分", "ext": {".xlsx", ".xls"}},
}
ROLE_ORDER = ("questions", "answers", "scores")
OUTPUTS = (
    ("试题集合", "试题集合.docx", ".docx"),
)
INTERNAL_FILES = {"生成任务.json", "生成完成.json", "run.json", "出卷记录.json", "交给agent.md"}
WRAPPER_FILES = {"生成任务.json", "交给agent.md", "生成完成.json"}
TYPES = {
    ".html": "text/html; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".md": "text/plain; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".pdf": "application/pdf",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xls": "application/vnd.ms-excel",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".doc": "application/msword",
}


def parse_folder(raw: str) -> dict:
    name = (raw or "").strip().strip('"').strip("'")
    name = name.replace("/", "\\")
    if "\\" in name:
        name = name.rstrip("\\").split("\\")[-1]
    name = name.strip()
    out = {
        "ok": False,
        "folder_name": name,
        "class_name": "",
        "teacher_name": "",
        "message": "",
    }
    if not name or name in {".", ".."}:
        out["message"] = "请填写目录名。"
        return out
    if any(ch in name for ch in '<>:"/\\|?*'):
        out["message"] = "目录名不含 \\ / : * ? \" < > |。"
        return out
    class_name, teacher_name = name, ""
    probe = (
        name.replace("＋", "+")
        .replace("－", "-")
        .replace("—", "-")
        .replace("–", "-")
        .replace("+", "-")
        .replace(" ", "")
    )
    match = FOLDER_RE.fullmatch(probe)
    if match and len(re.findall(r"[\u4e00-\u9fff]", match.group("teacher"))) >= 2:
        class_name = match.group("cls")
        teacher_name = match.group("teacher")
    out.update(
        ok=True,
        class_name=class_name,
        teacher_name=teacher_name,
        message="将存为「%s」。" % name,
    )
    return out


def explain_folder(name: str) -> str:
    general = (
        "目录名作「班级－教师姓名」，如%s。班级写到“班”，教师写汉字姓名。"
        % EXAMPLE
    )
    if "-" not in name:
        if CLASS_RE.fullmatch(name):
            return "班级已齐。请接上短横线与教师姓名，如%s－吴佳芮。" % name
        return general
    class_name, teacher = name.rsplit("-", 1)
    if not CLASS_RE.fullmatch(class_name):
        return "班级写到“班”，用中文、数字与字母，如高2024级思想政治A04班。"
    if not TEACHER_RE.fullmatch(teacher) or len(re.findall(r"[\u4e00-\u9fff]", teacher)) < 2:
        return "教师姓名用汉字，两至十个字。"
    return general


def class_tag(class_name: str) -> str:
    match = re.search(r"([A-Za-z]\d{2})班$", class_name)
    return match.group(1) if match else ""


def safe_filename(name: str, allow_wrapper: bool = False) -> str:
    base = Path(name or "").name
    if not base or base in {".", ".."} or base.startswith("."):
        raise ValueError("文件名不能用。")
    if any(ch in base for ch in '<>:"/\\|?*'):
        raise ValueError("文件名里有不能使用的符号。")
    if not allow_wrapper and base in WRAPPER_FILES:
        raise ValueError("请换一个文件名，%s 由诊断台使用。" % base)
    return base


def folder_path(parsed: dict) -> Path:
    if not parsed.get("ok"):
        raise ValueError(parsed.get("message") or "目录名不能用。")
    dest = (DIAG / parsed["folder_name"]).resolve()
    if DIAG.resolve() not in dest.parents:
        raise ValueError("目录必须建在诊断目录下面。")
    return dest


def read_json(path: Path):
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def output_hits(directory: Path) -> list:
    files = [p for p in directory.iterdir() if p.is_file()] if directory.exists() else []
    class_papers = [p for p in files if p.name == "试题集合.docx"]
    return [
        {
            "label": "试题集合",
            "path": class_papers[0] if class_papers else None,
            "count": 1 if class_papers else 0,
        },
    ]


def classify_file(name: str, materials: dict) -> str:
    for role, filename in materials.items():
        if filename == name and role in ROLES:
            return "材料·" + ROLES[role]["label"]
    if name == "试题集合.docx":
        return "结果·考题"
    if name == "生成完成.json":
        return "完成标记"
    if name in {"生成任务.json", "交给agent.md", "run.json"}:
        return "任务"
    return "中间文件"


def list_entries(directory: Path, materials: dict) -> list:
    if not directory.exists():
        return []
    rows = []
    for path in directory.iterdir():
        if path.name.startswith(".") or path.name in INTERNAL_FILES:
            continue
        if path.is_dir():
            rows.append({"name": path.name + "/", "size": 0, "kind": "子目录"})
            continue
        rows.append(
            {
                "name": path.name,
                "size": path.stat().st_size,
                "kind": classify_file(path.name, materials),
            }
        )
    order = {"材料": 0, "结果": 1, "完成标记": 2, "任务": 3, "中间文件": 4, "子目录": 5}
    rows.sort(key=lambda row: (order.get(row["kind"].split("·")[0], 9), row["name"]))
    return rows


def empty_exam() -> dict:
    return {
        "id": "",
        "name": "",
        "date": "",
        "total_score": None,
        "duration_min": None,
        "objective_score": None,
        "subjective_score": None,
        "scope_books": [],
        "scope_note": "",
    }


def status_for(parsed: dict) -> dict:
    base = {
        "ok": parsed["ok"],
        "name_ok": parsed["ok"],
        "folder_name": parsed["folder_name"],
        "class_name": parsed["class_name"],
        "teacher_name": parsed["teacher_name"],
        "exists": False,
        "phase": "bad_name" if not parsed["ok"] else "empty",
        "message": parsed["message"],
        "relative": "",
        "absolute": "",
        "prompt": "",
        "materials_ready": False,
        "materials": {},
        "files": [],
        "outputs": [
            {"label": label, "file": "", "ready": False} for label, _prefix, _ext in OUTPUTS
        ],
    }
    if not parsed["ok"]:
        guess = DIAG / parsed["folder_name"]
        if parsed["folder_name"] and guess.exists() and guess.is_dir():
            base["exists"] = True
            base["files"] = list_entries(guess, {})
            base["relative"] = rel_of(guess)
            base["absolute"] = str(guess)
        return base

    dest = folder_path(parsed)
    base["relative"] = rel_of(dest)
    base["absolute"] = str(dest)
    if not dest.exists():
        base["message"] = "目录名可用。保存材料后，将在此生成试题集合。"
        return base

    base["exists"] = True
    task = {}
    task_path = dest / "生成任务.json"
    try:
        loaded = read_json(task_path)
        if isinstance(loaded, dict):
            task = loaded
    except json.JSONDecodeError:
        task = {}
    materials = task.get("materials") if isinstance(task.get("materials"), dict) else {}
    materials = {
        role: filename
        for role, filename in materials.items()
        if role in ROLES and isinstance(filename, str) and (dest / filename).is_file()
    }
    base["materials"] = materials
    base["materials_ready"] = all(role in materials for role in ROLE_ORDER)
    base["files"] = list_entries(dest, materials)

    task_mtime = task_path.stat().st_mtime if task_path.exists() else 0

    def fresh(path: Path) -> bool:
        # 严格新于这次保存。同一秒里的旧报告不能再算完成。
        return bool(path and path.stat().st_mtime > task_mtime)

    hits = output_hits(dest)
    marker_path = dest / "生成完成.json"
    marker = {}
    marker_fresh = fresh(marker_path) if marker_path.is_file() else False
    if marker_path.is_file():
        try:
            loaded = read_json(marker_path)
            if isinstance(loaded, dict):
                marker = loaded
        except json.JSONDecodeError:
            marker = {}

    task_saved = str(task.get("saved_at") or "")
    marker_saved = str(marker.get("saved_at") or "")
    saved_matches = (not task_saved) or (not marker_saved) or marker_saved == task_saved
    done_by_marker = bool(marker_fresh and marker.get("status") == "done" and saved_matches)
    outputs = []
    fresh_flags = []
    for item in hits:
        path = item["path"]
        is_fresh = fresh(path)
        fresh_flags.append(is_fresh)
        count = item.get("count") or 0
        ready = bool(path) and (is_fresh or done_by_marker)
        file_label = path.name if path else ""
        outputs.append(
            {
                "label": item["label"],
                "file": file_label,
                "ready": ready,
                "stale": bool(path) and not ready,
            }
        )
    base["outputs"] = outputs

    if not base["materials_ready"]:
        base["phase"] = "need_files"
        base["message"] = "目录已在。补齐试题、答案与学生小分后即可生成。"
        return base

    base["prompt"] = ""
    if marker_fresh and marker.get("status") == "blocked":
        base["phase"] = "blocked"
        base["message"] = str(marker.get("message") or "试题集合尚未生成。")
        return base
    if done_by_marker or all(fresh_flags):
        base["phase"] = "done"
        base["message"] = str(marker.get("message") or "试题集合已生成，并保存在此目录。")
        return base
    base["phase"] = "waiting"
    base["message"] = "材料已保存。再次建立目录，即可生成试题集合。"
    return base


def rel_of(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return path.name


def write_handoff(dest: Path, parsed: dict, materials: dict) -> None:
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    kb_rel = Path(os.path.relpath(KB, dest)).as_posix()
    run_path = dest / "run.json"
    if run_path.exists():
        try:
            data = read_json(run_path)
        except json.JSONDecodeError as exc:
            raise ValueError("这个目录里的 run.json 无法读取，没有覆盖它。") from exc
        if not isinstance(data, dict):
            raise ValueError("这个目录里的 run.json 不是对象，没有覆盖它。")
    else:
        data = {}
    if not isinstance(data.get("exam"), dict):
        data["exam"] = empty_exam()
    class_info = data.get("class") if isinstance(data.get("class"), dict) else {}
    class_info["name"] = parsed["class_name"]
    class_info["teacher"] = parsed["teacher_name"]
    class_info["tag"] = class_tag(parsed["class_name"])
    data["class"] = class_info
    data["kb"] = kb_rel
    data["output_dir"] = "."
    data["layout"] = "single_directory"
    data["materials"] = materials
    write_json(run_path, data)

    task = {
        "saved_at": now,
        "folder_name": parsed["folder_name"],
        "class_name": parsed["class_name"],
        "teacher_name": parsed["teacher_name"],
        "output_dir": str(dest),
        "kb": str(KB),
        "materials": materials,
        "status": "saved",
        "expect": ["试题集合.docx", "姓名_专项练习.docx", "出卷记录.json", "生成完成.json"],
    }
    write_json(dest / "生成任务.json", task)
    handoff = dest / "交给agent.md"
    if handoff.exists():
        handoff.unlink()
    marker = dest / "生成完成.json"
    if marker.exists():
        marker.unlink()


def prepare(payload: dict) -> dict:
    parsed = parse_folder(str(payload.get("folder_name") or ""))
    if not parsed["ok"]:
        raise ValueError(parsed["message"])
    dest = folder_path(parsed)

    incoming = payload.get("files") or []
    if not isinstance(incoming, list):
        raise ValueError("材料格式不对。")
    decoded = []
    seen = set()
    for item in incoming:
        if not isinstance(item, dict):
            raise ValueError("材料格式不对。")
        role = item.get("role")
        if role not in ROLES:
            raise ValueError("有一份材料没有标明是试题、答案还是学生小分。")
        if role in seen:
            raise ValueError("%s传了两份。" % ROLES[role]["label"])
        seen.add(role)
        filename = safe_filename(str(item.get("name") or ""))
        ext = Path(filename).suffix.lower()
        if ext not in ROLES[role]["ext"]:
            raise ValueError(
                "%s请使用 %s。"
                % (ROLES[role]["label"], "、".join(sorted(ROLES[role]["ext"])))
            )
        raw = item.get("data_base64") or ""
        if not isinstance(raw, str) or not raw:
            raise ValueError("%s是空的。" % ROLES[role]["label"])
        try:
            blob = base64.b64decode(raw, validate=True)
        except Exception as exc:
            raise ValueError("%s没有读完整。" % ROLES[role]["label"]) from exc
        if not blob:
            raise ValueError("%s是空的。" % ROLES[role]["label"])
        if len(blob) > MAX_FILE:
            raise ValueError("%s超过 32MB。" % ROLES[role]["label"])
        decoded.append((role, filename, blob))
    if len({filename for _role, filename, _blob in decoded}) != len(decoded):
        raise ValueError("三份材料的文件名重了。")

    existing = {}
    task_path = dest / "生成任务.json"
    if dest.exists():
        try:
            loaded = read_json(task_path)
            if isinstance(loaded, dict) and isinstance(loaded.get("materials"), dict):
                existing = loaded["materials"]
        except json.JSONDecodeError:
            existing = {}
    materials = {}
    for role in ROLE_ORDER:
        hit = next((item for item in decoded if item[0] == role), None)
        if hit:
            materials[role] = hit[1]
            continue
        filename = existing.get(role)
        if isinstance(filename, str) and (dest / filename).is_file():
            materials[role] = filename
    missing = [ROLES[role]["label"] for role in ROLE_ORDER if role not in materials]
    if missing:
        raise ValueError("还缺：" + "、".join(missing) + "。")

    dest.mkdir(parents=True, exist_ok=True)
    for _role, filename, blob in decoded:
        (dest / filename).write_bytes(blob)
    write_handoff(dest, parsed, materials)
    try:
        papers.generate(dest, parsed, materials)
    except ValueError as exc:
        saved_at = ""
        task_path = dest / "生成任务.json"
        if task_path.is_file():
            try:
                saved_at = str(json.loads(task_path.read_text(encoding="utf-8")).get("saved_at") or "")
            except json.JSONDecodeError:
                saved_at = ""
        marker_path = dest / "生成完成.json"
        write_json(
            marker_path,
            {"status": "blocked", "message": str(exc), "saved_at": saved_at},
        )
        if task_path.is_file():
            stamp = task_path.stat().st_mtime + 1
            os.utime(marker_path, (stamp, stamp))
    return status_for(parsed)


def list_jobs() -> list:
    if not DIAG.exists():
        return []
    jobs = []
    for path in DIAG.iterdir():
        if not path.is_dir() or path.name.startswith((".", "_")):
            continue
        jobs.append(status_for(parse_folder(path.name)))
    jobs.sort(key=lambda job: (not job["name_ok"], job["folder_name"]))
    return jobs


def self_check() -> None:
    expect_ok = [
        EXAMPLE,
        "一段",
        "高2024级思想政治A04班",
        "A04班-吴佳芮",
        r"C:\temp\一段",
        "高三班 笔记",
    ]
    expect_bad = [
        "",
        ".",
        "..",
        "高三班?",
        "班:次",
    ]
    failed = False
    for raw in expect_ok:
        got = parse_folder(raw)
        if not got["ok"]:
            failed = True
            print("应通过但未通过:", raw, got["message"])
        elif got["folder_name"] != parse_folder(raw)["folder_name"]:
            failed = True
    for raw in expect_bad:
        got = parse_folder(raw)
        if got["ok"]:
            failed = True
            print("应拒绝但通过了:", raw, "->", got["folder_name"])
    named = parse_folder(EXAMPLE)
    if named["teacher_name"] != "吴佳芮" or named["class_name"] != "高2024级思想政治A04班":
        failed = True
        print("班级和教师没有读出来", named)
    free = parse_folder("一段")
    if free["folder_name"] != "一段" or not free["ok"]:
        failed = True
        print("普通目录名被拒绝", free)
    if failed:
        raise SystemExit(1)
    print("目录名校验通过")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args) -> None:
        print("%s %s" % (self.address_string(), fmt % args))

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        query = parse_qs(parsed.query, keep_blank_values=True)
        try:
            if path in {"/", "/index.html"}:
                self._send(200, (Path(__file__).parent / "index.html").read_bytes(), "text/html; charset=utf-8")
                return
            if path == "/api/health":
                self._json(200, {"ok": True})
                return
            if path == "/api/validate":
                self._json(200, parse_folder(query.get("name", [""])[0]))
                return
            if path == "/api/status":
                self._json(200, status_for(parse_folder(query.get("folder", [""])[0])))
                return
            if path == "/api/jobs":
                self._json(200, {"jobs": list_jobs()})
                return
            if path == "/api/file":
                info = parse_folder(query.get("folder", [""])[0])
                dest = folder_path(info)
                file_path = (dest / safe_filename(query.get("name", [""])[0], allow_wrapper=True)).resolve()
                if dest not in file_path.parents or not file_path.is_file():
                    raise ValueError("没有这个文件。")
                mime = TYPES.get(file_path.suffix.lower(), "application/octet-stream")
                self._send(200, file_path.read_bytes(), mime)
                return
            self._json(404, {"ok": False, "message": "没有这个地址。"})
        except ValueError as exc:
            self._json(400, {"ok": False, "message": str(exc)})
        except Exception as exc:
            self._json(500, {"ok": False, "message": "诊断台出错：%s" % exc})

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path != "/api/prepare":
            self._json(404, {"ok": False, "message": "没有这个地址。"})
            return
        length = int(self.headers.get("Content-Length") or "0")
        if length <= 0 or length > MAX_BODY:
            self._json(400, {"ok": False, "message": "材料太大或是空的。单次请小于 80MB。"})
            return
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            self._json(200, prepare(payload))
        except ValueError as exc:
            self._json(400, {"ok": False, "message": str(exc)})
        except PermissionError:
            self._json(400, {"ok": False, "message": "有文件正被打开，请先关闭再保存。"})
        except Exception as exc:
            self._json(500, {"ok": False, "message": "没有保存成：%s" % exc})

    def _json(self, code: int, obj: dict) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _send(self, code: int, body: bytes, content_type: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    parser = argparse.ArgumentParser(description="本地错题诊断台")
    parser.add_argument("--check", action="store_true", help="只跑目录名校验")
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    args = parser.parse_args()
    if args.check:
        self_check()
        return
    try:
        server = ThreadingHTTPServer((HOST, PORT), Handler)
    except OSError as exc:
        raise SystemExit("端口 %s 打不开：%s" % (PORT, exc)) from exc
    url = "http://%s:%s/" % (HOST, PORT)
    print("诊断台", url)
    print("结果目录", DIAG)
    if not args.no_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("已停止")


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    main()
