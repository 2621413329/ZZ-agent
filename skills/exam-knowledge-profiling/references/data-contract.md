# 数据契约

**文件位置**（材料目录 = 老师上传三份文件的地方；工程目录 = 同级 `_工程_<名称>`）：

| 文件 | 位置 | 说明 |
|---|---|---|
| `knowledge_tree.json` | **知识库** | 跨考试唯一主版本 |
| `question_bank.json` | **知识库** | 题库 |
| `run.json` | **材料目录**根 | 本次考试配置（含 `work_dir`、`kb`） |
| `question_index.json` | **工程目录** `data/` | 本次试卷索引 |
| `students_*.json` | **工程目录** `data/` | 本次学生数据 |
| `student_profile_*.json` | **工程目录** `data/` | 计算结果 |
| `学生知识点画像_*.xlsx` | **材料目录**根 | 最终报告 |
| `班级诊断分析_*.md` | **材料目录**根 | 讲评建议 |

**JSON 是唯一事实源**；`docs/`（工程目录）与材料目录里的报告都是生成物。

---

## 〇、run.json（诊断配置）

```json
{
  "exam": {
    "id": "E2026G3-01",
    "name": "高三上期第一次阶段性考试",
    "date": "2026-10-09",
    "total_score": 100,
    "duration_min": 75,
    "objective_score": 0,
    "subjective_score": 0,
    "scope_books": [],
    "scope_note": ""
  },
  "class": {
    "name": "高2024级思想政治A04班",
    "tag": "A04",
    "teacher": "吴佳芮"
  },
  "work_dir": "../_工程_一段",
  "kb": "../../知识库"
}
```

两个路径都用**相对材料目录**的写法，整个 `诊断/` 文件夹搬走也不会断：

- `work_dir`：工程目录，缺省时按 `<材料目录父目录>/_工程_<材料目录名>` 推断，所以老配置不写也能跑。
- `kb`：知识库目录。

由 `init_diagnosis.py` 生成，一般不用手改。

---

## 一、knowledge_tree.json（知识点树）

> 位于**知识库**目录，不在材料目录或工程目录。四级结构：模块 → 课 → 框 → 考点。

```json
{
  "meta": {
    "name": "高中政治知识点树",
    "version": "0.1",
    "updated": "2026-11-15",
    "scope_note": "必修1-3 到框+考点；必修4 到框；选必1-3 到课",
    "confidence_legend": {
      "high": "教材框架型内容，把握大",
      "mid": "框题/考点名称可能有字差，意思对",
      "low": "需翻教材确认后再用"
    },
    "caution": "本树由 AI 依记忆构建，非照抄教材。所有 low 档必须核教材后方可作为评分依据。"
  },
  "books": [
    {
      "id": "B2",
      "name": "必修2 经济与社会",
      "units": [
        {
          "id": "B2U4",
          "name": "第四课 我国的个人收入分配与社会保障",
          "confidence": "high",
          "sections": [
            {
              "id": "B2U4S1",
              "name": "第一框 我国的个人收入分配",
              "confidence": "high",
              "points": [
                {
                  "id": "B2U4S1P1",
                  "name": "居民收入来源（劳动性、财产性、经营性、转移性）",
                  "confidence": "high",
                  "keywords": ["劳动报酬", "财产性收入", "转移性收入"],
                  "error_types": ["性质误判：分红当转移性收入"],
                  "questions": ["Q6", "Q10", "Q11"]
                }
              ]
            }
          ]
        }
      ]
    }
  ]
}
```

### id 命名规则

```
B2  U4  S1  P1
│   │   │   └─ 考点序号
│   │   └───── 框序号
│   └───────── 课序号
└───────────── 模块（B1-B4 必修，X1-X3 选必）
```

### 字段说明

| 字段 | 必填 | 说明 |
|---|---|---|
| `id` | ✓ | 全局唯一 |
| `name` | ✓ | 考点名称，简述到能出题的程度 |
| `confidence` | ✓ | high / mid / low，low 会进待核清单 |
| `keywords` | | 教材原文术语，用于判断学生是否答到点 |
| `error_types` | | 该考点常见错法，用于生成补练建议 |
| `teaching_role` | | 可选。`主干` / `延伸`。主干是定盘星，补弱优先；挂题少也不能在架构里消失 |
| `exam_hot` | | 可选。布尔。题库/关联高频挂靠；不等于比主干更重要 |
| `prereq` | | 可选。先修考点 id 列表 |
| `part_of` | | 可选。本点从属的上位考点 id 列表 |
| `contrast` | | 可选。易混对照考点 id 列表 |
| `questions` | | 反指：哪些题考了这个考点（用 `Q<题号>`） |
| `verify` | | 仅 low 档需要，写清要核什么 |

教学依赖边目前在必修2试点。`build_tree.py` 会校验边的目标 id 存在，并把全书边汇总到 `knowledge_tree.json` 的 `meta.edges`。

---

## 二、question_index.json（试卷索引）

