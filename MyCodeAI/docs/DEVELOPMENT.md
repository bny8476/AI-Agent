# Development & Testing

## Environment Configuration
- Backend: copy `backend/.env.example` to `backend/.env`.
- Frontend: `frontend/.env` with `VITE_API_BASE_URL=http://127.0.0.1:8000`.

## Running Tests
### Backend
```powershell
.\backend\.venv\Scripts\python.exe -m pytest backend/tests -v
```

### Frontend Build
```powershell
cd frontend
npm run build
```
