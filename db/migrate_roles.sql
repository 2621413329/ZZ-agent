-- 角色改成目录，方便以后加角色。先有管理员、教师、班级。
-- 学生账号继续用原来的 student，避免已经发出的学生登录失效。

CREATE TABLE IF NOT EXISTS app_role (
  code text PRIMARY KEY,
  name text NOT NULL,
  sort int NOT NULL,
  note text NOT NULL DEFAULT ''
);

INSERT INTO app_role (code, name, sort, note) VALUES
  ('admin', '管理员', 1, '维护班级和教师'),
  ('teacher', '教师', 2, '查看自己在任的班级'),
  ('class', '班级', 3, '不作为登录账号'),
  ('student', '学生', 4, '使用现在的学生账号')
ON CONFLICT (code) DO UPDATE
  SET name = EXCLUDED.name,
      sort = EXCLUDED.sort,
      note = EXCLUDED.note;

ALTER TABLE app_user ADD COLUMN IF NOT EXISTS class_tag text REFERENCES class (tag);

DO $$
DECLARE
  v_name text;
BEGIN
  FOR v_name IN
    SELECT con.conname
    FROM pg_constraint con
    JOIN pg_attribute att
      ON att.attrelid = con.conrelid
     AND att.attnum = ANY (con.conkey)
    WHERE con.conrelid = 'app_user'::regclass
      AND con.contype = 'c'
      AND att.attname = 'role'
      AND con.conname <> 'app_user_role_shape'
  LOOP
    EXECUTE format('ALTER TABLE app_user DROP CONSTRAINT %I', v_name);
  END LOOP;
END $$;

ALTER TABLE app_user DROP CONSTRAINT IF EXISTS app_user_role_fk;
ALTER TABLE app_user
  ADD CONSTRAINT app_user_role_fk FOREIGN KEY (role) REFERENCES app_role (code);

ALTER TABLE app_user DROP CONSTRAINT IF EXISTS app_user_role_shape;
ALTER TABLE app_user
  ADD CONSTRAINT app_user_role_shape CHECK (
    (role = 'student' AND student_id IS NOT NULL AND class_tag IS NULL)
    OR (role = 'class' AND class_tag IS NOT NULL AND student_id IS NULL)
    OR (role <> 'student' AND role <> 'class' AND student_id IS NULL AND class_tag IS NULL)
  );

CREATE UNIQUE INDEX IF NOT EXISTS app_user_one_class_login
  ON app_user (class_tag)
  WHERE role = 'class';

CREATE OR REPLACE FUNCTION app_current_class() RETURNS text
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
  SELECT CASE
    WHEN u.role = 'class' THEN u.class_tag
    WHEN u.role = 'teacher' THEN (
      SELECT uc.class_tag
      FROM user_class uc
      WHERE uc.user_id = u.id
        AND uc.is_current
        AND uc.ended_on IS NULL
    )
    ELSE NULL
  END
  FROM app_session s
  JOIN app_user u ON u.id = s.user_id
  WHERE s.token = current_setting('app.token', true)
    AND s.expires_at > now()
    AND u.status = 'active'
$$;

CREATE OR REPLACE FUNCTION app_whoami()
RETURNS TABLE (
  user_id bigint,
  login_name text,
  display_name text,
  role text,
  student_id text,
  class_tag text
)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
  SELECT u.id, u.login_name, u.display_name, u.role, u.student_id,
         CASE
           WHEN u.role = 'teacher' THEN app_current_class()
           WHEN u.role = 'class' THEN u.class_tag
           WHEN u.role = 'student' THEN (
             SELECT st.class_tag FROM student st WHERE st.id = u.student_id
           )
           ELSE NULL
         END
  FROM app_user u
  WHERE u.id = app_uid()
$$;

CREATE OR REPLACE FUNCTION app_admin_roles()
RETURNS TABLE (code text, name text, sort int, note text)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
BEGIN
  PERFORM app_require_admin();
  RETURN QUERY
  SELECT r.code, r.name, r.sort, r.note
  FROM app_role r
  ORDER BY r.sort, r.code;
END;
$$;

CREATE OR REPLACE FUNCTION app_admin_classes()
RETURNS TABLE (
  tag text,
  name text,
  student_count bigint,
  login_name text,
  login_display text,
  login_status text,
  user_id bigint
)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
BEGIN
  PERFORM app_require_admin();
  RETURN QUERY
  SELECT c.tag, c.name,
         (SELECT count(*) FROM student s WHERE s.class_tag = c.tag),
         u.login_name, u.display_name, u.status, u.id
  FROM class c
  LEFT JOIN app_user u ON u.role = 'class' AND u.class_tag = c.tag
  ORDER BY c.tag;
END;
$$;

