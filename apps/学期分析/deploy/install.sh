#!/bin/bash
set -euo pipefail

sed -i 's/@127.0.0.1:15432\//@127.0.0.1:5432\//' /home/dream/zzct/.env
chmod 600 /home/dream/zzct/.env
chown -R dream:dream /home/dream/zzct
chmod 755 /home/dream /home/dream/zzct /home/dream/zzct/web /home/dream/zzct/backend
chmod 644 /home/dream/zzct/web/*

if [ ! -x /home/dream/zzct/.venv/bin/python ]; then
  sudo -u dream /usr/local/bin/python3.10 -m venv /home/dream/zzct/.venv
fi
sudo -u dream /home/dream/zzct/.venv/bin/pip install -i https://pypi.org/simple fastapi uvicorn python-multipart openpyxl pypdf cursor-sdk pypinyin 'psycopg[binary]'

install -m 644 /home/dream/zzct/deploy/zz-semester.service /etc/systemd/system/zz-semester.service
systemctl daemon-reload
systemctl disable zz-semester.service
systemctl restart zz-semester.service
