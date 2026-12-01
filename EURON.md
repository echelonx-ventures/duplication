# Duplication Finder

Full-stack platform to identify and remove duplicate files across local storage and cloud drives.

**Tech stack:** Python 3.12 + FastAPI (backend), React + Vite (frontend)

## Architecture

```
backend/
  main.py              # FastAPI app, routes
  scanner/
    local.py           # Local filesystem scanner (recursive, metadata, hashing)
    cloud/             # Cloud storage connectors
      google_drive.py  # Google Drive API
      dropbox.py       # Dropbox API
      onedrive.py      # OneDrive (Graph API)
      base.py          # Shared connector interface
  engine/
    detector.py        # Duplicate detection (size prefilter + SHA-256 + metadata)
    remover.py         # Safe delete, custom selection, preview
    models.py          # Data models (FileEntry, DuplicateGroup)
  security/
    auth.py            # Session-based auth
    validator.py       # Input validation, sanitization
  config.py            # Configuration, secrets handling
  requirements.txt
frontend/
  src/
    main.jsx
    App.jsx
    components/        # Scan triggers, results, selection, confirmation
    api.js             # API client
  index.html
  package.json
  vite.config.js
```

## Commands

```bash
# Backend
cd backend
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --reload --port 8000

# Frontend
cd frontend
npm install
npm run dev
```

## Security
- Session-based authentication (no API keys in URLs)
- Parameterised queries (SQLite)
- Input validation on all endpoints
- No secrets in logs
- TLS recommended in production

## Conventions
- Python: snake_case, type hints, docstrings
- JS/React: camelCase, functional components, hooks
- Small focused functions, one job each
- Tests in `backend/tests/` and `frontend/src/__tests__/`
