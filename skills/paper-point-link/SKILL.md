---
name: paper-point-link
description: >
  把高考卷或新进入知识库的试卷和教材考点做成带权重的关联文件，并按学生的薄弱考点从这些卷里找题。
  用户说关联试卷、考点权重、按薄弱点出题、新试卷进知识库，或运行 /paper-point-link 时使用。
---

# 试卷和教材考点关联

知识库在诊断目录的 `知识库/`，和 `约束.md` 同级。`scripts/link_paper.py` 从脚本位置、当前目录和环境变量 `CUOTI_PROJECT` 向上查找 `知识库/高考真题/catalog.json`。约束文件是同级的 `约束.md`。同一份技能在诊断目录的 `.grok/skills/`，WorkBuddy 从该目录的 `.codebuddy/skills/` 读到它。

关联文件只引用各书 `points.json` 里已有的考点 id，不新造考点。卷内答案不能当采分依据，也不能写进学生画像。

脚本在本技能的 `scripts/link_paper.py`。下面用 `LINK` 代表它的绝对路径，不要写成相对当前目录的 `.grok/skills/...`。

## 文件

每份原卷旁边有两份同名文件：

- `.文本.txt`：从压缩包抽出的卷面，只供对照。
- `.关联.json`：题目和考点的权重。`questions[].links` 是这份文件里要写的内容。整卷的 `points` 由 `rollup` 重算，不要手填。

## 给一份卷做关联

1. `python LINK pending` 看哪份卷还没有文本或关联。
2. `python LINK extract --paper SJ编号`。一批还没有文本的卷用 `extract --missing`。
3. 读该卷的 `.文本.txt`。用 `python LINK points --book B2` 这种命令按书列出考点 id 和名称，只从这里选 id。
4. 先看题干：`python LINK stems --paper SJ编号`。主观题和带图的题再读 `.文本.txt` 里的全文。设问如果考的不是同一个点，拆成 `17(1)`、`17(2)`。
5. 写下 `.关联.json`。每题 `links` 的权重和为 1，最多 4 个考点。权重只用 1、0.7、0.5、0.4、0.3、0.2、0.1。一题一个主考时写 1；一主一兼写 0.7 和 0.3；两题并重写两个 0.5。每个 link 写 `role`：主考或兼考。每题写 `confidence`：high、mid、low。教材里没有正好的点时，挂最接近的一个，`confidence` 用 mid，并写 `gap` 说明缺哪一类考点。图没抽出来、旧课标卷只能勉强对应时，`confidence` 用 low。不写答案字母，卷面没有官方答案。`locator` 用题干里十个字以内的短语。
6. 整卷 `status` 只有每道题都读过才写成 `reviewed`。文本 header 里写了「抽出的文字太少」，或正文主要是软件信息、幻灯片残片时，写成 `no_text`，`questions` 留空。2019 年以前的文综卷可以关联，但只挂统编教材里仍然有的点，并在文件里写 `"curriculum": "旧课标"`。
7. `python LINK rollup --paper SJ编号`。校验失败就改 `links` 再跑，不要改算出的 `points`。

`points_fingerprint` 对不上当前考点表时，这份关联过期。对照新的考点表改完再 `rollup`。

## 按薄弱考点找题

`python LINK suggest --point 考点id --point 考点id`

只把 `reviewed`、题目 `confidence` 不是 low、且标题不含「解析」的结果给学生。解析版仍要写关联，但派题用原卷。主考排在兼考前面。先打开对应 `.文本.txt` 核对题号和考点，再出这一题。权重是这道题对这个点的依赖，不是试卷分值。

没有 `reviewed` 结果时，去 `pending` 里补关联，不要凭记忆另出一套题，也不要把整卷抄进 `question_bank.json`。

## 同一学生换题

组专项练习卷、排除已出题目、写 `出卷记录.json`，按技能 `targeted-practice`。这里只负责关联和 `suggest`。
