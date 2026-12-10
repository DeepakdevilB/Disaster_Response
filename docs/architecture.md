# System Architecture, SRS Summary & Design (T-068)

## 1. System Overview & Non-Functional Requirements
**DisasterFlow AI** is an INR 0-budget, open-source emergency coordination platform designed for real-time citizen distress ingestion, AI-assisted triage, spatio-temporal deduplication, explainable priority scoring, and human-approved resource dispatch.

* **Zero Paid APIs:** No OpenAI, Google Maps, or commercial cloud ML APIs. All NLP, embeddings, CV, geocoding, and optimization run locally or via free OpenStreetMap Nominatim.
* **Non-Blocking Ingestion:** `POST /api/v1/incidents/reports` validates, persists, publishes an event, and returns **HTTP 202 Accepted** without running AI inference inside the HTTP request thread.
* **Deny-by-Default RBAC:** Four roles (`citizen`, `authority`, `rescue`, `admin`) enforced via FastAPI dependency guards (`backend/app/core/rbac.py`).
* **Human-in-the-Loop Safety:** AI predictions, local LLM summaries, and Hungarian resource recommendations are strictly **advisory**. Resource dispatch requires explicit authority approval, and prediction overrides require a logged reason.

---

## 2. High-Level Architecture
```
[React + Vite + Leaflet UI]
       │  HTTPS / WebSocket (WS /api/v1/ws) / SSE (/api/v1/events/stream)
       ▼
[Nginx Reverse Proxy] ──> [FastAPI Modular Monolith (Python 3.11+)]
                                 ├── PostgreSQL 16 + PostGIS + pgvector
                                 ├── Redis 7 (geocoding cache, blacklist)
                                 ├── RabbitMQ (async triage queue + DLQ)
                                 ├── MinIO (S3-compatible media storage)
                                 └── Prometheus (/metrics telemetry)
```

---

## 3. Core Database Schema (Low-Level Design)
Defined via SQLAlchemy 2 models and Alembic migrations (`backend/alembic/versions/`):

1. `users`: `id`, `name`, `email` (lowercase constraint), `phone`, `password_hash` (bcrypt), `role`, `is_active`.
2. `incidents`: Canonical merged emergencies (`title`, `description`, `category`, `severity`, `people_affected`, `priority_score` 0–100, `location` PostGIS `POINT`, `location_text`, `status`, `report_count`).
3. `incident_reports`: Raw citizen submissions (`incident_id`, `user_id`, `raw_text`, `idempotency_key`, `processing_state`, `processing_attempts`).
4. `ai_predictions`: Stored model outputs (`report_id`, `model_name`, `model_version`, `predicted_category`, `category_confidence`, `predicted_severity`, `severity_confidence`, `extracted_entities`, `override_category`, `override_severity`, `override_reason`).
5. `report_embeddings`: 384-d vectors (`pgvector` in Postgres, JSON array fallback in SQLite).
6. `resources`: Deployable units (`name`, `type`, `status`, `location`, `capacity`).
7. `assignments`: Resource-to-incident dispatch workflow (`recommended` -> `approved` -> `accepted` -> `in_progress` -> `completed` / `cancelled`) with partial unique index preventing double-booking an active resource.
8. `media`: Uploaded attachments (`report_id`, `object_key`, `mime_type`, `file_size`, `cv_label`, `cv_score`).
9. `audit_logs`: Append-only record of sensitive actions (overrides, approvals, broadcasts, status changes).

---

## 4. API Surface Summary (`/api/v1`)
* **Auth & Admin:** `POST /auth/register`, `POST /auth/login`, `POST /auth/refresh`, `POST /auth/logout`, `GET /users/me`, `GET/PATCH /admin/users`
* **Incidents & Reports:** `POST /incidents/reports` (202), `GET /incidents/reports/{id}`, `GET /incidents`, `GET /incidents/ranked`, `GET /incidents/{id}/priority-breakdown`, `PATCH /incidents/{id}/status`
* **AI & NLP/LLM:** `GET /predictions/reports/{id}`, `POST /predictions/{id}/override`, `POST /predictions/incidents/{id}/summarize`, `POST /predictions/incidents/nl-query`, `GET /predictions/situation-now`
* **Media & CV:** `POST /media/upload-url`, `GET /media/{id}`, `POST /media/analyze-preview`, `POST /media/{id}/analyze`
* **Resources & Allocations:** `GET/POST/PATCH /resources`, `POST /allocations/recommend`, `POST /allocations/{id}/approve`, `GET /assignments/mine`, `PATCH /assignments/{id}/status`
* **Analytics & Real-Time:** `GET /analytics/overview`, `WS /ws`, `GET /events/stream`, `POST /events/broadcast`
* **Infra:** `GET /health`, `GET /health/ready`, `GET /metrics`
