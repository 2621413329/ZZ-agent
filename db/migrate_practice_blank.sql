-- 主观题可以留空提交。空白不记为未完成，选择题仍要作答。

CREATE OR REPLACE FUNCTION app_submit_practice(p_question_id bigint, p_choice text)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
  v_student text;
  v_answer text;
  v_title text;
  v_choice text;
  v_correct boolean;
  v_objective boolean;
  v_paper bigint;
BEGIN
  SELECT p.student_id, p.id, q.answer, p.title
    INTO v_student, v_paper, v_answer, v_title
  FROM practice_question q
  JOIN practice_paper p ON p.id = q.paper_id
  WHERE q.id = p_question_id;

  IF NOT FOUND THEN
    RAISE EXCEPTION '没有这道题';
  END IF;
  IF v_title IS NULL OR position('补弱' in v_title) = 0 THEN
    RAISE EXCEPTION '这套卷不在补弱练习里';
  END IF;
  IF NOT app_can_student(v_student) THEN
    RAISE EXCEPTION '看不到这个学生';
  END IF;

  v_choice := btrim(coalesce(p_choice, ''));
  v_objective := v_answer IS NOT NULL AND btrim(v_answer) ~ '^[A-Da-d]+$';
  IF v_objective THEN
    v_choice := upper(v_choice);
    IF v_choice !~ '^[A-D]+$' THEN
      RAISE EXCEPTION '请选择选项';
    END IF;
    v_correct := v_choice = upper(btrim(v_answer));
  ELSE
    IF length(v_choice) > 4000 THEN
      RAISE EXCEPTION '作答超过 4000 字';
    END IF;
    v_correct := NULL;
  END IF;

  INSERT INTO practice_attempt (question_id, chosen, correct)
  VALUES (p_question_id, v_choice, v_correct)
  ON CONFLICT (question_id) DO UPDATE
    SET chosen = EXCLUDED.chosen,
        correct = EXCLUDED.correct,
        answered_at = now();

  RETURN jsonb_build_object('chosen', v_choice, 'paper_id', v_paper, 'done', false);
END;
$$;


CREATE OR REPLACE FUNCTION app_finish_practice(p_paper_id bigint)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
  v_student text;
  v_title text;
  v_missing int;
  v_total int;
  v_right int;
  v_semester text;
  v_label text;
  v_up int := 0;
  v_down int := 0;
  v_items jsonb := '[]'::jsonb;
  v_reviews jsonb := '[]'::jsonb;
  v_summary text;
  v_report jsonb;
  v_submission bigint;
  rec record;
  v_before numeric;
  v_after numeric;
  v_before_level smallint;
  v_after_level smallint;
  v_tested int;
  v_trend text;
