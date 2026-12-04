# WhatsFlow Audit — WhatsApp Business Workflow Failure Tracker

**WhatsFlow Audit** turns fire-and-forget WhatsApp Business messaging pipelines into an observable, idempotent, recoverable workflow engine built for hospitality SaaS teams.

## Architecture Overview

- **Backend:** Python 3.13 (`uv`), Django 6.1, Django REST Framework, `drf-spectacular` (OpenAPI 3.0), `django-cors-headers`, `httpx`
- **Database & Async Execution:** PostgreSQL 16 (SQLite fallback for local dev), Celery 5, Redis 7, Celery Beat (60s stall watchdog)
- **Frontend:** React.js (Vite), React Router, TanStack Query, Lucide Icons
- **Infrastructure:** Docker & Docker Compose (`db`, `redis`, `web`, `worker`, `beat`, `frontend`)

## 6 Core Reliability Guarantees

1. **Destination API Timeout Recovery:** Classifies `httpx` timeouts/429/5xx as `transient` and schedules Celery exponential-backoff retries; escalates with alerts if retries exhaust.
2. **Duplicate Webhook Protection:** Enforces tenant-scoped DB uniqueness (`tenant + idempotency_key` & `tenant + wamid`) on `WebhookEvent`, incrementing `duplicate_count` without re-sending guest messages.
3. **Silent Delivery Failure Tracking:** Ingests Meta `statuses` webhooks (`sent` → `delivered` → `read` / `failed`), capturing Meta error codes (e.g., `131026`).
4. **Tracked Redirects:** Routes booking links through `/r/<token>/` to log click timestamps, increment click counts, and flag broken redirect URLs (`410 Gone`).
5. **Stalled Mid-Journey Watchdog:** Celery Beat task `detect_stalled_workflows_task` marks inactive runs `stalled` once `tenant.stall_timeout_seconds` elapses.
6. **Audited Manual Recovery:** `POST /api/v1/workflows/<id>/retry/` uses `select_for_update()` to safely resume from the failed step and appends an immutable `AuditLog` record.

---

## Option A: Quick Local Development (No Docker Required)

Uses SQLite + `CELERY_TASK_ALWAYS_EAGER=true`.

### 1. First-time Backend Setup & Seeding
```powershell
cd backend
uv sync
uv run python manage.py migrate
$env:CELERY_TASK_ALWAYS_EAGER = "true"
uv run python manage.py seed_demo
```

### 2. First-time Frontend Install
```powershell
cd frontend
npm install
```

### 3. Launch Both Servers Together
From `whatsflow-audit/`:
```powershell
.\start-dev.ps1
```
- **React Operations Console:** `http://localhost:5173`
- **Django API Root & Swagger Docs:** `http://127.0.0.1:8000/` and `http://127.0.0.1:8000/api/docs/`

---

## Option B: Full Distributed Stack with Docker Compose

Runs PostgreSQL, Redis, Django (`web`), Celery (`worker`), Celery Beat (`beat`), and Nginx + React (`frontend`):

```powershell
cd whatsflow-audit
docker compose up --build
```

- **React Operations Console:** `http://localhost:5173`
- **Django API & Swagger UI:** `http://localhost:8000/api/docs/`

---

## Automated Tests & Linting

### Backend (`pytest` + `ruff`)
```powershell
cd backend
uv run ruff check .
uv run pytest
```

### Frontend (`oxlint` + `vite build`)
```powershell
cd frontend
npm run lint
npm run build
```
