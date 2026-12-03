-- 用事务里的假数据核对行级限制，结束时回滚。
BEGIN;

INSERT INTO class (tag, name) VALUES
  ('ZX1', '验证班一'),
  ('ZX2', '验证班二');

INSERT INTO student (id, class_tag, name) VALUES
  ('S-ZX-1', 'ZX1', '验证学生甲'),
  ('S-ZX-2', 'ZX1', '验证学生乙'),
  ('S-ZX-3', 'ZX2', '验证学生丙');

INSERT INTO semester (id, school_year, term, label) VALUES
  ('SM1', '2099-2100', '上', '验证学期一'),
  ('SM2', '2099-2100', '下', '验证学期二');

INSERT INTO semester_exam (semester_id, exam_id, name, exam_date, seq) VALUES
  ('SM1', 'EX1', '验证考试', DATE '2099-01-01', 1);

INSERT INTO class_semester (class_tag, semester_id, student_count, class_avg, algo_version) VALUES
  ('ZX1', 'SM1', 2, 70, 'test'),
  ('ZX2', 'SM1', 1, 60, 'test');

INSERT INTO student_exam_score (
  student_id, semester_id, exam_id, total, objective_score, subjective_score,
  class_avg, rank, absent
) VALUES
  ('S-ZX-1', 'SM1', 'EX1', 80, 40, 40, 70, 1, false),
  ('S-ZX-2', 'SM1', 'EX1', 60, 30, 30, 70, 2, false),
  ('S-ZX-3', 'SM1', 'EX1', 60, 30, 30, 60, 1, false);

INSERT INTO student_point (
  student_id, semester_id, point_id, point_name, avg_rate, level, tested_count, trend
) VALUES
  ('S-ZX-1', 'SM1', 'P1', '验证考点', 1, 2, 1, 'new'),
  ('S-ZX-2', 'SM1', 'P1', '验证考点', 0, 0, 1, 'new');

INSERT INTO class_point (
  class_tag, semester_id, point_id, point_name, tested, level0, level1, level2, avg_rate
) VALUES
  ('ZX1', 'SM1', 'P1', '验证考点', 2, 1, 0, 1, 0.5),
  ('ZX2', 'SM1', 'P1', '验证考点', 1, 1, 0, 0, 0);

INSERT INTO semester_analysis (class_tag, semester_id, title, body) VALUES
  ('ZX1', 'SM1', '验证分析', '甲乙两人的班情'),
  ('ZX2', 'SM1', '验证分析', '丙的班情');

INSERT INTO app_user (login_name, password_hash, display_name, role)
VALUES ('zz_test_teacher', 'x', '验证教师', 'teacher');

INSERT INTO app_user (login_name, password_hash, display_name, role, student_id)
VALUES ('zz_test_student', 'x', '验证学生甲', 'student', 'S-ZX-1');

INSERT INTO user_class (user_id, class_tag, is_current, started_on)
SELECT id, 'ZX1', true, CURRENT_DATE FROM app_user WHERE login_name = 'zz_test_teacher';
INSERT INTO user_class (user_id, class_tag, is_current, started_on)
SELECT id, 'ZX2', false, CURRENT_DATE FROM app_user WHERE login_name = 'zz_test_teacher';

INSERT INTO app_session (token, user_id, expires_at)
SELECT 'tok-admin', id, now() + interval '1 hour'
FROM app_user WHERE login_name = 'admin';
INSERT INTO app_session (token, user_id, expires_at)
SELECT 'tok-teacher', id, now() + interval '1 hour'
FROM app_user WHERE login_name = 'zz_test_teacher';
INSERT INTO app_session (token, user_id, expires_at)
SELECT 'tok-student', id, now() + interval '1 hour'
FROM app_user WHERE login_name = 'zz_test_student';

SET ROLE zz_app;

DO $$
DECLARE
  n int;
BEGIN
  PERFORM set_config('app.token', 'tok-admin', true);
  SELECT count(*) INTO n FROM student;
  IF n <> 3 THEN
    RAISE EXCEPTION '管理员应看到 3 名学生，实际 %', n;
  END IF;

  PERFORM set_config('app.token', 'tok-teacher', true);
  SELECT count(*) INTO n FROM student;
  IF n <> 2 THEN
    RAISE EXCEPTION '教师当前班应看到 2 名学生，实际 %', n;
  END IF;
  SELECT count(*) INTO n FROM semester_analysis;
  IF n <> 1 THEN
    RAISE EXCEPTION '教师应只看到当前班的 1 份分析，实际 %', n;
  END IF;
  BEGIN
    PERFORM password_hash FROM app_user;
    RAISE EXCEPTION '密码哈希不应被读到';
  EXCEPTION
    WHEN insufficient_privilege THEN
      NULL;
  END;

  PERFORM app_switch_class('ZX2');
  SELECT count(*) INTO n FROM student;
  IF n <> 1 THEN
    RAISE EXCEPTION '换到验证班二后应看到 1 名学生，实际 %', n;
  END IF;
  BEGIN
    PERFORM app_switch_class('A04');
    RAISE EXCEPTION '不应切到未关联的班';
  EXCEPTION
    WHEN OTHERS THEN
      IF SQLERRM NOT LIKE '%没有这个班的在任关联%' THEN
        RAISE;
      END IF;
  END;

  PERFORM set_config('app.token', 'tok-student', true);
  SELECT count(*) INTO n FROM student;
  IF n <> 1 THEN
    RAISE EXCEPTION '学生应只看到自己，实际学生行 %', n;
  END IF;
  SELECT count(*) INTO n FROM student_exam_score;
  IF n <> 1 THEN
    RAISE EXCEPTION '学生应只看到自己的 1 条成绩，实际 %', n;
  END IF;
  SELECT count(*) INTO n FROM student_point;
  IF n <> 1 THEN
    RAISE EXCEPTION '学生应只看到自己的考点，实际 %', n;
  END IF;
  SELECT count(*) INTO n FROM class_point;
  IF n <> 0 THEN
    RAISE EXCEPTION '学生不应看到班级考点分布，实际 %', n;
  END IF;
  SELECT count(*) INTO n FROM semester_analysis;
  IF n <> 0 THEN
    RAISE EXCEPTION '学生不应看到学期分析，实际 %', n;
  END IF;
  SELECT count(*) INTO n FROM semester;
  IF n <> 1 THEN
    RAISE EXCEPTION '学生应只看到自己有成绩的学期，实际 %', n;
  END IF;
  BEGIN
    PERFORM app_switch_class('ZX1');
    RAISE EXCEPTION '学生不应能切换班级';
  EXCEPTION
    WHEN OTHERS THEN
      IF SQLERRM NOT LIKE '%只有教师可以切换当前班%' THEN
        RAISE;
      END IF;
  END;

  PERFORM set_config('app.token', 'not-a-real-token', true);
  PERFORM set_config('app.role', 'admin', true);
  SELECT count(*) INTO n FROM student;
  IF n <> 0 THEN
    RAISE EXCEPTION '伪造令牌不应看到学生，实际 %', n;
  END IF;
END $$;

RESET ROLE;
ROLLBACK;
