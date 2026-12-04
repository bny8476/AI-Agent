# API Reference

Base URL: `http://127.0.0.1:8000`

## Health & Chat
- `GET /api/health` — Service health and active provider/model.
- `POST /api/chat` — ChatGPT mode (`ChatAgent`).
- `POST /api/codex` — Codex mode (`CodexAgent` with `ContextBuilder` when `project_id` is provided).

## Conversations
- `POST /api/conversations` — Create conversation.
- `GET /api/conversations` — List conversations.
- `GET /api/conversations/{id}` — Get conversation.
- `PATCH /api/conversations/{id}` — Rename or archive conversation.
- `DELETE /api/conversations/{id}` — Delete conversation.
- `POST /api/conversations/{id}/messages` — Save message.
- `GET /api/conversations/{id}/messages` — List messages.

## Projects & Search
- `POST /api/projects` / `GET /api/projects` / `GET /api/projects/{id}`
- `POST /api/search` — Search files, code, and symbols.
