# RAG Chunk 契约

本目录下的 JSONL / 索引都是**生成物**，禁止手改。真源仍是各书 `points.json` 与 `pages/`（见仓库根 `约束.md`）。

## 关联政策（优先读）

- **题目挂考点**：只认 `reviewed` 的 `.关联.json` / 题库 `point_ids`（见 `links/`）。依据是采分点与设问立意，不是题干语义相似。
- **chunk 语义检索**（`search.py`）：只用于概念查找、答疑辅助；**不得**把命中结果直接写成挂题关联。
- 重建真实关联：`python 知识库/rag/build_link_index.py`。

改考点或对齐表之后，在 `知识库/` 下重跑：

```bash
python rag/build_rag_chunks.py
```

## 三种检索单元

每行一条 JSON。公共字段：

| 字段 | 说明 |
|---|---|
| `chunk_id` | 稳定唯一，如 `point:B2U2S2P1`、`page:B2:023`、`question:E2026G3-01-Q01` |
| `kind` | `point` / `page` / `question` |
| `book_id` | `B1`–`B4` / `X1`–`X3`；题目可为空或取自主考点 |
| `text` | 供 BM25 / 向量检索的拼接正文 |
| `point_ids` | 本条锚定的考点 id 列表；`page` 未对齐时为空 |
| `citation` | 引用信息，生成时必须带回 |
| `meta` | 种类专有字段 |
| `aligned` | 是否允许当作采分/挂题依据。`page` 未挂上考点时为 `false` |

### 1. 考点卡 `kind=point`

- 来源：`教材/<书>/points.json`
- `citation`：`printed`、`files`（原图文件名）、`path`（points 相对路径）
- `meta`：`name`、`summary`、`keywords`、`error_types`、`teaching_role`、`exam_hot`、`topic`、`unit_id`、`section_id`、`prereq`、`part_of`、`contrast`
- `text`：名称 + 概括 + 关键词 + 错因（空格拼接）
- `aligned`：恒为 `true`（考点本身即真源条目；具体表述仍以原图为准）

### 2. 教材段 `kind=page`

- 来源：`教材/<书>/text/NNN.txt`，按文件页对齐印刷页
- `citation`：`file_page`、`printed`、`image`（`pages/NNN.jpg`）
- `point_ids`：落在该印刷页上的考点；没有则为 `[]` 且 `aligned=false`
- `text`：该页 OCR（经轻度清洗）
- **未对齐页不得单独作为采分定论**

### 3. 题卡 `kind=question`

- 来源：`question_bank.json`
- `citation`：`question_id`、`source`
- `point_ids`：题上已挂考点
- `meta`：`type`、`difficulty`、`source`
- `text`：题干 + 选项
- `aligned`：至少挂一个存在的考点时为 `true`

## 检索输出约定

检索脚本返回的每一命中应能还原为：

```json
{
  "point_ids": ["B2U2S2P1"],
  "score": 0.0,
  "chunk_id": "point:B2U2S2P1",
  "kind": "point",
  "citation": {},
  "via": "hit"
}
```

`via`：`hit`（直接命中）或 `expand`（图谱扩展）。问答与挂题只许引用返回列表里的 `point_ids` 与 `citation`。
