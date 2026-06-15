@echo off
set PYTHONUNBUFFERED=1
cd /d E:\01_Projects\TestGenAI_V1.3\backend
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":8000"') do taskkill /PID %%a /F 2>nul
timeout /t 1 /nobreak >nul
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --log-level info
