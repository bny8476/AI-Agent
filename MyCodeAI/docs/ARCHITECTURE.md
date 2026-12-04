# Architecture

## Overview
- **Frontend (`frontend/`)**: React + TypeScript + Vite + Tailwind CSS v4.
  - `App.tsx`: Main workspace (ChatGPT & Codex modes, split-screen `DocumentPreview`, sidebar, settings, projects).
  - `services/api.ts`, `conversations.ts`, `projects.ts`, `search.ts`: Typed API clients.
- **Backend (`backend/app/`)**: FastAPI + Pydantic + SQLAlchemy (SQLite).
  - `agent/`: `ChatAgent`, `CodexAgent`, `ContextBuilder`, `ToolRegistry`.
  - `tools/search/`: `search_files.py`, `search_code.py`, `search_symbols.py`.
  - `security/`: `PathValidator` and `command_runner.py`.
  - `database/`: SQLite connection, ORM models (`User`, `Project`, `Conversation`, `Message`, `UserSetting`), and repositories.
