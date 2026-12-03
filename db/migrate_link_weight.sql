ALTER TABLE student_point_exam ADD COLUMN IF NOT EXISTS link_weight numeric(3, 2);

COMMENT ON COLUMN student_point_exam.link_weight IS '这次导入里，该生没拿满的题目挂到这个考点的最大权重。出补弱练习时权重大的排前面。';

CREATE OR REPLACE FUNCTION app_issue_practice(p_student text, p_questions jsonb)
RETURNS bigint
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
  v_paper bigint;
  v_seq int := 0;
  rec record;
BEGIN
  IF NOT app_can_student(p_student) THEN
    RAISE EXCEPTION '看不到这个学生';
  END IF;
  IF p_questions IS NULL OR jsonb_array_length(p_questions) = 0 THEN
    RAISE EXCEPTION '这次没有可出的题';
  END IF;
  INSERT INTO practice_paper (student_id, issued, title, status, reason, source_exam)
  VALUES (p_student, CURRENT_DATE, '补弱练习', 'current', '按最近一场导入的挂靠出题，权重大的考点在前', '补弱练习')
  RETURNING id INTO v_paper;

  FOR rec IN
    SELECT value FROM jsonb_array_elements(p_questions)
  LOOP
    v_seq := v_seq + 1;
    INSERT INTO practice_question (
      paper_id, seq, bank_id, source_paper, question_no, year, region, qtype, stem, options, answer, points
    ) VALUES (
      v_paper,
      v_seq,
      rec.value->>'bank_id',
      rec.value->>'source_paper',
      v_seq::text,
      nullif(rec.value->>'year', ''),
      nullif(rec.value->>'region', ''),
      rec.value->>'qtype',
      rec.value->>'stem',
      CASE WHEN jsonb_typeof(rec.value->'options') = 'object' THEN rec.value->'options' ELSE NULL END,
      rec.value->>'answer',
      coalesce(rec.value->'points', '[]'::jsonb)
    );
  END LOOP;
  RETURN v_paper;
END;
$$;
