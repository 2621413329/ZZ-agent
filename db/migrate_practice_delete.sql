-- 删除一套补弱练习时，题目、作答和提交记录随试卷一起去掉。

CREATE OR REPLACE FUNCTION app_delete_practice(p_paper_id bigint)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
  v_student text;
  v_title text;
  v_report jsonb;
  v_semester text;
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

  DELETE FROM practice_paper WHERE id = p_paper_id;

  SELECT report INTO v_report
  FROM practice_submission
  WHERE student_id = v_student
  ORDER BY submitted_at DESC, id DESC
  LIMIT 1;

  IF v_report IS NULL THEN
    DELETE FROM practice_sync WHERE student_id = v_student;
  ELSE
    v_semester := v_report->>'semester_id';
    IF v_semester IS NOT NULL THEN
      INSERT INTO practice_sync (student_id, semester_id, report)
      VALUES (v_student, v_semester, v_report)
      ON CONFLICT (student_id) DO UPDATE
        SET semester_id = EXCLUDED.semester_id,
            report = EXCLUDED.report,
            applied_at = now();
    END IF;
  END IF;

  RETURN jsonb_build_object('ok', true);
END;
$$;

REVOKE ALL ON FUNCTION app_delete_practice(bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION app_delete_practice(bigint) TO zz_app;
