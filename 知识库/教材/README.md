# 教材

每本书一个目录。这个目录里有两样真源：`pages/` 原图，和 `points.json` 考点。skill 和问答以这两样为准，见 [`约束.md`](../../约束.md)。

## 怎么用

1. 打开 `catalog.json` 找书。
2. 进该书目录，先看 `目录.md`（课 / 框 / 目 + 页码）。考点在同目录的 `points.json`。按页查找用 `考点索引.md`，它由脚本生成，不要手改。
3. 对照 `pages/` 原图。`text/` 和 `全文检索.md` 只供检索，OCR 有误时以原图为准。
4. 核对结论写进该书的 `核对摘记.md`。确认后的考点改 `points.json`，再运行 `知识库/build_tree.py`。不要手改 `knowledge_tree.json`。

页码规则（本套电子页）：

- `pages/001.jpg` 起为文件页。
- 教材印刷页 = 文件页 − 5（印刷第 1 页 = `006.jpg`）。

## 新增一本

1. 在本目录下建 `必修N_书名/`（或 `选必N_书名/`）。
2. 放入 `pages/`、`meta.json`、`目录.md`、`outline.json`、`points.json`。
3. 在 `catalog.json` 加一条。
4. `points.json` 里的课、框 id 必须与 `outline.json` 一致（`B1U1S1` 这种）。考点还没从原图整理完时，`status` 写 `skeleton` 或 `partial`。

## 目录

```
教材/
├── README.md
├── catalog.json
├── 必修1_中国特色社会主义/
├── 必修2_经济与社会/
├── 必修3_政治与法治/
├── 必修4_哲学与文化/
├── 选必1_当代国际政治与经济/
├── 选必2_法律与生活/
└── 选必3_逻辑与思维/
```

每本书目录内：`meta.json`、`目录.md`、`outline.json`、`points.json`、`考点索引.md`（生成）、`核对摘记.md`、`pages/`、`text/`、`全文检索.md`。
