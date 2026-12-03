# RAG / 关联检索层

生成物目录。**考点真源**仍是各书 `points.json`；**题目考点真源**是 `reviewed` 的 `.关联.json`（题库 `point_ids` 是抄本）。

## 硬政策：挂题不靠语义

| 场景 | 正确做法 | 禁止 |
|---|---|---|
| 新题挂考点 | 读题干 + **采分点/设问立意** → `paper-point-link` `put_links` | 用题干 BM25/hybrid「猜」考点并写入关联 |
| 出练习 / 推题 | 已知薄弱 `point_id` → 只推**已真实挂靠**的题 | 按题干语义找「看起来像」的题 |
| 查某题挂了啥 | `--question-id` 查真实索引 | — |
| 概念答疑（非挂题） | 可用 `search.py --mode point` 查考点卡 | 结果不得直接 `put_links` |

依据见 `skills/exam-knowledge-profiling/references/mounting-rules.md`：挂靠看采分点落点，不看材料词面像什么。

## 怎么用

```bash
# 1) 考点卡 / 教材页 chunk（答疑、检索用）
python 知识库/rag/build_rag_chunks.py

# 2) 真实题↔点索引（挂题核对、出练习用）
python 知识库/rag/build_link_index.py

# 3) 按真实关联查询
python 知识库/rag/suggest_points.py --question-id E2026G3-01-Q05
python 知识库/rag/suggest_points.py --points B2U2S2P1,B2U2S1P1 --top 10

# 只给题干：会拒绝语义联想，并提示走 put_links
python 知识库/rag/suggest_points.py "一段题干..."
```

语义检索（仅概念查找，**不用于挂题**）：

```bash
python 知识库/rag/search.py "市场调节的局限性" --mode point --top 5
```

## 产物

| 路径 | 含义 |
|---|---|
| `chunks/*.jsonl` | 考点卡 / 教材页 / 题干文本块 |
| `links/question_to_points.jsonl` | 题 → 真实考点 |
| `links/point_to_questions.jsonl` | 考点 → 真实挂题 |
| `links/edges.jsonl` | 全部真实边 |
| `cold_points.json` | 主干但无真实挂题的冷点 |
| `eval_report.json` | 旧语义召回实验指标；**不代表挂题质量** |
| `true_link_eval.json` | **真实挂靠**评估（覆盖率、坏链、题库↔reviewed 对拍） |

```bash
python 知识库/rag/eval_true_links.py
# 题库 point_ids 相对 reviewed 漂移时：
python 知识库/rag/sync_bank_from_links.py
python 知识库/rag/build_link_index.py
python 知识库/rag/eval_true_links.py
```

生成物禁止手改。改关联后重跑 `build_link_index.py`；改考点后重跑 `build_rag_chunks.py`。
