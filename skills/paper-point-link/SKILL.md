---
name: paper-point-link
description: >
  把高考卷、模考卷或新进入知识库的试卷和教材考点做成带权重的关联文件，并按学生的薄弱考点从这些卷里找题。
  试题写入题库时必须先完成这份挂靠，point_ids 从关联文件抄，两边一起改。
  用户说关联试卷、考点权重、按薄弱点出题、导入试题、新试卷进知识库，或运行 /paper-point-link 时使用。
  导入新题时作为模型工具调用（tools/paper_point_link.py），挂进 exam-knowledge-profiling 第 5 步。
---

# 试卷和教材考点关联

知识库在项目根的 `知识库/`，和 `约束.md` 同级。本技能在 `skills/paper-point-link/`。

关联文件只引用各书 `points.json` 里已有的考点 id，不新造考点。卷内答案不能当采分依据，也不能写进学生画像。本工具不判断某题该挂哪个考点——读题、定权重由模型做；脚本只抽文本、列考点、落盘、校验、找题。

**挂靠口径：按该题真正考查的采分点/设问立意，不按题干语义相似。** 禁止用 `知识库/rag/search.py` 的 BM25/hybrid 命中直接 `put_links`。`rag/suggest_points.py` 只用于查询已写入的真实关联，或按考点列出已挂题；只给题干时会拒绝语义猜测。

## 模型工具（主入口）

导入新题、补关联、按薄弱点找题，都走这个 JSON 工具，不要手敲一长串 CLI 子命令。

```bash
python tools/paper_point_link.py '{"action":"pending"}'
python skills/paper-point-link/scripts/tool.py '{"action":"stems","paper":"MK2612"}'
```

| action | 入参 | 作用 |
|---|---|---|
| `pending` | 可选 `lib`：`高考真题` / `模考` | 缺文本、缺关联、未 `reviewed` 的卷 |
| `extract` | `paper` 或 `missing=true`；可选 `lib` | 抽出 `.文本.txt` |
| `points` | 可选 `book`（如 `B2`） | 列出可挂的考点 id 与名称 |
| `stems` | `paper` | 题号与题干摘要 |
| `suggest` | `points`：考点 id 列表；可选 `top`、`lib` | 只返回可派给学生的题 |
| `put_links` | `paper`、`questions`、`status` | 写入 `.关联.json` 并 rollup |
| `import_ready` | `paper` | 入库硬闸：`ready=true` 才允许 `import_bank` |

`put_links` 的 `questions` 每项：`no`、`locator`（题干里不超过十字）、`confidence`（high/mid/low）、`links`（`point_id` / `weight` / `role`）。权重和为 1，最多 4 个考点，权重只用 1、0.7、0.5、0.4、0.3、0.2、0.1；`role` 为 `主考` 或 `兼考`。`status` 只有每题都读过才写 `reviewed`；文本太少写 `no_text` 且 `questions` 为空。校验失败时不会保持 `reviewed`。

底层实现仍是 `scripts/link_paper.py`（`pending` / `extract` / `points` / `stems` / `suggest` / `rollup`）。下面用 `TOOL` 代表 `tools/paper_point_link.py`。

## 文件

每份原卷旁边有两份同名文件：

- `.文本.txt`：从压缩包抽出的卷面，只供对照。
- `.关联.json`：题目和考点的权重。`questions[].links` 是这份文件里要写的内容。整卷的 `points` 由 rollup 重算，不要手填。

## 给一份卷做关联

1. `{"action":"pending"}` 看哪份卷还没有文本或关联。
2. `{"action":"extract","paper":"<编号>"}`。一批缺文本用 `"missing": true`。
3. `{"action":"points","book":"B2"}` 只从返回的 id 里选。
4. `{"action":"stems","paper":"<编号>"}` 先看题干；主观题和带图的题再读 `.文本.txt`。设问若考不同点，拆成 `17(1)`、`17(2)`。
5. `{"action":"put_links",…}` 写入关联。教材没有正好的点时挂最接近的，`confidence` 用 mid，并写 `gap`。图没抽出来或旧课标勉强对应时用 low。不写答案字母。2019 年以前文综卷可关联，只挂统编教材仍有的点，并带 `"curriculum":"旧课标"`。
6. `{"action":"import_ready","paper":"<编号>"}` 确认 `ready=true`。`points_fingerprint` 过期时对照新考点表改完再 `put_links`。

## 按薄弱考点找题

`{"action":"suggest","points":["B2U4S1P1","B4U2S1P3"]}`

只返回 `reviewed`、题目 `confidence` 不是 low、标题不含「解析」的结果。解析版仍要写关联，派题用原卷。主考排在兼考前面。先打开对应 `.文本.txt` 核对题号和考点，再出这一题。权重是这道题对这个点的依赖，不是试卷分值。没有结果时去 `pending` 补关联，不要凭记忆另出一套题。

## 入库硬同步（主工作流第 5 步）

`.关联.json` 是题目考点的真源。`question_bank.json` 的 `point_ids` 是从它抄出的副本。清单里的每一份原卷都要挂到 `reviewed`；答案卷和解析版也挂，题库只收原卷一遍。

有试题要进知识库时，下面做完才算导入结束。缺一步就停，不先写入题库再补挂。

1. 原卷写入 `知识库/高考真题/catalog.json` 或 `知识库/模考/catalog.json`，并跑该库的 `build_index.py`。诊断卷要进题库时，同样先收进其中一个清单。
2. 调用工具：`pending` → `extract` → `stems` / `points` → `put_links(status=reviewed)` → `import_ready`。
3. `question_index.json` 每题 `points` 与工具返回的 `point_ids` 相同。
4. `python skills/exam-knowledge-profiling/scripts/import_bank.py --project <材料目录> --paper <编号>`。该脚本会再调 `import_ready`；未通过或索引与关联不一致则拒绝写入。
5. 再 `pending`：刚导入的那一卷还在缺文本、缺关联、`no_text` 或其他非 `reviewed` 里，这次导入不算结束。

`links` 改了，同一题的 `point_ids` 一起改，并再 `put_links`。已经在题库里、原卷却还不是 `reviewed` 的题，算未同步；派题时跳过，先补挂。

## 同一学生换题

组练习卷、排除已出题目、写 `出卷记录.json`，按主流程第 6 步 `exam-knowledge-profiling` 的 `build_practice.py`。这里只负责关联和 `suggest`。
