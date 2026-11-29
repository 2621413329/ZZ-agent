# 看板数据接口 · exam-board/v1

看板的唯一数据源是 `看板/manifest.json`。页面（`看板/index.html`）在构建时把这份 JSON **内联**进 HTML，所以双击即可打开、不联网、不需要开服务——`manifest.json` 同时独立存在，留给以后的小程序 / 别的页面 / 脚本直接读。

## 目录约定

```
<根>/
├── 数据/                 ← 机器读写
│   ├── 诊断/             ← 材料目录 + _工程_*/data + docs
│   └── 学生画像/         ← students.json / exams.json / classes/<班>/...
└── 看板/                 ← 人看的导出层，可整目录拷走
    ├── index.html        ← 入口：选班级 → 选考试
    ├── manifest.json     ← 本文档描述的接口
    ├── _说明.md
    └── <班级tag>/        ← 该班所有人看产物（讲评 md、仪表盘、画像页、xlsx）
```

`看板/` 是**导出层**，每次 `build_board.py` 覆盖重建，不要在里面手改文件。真源永远在 `数据/`。

## 结构

```json
{
  "meta": {
    "schema": "exam-board/v1",
    "generated_at": "2026-11-27",
    "class_count": 1,
    "exam_count": 2,
    "source": "数据/ 下的单考画像与数据；本文件是「人看」导出层的接口"
  },
  "classes": [
    {
      "tag": "A04",
      "name": "高2024级思想政治A04班",
      "student_count": 39,
      "exams": [ { …见下… } ]
    }
  ]
}
```

`classes[]` 按 tag 升序；`exams[]` 按日期**倒序**（最新在第一个，页面默认选它）。

## 单个考试对象

| 字段 | 类型 | 说明 |
|---|---|---|
| `exam_id` | str | 如 `E2026G3-01` |
| `name` | str | 考试全称 |
| `date` | str | `YYYY-MM-DD`，缺则空串 |
| `total_score` | int | 满分 |
| `kpi` | obj | 见下表，**内部是百分数 0–100** |
| `points` | array | 考点向量 |
| `abilities` | array | 能力维度向量 |
| `questions` | array | 逐题指标 |
| `flags` | obj | 主客观失衡名单（内部指标，页面不展示） |
| `notes` | array | 数据质量说明，直接来自考试注册表 |
| `review_md` | str | 班级讲评意见全文（markdown），缺则空串 |
| `review_html` | str | 上面那份 md 预渲染后的 HTML，页面直接插入 |
| `links` | obj | 四个配套文件相对 `看板/` 的路径，缺则 `null` |

### kpi

| 字段 | 含义 |
|---|---|
| `count` | 实考人数 |
| `avg` / `max` / `min` / `median` | 总分四数 |
| `pass_rate` / `excellent_rate` | ≥60 / ≥80 的占比（%） |
| `obj_rate` / `sub_rate` | 客观 / 主观得分率（%），无分项数据时 `null` |

### points[]（考点向量）

`{id, name, full, book, unit, rate, level, score, loss, lv_count}`

- `rate`：0–1，**本场考试**该考点全班平均得分率（不是跨考累积均值）
- `level`：0 未掌握 `<0.5` / 1 薄弱 `/ 2 掌握 `≥0.8`
- `score`：该考点在本卷关联的总分值
- `loss`：`score × (1−rate)`，期望失分，用来排补漏优先级
- `lv_count`：`{"0":n,"1":n,"2":n}` 本班学生在各档的人数

### abilities[]

`{name, rate, score}` —— `name` 取试题索引里的 `ability`（识记/理解/分析/综合运用），`rate` 0–1。

### questions[]（逐题）

`{no, type, score, rate, disc, answer, ability, top_wrong, top_wrong_n, top_wrong_pct, trap, dist}`

- `type`：`单选` / `主观`
- `rate`：0–1 得分率
- `disc`：**区分度** = 高分组得分率 − 低分组得分率，各取 27%（至少 3 人）。这是内部指标，不进学生材料
- `top_wrong`：客观题错选最多的选项（主观题为 `null`）
- `dist`：客观题各错选项人数，如 `{"C":8,"D":2}`

### links

```json
{"review": "A04/班级讲评_E2026G3-01_A04.md",
 "dashboard": "A04/仪表盘_E2026G3-01_A04.html",
 "xlsx": "A04/学生知识点画像_E2026G3-01_A04.xlsx",
 "students": "A04/学生画像_A04.html"}
```

## 缺数据时怎么表现（重要）

页面完全由这份 JSON 驱动，因此**没有的数据不会假装有**：

| 情况 | 表现 |
|---|---|
| 某班某场考试没有 `students_*.json` | 该考试不出现在列表里 |
| 讲评意见没生成 | `review_md` 为空，页面显示「本场还没有班级讲评意见」+ 补跑命令 |
| 仪表盘 / xlsx / 画像页不存在 | `links` 对应项为 `null`，按钮置灰不可点 |
| 试卷索引缺 `ability` | `abilities` 为空，页面提示无能力维度数据 |

所以外部只要保证三件套齐全（`students_<考试>_<班级>.json`、`question_index.json`、`student_profile_<考试>_<班级>.json`），跑一次 `build_board.py` 就能上页面；缺的环节会明确显示缺口，不会静默出错。

## 以后要接新页面时

1. **只想换个前端**：直接读 `看板/manifest.json`，字段照本文档，不用碰 Python。
2. **想把新考试接进来**：产出三件套 → 跑 `run_diagnosis.py --project <材料目录>`，看板自动多出一个考试按钮。
3. **想手工补一场讲评**：把 md 放到材料目录、命名为 `班级讲评意见_<考试ID>_<班级tag>.md`，重跑 `build_board.py` 即可。

版本承诺：`v1` 只增字段、不改已有字段含义；真要改口径会升 `schema` 到 `v2` 并在页面同时兼容。
