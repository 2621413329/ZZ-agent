-- 空班初次导入时，管理员按小分建立学生和学生账号。
-- 初始密码可以短于 8 位，不放宽教师改密的长度限制。

CREATE OR REPLACE FUNCTION app_create_student_account(
  p_student_id text,
  p_class_tag text,
  p_name text,
  p_login text,
  p_password text
) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
BEGIN
  PERFORM app_require_admin();
  IF p_student_id IS NULL OR btrim(p_student_id) = '' THEN
    RAISE EXCEPTION '缺少学生编号';
  END IF;
  IF p_class_tag IS NULL OR NOT EXISTS (SELECT 1 FROM class WHERE tag = p_class_tag) THEN
    RAISE EXCEPTION '班级不存在';
  END IF;
  IF p_name IS NULL OR btrim(p_name) = '' THEN
    RAISE EXCEPTION '缺少学生姓名';
  END IF;
  IF p_login IS NULL OR btrim(p_login) = '' OR p_password IS NULL OR btrim(p_password) = '' THEN
    RAISE EXCEPTION '缺少用户名或密码';
  END IF;
  INSERT INTO student (id, class_tag, name, active)
  VALUES (btrim(p_student_id), p_class_tag, btrim(p_name), true);
  INSERT INTO app_user (login_name, password_hash, display_name, role, student_id)
  VALUES (
    btrim(p_login),
    app_hash_password(btrim(p_password)),
    btrim(p_name),
    'student',
    btrim(p_student_id)
  );
END;
$$;

REVOKE ALL ON FUNCTION app_create_student_account(text, text, text, text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION app_create_student_account(text, text, text, text, text) TO zz_app;
