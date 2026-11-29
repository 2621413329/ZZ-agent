# 政治模考

本校收进知识库的模考、联考和押题。和高考真题分开，不进某次诊断目录。

清单真源是 `catalog.json`，原件在 `原卷/`。`index.json` 和 `索引.md` 由 `build_index.py` 生成，禁止手改。

每份原卷旁边可以有 `.文本.txt` 和 `.关联.json`。关联只引用教材 `points.json` 里已有的考点 id。卷内答案没有对照官方答案之前，不能当采分依据，也不能写进学生画像。

**原卷不整卷抄进 `question_bank.json`**，要拆成单题再入库，口径见下节。同一份卷的多个版本（如「原卷版 + 解析版」、「学校单发 + 精品解析」）只入库一次。

## 拆题入库口径（2026-11-29 起执行）

- 题目 id：`<模考编号>-Q<两位题号>`，如 `MK2612-Q16`。`source` 写「编号｜年份｜卷名」，`source_file` 写 `原卷/年份/文件名`。
- `point_ids` 只能取教材 `points.json` 里已有的考点 id；选择题按题干主旨挂，干扰项的错误知识点不挂。
- 主观题 `answer` 置 `null`（原卷详解文字不入库），采分点写进 `scoring_points`。
- 扫描件（OCR 提取）题在 `note` 标明「原卷未附答案，answer 待补」，不猜答案。
- 时政常识填空题无教材考点，`point_ids` 留空并在 `note` 说明。

```bash
python 知识库/模考/build_index.py
python .grok/skills/paper-point-link/scripts/link_paper.py pending --lib 模考
```

原卷只供本校诊断检索，不向外传。
