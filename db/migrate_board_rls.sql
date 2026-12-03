-- 班级看板按考点逐行调用 app_can_student，每行都重查会话。
-- 改成同一次查询只解析一次当前身份。

DROP POLICY student_read ON student;
CREATE POLICY student_read ON student FOR SELECT TO zz_app
  USING (
    (SELECT app_is_admin())
    OR id = (SELECT app_student_id())
    OR class_tag = (SELECT app_current_class())
  );

DROP POLICY student_exam_score_read ON student_exam_score;
CREATE POLICY student_exam_score_read ON student_exam_score FOR SELECT TO zz_app
  USING (
    (SELECT app_is_admin())
    OR student_id = (SELECT app_student_id())
    OR student_id IN (
      SELECT st.id FROM student st
      WHERE st.class_tag = (SELECT app_current_class())
    )
  );

DROP POLICY student_point_read ON student_point;
CREATE POLICY student_point_read ON student_point FOR SELECT TO zz_app
  USING (
    (SELECT app_is_admin())
    OR student_id = (SELECT app_student_id())
    OR student_id IN (
      SELECT st.id FROM student st
      WHERE st.class_tag = (SELECT app_current_class())
    )
  );

DROP POLICY student_point_exam_read ON student_point_exam;
CREATE POLICY student_point_exam_read ON student_point_exam FOR SELECT TO zz_app
  USING (
    (SELECT app_is_admin())
    OR student_id = (SELECT app_student_id())
    OR student_id IN (
      SELECT st.id FROM student st
      WHERE st.class_tag = (SELECT app_current_class())
    )
  );