```json
{
  "meta": {
    "exam_id": "E2026G3-01",
    "name": "某中学 2026-2027 上期第一次阶段性考试·高三政治",
    "date": "2026-10-09",
    "total_score": 100,
    "duration_min": 75,
    "objective_score": 48,
    "subjective_score": 52,
    "scope_books": ["B1", "B2", "B3"],
    "scope_note": "本卷未涉及必修4与选修模块",
    "source_files": { "questions": "...", "answers": "...", "detail": "..." },
    "answer_key": { "1": "A", "2": "B", "...": "..." }
  },
  "questions": [
    {
      "no": 1,
      "type": "单选",
      "score": 3,
      "answer": "A",
      "module_declared": null,
      "points": ["B1U1S1P1"],
      "ability": "理解",
      "stem_gist": "一句话概括这道题考什么",
      "trap": "干扰项错在哪"
    },
    {
      "no": 17,
      "type": "主观",
      "score": 10,
      "answer": null,
      "module_declared": "经济与社会",
      "points": ["B2U2S2P1", "B2U2S1P1"],
      "ability": "综合运用",
      "stem_gist": "...",
      "scoring_points": [
        { "point": "...", "score": 4 },
        { "point": "...", "score": 3 },
        { "point": "...", "score": 3 }
      ]
    }
  ]
}
```

### 字段说明

| 字段 | 适用 | 说明 |
|---|---|---|
| `no` | 全部 | 题号，整数 |
| `type` | 全部 | `单选` 或 `主观` |
| `score` | 全部 | 满分 |
| `answer` | 单选 | 正确答案字母 |
| `module_declared` | 全部 | 题干明说的模块，没有则 null |
| `points` | 全部 | 关联考点 id 数组 |
| `ability` | 全部 | 识记 / 理解 / 分析 / 综合运用 |
| `trap` | 单选 | 干扰项错在哪（用于讲评） |
| `scoring_points` | 主观 | 采分点数组，之和 = score |

---

## 三、students_<考试ID>_<班级>.json（原始作答）

```json
{
  "meta": {
    "exam_id": "E2026G3-01",
    "class_name": "高2024级思想政治A04班",
    "class_tag": "A04",
    "teacher": "某某",
    "student_count": 39,
    "source": "明细表文件名.xlsx",
    "extracted_at": "2026-11-15",
    "data_quality_notes": [
      "表内得分率按40人折算，明细实为39人，推测1人缺考",
      "第19题某两人分数缺失，依据分数段人数反算判定为满分"
    ]
  },
  "students": [
    {
      "name": "张三",
      "answers": { "1": "A", "2": "B", "...": "...", "16": "D" },
      "objective_score": 42,
      "subjective": { "17": 8, "18": 5, "19": 9, "20": 6, "21": 4 },
      "total": 74
    }
  ]
}
```

### 注意

- `answers` 必须包含全部选择题，缺考填 `"X"`
- `subjective` 必须包含全部主观题，找不到分数填 0 **并在 `data_quality_notes` 说明**
- `data_quality_notes` 会一路带到最终报告的 README 里，不要省略

---

## 四、student_profile_<考试ID>_<班级>.json（计算结果）

由 `analyze_students.py` 生成，**不需要手写**。

```json
{
  "meta": {
    "exam_id": "E2026G3-01",
    "class_name": "...",
    "student_count": 39,
    "algo": { "mastered": 0.8, "weak": 0.5 },
    "level_legend": { "2": "掌握", "1": "薄弱", "0": "未掌握" },
    "point_count": 23,
    "data_quality_notes": ["..."]
  },
  "profiles": [
    {
      "name": "张三",
      "total": 74,
      "objective_score": 42,
      "subjective_total": 32,
      "points": [
        {
          "point_id": "B2U4S1P1",
          "point_name": "居民收入来源",
          "book": "必修2 经济与社会",
          "unit": "第四课 ...",
          "section": "第一框 我国的个人收入分配",
          "rate": 0.667,
          "level": 1,
          "level_label": "薄弱",
          "questions": [6, 10, 11],
          "evidence_count": 3,
          "evidence_type": "客观题",
          "keywords": ["..."],
          "error_types": ["..."]
        }
      ],
      "wrong_list": [
        {
          "no": 6, "type": "单选", "score": 3, "answer": "C",
          "student_answer": "D", "got": null, "rate": 0.0,
          "points": ["B2U1S1P1"], "trap": "..."
        }
      ],
      "weak_summary": ["..."]
    }
  ]
}
```

### `evidence_type` 的作用

取值：`客观题` / `主观题` / `客观+主观`。

**这是判读的关键字段。** 证据仅来自主观题的考点，掌握度低可能是表述问题而非知识缺失。生成建议时必须区分。

---

## 五、校验

修改任何 JSON 后先跑：

```bash
python3 scripts/build_docs.py --check --project <工程目录>
```

会检查：
- 考点 id 是否重复
- `questions[].points` 里的 id 是否在知识点树中存在
- 考点 `questions` 反指的题号是否真实存在
- 汇总必修 1-4 的 low 档待核清单