CREATE OR REPLACE FUNCTION app_save_class(p_tag text, p_name text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
DECLARE
  v_tag text := btrim(coalesce(p_tag, ''));
  v_name text := btrim(coalesce(p_name, ''));
BEGIN
  PERFORM app_require_admin();
  IF v_tag !~ '^[A-Za-z0-9][A-Za-z0-9_-]{0,15}$' THEN
    RAISE EXCEPTION '班级代号用字母或数字，最长 16 位';
  END IF;
  IF v_name = '' OR length(v_name) > 40 THEN
    RAISE EXCEPTION '班级名称不能为空，且不超过 40 字';
  END IF;
  INSERT INTO class (tag, name) VALUES (v_tag, v_name)
  ON CONFLICT (tag) DO UPDATE SET name = EXCLUDED.name;
END;
$$;

CREATE OR REPLACE FUNCTION app_save_class_login(
  p_tag text,
  p_login text,
  p_display text,
  p_password text
) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
DECLARE
  v_tag text := btrim(coalesce(p_tag, ''));
  v_login text := btrim(coalesce(p_login, ''));
  v_display text := btrim(coalesce(p_display, ''));
  v_id bigint;
BEGIN
  PERFORM app_require_admin();
  IF NOT EXISTS (SELECT 1 FROM class WHERE tag = v_tag) THEN
    RAISE EXCEPTION '班级不存在：%', v_tag;
  END IF;
  IF v_login = '' OR v_login ~ '\s' OR length(v_login) > 32 THEN
    RAISE EXCEPTION '班级账号不能有空格，且不超过 32 位';
  END IF;
  IF v_display = '' THEN
    SELECT name INTO v_display FROM class WHERE tag = v_tag;
  END IF;
  SELECT id INTO v_id FROM app_user WHERE role = 'class' AND class_tag = v_tag;
  IF EXISTS (
    SELECT 1 FROM app_user
    WHERE login_name = v_login AND (v_id IS NULL OR id <> v_id)
  ) THEN
    RAISE EXCEPTION '这个账号已经被占用';
  END IF;
  IF v_id IS NULL THEN
    IF p_password IS NULL OR length(p_password) < 8 THEN
      RAISE EXCEPTION '密码至少 8 位';
    END IF;
    INSERT INTO app_user (login_name, password_hash, display_name, role, class_tag)
    VALUES (v_login, app_hash_password(p_password), v_display, 'class', v_tag)
    RETURNING id INTO v_id;
  ELSE
    UPDATE app_user
    SET login_name = v_login,
        display_name = v_display
    WHERE id = v_id;
    IF p_password IS NOT NULL AND length(btrim(p_password)) > 0 THEN
      IF length(p_password) < 8 THEN
        RAISE EXCEPTION '密码至少 8 位';
      END IF;
      UPDATE app_user SET password_hash = app_hash_password(p_password) WHERE id = v_id;
    END IF;
  END IF;
  RETURN v_id;
END;
$$;

CREATE OR REPLACE FUNCTION app_set_user_status(p_user_id bigint, p_status text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
DECLARE
  v_role text;
BEGIN
  PERFORM app_require_admin();
  IF p_status NOT IN ('active', 'disabled') THEN
    RAISE EXCEPTION '状态只能是启用或停用';
  END IF;
  SELECT role INTO v_role FROM app_user WHERE id = p_user_id;
  IF NOT FOUND THEN
    RAISE EXCEPTION '账号不存在';
  END IF;
  IF v_role = 'student' THEN
    RAISE EXCEPTION '学生账号不在这里停用';
  END IF;
  IF p_user_id = app_uid() AND p_status = 'disabled' THEN
    RAISE EXCEPTION '不能停用自己';
  END IF;
  IF v_role = 'admin' AND p_status = 'disabled' AND (
    SELECT count(*) FROM app_user
    WHERE role = 'admin' AND status = 'active' AND id <> p_user_id
  ) = 0 THEN
    RAISE EXCEPTION '至少保留一个管理员';
  END IF;
  UPDATE app_user SET status = p_status WHERE id = p_user_id;
  IF p_status = 'disabled' THEN
    DELETE FROM app_session WHERE user_id = p_user_id;
  END IF;
END;
$$;

CREATE OR REPLACE FUNCTION app_admin_teachers()
RETURNS TABLE (
  user_id bigint,
  login_name text,
  display_name text,
  status text,
  classes jsonb
)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
BEGIN
  PERFORM app_require_admin();
  RETURN QUERY
  SELECT u.id, u.login_name, u.display_name, u.status,
         coalesce(
           jsonb_agg(
             jsonb_build_object(
               'class_tag', uc.class_tag,
               'class_name', c.name,
               'is_current', uc.is_current
             )
             ORDER BY c.tag
           ) FILTER (WHERE uc.ended_on IS NULL AND uc.class_tag IS NOT NULL),
           '[]'::jsonb
         )
  FROM app_user u
  LEFT JOIN user_class uc ON uc.user_id = u.id
  LEFT JOIN class c ON c.tag = uc.class_tag
  WHERE u.role = 'teacher'
  GROUP BY u.id
  ORDER BY u.login_name;
END;
$$;

CREATE OR REPLACE FUNCTION app_save_teacher(
  p_user_id bigint,
  p_login text,
  p_display text,
  p_password text,
  p_classes text[],
  p_current text
) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
DECLARE
  v_id bigint := p_user_id;
  v_login text := btrim(coalesce(p_login, ''));
  v_display text := btrim(coalesce(p_display, ''));
  v_current text := btrim(coalesce(p_current, ''));
  v_tag text;
BEGIN
  PERFORM app_require_admin();
  SELECT coalesce(array_agg(DISTINCT btrim(tag)), '{}')
  INTO p_classes
  FROM unnest(coalesce(p_classes, '{}')) AS wanted(tag)
  WHERE btrim(tag) <> '';
  IF p_classes IS NULL OR array_length(p_classes, 1) IS NULL THEN
    RAISE EXCEPTION '教师至少关联一个班级';
  END IF;
  IF v_current = '' OR NOT (v_current = ANY(p_classes)) THEN
    RAISE EXCEPTION '当前班要选在关联班级里';
  END IF;
  IF v_display = '' OR length(v_display) > 40 THEN
    RAISE EXCEPTION '教师姓名不能为空，且不超过 40 字';
  END IF;
  IF EXISTS (
    SELECT 1 FROM unnest(p_classes) AS wanted(tag)
    WHERE NOT EXISTS (SELECT 1 FROM class c WHERE c.tag = wanted.tag)
  ) THEN
    RAISE EXCEPTION '有班级不存在';
  END IF;

  IF v_id IS NULL THEN
    IF v_login = '' OR v_login ~ '\s' OR length(v_login) > 32 THEN
      RAISE EXCEPTION '教师账号不能有空格，且不超过 32 位';
    END IF;
    IF p_password IS NULL OR length(p_password) < 8 THEN
      RAISE EXCEPTION '密码至少 8 位';
    END IF;
    IF EXISTS (SELECT 1 FROM app_user WHERE login_name = v_login) THEN
      RAISE EXCEPTION '这个账号已经被占用';
    END IF;
    INSERT INTO app_user (login_name, password_hash, display_name, role)
    VALUES (v_login, app_hash_password(p_password), v_display, 'teacher')
    RETURNING id INTO v_id;
  ELSE
    IF NOT EXISTS (SELECT 1 FROM app_user WHERE id = v_id AND role = 'teacher') THEN
      RAISE EXCEPTION '只能维护教师账号';
    END IF;
    UPDATE app_user SET display_name = v_display WHERE id = v_id;
    IF p_password IS NOT NULL AND length(btrim(p_password)) > 0 THEN
      IF length(p_password) < 8 THEN
        RAISE EXCEPTION '密码至少 8 位';
      END IF;
      UPDATE app_user SET password_hash = app_hash_password(p_password) WHERE id = v_id;
    END IF;
  END IF;

  UPDATE user_class
  SET ended_on = CURRENT_DATE,
      is_current = false
  WHERE user_id = v_id
    AND ended_on IS NULL
    AND NOT (class_tag = ANY(p_classes));

  FOREACH v_tag IN ARRAY p_classes LOOP
    INSERT INTO user_class (user_id, class_tag, is_current, started_on)
    VALUES (v_id, v_tag, false, CURRENT_DATE)
    ON CONFLICT (user_id, class_tag) DO UPDATE
    SET ended_on = NULL,
        started_on = COALESCE(user_class.started_on, CURRENT_DATE);
  END LOOP;

  UPDATE user_class
  SET is_current = false
  WHERE user_id = v_id AND is_current;
  UPDATE user_class
  SET is_current = true
  WHERE user_id = v_id
    AND class_tag = v_current
    AND ended_on IS NULL;

  RETURN v_id;
END;
$$;

GRANT SELECT ON app_role TO zz_app;
GRANT SELECT (class_tag) ON app_user TO zz_app;

GRANT EXECUTE ON FUNCTION
  app_admin_roles(),
  app_admin_classes(),
  app_save_class(text, text),
  app_save_class_login(text, text, text, text),
  app_set_user_status(bigint, text),
  app_admin_teachers(),
  app_save_teacher(bigint, text, text, text, text[], text)
TO zz_app;

REVOKE ALL ON FUNCTION app_admin_roles() FROM PUBLIC;
REVOKE ALL ON FUNCTION app_admin_classes() FROM PUBLIC;
REVOKE ALL ON FUNCTION app_save_class(text, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION app_save_class_login(text, text, text, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION app_set_user_status(bigint, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION app_admin_teachers() FROM PUBLIC;
REVOKE ALL ON FUNCTION app_save_teacher(bigint, text, text, text, text[], text) FROM PUBLIC;