BEGIN
  SELECT student_id, title INTO v_student, v_title
  FROM practice_paper WHERE id = p_paper_id;
  IF NOT FOUND THEN
    RAISE EXCEPTION '没有这套练习';
  END IF;
  IF v_title IS NULL OR position('补弱' in v_title) = 0 THEN
    RAISE EXCEPTION '这套卷不在补弱练习里';
  END IF;
  IF NOT app_can_student(v_student) THEN
    RAISE EXCEPTION '看不到这个学生';
  END IF;

  PERFORM pg_advisory_xact_lock(hashtext('practice-student:' || v_student)::bigint);

  INSERT INTO practice_attempt (question_id, chosen, correct)
  SELECT q.id, '', NULL
  FROM practice_question q
  LEFT JOIN practice_attempt a ON a.question_id = q.id
  WHERE q.paper_id = p_paper_id
    AND a.question_id IS NULL
    AND coalesce(btrim(q.answer), '') !~ '^[A-Da-d]+$';

  SELECT count(*) FILTER (
           WHERE a.question_id IS NULL
             AND coalesce(btrim(q.answer), '') ~ '^[A-Da-d]+$'
         ), count(*)
    INTO v_missing, v_total
  FROM practice_question q
  LEFT JOIN practice_attempt a ON a.question_id = q.id
  WHERE q.paper_id = p_paper_id;
  IF v_total = 0 OR v_missing > 0 THEN
    RAISE EXCEPTION '还有题目没有作答';
  END IF;

  IF EXISTS (
    SELECT 1 FROM practice_submission s
    WHERE s.paper_id = p_paper_id
      AND s.submitted_at >= ALL (
        SELECT a.answered_at
        FROM practice_attempt a
        JOIN practice_question q ON q.id = a.question_id
        WHERE q.paper_id = p_paper_id
      )
  ) THEN
    RAISE EXCEPTION '这套作答已经提交。要再交一次，请先重新作答';
  END IF;

  SELECT sc.semester_id, sem.label
    INTO v_semester, v_label
  FROM student_exam_score sc
  JOIN semester_exam e ON e.semester_id = sc.semester_id AND e.exam_id = sc.exam_id
  JOIN semester sem ON sem.id = sc.semester_id
  WHERE sc.student_id = v_student
  ORDER BY e.exam_date DESC NULLS LAST, e.seq DESC, sc.semester_id DESC
  LIMIT 1;
  IF v_semester IS NULL THEN
    RAISE EXCEPTION '还没有学期成绩，无法同步掌握';
  END IF;

  SELECT count(*) FILTER (WHERE a.correct)
    INTO v_right
  FROM practice_question q
  JOIN practice_attempt a ON a.question_id = q.id
  WHERE q.paper_id = p_paper_id;

  FOR rec IN
    SELECT pt.value->>'id' AS point_id,
           max(pt.value->>'name') AS point_name,
           max(pt.value->>'book') AS book,
           max(pt.value->>'unit') AS unit,
           max(pt.value->>'section') AS section,
           avg((a.correct)::int) AS practice_rate,
           count(*) FILTER (WHERE a.correct) AS practice_hit,
           count(*) AS practice_total
    FROM practice_question q
    JOIN practice_attempt a ON a.question_id = q.id
    CROSS JOIN LATERAL jsonb_array_elements(coalesce(q.points, '[]'::jsonb)) AS pt(value)
    WHERE q.paper_id = p_paper_id
      AND a.correct IS NOT NULL
      AND coalesce(pt.value->>'id', '') <> ''
    GROUP BY pt.value->>'id'
  LOOP
    v_before := NULL;
    v_before_level := NULL;
    v_tested := 0;
    SELECT avg_rate, level, coalesce(tested_count, 0)
      INTO v_before, v_before_level, v_tested
    FROM student_point
    WHERE student_id = v_student
      AND semester_id = v_semester
      AND point_id = rec.point_id;
    IF NOT FOUND THEN
      SELECT count(*), avg(rate)
        INTO v_tested, v_before
      FROM student_point_exam
      WHERE student_id = v_student
        AND semester_id = v_semester
        AND point_id = rec.point_id;
      IF v_tested = 0 THEN
        v_before := NULL;
      END IF;
    END IF;

    v_after := (coalesce(v_before, 0) * coalesce(v_tested, 0) + rec.practice_rate)
      / (coalesce(v_tested, 0) + 1);
    IF v_after >= 0.8 THEN
      v_after_level := 2;
    ELSIF v_after >= 0.5 THEN
      v_after_level := 1;
    ELSE
      v_after_level := 0;
    END IF;
    IF v_before IS NULL THEN
      v_trend := 'new';
    ELSIF v_after > v_before + 0.02 THEN
      v_trend := 'up';
    ELSIF v_after < v_before - 0.02 THEN
      v_trend := 'down';
    ELSE
      v_trend := 'flat';
    END IF;
    IF v_before_level IS NOT NULL AND v_after_level > v_before_level THEN
      v_up := v_up + 1;
    ELSIF v_before_level IS NOT NULL AND v_after_level < v_before_level THEN
      v_down := v_down + 1;
    END IF;

    INSERT INTO student_point (
      student_id, semester_id, point_id, point_name, book, unit, section,
      avg_rate, level, tested_count, trend
    ) VALUES (
      v_student, v_semester, rec.point_id, coalesce(rec.point_name, rec.point_id),
      nullif(rec.book, ''), nullif(rec.unit, ''), nullif(rec.section, ''),
      round(v_after, 4), v_after_level, coalesce(v_tested, 0) + 1, v_trend
    )
    ON CONFLICT (student_id, semester_id, point_id) DO UPDATE SET
      point_name = EXCLUDED.point_name,
      avg_rate = EXCLUDED.avg_rate,
      level = EXCLUDED.level,
      tested_count = EXCLUDED.tested_count,
      trend = EXCLUDED.trend,
      book = coalesce(student_point.book, EXCLUDED.book),
      unit = coalesce(student_point.unit, EXCLUDED.unit),
      section = coalesce(student_point.section, EXCLUDED.section);

    v_items := v_items || jsonb_build_array(jsonb_build_object(
      'point_id', rec.point_id,
      'point_name', coalesce(rec.point_name, rec.point_id),
      'before', v_before,
      'after', round(v_after, 4),
      'before_level', v_before_level,
      'after_level', v_after_level,
      'delta', CASE WHEN v_before IS NULL THEN NULL ELSE round(v_after - v_before, 4) END,
      'practice_rate', round(rec.practice_rate, 4),
      'practice_hit', rec.practice_hit,
      'practice_total', rec.practice_total
    ));
  END LOOP;

  SELECT coalesce(jsonb_agg(jsonb_build_object(
           'question_id', q.id,
           'seq', q.seq,
           'question_no', q.question_no,
           'kind', CASE WHEN q.answer ~ '^[A-Da-d]+$' THEN 'choice' ELSE 'open' END,
           'stem', left(coalesce(q.stem, ''), 180),
           'chosen', a.chosen,
           'correct', a.correct,
           'answer', q.answer,
           'points', coalesce(q.points, '[]'::jsonb)
         ) ORDER BY q.seq), '[]'::jsonb)
    INTO v_reviews
  FROM practice_question q
  JOIN practice_attempt a ON a.question_id = q.id
  WHERE q.paper_id = p_paper_id;

  v_summary := format(
    '选择题答对 %s 道。计入%s之后，%s 个考点有了新的掌握位置，其中 %s 个档位上升，%s 个下降。',
    v_right, coalesce(v_label, '本学期'), jsonb_array_length(v_items), v_up, v_down
  );
  v_report := jsonb_build_object(
    'paper_id', p_paper_id,
    'semester_id', v_semester,
    'semester_label', v_label,
    'summary', v_summary,
    'correct', v_right,
    'total', v_total,
    'up', v_up,
    'down', v_down,
    'points', v_items,
    'reviews', v_reviews
  );

  INSERT INTO practice_submission (paper_id, student_id, report)
  VALUES (p_paper_id, v_student, v_report)
  RETURNING id INTO v_submission;
  v_report := v_report || jsonb_build_object('submission_id', v_submission);

  UPDATE practice_submission SET report = v_report WHERE id = v_submission;
  INSERT INTO practice_sync (student_id, semester_id, report)
  VALUES (v_student, v_semester, v_report)
  ON CONFLICT (student_id) DO UPDATE
    SET semester_id = EXCLUDED.semester_id,
        report = EXCLUDED.report,
        applied_at = now();
  RETURN v_report;
END;
$$;

