-- 给已有的 zz_diagnosis 补上写入权限。学生仍然只能读自己的记录。

CREATE OR REPLACE FUNCTION app_can_write_student(p_student text) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
  SELECT app_is_admin()
    OR EXISTS (
      SELECT 1 FROM student st
      WHERE st.id = p_student
        AND st.class_tag = app_current_class()
    );
$$;

REVOKE ALL ON FUNCTION app_can_write_student(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION app_can_write_student(text) TO zz_app;

GRANT INSERT, UPDATE, DELETE ON
  class, student, semester, semester_exam,
  class_semester, class_point, semester_analysis,
  student_exam_score, student_point, student_point_exam
TO zz_app;

DROP POLICY IF EXISTS class_insert ON class;
DROP POLICY IF EXISTS class_update ON class;
DROP POLICY IF EXISTS class_delete ON class;
CREATE POLICY class_insert ON class FOR INSERT TO zz_app
  WITH CHECK (app_is_admin());
CREATE POLICY class_update ON class FOR UPDATE TO zz_app
  USING (app_is_admin()) WITH CHECK (app_is_admin());
CREATE POLICY class_delete ON class FOR DELETE TO zz_app
  USING (app_is_admin());

DROP POLICY IF EXISTS student_insert ON student;
DROP POLICY IF EXISTS student_update ON student;
DROP POLICY IF EXISTS student_delete ON student;
CREATE POLICY student_insert ON student FOR INSERT TO zz_app
  WITH CHECK (app_is_admin() OR class_tag = app_current_class());
CREATE POLICY student_update ON student FOR UPDATE TO zz_app
  USING (app_is_admin() OR class_tag = app_current_class())
  WITH CHECK (app_is_admin() OR class_tag = app_current_class());
CREATE POLICY student_delete ON student FOR DELETE TO zz_app
  USING (app_is_admin() OR class_tag = app_current_class());

DROP POLICY IF EXISTS semester_insert ON semester;
DROP POLICY IF EXISTS semester_update ON semester;
DROP POLICY IF EXISTS semester_delete ON semester;
CREATE POLICY semester_insert ON semester FOR INSERT TO zz_app
  WITH CHECK (app_is_admin());
CREATE POLICY semester_update ON semester FOR UPDATE TO zz_app
  USING (app_is_admin()) WITH CHECK (app_is_admin());
CREATE POLICY semester_delete ON semester FOR DELETE TO zz_app
  USING (app_is_admin());

DROP POLICY IF EXISTS semester_exam_insert ON semester_exam;
DROP POLICY IF EXISTS semester_exam_update ON semester_exam;
DROP POLICY IF EXISTS semester_exam_delete ON semester_exam;
CREATE POLICY semester_exam_insert ON semester_exam FOR INSERT TO zz_app
  WITH CHECK (app_is_admin());
CREATE POLICY semester_exam_update ON semester_exam FOR UPDATE TO zz_app
  USING (app_is_admin()) WITH CHECK (app_is_admin());
CREATE POLICY semester_exam_delete ON semester_exam FOR DELETE TO zz_app
  USING (app_is_admin());

DROP POLICY IF EXISTS class_semester_insert ON class_semester;
DROP POLICY IF EXISTS class_semester_update ON class_semester;
DROP POLICY IF EXISTS class_semester_delete ON class_semester;
CREATE POLICY class_semester_insert ON class_semester FOR INSERT TO zz_app
  WITH CHECK (app_can_class(class_tag));
CREATE POLICY class_semester_update ON class_semester FOR UPDATE TO zz_app
  USING (app_can_class(class_tag)) WITH CHECK (app_can_class(class_tag));
CREATE POLICY class_semester_delete ON class_semester FOR DELETE TO zz_app
  USING (app_can_class(class_tag));

DROP POLICY IF EXISTS class_point_insert ON class_point;
DROP POLICY IF EXISTS class_point_update ON class_point;
DROP POLICY IF EXISTS class_point_delete ON class_point;
CREATE POLICY class_point_insert ON class_point FOR INSERT TO zz_app
  WITH CHECK (app_can_class(class_tag));
CREATE POLICY class_point_update ON class_point FOR UPDATE TO zz_app
  USING (app_can_class(class_tag)) WITH CHECK (app_can_class(class_tag));
CREATE POLICY class_point_delete ON class_point FOR DELETE TO zz_app
  USING (app_can_class(class_tag));

DROP POLICY IF EXISTS semester_analysis_insert ON semester_analysis;
DROP POLICY IF EXISTS semester_analysis_update ON semester_analysis;
DROP POLICY IF EXISTS semester_analysis_delete ON semester_analysis;
CREATE POLICY semester_analysis_insert ON semester_analysis FOR INSERT TO zz_app
  WITH CHECK (app_can_class(class_tag));
CREATE POLICY semester_analysis_update ON semester_analysis FOR UPDATE TO zz_app
  USING (app_can_class(class_tag)) WITH CHECK (app_can_class(class_tag));
CREATE POLICY semester_analysis_delete ON semester_analysis FOR DELETE TO zz_app
  USING (app_can_class(class_tag));

DROP POLICY IF EXISTS student_exam_score_insert ON student_exam_score;
DROP POLICY IF EXISTS student_exam_score_update ON student_exam_score;
DROP POLICY IF EXISTS student_exam_score_delete ON student_exam_score;
CREATE POLICY student_exam_score_insert ON student_exam_score FOR INSERT TO zz_app
  WITH CHECK (app_can_write_student(student_id));
CREATE POLICY student_exam_score_update ON student_exam_score FOR UPDATE TO zz_app
  USING (app_can_write_student(student_id))
  WITH CHECK (app_can_write_student(student_id));
CREATE POLICY student_exam_score_delete ON student_exam_score FOR DELETE TO zz_app
  USING (app_can_write_student(student_id));

DROP POLICY IF EXISTS student_point_insert ON student_point;
DROP POLICY IF EXISTS student_point_update ON student_point;
DROP POLICY IF EXISTS student_point_delete ON student_point;
CREATE POLICY student_point_insert ON student_point FOR INSERT TO zz_app
  WITH CHECK (app_can_write_student(student_id));
CREATE POLICY student_point_update ON student_point FOR UPDATE TO zz_app
  USING (app_can_write_student(student_id))
  WITH CHECK (app_can_write_student(student_id));
CREATE POLICY student_point_delete ON student_point FOR DELETE TO zz_app
  USING (app_can_write_student(student_id));

DROP POLICY IF EXISTS student_point_exam_insert ON student_point_exam;
DROP POLICY IF EXISTS student_point_exam_update ON student_point_exam;
DROP POLICY IF EXISTS student_point_exam_delete ON student_point_exam;
CREATE POLICY student_point_exam_insert ON student_point_exam FOR INSERT TO zz_app
  WITH CHECK (app_can_write_student(student_id));
CREATE POLICY student_point_exam_update ON student_point_exam FOR UPDATE TO zz_app
  USING (app_can_write_student(student_id))
  WITH CHECK (app_can_write_student(student_id));
CREATE POLICY student_point_exam_delete ON student_point_exam FOR DELETE TO zz_app
  USING (app_can_write_student(student_id));
