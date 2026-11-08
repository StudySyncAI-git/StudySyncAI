@echo off
cd /d "D:\ͷ�Է籩\StudySync-AI\backend"
start "StudySync" /min ".venv\Scripts\python.exe" -m app.cli serve
timeout /t 6 /nobreak >nul
start "" "http://127.0.0.1:8710"
