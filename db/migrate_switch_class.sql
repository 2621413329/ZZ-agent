-- 同一条 UPDATE 里先把新班标成当前、旧班还是当前时，会撞上 user_class_one_current。
-- 先全部清掉，再标目标班。

CREATE OR REPLACE FUNCTION app_switch_class(p_class text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
DECLARE
  v_uid bigint;
BEGIN
  SELECT u.id INTO v_uid
  FROM app_session s
  JOIN app_user u ON u.id = s.user_id
  WHERE s.token = current_setting('app.token', true)
    AND s.expires_at > now()
    AND u.status = 'active'
    AND u.role = 'teacher';
  IF v_uid IS NULL THEN
    RAISE EXCEPTION '只有教师可以切换当前班';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM user_class
    WHERE user_id = v_uid AND class_tag = p_class AND ended_on IS NULL
  ) THEN
    RAISE EXCEPTION '没有这个班的在任关联';
  END IF;
  UPDATE user_class
  SET is_current = false
  WHERE user_id = v_uid AND is_current;
  UPDATE user_class
  SET is_current = true
  WHERE user_id = v_uid AND class_tag = p_class AND ended_on IS NULL;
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
