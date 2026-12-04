# MyCodeAI Backend

FastAPI backend powering ChatGPT mode, Codex mode, project workspace management, search tools, and SQLite conversation persistence.

## Setup
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

## Run Server
```powershell
cd ..
.\backend\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --reload
```
API docs: `http://127.0.0.1:8000/docs`

## Run Tests
```powershell
.\backend\.venv\Scripts\python.exe -m pytest backend/tests -v
```
