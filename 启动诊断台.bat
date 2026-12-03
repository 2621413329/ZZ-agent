@echo off
cd /d "%~dp0apps\诊断台"
python server.py
if errorlevel 1 pause
