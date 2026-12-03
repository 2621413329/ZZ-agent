#!/bin/bash
# 在服务器上新建 zz_diagnosis。不改动已有库。
set -euo pipefail
cd /tmp

echo "===== databases before ====="
sudo -u postgres psql -c '\l'

if sudo -u postgres psql -d zz_diagnosis -tAc "SELECT to_regclass('public.app_user')" 2>/dev/null | grep -q app_user; then
  echo "zz_diagnosis 已建完，停止。不会覆盖。"
  exit 1
fi

APP_PW=$(python3 -c "import secrets; print(secrets.token_urlsafe(24))")
ADMIN_PW=$(python3 -c "import secrets; print(secrets.token_urlsafe(18))")

sudo -u postgres psql -v ON_ERROR_STOP=1 -v app_pw="$APP_PW" <<'SQL'
SELECT CASE
  WHEN EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'zz_app') THEN format(
    'ALTER ROLE zz_app WITH LOGIN PASSWORD %L',
    :'app_pw'
  )
  ELSE format(
    'CREATE ROLE zz_app LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS',
    :'app_pw'
  )
END
\gexec
SQL
sudo -u postgres psql -v ON_ERROR_STOP=1 -c "ALTER ROLE zz_app SET search_path = public"

if ! sudo -u postgres psql -tAc "SELECT 1 FROM pg_database WHERE datname = 'zz_diagnosis'" | grep -q 1; then
  sudo -u postgres psql -v ON_ERROR_STOP=1 -c "CREATE DATABASE zz_diagnosis WITH ENCODING 'UTF8' TEMPLATE template0 LC_COLLATE 'en_US.UTF-8' LC_CTYPE 'en_US.UTF-8'"
fi

sudo -u postgres psql -d zz_diagnosis -c "DROP SCHEMA IF EXISTS ext CASCADE"
sudo -u postgres psql -v ON_ERROR_STOP=1 -d zz_diagnosis -f /tmp/zz_schema.sql

sudo -u postgres psql -v ON_ERROR_STOP=1 -d zz_diagnosis -v admin_pw="$ADMIN_PW" <<'SQL'
INSERT INTO app_user (login_name, password_hash, display_name, role)
VALUES ('admin', app_hash_password(:'admin_pw'), '管理员', 'admin');
SQL

HBA=$(sudo -u postgres psql -tAc "SHOW hba_file")
cp -a "$HBA" "${HBA}.bak.zz_diagnosis"
python3 - "$HBA" <<'PY'
import sys
path = sys.argv[1]
text = open(path, encoding="utf-8").read()
rule = """# zz_diagnosis app login
local   zz_diagnosis  zz_app                     scram-sha-256
host    zz_diagnosis  zz_app  127.0.0.1/32       scram-sha-256
host    zz_diagnosis  zz_app  ::1/128            scram-sha-256
"""
if "zz_diagnosis  zz_app" not in text:
    open(path, "w", encoding="utf-8").write(rule + text)
PY
sudo -u postgres psql -c "SELECT pg_reload_conf()"

echo "===== verify row security ====="
sudo -u postgres psql -v ON_ERROR_STOP=1 -d zz_diagnosis -f /tmp/zz_verify_rls.sql
echo "RLS_OK"

if [ -f /tmp/zz_portraits.sql ]; then
  echo "===== import portraits ====="
  sudo -u postgres psql -v ON_ERROR_STOP=1 -d zz_diagnosis -f /tmp/zz_portraits.sql
fi

echo "===== login check ====="
PGPASSWORD="$APP_PW" psql -h 127.0.0.1 -U zz_app -d zz_diagnosis -v ON_ERROR_STOP=1 -v admin_pw="$ADMIN_PW" <<'SQL'
SELECT length(app_login('admin', :'admin_pw')) AS token_len;
SELECT role, display_name FROM app_whoami();
SELECT count(*) AS students FROM student;
SELECT count(*) AS classes FROM class;
SQL

umask 077
cat > /root/zz_diagnosis_credentials.txt <<EOF
host=127.0.0.1
database=zz_diagnosis
user=zz_app
password=$APP_PW
admin_login=admin
admin_password=$ADMIN_PW
EOF
chmod 600 /root/zz_diagnosis_credentials.txt

echo "===== databases after ====="
sudo -u postgres psql -c '\l'
echo "APP_PW=$APP_PW"
echo "ADMIN_PW=$ADMIN_PW"
echo "SETUP_OK"
