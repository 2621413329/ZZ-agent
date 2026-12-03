# 知识库

引擎（skill）和每次诊断都读这里，不在每次考试里复制一份。

**考点不在本目录的根上。** 每本书的考点在 `教材/<书>/points.json`，原图在同目录的 `pages/`。这两处是唯一真源，约束见上一级 [`约束.md`](../约束.md)。

## 文件

| 文件 / 目录 | 内容 | 谁维护 |
|---|---|---|
| `教材/<书>/points.json` | 该书考点。改考点只改这个文件 | 对照原图后改 |
| `教材/<书>/pages/` | 该书原图 | 不改 |
| `build_tree.py` | 把各书 `points.json` 拼成下面的索引，并写出各书 `考点索引.md` | 脚本 |
| `knowledge_tree.json` | 拼出来的索引，给现有诊断脚本读。禁止手改 | `build_tree.py` |
| `教材/<书>/考点索引.md` | 按课、框、页列出的查找表。禁止手改 | `build_tree.py` |
| `question_bank.json` | 题库：题目用 `point_ids` 挂考点，不另写知识点 | 拆题入库，见 `模考/题库入库报告.md` |
| `rag/` | 检索 chunk + **真实题↔点索引**（`links/`）。挂题禁止语义猜点 | `rag/build_rag_chunks.py`、`rag/build_link_index.py` |
| `高考真题/catalog.json` | 高考政治原卷清单。和教材分开 | 拉取脚本 |
| `高考真题/原卷/` | 原卷文件 | 不手改内容 |
| `高考真题/index.json`、`高考真题/索引.md` | 由清单生成的索引。禁止手改 | `高考真题/build_index.py` |

## 为什么单独一个目录

- **单一主版本**：以前每次考试复制一份树，改了几次就有几个版本，互相不知道谁对。现在只有一份。
- **跨考试累积**：这次补充的考点，下次考试直接可用；学生的掌握度可以跨考试叠加。
- **改一处，全部生效**：修一个错题框，历史所有诊断都能用上。

## 维护要点

### 考点

- **错题只挂 `points.json` 里的考点 id。** 七本书（2026-11-16）已按教材原页补全，`confidence` 为 `high`。必修1旧 id `B1U3S1P2` 改挂为 `B1U4S1P4`（见该书 `id_aliases`）。
- **2026-12-01 教学架构试点（七本齐）**：每点补齐课堂级 `error_types`；增加 `teaching_role`（主干/延伸）、`exam_hot`；增加 `prereq` / `part_of` / `contrast` 依赖边（汇总见 `knowledge_tree.json` 的 `meta.edges`）；打包名改为可命题判断名。已挂题的旧 id 没有改。拆点示例：B2 `B2U3S2P11`/`B2U4S2P11`；B3 `B3U5S1P5`；B4 `B4U3S3P8`/`B4U7S1P4`；X2 物权/违约/侵权若干；X3 `X3U5S3P5`/`P6`（必要/充要）。当前合计约 564 考点。
- 新增考点的 id：`书(B1–B4/X1–X3) + 课(U) + 框(S) + 考点(P)`，如 `B2U4S1P1`。课、框 id 必须已在该书 `outline.json` 里。
- 改完先拼索引，再跑校验：

```bash
python build_tree.py
```

校验：

```bash
python ../skills/exam-knowledge-profiling/scripts/check_kb.py --kb .
```

### 题库

每道题必须挂至少一个 `point_ids`，否则永远不会被推到学生面前。

现状（2026-11-30）：398 题。其中诊断题 21 题（`E2026G3-01-Qxx`），模考题 377 题（18 套，明细见 `模考/题库入库报告.md`）。抽不出正文的原卷已从高考真题和模考清单删除。

### 高考真题

原卷在 `高考真题/`，用来按年份和卷别查原题、找平行设问。它不是考点真源。约束见上一级 [`约束.md`](../约束.md)。查卷先打开 `高考真题/索引.md`。每份卷和教材考点的权重在同名 `.关联.json`，由技能 `paper-point-link` 维护。

### 题库入库时

真题整卷不要直接倒进 `question_bank.json`。拆题入库按技能 `paper-point-link` 的「入库硬同步」：该卷先有 `reviewed` 的 `.关联.json`，`point_ids` 从 `links` 抄。`source` 写年份和卷别。

## 目录

```
知识库/
├── build_tree.py
├── knowledge_tree.json   生成物，勿手改
├── question_bank.json
├── 教材/
│   ├── catalog.json
│   └── 必修1_中国特色社会主义/
│       ├── pages/        原图
│       ├── points.json   该书考点
│       └── outline.json
├── 高考真题/             原卷，不是考点真源
│   ├── catalog.json      清单真源
│   ├── 原卷/
│   ├── build_index.py
│   ├── index.json        生成物，勿手改
│   └── 索引.md           生成物，勿手改
└── README.md
```
