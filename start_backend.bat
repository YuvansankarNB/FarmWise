@echo off
cd /d "%~dp0backend"
echo ========================================================
echo Starting FarmwiseAI FastAPI Backend Server...
echo API ^& Docs: http://127.0.0.1:8000/docs
echo ========================================================
if exist "C:\Users\yuvan\AppData\Local\Programs\Python\Python310\python.exe" (
    "C:\Users\yuvan\AppData\Local\Programs\Python\Python310\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
) else (
    python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
)
pause
