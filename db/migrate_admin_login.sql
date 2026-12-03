-- 管理员登录名保持 admin。教师账号是 wjr。
-- 新建教师时沿用管理员现有密码，之后可在账号维护里修改。学生账号不动。

DO $$
DECLARE
  v_hash text;
  v_teacher_id bigint;
BEGIN
  UPDATE app_user
  SET login_name = 'admin',
      display_name = '管理员'
  WHERE role = 'admin'
    AND login_name = 'wjr';

  SELECT password_hash INTO v_hash
  FROM app_user
  WHERE login_name = 'admin'
    AND role = 'admin';
  IF v_hash IS NULL THEN
    RAISE EXCEPTION '没有管理员账号 admin';
  END IF;

  SELECT id INTO v_teacher_id
  FROM app_user
  WHERE login_name = 'wjr';
  IF v_teacher_id IS NULL THEN
    INSERT INTO app_user (login_name, password_hash, display_name, role)
    VALUES ('wjr', v_hash, 'wjr', 'teacher')
    RETURNING id INTO v_teacher_id;
  ELSIF EXISTS (
    SELECT 1 FROM app_user WHERE id = v_teacher_id AND role <> 'teacher'
  ) THEN
    RAISE EXCEPTION 'wjr 不是教师账号';
  END IF;

  INSERT INTO user_class (user_id, class_tag, is_current, started_on)
  SELECT v_teacher_id, c.tag, false, CURRENT_DATE
  FROM class c
  WHERE c.tag IN ('A04', 'B07')
  ON CONFLICT (user_id, class_tag) DO UPDATE
  SET ended_on = NULL;

  UPDATE user_class
  SET is_current = (class_tag = 'A04')
  WHERE user_id = v_teacher_id
    AND ended_on IS NULL
    AND class_tag IN ('A04', 'B07');
END $$;
