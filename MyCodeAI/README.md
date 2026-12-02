# MyCodeAI

Codebase-Aware AI Coding Agent (Phase 1: Basic AI Coding Chat).

## Phase 1 Architecture

- **Backend**: FastAPI + Pydantic + modular `LLMProvider` abstraction (`openai`, `anthropic`, `gemini`, `ollama`, `mock`)
- **Frontend**: React + TypeScript + Vite chat workspace

## Prerequisites

- Python 3.11+
- Node.js 18+ and npm

## Setup Instructions

### 1. Configure Environment Variables

```bash
cp .env.example .env
```

Edit `.env` and set `LLM_PROVIDER`, `LLM_MODEL`, and `LLM_API_KEY` (or use `LLM_PROVIDER=mock` to test without an external API key).

### 2. Backend Setup

```bash
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# macOS/Linux:
# source .venv/bin/activate

pip install -r requirements.txt
uvicorn backend.app.main:app --reload --host 0.0.0.0 --port 8000
```

Backend API will be available at `http://localhost:8000` (docs at `http://localhost:8000/docs`).

### 3. Frontend Setup

```bash
cd frontend
npm install
npm run dev
```

Frontend will be available at `http://localhost:5173`.

## Running Tests

From the `MyCodeAI` root directory:

```bash
pytest backend/tests
```
