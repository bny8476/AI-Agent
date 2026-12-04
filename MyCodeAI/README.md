# MyCodeAI (Agentra)

Codebase-aware AI workspace with **ChatGPT** (general assistant + document/slide preview) and **Codex** (project-aware software engineering agent) modes.

## Quick Start

### Backend
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
cd ..
.\backend\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --reload
```

### Frontend
```powershell
cd frontend
npm install
npm run dev
```

## Documentation
- [Architecture](docs/ARCHITECTURE.md)
- [API Reference](docs/API.md)
- [Security](docs/SECURITY.md)
- [Development & Testing](docs/DEVELOPMENT.md)
- [Backend README](backend/README.md)
