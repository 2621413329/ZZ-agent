-- 把主观题阅卷结果写进这次提交的报告。选择题的掌握计算不变。

CREATE OR REPLACE FUNCTION app_set_practice_grades(p_submission bigint, p_reviews jsonb)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
  v_student text;
BEGIN
  SELECT student_id INTO v_student FROM practice_submission WHERE id = p_submission;
  IF NOT FOUND THEN
    RAISE EXCEPTION '没有这次提交';
  END IF;
  IF NOT app_can_student(v_student) THEN
    RAISE EXCEPTION '看不到这个学生';
  END IF;
  IF p_reviews IS NULL OR jsonb_typeof(p_reviews) <> 'array' THEN
    RAISE EXCEPTION '阅卷结果不是题目列表';
  END IF;

  UPDATE practice_submission
    SET report = jsonb_set(report, '{reviews}', p_reviews, true)
  WHERE id = p_submission;

  UPDATE practice_sync
    SET report = jsonb_set(report, '{reviews}', p_reviews, true)
  WHERE student_id = v_student
    AND coalesce(report->>'submission_id', '') = p_submission::text;

  RETURN jsonb_build_object('ok', true);
END;
$$;

REVOKE ALL ON FUNCTION app_set_practice_grades(bigint, jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION app_set_practice_grades(bigint, jsonb) TO zz_app;
