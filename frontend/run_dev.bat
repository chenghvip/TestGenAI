@echo off
set PYTHONUNBUFFERED=1
cd /d E:\01_Projects\TestGenAI_V1.1\frontend
npm run dev > vite.log 2>&1
