const API = (location.hostname === "127.0.0.1" || location.hostname === "localhost")
  ? "http://127.0.0.1:8780"
  : "";

const LEVEL_NAME = {0: "未掌握", 1: "薄弱", 2: "掌握"};
const TREND_NAME = {up: "上升", down: "下降", flat: "持平", new: "新出现"};
const LINE_COLORS = ["#4c8dff", "#3dd68c", "#f5a524", "#ff6b6b", "#7c6cf0", "#36cfc9", "#ff9f7a", "#d3adf7"];
const LEVEL_COLOR = {2: "#3dd68c", 1: "#f5a524", 0: "#ff6b6b"};
const charts = {};

const {createApp, ref, computed, watch, nextTick, onMounted} = Vue;

createApp({
  setup() {
    const token = ref(sessionStorage.getItem("token") || "");
    const user = ref(null);
    const classes = ref([]);
    const classTag = ref("");
    const students = ref([]);
    const studentId = ref("");
    const board = ref(null);
    const semester = ref("all");
    const examScope = ref("all");
    const viewTab = ref("analysis");
    const papers = ref([]);
    const practiceReport = ref(null);
    const activePaperId = ref(null);
    const reportOpen = ref(false);
    const reportBusy = ref(false);
    const gradeCalling = ref(false);
    const gradeLog = ref([]);
    const activeReport = ref(null);
    const issuing = ref(false);
    const issueOpen = ref(false);
    const issueForm = ref({levels: ["0", "1"], scope: "repeat", choice_n: 10, subjective_n: 0});
    const issueWord = ref(false);
    const issueDraft = ref([]);
    const issueSummary = ref("");
    const issueNote = ref("");
    const swappingId = ref("");
    const issueLevels = [
      {id: "0", label: "未掌握"},
      {id: "1", label: "薄弱"},
      {id: "drop", label: "最近下滑"},
    ];
    const issueScopes = [
      {id: "latest", label: "最近一场"},
      {id: "semester", label: "本学期"},
      {id: "repeat", label: "反复没过关"},
    ];
    const masteryLevel = ref(null);
    const bookOpen = ref([]);
    const pointStoryOpen = ref([]);
    const questionStoryOpen = ref([]);
    const analysisOpen = ref([]);
    const rosterQuery = ref("");
    const sortKey = ref("score");
    const sortAsc = ref(true);
    const pointQuery = ref("");
    const bookFilter = ref("");
    const levelFilter = ref(null);
    const focusedExam = ref("");
    const manualPoints = ref(false);
    const selectedIds = ref([]);
    const busy = ref(false);
    const loginName = ref("");
    const loginPassword = ref("");
    const loginError = ref("");
    // 管理员左侧导航。以后加一块功能，就在这里加一项；这项里的页放在 tabs。
    const adminNav = [
      {
        id: "org",
        label: "组织",
        hint: "",
        tabs: [
          {id: "classes", label: "班级管理", note: "维护班级。点进班级后维护学生姓名和账号。"},
          {id: "teachers", label: "教师管理", note: "维护教师登录、关联班级和启用状态。"},
        ],
      },
      {
        id: "import",
        label: "学情导入",
        hint: "导入考试并挂靠考点",
        tabs: [
          {id: "intake", label: "导入", note: "选择已维护的教师和班级，上传试题、答案和小分。名称、日期和满分能从材料里读到就直接用。"},
        ],
      },
    ];
    const adminNavId = ref(adminNav[0].id);
    const adminTabId = ref(adminNav[0].tabs[0].id);
    const adminClasses = ref([]);
    const adminTeachers = ref([]);
    const classDialog = ref(false);
    const classForm = ref({tag: "", name: "", editing: false});
    const classFocus = ref(null);
    const classStudents = ref([]);
    const studentDialog = ref(false);
    const studentForm = ref({id: "", name: ""});
    const teacherDialog = ref(false);
    const teacherForm = ref({user_id: null, login_name: "", display_name: "", password: "", class_tags: [], current_tag: ""});
    const importJobs = ref([]);
    const importJob = ref(null);
    const importForm = ref({teacher_id: null, class_tags: []});
    const importFiles = ref({questions: null, answers: null, scores: null});
    const importMissingOpen = ref(false);
    const importFill = ref({name: "", date: "", total_score: ""});
    const importLogs = ref([]);
    const importLinking = ref(false);
    const importChecked = ref(false);
    // 平台外壳只负责导航。每一项的页面放在 tabs 里，加页面就在这里加一项。
    const teachNav = [
      {
        id: "study",
        label: "学情",
        tabs: [
          {id: "student", label: "学生", note: "按一位学生看成绩、考点和补弱。"},
          {id: "class", label: "班级", note: "看全班的综合平均、分数段和共性薄弱。"},
        ],
      },
    ];
    const teachNavId = ref(teachNav[0].id);
    const teachTabId = ref(teachNav[0].tabs[0].id);
    const legacyRailsClosed = sessionStorage.getItem("rails-open") === "0";
    const navOpen = ref(sessionStorage.getItem("rails-nav") ? sessionStorage.getItem("rails-nav") !== "0" : !legacyRailsClosed);
    const rosterOpen = ref(sessionStorage.getItem("rails-roster") ? sessionStorage.getItem("rails-roster") !== "0" : !legacyRailsClosed);
    const phoneQuery = window.matchMedia("(max-width: 719px)");
    const phone = ref(phoneQuery.matches);
    const phoneDetail = ref(false);
    const phoneReturn = ref("roster");
    const scopeSheet = ref("");
    const classWatch = ref("below");
    const classChartsOpen = ref(false);
    const studentChartsOpen = ref(false);
    const classBoard = ref(null);
    const classSemester = ref("all");
    const classExam = ref("all");
    const classLevelFilter = ref(null);
    const classBook = ref("");
    const classPointQuery = ref("");

    const isStudent = computed(() => user.value && user.value.role === "student");
    const isAdmin = computed(() => user.value && user.value.role === "admin");
    const isClass = computed(() => user.value && user.value.role === "class");
    const currentAdminNav = computed(() => adminNav.find((item) => item.id === adminNavId.value) || adminNav[0]);
    const currentAdminTab = computed(() => currentAdminNav.value.tabs.find((tab) => tab.id === adminTabId.value) || currentAdminNav.value.tabs[0]);
    const importTeachers = computed(() => adminTeachers.value.filter((item) => item.status === "active"));
    const importClassOptions = computed(() => {
      const teacher = importTeachers.value.find((item) => item.user_id === importForm.value.teacher_id);
      return teacher ? (teacher.classes || []) : [];
    });
    const whoText = computed(() => {
      if (!user.value) return "";
      const roleName = {admin: "管理员", teacher: "教师", class: "班级", student: "学生"}[user.value.role] || user.value.role;
      if (user.value.display_name === roleName) return roleName;
      return user.value.display_name + " · " + roleName;
    });

    const roster = computed(() => {
      const query = rosterQuery.value.trim();
      const list = students.value.filter((item) => !query || item.name.includes(query) || item.id.includes(query));
      const dir = sortAsc.value ? 1 : -1;
      return list.slice().sort((a, b) => {
        if (sortKey.value === "score") {
          const aMissing = a.latest_total == null;
          const bMissing = b.latest_total == null;
          if (aMissing !== bMissing) return aMissing ? 1 : -1;
          if (!aMissing && a.latest_total !== b.latest_total) return (a.latest_total - b.latest_total) * dir;
          return a.name.localeCompare(b.name, "zh");
        }
        const byName = a.name.localeCompare(b.name, "zh");
        if (byName) return byName * dir;
        const aMissing = a.latest_total == null;
        const bMissing = b.latest_total == null;
        if (aMissing !== bMissing) return aMissing ? 1 : -1;
        return (a.latest_total || 0) - (b.latest_total || 0);
      });
    });

    const scopeExams = computed(() => {
      const scores = board.value ? board.value.scores : [];
      if (semester.value === "all") return scores;
      return scores.filter((item) => item.semester_id === semester.value);
    });

    const shownScores = computed(() => {
      if (examScope.value === "all") return scopeExams.value;
      return scopeExams.value.filter((item) => item.exam_id === examScope.value);
    });

    function examInScope(examId) {
      return scopeExams.value.some((item) => item.exam_id === examId);
    }

    function pointExamInScope(item) {
      if (semester.value !== "all" && item.semester_id !== semester.value) return false;
      if (examScope.value !== "all" && item.exam_id !== examScope.value) return false;
      return true;
    }

    const shownPoints = computed(() => {
      const points = board.value ? board.value.points : [];
      return points.map((point) => {
        const exams = point.exams.filter(pointExamInScope);
        if (!exams.length) return null;
        const rates = exams.map((item) => item.rate).filter((value) => value != null);
        const avg = rates.length ? rates.reduce((sum, value) => sum + value, 0) / rates.length : null;
        return {
          ...point,
          exams,
          avg_rate: avg,
          tested_count: exams.length,
          level: levelFromRate(avg),
          trend: trendOf(exams),
        };
      }).filter(Boolean);
    });

    const pieSource = computed(() => {
      if (!focusedExam.value) return shownPoints.value;
      return shownPoints.value.map((point) => {
        const hit = point.exams.find((item) => examKey(item) === focusedExam.value);
        if (!hit) return null;
        return {...point, level: levelFromRate(hit.rate), avg_rate: hit.rate};
      }).filter(Boolean);
    });

    const levelCount = computed(() => {
      const count = {0: 0, 1: 0, 2: 0};
      pieSource.value.forEach((point) => {
        if (count[point.level] != null) count[point.level] += 1;
      });
      return count;
    });

    const showExamCards = computed(() => Boolean(focusedExam.value) || shownScores.value.length <= 1);
    const focusScore = computed(() => {
      if (focusedExam.value) {
        return shownScores.value.find((item) => examKey(item) === focusedExam.value) || null;
      }
      if (shownScores.value.length === 1) return shownScores.value[0];
      return null;
    });

    const gapText = computed(() => {
      const score = focusScore.value;
      if (!score || score.absent || score.total == null || score.class_avg == null) return "—";
      const gap = Math.round((score.total - score.class_avg) * 10) / 10;
      return (gap > 0 ? "+" : "") + gap;
    });
    const gapClass = computed(() => {
      if (gapText.value === "—") return "";
      return gapText.value.startsWith("+") ? "gap-up" : (Number(gapText.value) < 0 ? "gap-down" : "");
    });

    const pieTitle = computed(() => focusScore.value
      ? shortExam(focusScore.value.exam_name) + " 这一场的掌握结构"
      : "历次平均后的掌握结构");

    const headLine = computed(() => {
      const count = shownScores.value.length;
      const pointCount = shownPoints.value.length;
      return "范围内 " + count + " 次考试 · " + pointCount + " 个考点。横轴按考试先后排列。";
    });

    const activePaper = computed(() => {
      return papers.value.find((paper) => paper.id === activePaperId.value) || papers.value[0] || null;
    });

    const dialogPoints = computed(() => {
      const points = (activeReport.value && activeReport.value.points) || [];
      return points.slice().sort((a, b) => Math.abs(Number(b.delta) || 0) - Math.abs(Number(a.delta) || 0));
    });

    const practiceLine = computed(() => {
      const count = papers.value.length;
      const questions = papers.value.reduce((sum, paper) => sum + (paper.questions || []).length, 0);
      if (!count) return "还没有补弱练习。";
      const answered = papers.value.reduce((sum, paper) => sum + answeredCount(paper), 0);
      return "补弱练习 " + count + " 套，共 " + questions + " 题，已答 " + answered + " 题。";
    });

    const reportPoints = computed(() => {
      const points = (practiceReport.value && practiceReport.value.points) || [];
      return points.slice().sort((a, b) => Math.abs(Number(b.delta) || 0) - Math.abs(Number(a.delta) || 0));
    });

    const masteryPoints = computed(() => {
      const points = board.value ? board.value.points : [];
      const extra = {};
      reportPoints.value.forEach((item) => { extra[item.point_id] = item; });
      return points.slice().sort((a, b) => {
        const left = a.snapshot_level == null ? -1 : a.snapshot_level;
        const right = b.snapshot_level == null ? -1 : b.snapshot_level;
        if (left !== right) return right - left;
        const leftRate = a.snapshot_rate == null ? -1 : Number(a.snapshot_rate);
        const rightRate = b.snapshot_rate == null ? -1 : Number(b.snapshot_rate);
        if (leftRate !== rightRate) return rightRate - leftRate;
        return a.point_name.localeCompare(b.point_name, "zh");
      }).map((point) => {
        const practice = extra[point.point_id] || null;
        const series = (point.exams || []).filter((item) => item.rate != null).map((item) => ({
          label: shortExam(item.exam_name),
          rate: Number(item.rate),
        }));
        if (practice && practice.practice_rate != null) {
          series.push({label: "补弱", rate: Number(practice.practice_rate)});
        }
        return {
          ...point,
          showRate: point.snapshot_rate != null ? point.snapshot_rate : point.avg_rate,
          showLevel: point.snapshot_level != null ? point.snapshot_level : point.level,
          practice,
          series,
          story: storyOf(series, practice),
          questions: questionsOf(point.point_id),
        };
      });
    });

    const masteryBooks = computed(() => {
      const groups = new Map();
      masteryPoints.value.forEach((point) => {
        if (masteryLevel.value !== null && point.showLevel !== masteryLevel.value) return;
        const book = point.book || "未分册";
        if (!groups.has(book)) groups.set(book, []);
        groups.get(book).push(point);
      });
      return Array.from(groups, ([book, points]) => ({book, points})).sort((a, b) => {
        return bookOrder(a.book) - bookOrder(b.book) || a.book.localeCompare(b.book, "zh");
      });
    });

    const masteryCount = computed(() => {
      const count = {0: 0, 1: 0, 2: 0};
      masteryPoints.value.forEach((point) => {
        if (count[point.showLevel] != null) count[point.showLevel] += 1;
      });
      return count;
    });

    const questionStories = computed(() => {
      const list = [];
      papers.value.forEach((paper) => {
        (paper.questions || []).forEach((question) => list.push(question));
      });
      return list;
    });

    const answeredTotal = computed(() => papers.value.reduce((sum, paper) => sum + answeredCount(paper), 0));
    const questionTotal = computed(() => papers.value.reduce((sum, paper) => sum + (paper.questions || []).length, 0));

    const masteryLine = computed(() => {
      const reportLabel = practiceReport.value && practiceReport.value.semester_label;
      const last = board.value && board.value.semesters && board.value.semesters[board.value.semesters.length - 1];
      const label = reportLabel || (last && last.label) || "当前学期";
      return label + " · " + masteryPoints.value.length + " 个考点。点开一条，看它的来路和题目。";
    });

    const books = computed(() => {
      const names = new Set();
      shownPoints.value.forEach((point) => { if (point.book) names.add(point.book); });
      return Array.from(names);
    });

    const tablePoints = computed(() => {
      const query = pointQuery.value.trim();
      return shownPoints.value.filter((point) => {
        if (bookFilter.value && point.book !== bookFilter.value) return false;
        if (levelFilter.value !== null && displayLevel(point) !== levelFilter.value) return false;
        if (query && !point.point_name.includes(query) && !(point.section || "").includes(query)) return false;
        return true;
      });
    });

    const curveIds = computed(() => {
      const visible = new Set(shownPoints.value.map((point) => point.point_id));
      if (manualPoints.value) return selectedIds.value.filter((id) => visible.has(id)).slice(0, 8);
      return autoIds();
    });

    const curvePoints = computed(() => {
      const wanted = new Set(curveIds.value);
      return shownPoints.value.filter((point) => wanted.has(point.point_id));
    });

    const rateColumn = computed(() => focusedExam.value ? "本场得分率" : "平均得分率");

    function statusLabel(status) {
      return {current: "当前", replaced: "已更换"}[status] || "";
    }

    function optionRows(options) {
      if (!options || typeof options !== "object") return [];
      return Object.keys(options)
        .map((key) => ({key, text: options[key]}))
        .filter((item) => item.text);
    }

    function formatStem(text) {
      let value = String(text || "").replace(/\u00a0/g, " ").replace(/\r\n/g, "\n").trim();
      if (!value) return "";
      value = value.replace(/^(阅读材料，完成下列要求。[^\n]{0,16})\s+/, "$1\n");
      value = value.replace(/\s*(【[^】]{1,24}】)/g, "\n\n$1");
      value = value.replace(/[ \t]*([①②③④⑤⑥⑦⑧⑨⑩])/g, "\n$1");
      value = value.replace(/[ \t]*([（(]\s*[1-9]\s*[）)])/g, "\n$1");
      value = value.split("\n").map((line) => {
        const match = line.match(/^(.*[。！？；：:])\s*([^。！？；：:\n]{6,}[（(]\s*[）)][^。！？；\n]*)$/);
        if (match && match[1].trim() && match[2].trim()) return match[1].trim() + "\n" + match[2].trim();
        return line;
      }).join("\n");
      value = value.replace(/[ \t]+((?:结合材料|据此|由此可见)[^。\n]{0,120}。)/g, "\n\n$1");
      return value.replace(/\n{3,}/g, "\n\n").replace(/^\n+/, "").trim();
    }

    function formatOption(text) {
      return String(text || "").replace(/\u00a0/g, " ").replace(/\s+/g, " ").trim();
    }

    function toggleMasteryLevel(level) {
      masteryLevel.value = masteryLevel.value === level ? null : level;
    }

    function isWeakPaper(paper) {
      const title = String(paper.title || "");
      const file = String(paper.file_name || "");
      if (title.includes("专项") || file.includes("专项")) return false;
      return title.includes("补弱") || file.includes("补弱");
    }

    function isChoice(question) {
      if (question.kind === "open") return false;
      return optionRows(question.options).length > 0;
    }

    function answeredCount(paper) {
      return (paper.questions || []).filter((question) => question.chosen).length;
    }

    function letterOf(answer) {
      const text = String(answer || "").trim().toUpperCase();
      return /^[A-D]+$/.test(text) ? text : "";
    }

    function questionsOf(pointId) {
      const found = [];
      papers.value.forEach((paper) => {
        (paper.questions || []).forEach((question) => {
          const ids = (question.points || []).map((point) => point.id);
          if (ids.indexOf(pointId) >= 0) found.push(question);
        });
      });
      return found;
    }

    function storyOf(series, practice) {
      if (!series.length) return "这个考点还没有考试记录。";
      let text = series.map((item) => item.label + " " + pct(item.rate)).join(" → ") + "。";
      if (!practice) return text + "补弱练习还没有计入。";
      text += "补弱练习答对 " + practice.practice_hit + "/" + practice.practice_total + " 题";
      if (practice.before != null && practice.after != null) {
        text += "，学期掌握从 " + pct(practice.before) + " 到 " + pct(practice.after);
      } else if (practice.after != null) {
        text += "，这次新计入学期掌握 " + pct(practice.after);
      }
      return text + "。";
    }

    function pageLabel(point) {
      const pages = Array.from(new Set((point.pages || []).map(Number).filter((page) => Number.isFinite(page)))).sort((a, b) => a - b);
      if (!pages.length) return "";
      const ranges = [];
      let start = pages[0];
      let prev = pages[0];
      for (let index = 1; index <= pages.length; index += 1) {
        const page = pages[index];
        if (page === prev + 1) {
          prev = page;
          continue;
        }
        ranges.push(start === prev ? String(start) : start + "–" + prev);
        start = page;
        prev = page;
      }
      return "教材第 " + ranges.join("、") + " 页";
    }

    function questionTitle(question) {
      const mark = question.chosen ? (question.correct ? "答对" : "答错") : "未作答";
      return "第 " + question.question_no + " 题 · " + mark;
    }

    function questionStory(question) {
      const names = (question.points || []).map((point) => point.name).filter(Boolean).join("、");
      let text = "来自" + (question.source_paper || "题库") + "。";
      if (names) text += "考查" + names + "。";
      if (!question.chosen) return text + "还没有作答。";
      const letter = letterOf(question.chosen);
      if (!practiceReport.value) {
        return text + (letter ? "已选择 " + letter + "。全部做完后再分析。" : "已写下作答。全部做完后再对照参考答案。");
      }
      if (letter && question.answer) {
        return text + "选择了 " + letter + "，正确答案是 " + letterOf(question.answer) + "。" + (question.correct ? "这道题答对了。" : "这道题没有答对。");
      }
      return text + "作答已写入学期分析。";
    }

    function sparkDots(series) {
      const width = 160;
      const height = 46;
      const pad = 6;
      return series.map((item, index) => {
        const x = series.length === 1 ? width / 2 : pad + (width - pad * 2) * index / (series.length - 1);
        const rate = Math.min(1, Math.max(0, Number(item.rate) || 0));
        const y = pad + (height - pad * 2) * (1 - rate);
        return {x, y};
      });
    }

    function sparkLine(series) {
      return sparkDots(series).map((dot) => dot.x.toFixed(1) + "," + dot.y.toFixed(1)).join(" ");
    }

    function deltaText(point) {
      if (point.delta == null) return "新计入 " + pct(point.after);
      const value = Math.round(Number(point.delta) * 1000) / 10;
      return (value > 0 ? "+" : "") + value + "%";
    }

    function deltaClass(point) {
      if (point.delta == null || Number(point.delta) > 0) return "up";
      if (Number(point.delta) < 0) return "down";
      return "";
    }

    function meterStyle(rate, level) {
      const width = Math.max(4, Math.min(100, Math.round(Number(rate) * 100)));
      const color = level == null ? "rgba(142,160,187,.85)" : (LEVEL_COLOR[level] || "rgba(142,160,187,.85)");
      return {"--w": width + "%", background: color};
    }

    function bookOrder(name) {
      const text = String(name || "");
      const match = text.match(/(必修|选必)\s*(\d+)/);
      if (!match) return text ? 80 : 99;
      return (match[1] === "选必" ? 40 : 0) + Number(match[2]);
    }

    function roundNo(paper) {
      const ordered = papers.value.slice().sort((a, b) => a.id - b.id);
      return ordered.findIndex((item) => item.id === paper.id) + 1;
    }

    function latestStamp(paper) {
      const items = (paper && paper.submissions) || [];
      return items.length ? String(items[0].submitted_at || "") : "";
    }

    function canDeletePaper(paper) {
      if (!paper || (paper.submissions || []).length) return false;
      return answeredCount(paper) === 0;
    }

    function canViewReport(paper) {
      if (!paperLocked(paper)) return false;
      const report = paper.submissions && paper.submissions[0] && paper.submissions[0].report;
      return !!report;
    }

    function paperLocked(paper) {
      if (!paper) return false;
      const submitted = latestStamp(paper);
      if (!submitted) return false;
      const questions = paper.questions || [];
      return questions.length > 0 && questions.every((question) => {
        if (question.touched) return false;
        return question.answered_at && String(question.answered_at) <= submitted;
      });
    }

    function hasSubjectiveAnswer(paper) {
      return (paper.questions || []).some((question) => !isChoice(question) && String(question.draft || question.chosen || "").trim());
    }

    function canSubmit(paper) {
      if (!paper || paperLocked(paper)) return false;
      const questions = paper.questions || [];
      return questions.length > 0 && questions.every((question) => !isChoice(question) || question.chosen);
    }

    function paperStatus(paper) {
      const times = (paper.submissions || []).length;
      if (paperLocked(paper)) return "已交 " + times + " 次";
      if (times) return "重新作答中";
      return "作答中 " + answeredCount(paper) + "/" + (paper.questions || []).length;
    }

    function selectPaper(paper) {
      activePaperId.value = paper.id;
    }

    function mapPapers(list) {
      return (list || []).filter(isWeakPaper).map((paper) => ({
        ...paper,
        submissions: paper.submissions || [],
        questions: (paper.questions || []).map((question) => ({
          ...question,
          draft: question.kind === "open" ? (question.chosen || "") : "",
        })),
      }));
    }

    async function reloadPractice(preferId) {
      const practice = await api("/api/students/" + encodeURIComponent(studentId.value) + "/practice");
      papers.value = mapPapers(practice.papers);
      const wanted = preferId || activePaperId.value;
      if (papers.value.some((paper) => paper.id === wanted)) activePaperId.value = wanted;
      else activePaperId.value = papers.value.length ? papers.value[0].id : null;
      practiceReport.value = practice.report || null;
    }

    function openReport(report) {
      activeReport.value = report;
      reportBusy.value = false;
      reportOpen.value = true;
    }

    function narrativeParts(report) {
      const text = (report && (report.narrative || report.summary)) || "";
      return String(text).split(/\n{2,}/).map((item) => item.trim()).filter(Boolean);
    }

    async function resetPractice(paper) {
      if (!paper) return;
      try {
        await api(
          "/api/students/" + encodeURIComponent(studentId.value) + "/practice/" + paper.id + "/reset",
          {method: "POST"},
        );
        await reloadPractice(paper.id);
      } catch (error) {
        ElementPlus.ElMessage.error(error.message);
      }
    }

    async function stashQuestion(paper, question) {
      const text = (question.draft || "").trim();
      if (!text) {
        ElementPlus.ElMessage.warning("请先写下这道题的作答");
        return;
      }
      const saved = await answerQuestion(paper, question, text);
      if (saved) ElementPlus.ElMessage.success("已暂存");
    }

    async function submitWritten(paper, question) {
      if (!paper || paperLocked(paper) || reportBusy.value) return;
      const text = (question.draft || "").trim();
      if (text !== String(question.chosen || "").trim()) {
        const saved = await answerQuestion(paper, question, text);
        if (!saved) return;
      }
      if (!canSubmit(paper)) {
        ElementPlus.ElMessage.warning("还有题目没有作答");
        return;
      }
      await finishPractice(paper);
    }

    function pushGradeLog(line) {
      const text = String(line || "").trim();
      if (!text) return;
      gradeLog.value = gradeLog.value.concat([text]);
    }

    async function finishPractice(paper) {
      if (!canSubmit(paper)) return;
      const calling = hasSubjectiveAnswer(paper);
      reportOpen.value = true;
      reportBusy.value = true;
      gradeCalling.value = calling;
      gradeLog.value = calling ? ["正在调用 AI 分析主观题的作答记录，请稍后"] : ["主观题没有作答，正在生成结果。"];
      activeReport.value = null;
      try {
        const report = await readFinish(paper.id);
        activeReport.value = report;
        practiceReport.value = report;
        board.value = await api("/api/students/" + encodeURIComponent(studentId.value) + "/board");
        await reloadPractice(paper.id);
        reportOpen.value = true;
      } catch (error) {
        reportOpen.value = false;
        ElementPlus.ElMessage.error(error.message);
      } finally {
        reportBusy.value = false;
        gradeCalling.value = false;
      }
    }

    async function readFinish(paperId) {
      const headers = {};
      if (token.value) headers.Authorization = "Bearer " + token.value;
      const response = await fetch(
        API + "/api/students/" + encodeURIComponent(studentId.value) + "/practice/" + paperId + "/finish",
        {method: "POST", headers},
      );
      if (response.status === 401) {
        token.value = "";
        sessionStorage.removeItem("token");
        user.value = null;
        const data = await response.json().catch(() => ({}));
        throw new Error(data.detail || "登录已失效");
      }
      const type = response.headers.get("content-type") || "";
      if (!type.includes("ndjson")) {
        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
          const detail = data.detail;
          throw new Error(typeof detail === "string" ? detail : "请求没有成功");
        }
        return data.report;
      }
      if (!response.body) throw new Error("这次提交没有返回结果");
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let report = null;
      while (true) {
        const chunk = await reader.read();
        if (chunk.done) break;
        buffer += decoder.decode(chunk.value, {stream: true});
        const lines = buffer.split("\n");
        buffer = lines.pop();
        for (const line of lines) {
          if (!line.trim()) continue;
          const event = JSON.parse(line);
          if (event.type === "log") pushGradeLog(event.text);
          if (event.type === "error") throw new Error(event.text || "提交没有成功");
          if (event.type === "report") report = event.report;
        }
      }
      if (buffer.trim()) {
        const event = JSON.parse(buffer);
        if (event.type === "log") pushGradeLog(event.text);
        if (event.type === "error") throw new Error(event.text || "提交没有成功");
        if (event.type === "report") report = event.report;
      }
      if (!report) throw new Error("没有拿到这次报告");
      return report;
    }

    async function deletePractice(paper) {
      if (!paper) return;
      try {
        await ElementPlus.ElMessageBox.confirm(
          "第 " + roundNo(paper) + " 次还没有作答。删除后这套题取消，这些题记为没出过，下次可以再出。",
          "删除这套练习",
          {confirmButtonText: "删除", cancelButtonText: "取消", type: "warning"},
        );
      } catch (error) {
        return;
      }
      try {
        await api(
          "/api/students/" + encodeURIComponent(studentId.value) + "/practice/" + paper.id + "/delete",
          {method: "POST"},
        );
        if (activeReport.value && activeReport.value.paper_id === paper.id) {
          reportOpen.value = false;
          activeReport.value = null;
        }
        await reloadPractice();
        ElementPlus.ElMessage.success("这套练习已删除，题目可以再出");
      } catch (error) {
        ElementPlus.ElMessage.error(error.message);
      }
    }

    function issuePayload() {
      issueForm.value.choice_n = Math.max(0, Math.min(30, Number(issueForm.value.choice_n) || 0));
      issueForm.value.subjective_n = Math.max(0, Math.min(8, Number(issueForm.value.subjective_n) || 0));
      return issueForm.value;
    }

    function clearIssueDraft() {
      issueDraft.value = [];
      issueSummary.value = "";
      issueNote.value = "";
    }

    function setIssue(key, id) {
      if (issueForm.value[key] === id) return;
      issueForm.value[key] = id;
      clearIssueDraft();
    }

    function toggleIssueLevel(id) {
      const levels = issueForm.value.levels.slice();
      const index = levels.indexOf(id);
      if (index >= 0) levels.splice(index, 1);
      else levels.push(id);
      issueForm.value.levels = levels;
      clearIssueDraft();
    }

    function openIssue() {
      if (issuing.value) return;
      issueDraft.value = [];
      issueSummary.value = "";
      issueNote.value = "";
      issueOpen.value = true;
    }

    async function buildIssueDraft() {
      if (issuing.value) return;
      const payload = issuePayload();
      if (!payload.levels.length) {
        ElementPlus.ElMessage.error("请至少选一个掌握档位");
        return;
      }
      if (!payload.choice_n && !payload.subjective_n) {
        ElementPlus.ElMessage.error("请至少出一道题");
        return;
      }
      issuing.value = true;
      try {
        const result = await api(
          "/api/students/" + encodeURIComponent(studentId.value) + "/practice/draft",
          {method: "POST", body: payload},
        );
        issueDraft.value = result.questions || [];
        issueSummary.value = result.summary || "";
        issueNote.value = result.note || "";
      } catch (error) {
        ElementPlus.ElMessage.error(error.message);
      } finally {
        issuing.value = false;
      }
    }

    async function swapDraft(question) {
      if (swappingId.value) return;
      swappingId.value = question.bank_id;
      try {
        const result = await api(
          "/api/students/" + encodeURIComponent(studentId.value) + "/practice/swap",
          {
            method: "POST",
            body: {
              ...issuePayload(),
              bank_id: question.bank_id,
              keep: issueDraft.value.map((item) => item.bank_id),
            },
          },
        );
        const next = result.question;
        const index = issueDraft.value.findIndex((item) => item.bank_id === question.bank_id);
        if (index >= 0 && next) issueDraft.value.splice(index, 1, next);
      } catch (error) {
        ElementPlus.ElMessage.error(error.message);
      } finally {
        swappingId.value = "";
      }
    }

    async function downloadIssueDoc() {
      const headers = {"Content-Type": "application/json"};
      if (token.value) headers.Authorization = "Bearer " + token.value;
      const response = await fetch(
        API + "/api/students/" + encodeURIComponent(studentId.value) + "/practice/docx",
        {
          method: "POST",
          headers,
          body: JSON.stringify({bank_ids: issueDraft.value.map((item) => item.bank_id)}),
        },
      );
      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        const detail = data.detail;
        throw new Error(typeof detail === "string" ? detail : "Word 没有生成");
      }
      const blob = await response.blob();
      const header = response.headers.get("Content-Disposition") || "";
      const matched = header.match(/filename\*=UTF-8''([^;]+)/i);
      const filename = matched ? decodeURIComponent(matched[1]) : "补弱练习.zip";
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    }

    async function confirmIssue() {
      if (issuing.value || !issueDraft.value.length) return;
      issuing.value = true;
      try {
        const result = await api(
          "/api/students/" + encodeURIComponent(studentId.value) + "/practice/issue",
          {method: "POST", body: {bank_ids: issueDraft.value.map((item) => item.bank_id)}},
        );
        if (issueWord.value) {
          try {
            await downloadIssueDoc();
          } catch (error) {
            ElementPlus.ElMessage.error("题目已经发给学生，Word 没有下载成功：" + error.message);
          }
        }
        issueOpen.value = false;
        await reloadPractice(result.paper_id);
        viewTab.value = "practice";
      } catch (error) {
        ElementPlus.ElMessage.error(error.message);
      } finally {
        issuing.value = false;
      }
    }

    async function answerQuestion(paper, question, choice) {
      if (paperLocked(paper) || question.busy) return;
      question.busy = true;
      try {
        const result = await api(
          "/api/students/" + encodeURIComponent(studentId.value) + "/practice/" + question.id + "/answer",
          {method: "POST", body: {choice}},
        );
        question.chosen = result.chosen != null ? result.chosen : choice;
        question.touched = true;
        if (!isChoice(question)) question.draft = question.chosen;
        return true;
      } catch (error) {
        ElementPlus.ElMessage.error(error.message);
        return false;
      } finally {
        question.busy = false;
      }
    }

    function setSort(key) {
      if (sortKey.value === key) sortAsc.value = !sortAsc.value;
      else {
        sortKey.value = key;
        sortAsc.value = true;
      }
    }

    function sortTitle(key) {
      const ascending = sortKey.value === key ? sortAsc.value : true;
      if (key === "score") return ascending ? "正序：分数从低到高。再点一次改为倒序" : "倒序：分数从高到低。再点一次改为正序";
      return ascending ? "正序：姓名从前往后。再点一次改为倒序" : "倒序：姓名从后往前。再点一次改为正序";
    }

    function examKey(item) {
      return item.semester_id + "|" + item.exam_id;
    }

    function levelFromRate(rate) {
      if (rate == null) return null;
      if (rate >= 0.8) return 2;
      if (rate >= 0.5) return 1;
      return 0;
    }

    function examOptionLabel(item) {
      const label = shortExam(item.exam_name);
      const clash = scopeExams.value.filter((other) => shortExam(other.exam_name) === label).length > 1;
      if (!clash) return label;
      const date = item.exam_date ? String(item.exam_date).slice(5) : "";
      return date ? label + " " + date : item.exam_name;
    }

    function shortExam(name) {
      if (!name) return "";
      if (name.includes("零诊")) return "零诊";
      if (name.includes("蓉城")) return "蓉城联考";
      if (name.includes("第一次阶段性")) return "一段";
      if (name.includes("第二次阶段性")) return "二段";
      return name.length > 8 ? name.slice(0, 8) : name;
    }

    function trendOf(exams) {
      if (exams.length <= 1) return exams.length ? "new" : "";
      const last = exams[exams.length - 1].rate;
      const prev = exams.slice(0, -1).map((item) => item.rate).filter((value) => value != null);
      if (last == null || !prev.length) return "";
      const avg = prev.reduce((sum, value) => sum + value, 0) / prev.length;
      if (Math.abs(last - avg) < 0.005) return "flat";
      return last > avg ? "up" : "down";
    }

    function levelName(level) {
      return LEVEL_NAME[level] || "—";
    }
    function levelType(level) {
      return {2: "success", 1: "warning", 0: "danger"}[level] || "info";
    }
    function trendName(trend) {
      return TREND_NAME[trend] || "—";
    }
    function unit(value, suffix) {
      if (value == null || value === "") return "—";
      return String(value) + suffix;
    }

    function pct(value) {
      if (value == null || Number.isNaN(Number(value))) return "—";
      return Math.round(Number(value) * 1000) / 10 + "%";
    }
    function displayRate(point) {
      if (!focusedExam.value) return point.avg_rate;
      const hit = point.exams.find((item) => examKey(item) === focusedExam.value);
      return hit ? hit.rate : null;
    }
    function displayLevel(point) {
      if (!focusedExam.value) return point.level;
      const hit = point.exams.find((item) => examKey(item) === focusedExam.value);
      return hit ? levelFromRate(hit.rate) : point.level;
    }

    function autoIds() {
      let pool = shownPoints.value.slice();
      if (levelFilter.value !== null) pool = pool.filter((point) => displayLevel(point) === levelFilter.value);
      pool.sort((a, b) => (a.avg_rate ?? 1) - (b.avg_rate ?? 1));
      const repeated = pool.filter((point) => point.tested_count >= 2);
      const picked = (repeated.length ? repeated : pool).slice(0, 5);
      return picked.map((point) => point.point_id);
    }

    async function api(path, options) {
      const headers = {"Content-Type": "application/json"};
      if (token.value) headers.Authorization = "Bearer " + token.value;
      const response = await fetch(API + path, {
        method: (options && options.method) || "GET",
        headers,
        body: options && options.body ? JSON.stringify(options.body) : undefined,
      });
      const data = await response.json().catch(() => ({}));
      if (response.status === 401) {
        token.value = "";
        sessionStorage.removeItem("token");
        user.value = null;
        throw new Error(data.detail || "登录已失效");
      }
      if (!response.ok) {
        const detail = data.detail;
        throw new Error(typeof detail === "string" ? detail : "请求没有成功");
      }
      return data;
    }

    function readRoute() {
      const query = new URLSearchParams(location.hash.replace(/^#/, ""));
      return {
        student: query.get("student") || "",
        semester: query.get("semester") || "all",
        exam: query.get("exam") || "all",
        view: query.get("view") || "",
      };
    }

    function writeRoute() {
      const query = new URLSearchParams();
      const teacherPhone = phone.value && user.value && user.value.role !== "student" && user.value.role !== "admin";
      if (teacherPhone) {
        if (teachTabId.value === "class") query.set("view", "class");
        else if (phoneDetail.value) query.set("view", "student");
        else query.set("view", "roster");
      } else if (teachTabId.value === "class") {
        query.set("view", "class");
      }
      const hideStudent = teacherPhone && teachTabId.value === "student" && !phoneDetail.value;
      if (studentId.value && !hideStudent) query.set("student", studentId.value);
      if (semester.value && semester.value !== "all") query.set("semester", semester.value);
      if (examScope.value && examScope.value !== "all") query.set("exam", examScope.value);
      const next = query.toString();
      const current = location.hash.replace(/^#/, "");
      if (current !== next) history.replaceState(null, "", next ? "#" + next : location.pathname + location.search);
    }

    async function login() {
      loginError.value = "";
      busy.value = true;
      try {
        const result = await api("/api/login", {
          method: "POST",
          body: {login_name: loginName.value.trim(), password: loginPassword.value},
        });
        token.value = result.token;
        sessionStorage.setItem("token", token.value);
        loginPassword.value = "";
        await enter();
      } catch (error) {
        loginError.value = error.message;
      } finally {
        busy.value = false;
      }
    }

    async function logout() {
      try { await api("/api/logout", {method: "POST"}); } catch (error) { /* 会话已结束 */ }
      token.value = "";
      sessionStorage.removeItem("token");
      user.value = null;
      board.value = null;
      disposeCharts();
    }

    async function enter() {
      user.value = await api("/api/me");
      if (user.value.role === "admin") {
        await loadMaintain();
        if (location.hash) history.replaceState(null, "", location.pathname + location.search);
        return;
      }
      classes.value = await api("/api/my-classes");
      classTag.value = user.value.class_tag || (classes.value[0] && classes.value[0].class_tag) || "";
      const route = readRoute();
      semester.value = route.semester || "all";
      examScope.value = route.exam || "all";
      if (user.value.role !== "student") {
        if (route.view === "class") teachTabId.value = "class";
        else if (phone.value && route.view === "roster") {
          teachTabId.value = "student";
          phoneDetail.value = false;
        } else if (phone.value && (route.view === "student" || route.student)) {
          teachTabId.value = "student";
          phoneDetail.value = true;
          phoneReturn.value = "roster";
        } else if (phone.value) teachTabId.value = "class";
      }
      await loadClass(route.student);
    }

    async function onClass(next) {
      if (user.value.role === "teacher" && next !== user.value.class_tag) {
        try {
          user.value = await api("/api/switch-class", {method: "POST", body: {class_tag: next}});
        } catch (error) {
          ElementPlus.ElMessage.error(error.message);
          classTag.value = user.value.class_tag;
          return;
        }
      }
      semester.value = "all";
      examScope.value = "all";
      classSemester.value = "all";
      classExam.value = "all";
      classBoard.value = null;
      await loadClass("");
    }

    async function loadMaintain() {
      const [classRows, teacherRows] = await Promise.all([
        api("/api/admin/classes"),
        api("/api/admin/teachers"),
      ]);
      adminClasses.value = classRows;
      adminTeachers.value = teacherRows;
      importJobs.value = await api("/api/admin/imports");
    }

    function openAdminNav(id) {
      const item = adminNav.find((row) => row.id === id);
      if (!item) return;
      adminNavId.value = item.id;
      if (!item.tabs.some((tab) => tab.id === adminTabId.value)) {
        adminTabId.value = item.tabs[0].id;
      }
    }

    function openAdminTab(id) {
      adminTabId.value = id;
      if (id !== "classes") closeClassStudents();
    }

    function classNameOf(tag) {
      const found = adminClasses.value.find((item) => item.tag === tag);
      return found ? found.name : tag;
    }

    function teacherClassText(row) {
      const names = (row.classes || []).map((item) => item.class_name + (item.is_current ? "（当前）" : ""));
      return names.length ? names.join("、") : "未关联";
    }

    function openClass(item) {
      classForm.value = item
        ? {tag: item.tag, name: item.name, editing: true}
        : {tag: "", name: "", editing: false};
      classDialog.value = true;
    }

    async function openClassStudents(item) {
      classFocus.value = {tag: item.tag, name: item.name};
      classStudents.value = [];
      busy.value = true;
      try {
        await loadClassStudents();
      } catch (error) {
        classFocus.value = null;
        ElementPlus.ElMessage.error(error.message);
      } finally {
        busy.value = false;
      }
    }

    function closeClassStudents() {
      classFocus.value = null;
      classStudents.value = [];
    }

    async function loadClassStudents() {
      if (!classFocus.value) return;
      classStudents.value = await api("/api/admin/classes/" + encodeURIComponent(classFocus.value.tag) + "/students");
    }

    function openStudentForm(item) {
      studentForm.value = item
        ? {id: item.id, name: item.name}
        : {id: "", name: ""};
      studentDialog.value = true;
    }

    async function saveStudent() {
      const form = studentForm.value;
      const name = String(form.name || "").trim();
      if (!name) {
        ElementPlus.ElMessage.warning("请填写学生姓名");
        return;
      }
      if (!classFocus.value) return;
      busy.value = true;
      try {
        if (form.id) {
          await api("/api/students/" + encodeURIComponent(form.id), {method: "PATCH", body: {name}});
          ElementPlus.ElMessage.success("学生姓名已保存");
        } else {
          const created = await api("/api/admin/classes/" + encodeURIComponent(classFocus.value.tag) + "/students", {
            method: "POST",
            body: {name},
          });
          ElementPlus.ElMessage.success("已添加 " + created.name + "，账号和密码都是 " + created.login);
        }
        studentDialog.value = false;
        await loadClassStudents();
        await loadMaintain();
      } catch (error) {
        ElementPlus.ElMessage.error(error.message);
      } finally {
        busy.value = false;
      }
    }

    async function setStudentStatus(item, next) {
      const title = next === "disabled" ? "停用 " + item.name : "启用 " + item.name;
      const text = next === "disabled" ? "停用后这个学生不能登录，也不再出现在新的点名里。" : "启用后这个学生可以登录。";
      try {
        await ElementPlus.ElMessageBox.confirm(text, title, {
          type: "warning",
          confirmButtonText: next === "disabled" ? "停用" : "启用",
          cancelButtonText: "取消",
        });
      } catch (error) {
        return;
      }
      busy.value = true;
      try {
        if (item.user_id) {
          await api("/api/admin/users/" + item.user_id + "/status", {
            method: "POST",
            body: {status: next},
          });
        }
        await api("/api/students/" + encodeURIComponent(item.id), {
          method: "PATCH",
          body: {active: next === "active"},
        });
        await loadClassStudents();
        await loadMaintain();
        ElementPlus.ElMessage.success(next === "disabled" ? "学生已停用" : "学生已启用");
      } catch (error) {
        ElementPlus.ElMessage.error(error.message);
      } finally {
        busy.value = false;
      }
    }

    async function saveClass() {
      const form = classForm.value;
      if (!form.tag.trim() || !form.name.trim()) {
        ElementPlus.ElMessage.warning("请填写班级代号和名称");
        return;
      }
      busy.value = true;
      try {
        await api("/api/admin/classes", {method: "POST", body: {tag: form.tag.trim(), name: form.name.trim()}});
        classDialog.value = false;
        await loadMaintain();
        classes.value = await api("/api/my-classes");
        ElementPlus.ElMessage.success("班级已保存");
      } catch (error) {
        ElementPlus.ElMessage.error(error.message);
      } finally {
        busy.value = false;
      }
    }

    function openTeacher(item) {
      if (item) {
        const tags = (item.classes || []).map((row) => row.class_tag);
        const current = (item.classes || []).find((row) => row.is_current);
        teacherForm.value = {
          user_id: item.user_id,
          login_name: item.login_name,
          display_name: item.display_name,
          password: "",
          class_tags: tags,
          current_tag: current ? current.class_tag : (tags[0] || ""),
        };
      } else {
        teacherForm.value = {user_id: null, login_name: "", display_name: "", password: "", class_tags: [], current_tag: ""};
      }
      teacherDialog.value = true;
    }

    async function saveTeacher() {
      const form = teacherForm.value;
      if (!form.user_id && !form.login_name.trim()) {
        ElementPlus.ElMessage.warning("请填写教师账号");
        return;
      }
      if (!form.display_name.trim()) {
        ElementPlus.ElMessage.warning("请填写教师姓名");
        return;
      }
      if (!form.user_id && form.password.length < 8) {
        ElementPlus.ElMessage.warning("密码至少 8 位");
        return;
      }
      if (form.password && form.password.length < 8) {
        ElementPlus.ElMessage.warning("密码至少 8 位");
        return;
      }
      if (!form.class_tags.length || form.class_tags.indexOf(form.current_tag) < 0) {
        ElementPlus.ElMessage.warning("请选择关联班级和当前班");
        return;
      }
      busy.value = true;
      try {
        const body = {
          login_name: form.login_name.trim(),
          display_name: form.display_name.trim(),
          password: form.password,
          class_tags: form.class_tags,
          current_tag: form.current_tag,
        };
        const path = form.user_id ? "/api/admin/teachers/" + form.user_id : "/api/admin/teachers";
        await api(path, {method: "POST", body});
        teacherDialog.value = false;
        await loadMaintain();
        ElementPlus.ElMessage.success("教师账号已保存");
      } catch (error) {
        ElementPlus.ElMessage.error(error.message);
      } finally {
        busy.value = false;
      }
    }

    async function setAccountStatus(item, next) {
      const login = item.login_name || item.tag;
      const title = next === "disabled" ? "停用 " + login : "启用 " + login;
      const text = next === "disabled" ? "停用后这个账号不能登录。" : "启用后这个账号可以登录。";
      try {
        await ElementPlus.ElMessageBox.confirm(text, title, {
          type: "warning",
          confirmButtonText: next === "disabled" ? "停用" : "启用",
          cancelButtonText: "取消",
        });
      } catch (error) {
        return;
      }
      busy.value = true;
      try {
        await api("/api/admin/users/" + item.user_id + "/status", {method: "POST", body: {status: next}});
        await loadMaintain();
        ElementPlus.ElMessage.success(next === "disabled" ? "账号已停用" : "账号已启用");
      } catch (error) {
        ElementPlus.ElMessage.error(error.message);
      } finally {
        busy.value = false;
      }
    }

    function importStatus(status) {
      return {
        draft: "待读取",
        read: "待挂靠",
        need_fill: "待补录",
        linking: "挂靠中",
        linked: "待确认",
        pushed: "已上线",
      }[status] || status || "";
    }

    function onImportTeacher() {
      const allowed = new Set(importClassOptions.value.map((item) => item.class_tag));
      importForm.value.class_tags = importForm.value.class_tags.filter((tag) => allowed.has(tag));
    }

    function onImportFile(kind, event) {
      const file = event.target.files && event.target.files[0];
      importFiles.value = {...importFiles.value, [kind]: file || null};
    }

    function showImportJob(job) {
      importJob.value = job;
      importLogs.value = (job && job.logs) || [];
      importChecked.value = false;
      const missing = (job && job.missing) || [];
      if (missing.length) {
        const extracted = job.extracted || {};
        importFill.value = {
          name: extracted.name || "",
          date: extracted.date || "",
          total_score: extracted.total_score || "",
        };
        importMissingOpen.value = true;
      }
    }

    async function openImport(id) {
      busy.value = true;
      try {
        showImportJob(await api("/api/admin/imports/" + id));
        importMissingOpen.value = false;
      } catch (error) {
        ElementPlus.ElMessage.error(error.message);
      } finally {
        busy.value = false;
      }
    }

    function closeImport() {
      importJob.value = null;
      importLogs.value = [];
      importChecked.value = false;
      importMissingOpen.value = false;
    }

    function openImportFill() {
      const extracted = (importJob.value && importJob.value.extracted) || {};
      importFill.value = {
        name: extracted.name || "",
        date: extracted.date || "",
        total_score: extracted.total_score || "",
      };
      importMissingOpen.value = true;
    }

    async function uploadImportFiles(id) {
      const body = new FormData();
      if (importFiles.value.questions) body.append("questions", importFiles.value.questions);
      if (importFiles.value.answers) body.append("answers", importFiles.value.answers);
      if (importFiles.value.scores) body.append("scores", importFiles.value.scores);
      const headers = {};
      if (token.value) headers.Authorization = "Bearer " + token.value;
      const response = await fetch(API + "/api/admin/imports/" + id + "/files", {method: "POST", headers, body});
      const data = await response.json().catch(() => ({}));
      if (response.status === 401) {
        token.value = "";
        sessionStorage.removeItem("token");
        user.value = null;
        throw new Error(data.detail || "登录已失效");
      }
      if (!response.ok) {
        const detail = data.detail;
        throw new Error(typeof detail === "string" ? detail : "材料没有上传成功");
      }
      return data;
    }

    async function startImport() {
      if (!importForm.value.teacher_id || !importForm.value.class_tags.length) {
        ElementPlus.ElMessage.warning("请选择教师和班级");
        return;
      }
      if (!importFiles.value.questions || !importFiles.value.scores) {
        ElementPlus.ElMessage.warning("请上传试题和小分");
        return;
      }
      busy.value = true;
      try {
        const created = await api("/api/admin/imports", {
          method: "POST",
          body: {teacher_id: importForm.value.teacher_id, class_tags: importForm.value.class_tags},
        });
        await uploadImportFiles(created.id);
        showImportJob(await api("/api/admin/imports/" + created.id + "/read", {method: "POST"}));
        importJobs.value = await api("/api/admin/imports");
      } catch (error) {
        ElementPlus.ElMessage.error(error.message);
      } finally {
        busy.value = false;
      }
    }

    async function saveImportFill() {
      if (!importJob.value) return;
      const fill = importFill.value;
      const body = {};
      if (String(fill.name || "").trim()) body.name = String(fill.name).trim();
      if (fill.date) body.date = fill.date;
      if (fill.total_score !== "" && fill.total_score != null) body.total_score = Number(fill.total_score);
      busy.value = true;
      try {
        showImportJob(await api("/api/admin/imports/" + importJob.value.id + "/fill", {method: "POST", body}));
        const missing = importJob.value.missing || [];
        importMissingOpen.value = missing.includes("name") || missing.includes("date") || missing.includes("total_score");
        if (!importMissingOpen.value) ElementPlus.ElMessage.success("已保存");
        importJobs.value = await api("/api/admin/imports");
      } catch (error) {
        ElementPlus.ElMessage.error(error.message);
      } finally {
        busy.value = false;
      }
    }

    function pushImportLog(line) {
      const text = String(line || "").trim();
      if (!text) return;
      importLogs.value = importLogs.value.concat([text]);
      nextTick(() => {
        const box = document.querySelector(".import-log");
        if (box) box.scrollTop = box.scrollHeight;
      });
    }

    async function readImportStream(path) {
      const headers = {};
      if (token.value) headers.Authorization = "Bearer " + token.value;
      const response = await fetch(API + path, {method: "POST", headers});
      if (response.status === 401) {
        token.value = "";
        sessionStorage.removeItem("token");
        user.value = null;
        const data = await response.json().catch(() => ({}));
        throw new Error(data.detail || "登录已失效");
      }
      const type = response.headers.get("content-type") || "";
      if (!type.includes("ndjson")) {
        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
          const detail = data.detail;
          throw new Error(typeof detail === "string" ? detail : "挂靠没有开始");
        }
        return data;
      }
      if (!response.body) throw new Error("挂靠没有返回过程");
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let job = null;
      const take = (line) => {
        if (!line.trim()) return;
        const event = JSON.parse(line);
        if (event.type === "log") pushImportLog(event.text);
        if (event.type === "error") throw new Error(event.text || "挂靠没有完成");
        if (event.type === "job") job = event.job;
      };
      while (true) {
        const chunk = await reader.read();
        if (chunk.done) break;
        buffer += decoder.decode(chunk.value, {stream: true});
        const lines = buffer.split("\n");
        buffer = lines.pop();
        for (const line of lines) take(line);
      }
      if (buffer.trim()) take(buffer);
      if (job) {
        importJob.value = job;
        importLogs.value = job.logs || importLogs.value;
      }
      return job;
    }

    async function linkImport(no) {
      if (!importJob.value || importLinking.value) return;
      importLinking.value = true;
      importChecked.value = false;
      pushImportLog(no ? "重新挂靠第 " + no + " 题" : "开始挂靠");
      try {
        const path = "/api/admin/imports/" + importJob.value.id + "/link" + (no ? "?no=" + no : "");
        await readImportStream(path);
        importJobs.value = await api("/api/admin/imports");
      } catch (error) {
        ElementPlus.ElMessage.error(error.message);
      } finally {
        importLinking.value = false;
      }
    }

    async function pushImport() {
      if (!importJob.value || !importChecked.value) return;
      const preview = importJob.value.preview || {};
      const names = (preview.classes || []).map((item) => item.name).join("、");
      try {
        await ElementPlus.ElMessageBox.confirm(
          "将写入 " + names + "，学期 " + (preview.semester_label || "") + "，考试 " + (preview.exam_id || "") + "。",
          "确认推送",
          {type: "warning", confirmButtonText: "推送", cancelButtonText: "取消"},
        );
      } catch (error) {
        return;
      }
      busy.value = true;
      try {
        importJob.value = await api("/api/admin/imports/" + importJob.value.id + "/push", {method: "POST"});
        importLogs.value = importJob.value.logs || importLogs.value;
        importChecked.value = false;
        importJobs.value = await api("/api/admin/imports");
        ElementPlus.ElMessage.success("已推送到学生正在看的学期");
      } catch (error) {
        ElementPlus.ElMessage.error(error.message);
      } finally {
        busy.value = false;
      }
    }

    async function loadClass(preferId) {
      if (isAdmin.value || !classTag.value) return;
      busy.value = true;
      try {
        if (isStudent.value) {
          students.value = [];
          await openStudent(user.value.student_id, true);
          return;
        }
        students.value = await api("/api/classes/" + classTag.value + "/students");
        await loadClassBoard();
        const exists = students.value.some((item) => item.id === preferId);
        const first = roster.value[0];
        const nextId = exists ? preferId : (first && first.id);
        if (nextId) await openStudent(nextId, true);
        else board.value = null;
        await nextTick();
        if (teachTabId.value === "class") renderClassCharts();
      } catch (error) {
        ElementPlus.ElMessage.error(error.message);
      } finally {
        busy.value = false;
      }
    }

    async function openStudent(id, keepSemester) {
      studentId.value = id;
      viewTab.value = "analysis";
      papers.value = [];
      practiceReport.value = null;
      if (!keepSemester) {
        semester.value = "all";
        examScope.value = "all";
      }
      focusedExam.value = "";
      levelFilter.value = null;
      manualPoints.value = false;
      selectedIds.value = [];
      bookFilter.value = "";
      pointQuery.value = "";
      busy.value = true;
      try {
        const [nextBoard, practice] = await Promise.all([
          api("/api/students/" + encodeURIComponent(id) + "/board"),
          api("/api/students/" + encodeURIComponent(id) + "/practice").catch(() => ({papers: []})),
        ]);
        board.value = nextBoard;
        papers.value = mapPapers(practice.papers);
        activePaperId.value = papers.value.length ? papers.value[0].id : null;
        masteryLevel.value = null;
        reportOpen.value = false;
        practiceReport.value = practice.report || null;
        const known = (board.value.semesters || []).some((item) => item.id === semester.value);
        if (!known) semester.value = "all";
        if (examScope.value !== "all" && !examInScope(examScope.value)) examScope.value = "all";
        writeRoute();
        await nextTick();
        renderCharts();
      } catch (error) {
        ElementPlus.ElMessage.error(error.message);
      } finally {
        busy.value = false;
      }
    }

    function toggleExam(key) {
      focusedExam.value = focusedExam.value === key ? "" : key;
    }

    function toggleLevel(level) {
      levelFilter.value = levelFilter.value === level ? null : level;
      if (!manualPoints.value) selectedIds.value = [];
    }

    function togglePoint(row) {
      const ids = curveIds.value.slice();
      const index = ids.indexOf(row.point_id);
      if (index >= 0) ids.splice(index, 1);
      else if (ids.length >= 8) {
        ElementPlus.ElMessage.warning("曲线最多同时看 8 个考点");
        return;
      } else ids.push(row.point_id);
      manualPoints.value = true;
      selectedIds.value = ids;
    }

    function removePoint(point) {
      manualPoints.value = true;
      selectedIds.value = curveIds.value.filter((id) => id !== point.point_id);
    }

    function resetPoints() {
      manualPoints.value = false;
      selectedIds.value = [];
    }

    function rowClass({row}) {
      return curveIds.value.indexOf(row.point_id) >= 0 ? "is-picked" : "";
    }

    function axisTooltip() {
      return {
        trigger: "axis",
        backgroundColor: "#162238",
        borderColor: "rgba(186,208,240,.16)",
        textStyle: {color: "#e8eef8"},
      };
    }

    function resizeCharts() {
      Object.values(charts).forEach((chart) => {
        const el = chart.getDom && chart.getDom();
        if (el && el.isConnected) chart.resize();
      });
    }

    function categoryAxisLabel() {
      if (!phone.value) return {color: "#8ea0bb", interval: 0};
      return {color: "#8ea0bb", interval: 0, rotate: 28, fontSize: 10, hideOverlap: true};
    }

    function renderCharts() {
      if (phone.value && !studentChartsOpen.value) return;
      renderScore();
      renderPie();
      renderPoints();
      resizeCharts();
    }

    function renderScore() {
      const chart = ensureChart("score-chart", (params) => {
        const score = shownScores.value[params.dataIndex];
        if (score) toggleExam(examKey(score));
      });
      if (!chart) return;
      const scores = shownScores.value;
      chart.setOption({
        backgroundColor: "transparent",
        color: ["#4c8dff", "#f5a524"],
        tooltip: {
          ...axisTooltip(),
          formatter(params) {
            const score = scores[params[0].dataIndex];
            if (!score) return "";
            if (score.absent) return score.exam_name + "<br>缺考";
            return shortExam(score.exam_name) + "　" + score.exam_name
              + "<br>总分 " + unit(score.total, "分")
              + "　班级均分 " + unit(score.class_avg, "分")
              + "<br>客观 " + unit(score.objective_score, "分") + "　主观 " + unit(score.subjective_score, "分")
              + "<br>名次 " + unit(score.rank, "名");
          },
        },
        legend: {textStyle: {color: "#8ea0bb"}, top: 0},
        grid: {left: 48, right: 18, top: 36, bottom: 28},
        xAxis: {
          type: "category",
          data: scores.map((item) => shortExam(item.exam_name)),
          axisLabel: categoryAxisLabel(),
          axisLine: {lineStyle: {color: "rgba(186,208,240,.2)"}},
        },
        yAxis: {
          type: "value",
          name: "分",
          nameTextStyle: {color: "#8ea0bb"},
          axisLabel: {color: "#8ea0bb"},
          splitLine: {lineStyle: {color: "rgba(186,208,240,.08)"}},
        },
        series: [
          {
            name: "总分",
            type: "line",
            smooth: true,
            connectNulls: true,
            symbolSize: 9,
            data: scores.map((item) => item.absent ? null : item.total),
          },
          {
            name: "班级均分",
            type: "line",
            smooth: true,
            connectNulls: true,
            symbolSize: 7,
            lineStyle: {type: "dashed"},
            data: scores.map((item) => item.class_avg),
          },
        ],
      }, true);
    }

    function renderPie() {
      const chart = ensureChart("pie-chart", (params) => {
        if (params.data && params.data.level != null) toggleLevel(params.data.level);
      });
      if (!chart) return;
      const data = [2, 1, 0].map((level) => ({
        name: LEVEL_NAME[level],
        value: levelCount.value[level],
        level,
        itemStyle: {color: LEVEL_COLOR[level], opacity: levelFilter.value === null || levelFilter.value === level ? 1 : 0.35},
      }));
      const total = data.reduce((sum, item) => sum + item.value, 0);
      chart.setOption({
        backgroundColor: "transparent",
        tooltip: {
          trigger: "item",
          backgroundColor: "#162238",
          borderColor: "rgba(186,208,240,.16)",
          textStyle: {color: "#e8eef8"},
          formatter: (item) => item.name + " " + item.value + "个",
        },
        title: {
          text: "{n|" + total + "}{u|个}",
          subtext: "考点",
          left: "center",
          top: "38%",
          textStyle: {
            rich: {
              n: {color: "#e8eef8", fontSize: 28, fontWeight: 600, fontFamily: "inherit"},
              u: {color: "#8ea0bb", fontSize: 13, padding: [8, 0, 0, 2]},
            },
          },
          subtextStyle: {color: "#8ea0bb", fontSize: 12},
        },
        series: [{
          type: "pie",
          radius: ["52%", "74%"],
          center: ["50%", "48%"],
          label: {color: "#c5d2e6", formatter: "{b} {c}个"},
          data,
        }],
      }, true);
    }

    function renderPoints() {
      const chart = ensureChart("point-chart", (params) => {
        const score = shownScores.value[params.dataIndex];
        if (score) toggleExam(examKey(score));
      });
      if (!chart) return;
      const scores = shownScores.value;
      const keys = scores.map(examKey);
      const selectedKey = focusedExam.value;
      chart.setOption({
        backgroundColor: "transparent",
        color: LINE_COLORS,
        tooltip: {
          ...axisTooltip(),
          valueFormatter: (value) => value == null ? "—" : value + "%",
        },
        legend: {type: "scroll", textStyle: {color: "#8ea0bb"}, top: 0},
        grid: {left: 48, right: 24, top: 42, bottom: 28},
        xAxis: {
          type: "category",
          data: scores.map((item) => shortExam(item.exam_name)),
          axisLabel: categoryAxisLabel(),
          axisLine: {lineStyle: {color: "rgba(186,208,240,.2)"}},
        },
        yAxis: {
          type: "value",
          min: 0,
          max: 100,
          axisLabel: {color: "#8ea0bb", formatter: "{value}%"},
          splitLine: {lineStyle: {color: "rgba(186,208,240,.08)"}},
        },
        series: curvePoints.value.map((point, index) => {
          const byKey = {};
          point.exams.forEach((item) => { byKey[examKey(item)] = item.rate; });
          const series = {
            name: point.point_name,
            type: "line",
            smooth: true,
            symbolSize: 8,
            connectNulls: true,
            data: keys.map((key) => byKey[key] == null ? null : Math.round(byKey[key] * 1000) / 10),
          };
          if (index === 0) {
            const marks = [
              {yAxis: 80, label: {formatter: "80%", color: "#3dd68c"}, lineStyle: {color: "#3dd68c", type: "dashed"}},
              {yAxis: 50, label: {formatter: "50%", color: "#f5a524"}, lineStyle: {color: "#f5a524", type: "dashed"}},
            ];
            const focusIndex = scores.findIndex((item) => examKey(item) === selectedKey);
            if (focusIndex >= 0) {
              marks.push({xAxis: focusIndex, label: {formatter: shortExam(scores[focusIndex].exam_name), color: "#e8eef8"}, lineStyle: {color: "#4c8dff"}});
            }
            series.markLine = {silent: true, symbol: "none", data: marks};
          }
          return series;
        }),
      }, true);
    }

    function ensureChart(id, onClick) {
      const el = document.getElementById(id);
      if (!el || el.clientWidth === 0) return null;
      if (charts[id] && charts[id].getDom() !== el) {
        charts[id].dispose();
        delete charts[id];
      }
      if (!charts[id]) {
        charts[id] = echarts.init(el);
        if (onClick) charts[id].on("click", onClick);
      }
      return charts[id];
    }

    function disposeCharts() {
      Object.keys(charts).forEach((id) => {
        charts[id].dispose();
        delete charts[id];
      });
    }

    function round1(value) {
      if (value == null || Number.isNaN(Number(value))) return null;
      return Math.round(Number(value) * 10) / 10;
    }

    function bookRank(name) {
      const text = name || "";
      const order = [
        [/选择性必修\s*1|选必1/, 4],
        [/选择性必修\s*2|选必2/, 5],
        [/选择性必修\s*3|选必3/, 6],
        [/必修1/, 0],
        [/必修2/, 1],
        [/必修3/, 2],
        [/必修4/, 3],
      ];
      const hit = order.find(([pattern]) => pattern.test(text));
      return hit ? hit[1] : 99;
    }

    function meanOf(values) {
      const nums = values.filter((value) => value != null && !Number.isNaN(Number(value))).map(Number);
      if (!nums.length) return null;
      return nums.reduce((sum, value) => sum + value, 0) / nums.length;
    }

    const currentTeachNav = computed(() => teachNav.find((item) => item.id === teachNavId.value) || teachNav[0]);
    const currentTeachTab = computed(() => currentTeachNav.value.tabs.find((tab) => tab.id === teachTabId.value) || currentTeachNav.value.tabs[0]);

    const classScopeText = computed(() => {
      const data = classBoard.value;
      const sem = !data || classSemester.value === "all"
        ? "全部考试"
        : ((data.semesters || []).find((item) => item.id === classSemester.value) || {}).label || "学期";
      const examRow = data && classExam.value !== "all"
        ? (data.scope_exams || []).find((item) => item.key === classExam.value)
        : null;
      const exam = examRow ? shortExam(examRow.exam_name) : "全部场次";
      return sem + " · " + exam;
    });

    const studentScopeText = computed(() => {
      const data = board.value;
      const sem = !data || semester.value === "all"
        ? "全部考试"
        : ((data.semesters || []).find((item) => item.id === semester.value) || {}).label || "学期";
      const examRow = examScope.value === "all" ? null : scopeExams.value.find((item) => item.exam_id === examScope.value);
      const exam = examRow ? examOptionLabel(examRow) : "全部场次";
      return sem + " · " + exam;
    });

    const watchTabs = computed(() => {
      const data = classBoard.value || {};
      return [
        {id: "below", label: "低于均分", count: (data.below || []).length},
        {id: "drop", label: "下滑", count: (data.drop || []).length},
        {id: "subjective", label: "主观拖分", count: (data.subjective || []).length},
        {id: "absent", label: "缺考", count: (data.absent || []).length},
      ];
    });

    const classTablePoints = computed(() => {
      const query = classPointQuery.value.trim();
      const points = classBoard.value ? classBoard.value.points : [];
      return points.filter((point) => {
        if (classLevelFilter.value !== null && point.level !== classLevelFilter.value) return false;
        if (classBook.value && point.book !== classBook.value) return false;
        if (query && !point.point_name.includes(query)) return false;
        return true;
      });
    });

    async function loadClassBoard() {
      if (!classTag.value || isStudent.value) return;
      const params = new URLSearchParams();
      if (classSemester.value && classSemester.value !== "all") params.set("semester", classSemester.value);
      if (classExam.value && classExam.value !== "all") params.set("exam", classExam.value);
      const query = params.toString();
      classBoard.value = await api("/api/classes/" + encodeURIComponent(classTag.value) + "/board" + (query ? "?" + query : ""));
    }

    function toggleDrawer(openRef, key) {
      openRef.value = !openRef.value;
      sessionStorage.setItem(key, openRef.value ? "1" : "0");
      window.setTimeout(resizeCharts, 260);
    }

    function toggleNav() {
      toggleDrawer(navOpen, "rails-nav");
    }

    function toggleRoster() {
      toggleDrawer(rosterOpen, "rails-roster");
    }

    function openTeachNav(id) {
      const item = teachNav.find((row) => row.id === id);
      if (!item) return;
      teachNavId.value = item.id;
      if (!item.tabs.some((tab) => tab.id === teachTabId.value)) openTeachTab(item.tabs[0].id);
    }

    async function openTeachTab(id) {
      teachTabId.value = id;
      writeRoute();
      await nextTick();
      if (id === "class") renderClassCharts();
      else renderCharts();
    }

    function openPhoneTab(id) {
      if (id === "student") phoneDetail.value = false;
      return openTeachTab(id);
    }

    function openRosterStudent(id) {
      if (phone.value && !isStudent.value) {
        phoneDetail.value = true;
        phoneReturn.value = "roster";
      }
      return openStudent(id);
    }

    async function phoneBack() {
      phoneDetail.value = false;
      if (phoneReturn.value === "class") {
        teachTabId.value = "class";
        writeRoute();
        await nextTick();
        if (classChartsOpen.value) renderClassCharts();
        return;
      }
      writeRoute();
    }

    function paintCharts(render) {
      requestAnimationFrame(() => {
        render();
        requestAnimationFrame(() => resizeCharts());
      });
    }

    async function toggleClassCharts() {
      classChartsOpen.value = !classChartsOpen.value;
      if (!classChartsOpen.value) return;
      await nextTick();
      paintCharts(renderClassCharts);
    }

    async function toggleStudentCharts() {
      studentChartsOpen.value = !studentChartsOpen.value;
      if (!studentChartsOpen.value) return;
      await nextTick();
      paintCharts(renderCharts);
    }

    function onPhoneChange(event) {
      phone.value = event.matches;
      nextTick(() => {
        if (!phone.value) {
          if (teachTabId.value === "class") renderClassCharts();
          else if (board.value) renderCharts();
        }
        resizeCharts();
      });
    }

    function toggleClassLevel(level) {
      classLevelFilter.value = classLevelFilter.value === level ? null : level;
    }

    async function openClassStudent(id) {
      if (phone.value) {
        phoneDetail.value = true;
        phoneReturn.value = "class";
      }
      teachTabId.value = "student";
      semester.value = classSemester.value;
      examScope.value = classExam.value === "all" ? "all" : classExam.value.split("|").pop();
      writeRoute();
      await openStudent(id, true);
    }

    function renderClassCharts() {
      if (phone.value && !classChartsOpen.value) return;
      renderClassScore();
      renderClassBands();
      renderClassBooks();
      renderClassPie();
      resizeCharts();
    }

    function renderClassScore() {
      const chart = ensureChart("class-score-chart");
      if (!chart) return;
      const exams = classBoard.value ? classBoard.value.chart : [];
      const selected = classExam.value;
      chart.setOption({
        backgroundColor: "transparent",
        color: ["#4c8dff", "#7c6cf0", "#f5a524"],
        tooltip: {...axisTooltip(), valueFormatter: (value) => value == null ? "—" : value + "分"},
        legend: {textStyle: {color: "#8ea0bb"}, top: 0},
        grid: {left: 48, right: 18, top: 36, bottom: 28},
        xAxis: {
          type: "category",
          data: exams.map((item) => item.short),
          axisLabel: categoryAxisLabel(),
          axisLine: {lineStyle: {color: "rgba(186,208,240,.2)"}},
        },
        yAxis: {
          type: "value",
          name: "分",
          nameTextStyle: {color: "#8ea0bb"},
          axisLabel: {color: "#8ea0bb"},
          splitLine: {lineStyle: {color: "rgba(186,208,240,.08)"}},
        },
        series: [
          {name: "总分均分", type: "line", smooth: true, connectNulls: true, symbolSize: 9, data: exams.map((item) => item.avg_total)},
          {name: "客观均分", type: "line", smooth: true, connectNulls: true, symbolSize: 7, data: exams.map((item) => item.avg_objective)},
          {name: "主观均分", type: "line", smooth: true, connectNulls: true, symbolSize: 7, lineStyle: {type: "dashed"}, data: exams.map((item) => item.avg_subjective)},
        ].map((series, index) => {
          if (index !== 0 || selected === "all") return series;
          const focus = exams.findIndex((item) => item.key === selected);
          if (focus < 0) return series;
          series.markLine = {
            silent: true,
            symbol: "none",
            data: [{xAxis: focus, label: {formatter: exams[focus].short, color: "#e8eef8"}, lineStyle: {color: "#4c8dff"}}],
          };
          return series;
        }),
      }, true);
    }

    function renderClassBands() {
      const chart = ensureChart("class-band-chart");
      if (!chart) return;
      const bands = classBoard.value ? classBoard.value.bands : [];
      chart.setOption({
        backgroundColor: "transparent",
        tooltip: {...axisTooltip(), valueFormatter: (value) => value + "人"},
        grid: {left: 48, right: 18, top: 24, bottom: 28},
        xAxis: {
          type: "category",
          data: bands.map((item) => item.name),
          axisLabel: {color: "#8ea0bb"},
          axisLine: {lineStyle: {color: "rgba(186,208,240,.2)"}},
        },
        yAxis: {
          type: "value",
          minInterval: 1,
          name: "人",
          nameTextStyle: {color: "#8ea0bb"},
          axisLabel: {color: "#8ea0bb"},
          splitLine: {lineStyle: {color: "rgba(186,208,240,.08)"}},
        },
        series: [{
          type: "bar",
          barMaxWidth: 42,
          data: bands.map((item) => ({value: item.value, itemStyle: {color: item.color}})),
        }],
      }, true);
    }

    function renderClassBooks() {
      const chart = ensureChart("class-book-chart");
      if (!chart) return;
      const books = classBoard.value ? classBoard.value.books : [];
      chart.setOption({
        backgroundColor: "transparent",
        tooltip: {...axisTooltip(), valueFormatter: (value) => value == null ? "—" : value + "%"},
        grid: phone.value ? {left: 8, right: 12, top: 12, bottom: 24, containLabel: true} : {left: 132, right: 24, top: 16, bottom: 28},
        xAxis: {
          type: "value",
          min: 0,
          max: 100,
          axisLabel: {color: "#8ea0bb", formatter: "{value}%"},
          splitLine: {lineStyle: {color: "rgba(186,208,240,.08)"}},
        },
        yAxis: {
          type: "category",
          data: books.map((item) => item.book),
          inverse: true,
          axisLabel: {color: "#c5d2e6", width: phone.value ? 72 : 120, overflow: "truncate", fontSize: phone.value ? 10 : 12},
          axisLine: {lineStyle: {color: "rgba(186,208,240,.2)"}},
        },
        series: [{
          type: "bar",
          barMaxWidth: 18,
          data: books.map((item) => ({
            value: item.avg_rate == null ? null : Math.round(item.avg_rate * 1000) / 10,
            itemStyle: {color: LEVEL_COLOR[levelFromRate(item.avg_rate)] || "#4c8dff"},
          })),
          markLine: {
            silent: true,
            symbol: "none",
            data: [
              {xAxis: 80, lineStyle: {color: "#3dd68c", type: "dashed"}},
              {xAxis: 50, lineStyle: {color: "#f5a524", type: "dashed"}},
            ],
          },
        }],
      }, true);
    }

    function renderClassPie() {
      const chart = ensureChart("class-pie-chart", (params) => {
        if (params.data && params.data.level != null) toggleClassLevel(params.data.level);
      });
      if (!chart) return;
      const data = [2, 1, 0].map((level) => ({
        name: LEVEL_NAME[level],
        value: classBoard.value && classBoard.value.levels ? classBoard.value.levels[level] || 0 : 0,
        level,
        itemStyle: {color: LEVEL_COLOR[level], opacity: classLevelFilter.value === null || classLevelFilter.value === level ? 1 : 0.35},
      }));
      const total = data.reduce((sum, item) => sum + item.value, 0);
      chart.setOption({
        backgroundColor: "transparent",
        tooltip: {
          trigger: "item",
          backgroundColor: "#162238",
          borderColor: "rgba(186,208,240,.16)",
          textStyle: {color: "#e8eef8"},
          formatter: (item) => item.name + " " + item.value + "个考点",
        },
        title: {
          text: "{n|" + total + "}{u|个}",
          subtext: "考点",
          left: "center",
          top: "38%",
          textStyle: {
            rich: {
              n: {color: "#e8eef8", fontSize: 28, fontWeight: 600, fontFamily: "inherit"},
              u: {color: "#8ea0bb", fontSize: 13, padding: [8, 0, 0, 2]},
            },
          },
          subtextStyle: {color: "#8ea0bb", fontSize: 12},
        },
        series: [{
          type: "pie",
          radius: ["52%", "74%"],
          center: ["50%", "48%"],
          label: {color: "#c5d2e6", formatter: "{b} {c}个"},
          data,
        }],
      }, true);
    }

    const seenBooks = new Set();
    watch(masteryBooks, (groups) => {
      groups.forEach((group) => {
        if (seenBooks.has(group.book)) return;
        seenBooks.add(group.book);
        bookOpen.value = bookOpen.value.concat(group.book);
      });
    }, {immediate: true});

    watch(viewTab, async (tab) => {
      if (tab !== "analysis" || !board.value) return;
      await nextTick();
      renderCharts();
    });

    watch([classSemester, classExam], async () => {
      if (isStudent.value || !classTag.value) return;
      if (classExam.value !== "all" && classSemester.value !== "all" && !classExam.value.startsWith(classSemester.value + "|")) {
        classExam.value = "all";
        return;
      }
      try {
        await loadClassBoard();
        await nextTick();
        if (teachTabId.value === "class") renderClassCharts();
      } catch (error) {
        ElementPlus.ElMessage.error(error.message);
      }
    });

    watch(classLevelFilter, async () => {
      if (teachTabId.value !== "class") return;
      await nextTick();
      renderClassPie();
    });

    watch([semester, examScope, levelFilter, focusedExam, selectedIds, manualPoints], async () => {
      if (!board.value) return;
      if (examScope.value !== "all" && !examInScope(examScope.value)) {
        examScope.value = "all";
        return;
      }
      if (focusedExam.value && !shownScores.value.some((item) => examKey(item) === focusedExam.value)) {
        focusedExam.value = "";
        return;
      }
      writeRoute();
      await nextTick();
      renderCharts();
    });

    onMounted(() => {
      window.addEventListener("resize", () => resizeCharts());
      if (phoneQuery.addEventListener) phoneQuery.addEventListener("change", onPhoneChange);
      if (token.value) {
        busy.value = true;
        enter().catch((error) => {
          loginError.value = error.message;
          token.value = "";
          sessionStorage.removeItem("token");
        }).finally(() => { busy.value = false; });
      }
    });

    return {
      user, classes, classTag, studentId, board, semester, examScope, scopeExams, examOptionLabel, rosterQuery, sortKey, sortAsc, setSort, sortTitle,
      viewTab, papers, activePaper, practiceLine, practiceReport, reportPoints, dialogPoints, masteryPoints, masteryBooks, masteryCount, masteryLine,
      activePaperId, reportOpen, reportBusy, gradeCalling, gradeLog, activeReport, issuing, masteryLevel, bookOpen,
      roundNo, paperStatus, paperLocked, canSubmit, selectPaper, narrativeParts,
      resetPractice, finishPractice, stashQuestion, submitWritten, openIssue, buildIssueDraft, swapDraft, confirmIssue, deletePractice, openReport, canViewReport, canDeletePaper, formatStem, formatOption, toggleMasteryLevel,
      issueOpen, issueForm, issueWord, issueDraft, issueSummary, issueNote, swappingId, issueLevels, issueScopes, setIssue, toggleIssueLevel, clearIssueDraft,
      questionStories, answeredTotal, questionTotal, pointStoryOpen, questionStoryOpen, analysisOpen, pageLabel,
      statusLabel, optionRows, isChoice, answeredCount, letterOf, questionTitle, questionStory,
      sparkLine, sparkDots, deltaText, deltaClass, meterStyle, answerQuestion,
      pointQuery, bookFilter, levelFilter, focusedExam, manualPoints, busy, loginName, loginPassword,
      loginError, isStudent, isAdmin, isClass, whoText, roster, levelCount, showExamCards, focusScore, gapText, gapClass, pieTitle, shortExam,
      headLine, books, tablePoints, curvePoints, curveIds, rateColumn,
      login, logout, onClass, openStudent, toggleLevel, togglePoint, removePoint, resetPoints, rowClass,
      adminNav, adminNavId, adminTabId, currentAdminNav, currentAdminTab, adminClasses, adminTeachers, classDialog, classForm, teacherDialog, teacherForm,
      classFocus, classStudents, studentDialog, studentForm,
      openAdminNav, openAdminTab, openClass, saveClass, openClassStudents, closeClassStudents, openStudentForm, saveStudent, setStudentStatus,
      openTeacher, saveTeacher, setAccountStatus,
      teacherClassText, classNameOf,
      importJobs, importJob, importForm, importFiles, importMissingOpen, importFill, importLogs, importLinking, importChecked,
      teachNav, teachNavId, teachTabId, currentTeachNav, currentTeachTab, openTeachNav, openTeachTab, openClassStudent,
      navOpen, rosterOpen, toggleNav, toggleRoster,
      phone, phoneDetail, phoneReturn, scopeSheet, classWatch, classChartsOpen, studentChartsOpen, watchTabs,
      classScopeText, studentScopeText, openPhoneTab, openRosterStudent, phoneBack, toggleClassCharts, toggleStudentCharts,
      classBoard, classSemester, classExam, classLevelFilter, classBook, classPointQuery,
      classTablePoints, toggleClassLevel,
      importTeachers, importClassOptions, importStatus, onImportTeacher, onImportFile, openImport, closeImport, openImportFill,
      startImport, saveImportFill, linkImport, pushImport,
      levelName, levelType, trendName, pct, unit, displayRate, displayLevel,
    };
  },
}).use(ElementPlus, {locale: window.ElementPlusLocaleZhCn}).mount("#app");
