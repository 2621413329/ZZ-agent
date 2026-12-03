@echo off
cd /d "%~dp0"
start "学期分析隧道" ssh -i "F:\360MoveData\Users\Administrator\Desktop\dream.pem" -o StrictHostKeyChecking=accept-new -N -L 127.0.0.1:15432:127.0.0.1:5432 root@39.106.134.222
timeout /t 2 /nobreak >nul
start "学期分析后端" py -3 "apps\学期分析\backend\main.py"
start "学期分析前端" py -3 -m http.server 8766 --directory "apps\学期分析\web" --bind 127.0.0.1
timeout /t 2 /nobreak >nul
start "" "http://127.0.0.1:8766/"
