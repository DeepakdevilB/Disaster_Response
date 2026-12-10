# Project Handoff Context — DisasterFlow AI

> **Purpose of this file:** Upload or paste this document into ChatGPT (or any coding assistant) so it immediately has complete context of what we are building, how it is architected, what has already been completed and verified, and what remains.

---

## 1. Project Overview
* **Title:** Intelligent Disaster Response & Emergency Coordination Platform (**DisasterFlow AI**)
* **Type:** Final-Year B.Tech Major Project
* **Repository:** `https://github.com/DeepakdevilB/Disaster_Response.git` (branch `main`, latest verified commit `abc715a`)
* **Problem Solved:** During sudden disasters (flash floods, fires, collapses, mass-casualty accidents), emergency control rooms get flooded with duplicate calls, lack objective priority rankings, and struggle to match vehicles manually. DisasterFlow AI automates triage, deduplication, geocoding, transparent scoring, and optimal vehicle matching at **zero software/API cost**.

---

## 2. Hard Constraints & Architecture Rules (DO NOT VIOLATE)
1. **INR 0 Budget:** Only free and open-source software (FOSS). **No paid APIs** (no OpenAI, no Google Maps, no AWS/cloud ML). All AI/LLM/embeddings/CV run locally; mapping uses Leaflet + OpenStreetMap + Nominatim.
2. **Non-Blocking Ingestion:** `POST /api/v1/incidents/reports` validates input, enforces idempotency keys, saves the raw report, publishes an event to RabbitMQ, and returns **HTTP 202 Accepted** immediately. Never run AI inference inside the citizen request thread.
3. **Deny-by-Default RBAC:** Four roles: `citizen`, `authority`, `rescue`, `admin`.
4. **Human-in-the-Loop (HITL) Safety:**
   * AI predictions, Ollama summaries, and Hungarian resource recommendations are **strictly advisory** — the system **never auto-dispatches** resources. An `authority` must approve recommendations.
   * Authorities can override AI category/severity with a mandatory reason logged to `audit_logs`.
   * Natural-language queries (`T-053`) compile strictly to a Pydantic filter schema (`NaturalLanguageFilter`) applied via SQLAlchemy ORM — **never generate or execute raw SQL**.
   * Computer Vision fusion (`T-052`) can escalate severity upward when severe damage is detected, **never downgrade** an urgent text report.
5. **Explainable Priority Scoring:** Uses an auditable 6-factor linear formula (0–100) returning per-factor point breakdowns, not a black-box neural score.
6. **Honesty & Testing:** Never fake metrics or test results. Keep tests passing (`pytest`), `ruff` clean, and `oxlint`/Vite build clean on every change.

---

## 3. Tech Stack
* **Backend:** FastAPI (Python 3.11 in Docker / Python 3.12 local venv `backend/.venv`), SQLAlchemy 2, Alembic, Kombu/RabbitMQ, Redis 7, MinIO (S3-compatible storage).
* **Database:** PostgreSQL 16 + PostGIS + `pgvector` (with SQLite compatibility fallbacks in `backend/app/db/types.py` for unit tests and local Dockerless runs).
* **Frontend:** React 19 + Vite 8 + TypeScript + Leaflet + OpenStreetMap (`frontend/`).
* **AI / ML / Optimization:**
  * `scikit-learn`: TF-IDF + Logistic Regression (`category_tfidf_logreg` v1.0.0) and hybrid text+features (`severity_hybrid_logreg` v1.0.0).
  * `sentence-transformers`: 384-d `paraphrase-multilingual-MiniLM-L12-v2` (with deterministic offline SHA-256 + crisis-cluster hashing fallback).
  * `PyTorch` + `torchvision`: `MobileNetV3-Small` disaster image classifier (`ml/models/disaster_mobilenetv3.pt` when present, with offline RGB/luminance/edge heuristic fallback).
  * `Ollama`: Local `llama3:latest` for JSON summarization and optional NL query parsing, with deterministic fallbacks when offline.
  * `SciPy`: `scipy.optimize.linear_sum_assignment` (Hungarian algorithm) for bipartite resource matching.
* **DevOps & Observability:** Docker Compose, Nginx reverse proxy, Prometheus `/metrics`, Locust load test script, OWASP security test suite.

---

## 4. What Is Already Implemented & Verified

### Phases 1–4 + Hardening + Core Docker + Phase 6 Technical Docs (DONE)
* **Backend (`backend/app/`):**
  * `api/auth.py`, `api/users.py`, `api/admin.py`, `core/security.py`, `core/rbac.py`: Register/login/refresh/logout, bcrypt + JWT, Redis token blacklist, 4-role RBAC.
  * `api/incidents.py`, `modules/incidents/priority.py`: HTTP 202 ingestion, `GET /incidents/ranked`, `GET /incidents/{id}/priority-breakdown` (35% Severity, 20% People, 20% Life Threat, 10% Waiting Time, 10% Resource Need, 5% Location Risk).
  * `ai/category_classifier.py`, `ai/severity_classifier.py`, `ai/entity_extractor.py`, `ai/summarizer.py`, `workers/ai_worker.py`: Bilingual English/Hinglish NLP triage + Ollama/fallback summarizer.
  * `modules/ai/embeddings.py`, `modules/ai/dedup.py`, `services/geocoder.py`: 384-d embeddings, spatio-temporal clustering (`cosine >= 0.75`, `distance <= 1.5 km`, `time <= 2h`), Nominatim + Redis cache + local Delhi NCR gazetteer.
  * `modules/resources/allocator.py`, `api/allocations.py`: SciPy Hungarian matcher with domain compatibility penalties (`10000.0` km for incompatible pairs like boat-to-fire) and human approval + responder status workflow (`/assignments/mine`, `/assignments/{id}/status`).
  * `modules/realtime/`, `api/ws.py`: WebSocket (`WS /api/v1/ws`), SSE (`GET /api/v1/events/stream`), and authority broadcast alerts (`POST /api/v1/events/broadcast`).
  * `modules/analytics/service.py`, `api/analytics.py`: `GET /api/v1/analytics/overview` (dispatch latency, resolution time, dedup reduction %, fleet utilization, hotspots).
  * `ai/cv_classifier.py`, `api/media.py`: MobileNetV3-Small + visual fallback (`POST /media/analyze-preview`, `POST /media/{id}/analyze` with incident escalation).
  * `ai/nl_query.py`, `api/predictions.py`: Safe NL query (`POST /predictions/incidents/nl-query`) and DB-grounded global briefing (`GET /predictions/situation-now`).
  * `core/rate_limit.py`, `core/metrics.py`, `core/middleware.py`: Per-role ASGI rate limiter (`429`) + Prometheus `/metrics`.
* **Frontend (`frontend/src/`):**
  * `App.tsx`, `api/client.ts`, `api/websocket.ts`: Live WebSocket auto-reconnect, broadcast banners, 6 main tabs.
  * `components/EmergencyMap.tsx`: Leaflet map with `Live Pins`, `Heatmap`, and `1.5km Clusters` modes.
  * `components/AuthorityDashboard.tsx`: Triage feed, Zone filter, AI Filter (NL query), Situation Now briefing, 6-factor priority breakdown, AI override form, and Broadcast Alert composer.
  * `components/CitizenPortal.tsx`: Distress submission + GPS + tracking.
  * `components/ResourcePanel.tsx`: Fleet status + **Run Hungarian Allocation** + **Approve Dispatch**.
  * `components/RescuePortal.tsx` + `public/manifest.webmanifest`: Mobile PWA field responder view with OSM turn-by-turn directions & field notes.
  * `components/AnalyticsPanel.tsx`: KPIs, hazard bars, hotspots, CSV export.
  * `components/ModelDiagnostics.tsx`: Evaluation metrics display.
* **Infrastructure & Scripts:**
  * `docker-compose.yml`, `backend/Dockerfile`, `frontend/Dockerfile`, `infra/postgres/Dockerfile` (`pgvector/pgvector:pg16` + `postgresql-16-postgis-3`), `infra/nginx/nginx.conf`, `infra/prometheus/prometheus.yml` (using `cgr.dev/chainguard/minio:latest` since Docker Hub `minio/minio` was unavailable).
  * `backend/scripts/demo_phase3.py` (end-to-end Milestone M3 CLI demo), `backend/scripts/run_local_sqlite.py` (seeded Dockerless SQLite server), `backend/scripts/evaluate_models.py`, `backend/scripts/security_audit.py`, `tests/load/locustfile.py`.
* **Docs Created:**
  * `docs/architecture.md`, `docs/ml_report.md`, `docs/viva_prep.md`, `docs/security_checklist.md`, `docs/research_paper.html` (printable research paper), `data/reports/model_evaluation_report.md`.

---

## 5. Observed Verification & Metrics (Honest Baseline)
* **Backend Unit Tests:** `150 passed` (`backend\.venv\Scripts\pytest backend\tests\unit\ -q`) using SQLite.
* **Backend Lint:** `ruff check` & `ruff format --check` pass across all `115` files.
* **Frontend Build & Lint:** `npm run build` (`vite build`) and `npm run lint` (`oxlint` — `0 warnings, 0 errors` on `13` files).
* **NLP Evaluation (`data/reports/model_evaluation_report.md`, 400-sample synthetic English/Hinglish dataset, 80/20 split):**
  * `category_tfidf_logreg`: `93.75%` Accuracy, `0.9380` Macro-F1.
  * `severity_hybrid_logreg`: `98.75%` Accuracy, `1.0000` CRITICAL Recall (20/20).
* **Live Docker Stack:** All 8 containers (`postgres`, `redis`, `rabbitmq`, `minio`, `api`, `frontend`, `nginx`, `prometheus`) + `migrate` built and passed `/health` and `/health/ready` (`HTTP 200`).
  * *Local machine note:* The user runs another project (`healconnect`) on ports `5432`/`6379` and has local listeners on `8000`/`8080`, so `.env` (gitignored) sets `HOST_POSTGRES_PORT=5433`, `HOST_REDIS_PORT=6380`, `HOST_API_PORT=8001`, `HOST_HTTP_PORT=8088`.

---

## 6. What Remains / Optional Next Steps
1. **Integration & Load Benchmarks (`T-062`, `T-063`, `T-065`):**
   * Run `pytest -m integration` against Docker Postgres (`REQUIRE_INTEGRATION=1`).
   * Run live Locust load benchmark (`tests/load/locustfile.py`) against the Docker stack and record RPS / P95 latency.
   * Optional: wire Redis-backed distributed rate limiting (`rate_limit.py`) & Redis Pub/Sub (`realtime/bus.py`) if scaling to multiple API replicas.
2. **Real-World ML Fine-Tuning (Optional Improvement):**
   * Train/fine-tune `MobileNetV3-Small` weights (`ml/models/disaster_mobilenetv3.pt`) on a real flood/damage dataset (currently uses visual heuristic fallback when `.pt` weights are absent).
   * Benchmark NLP classifiers on real public crisis datasets (e.g., CrisisLex / HumAID).
3. **Final College Submission Artifacts (`T-070`, `T-071`, `T-072`):**
   * Format final Thesis Report PDF and PPT presentation slides using the college's official template + live screenshots and backup demo recording.

---

## 7. Quick Commands Cheat Sheet (Windows PowerShell)
```powershell
# Run all 150 backend unit tests
backend\.venv\Scripts\pytest backend\tests\unit\ -q

# Run Milestone M3 end-to-end intelligence demo
backend\.venv\Scripts\python.exe backend\scripts\demo_phase3.py

# Run WITHOUT Docker (seeded SQLite backend + React dev server)
backend\.venv\Scripts\python.exe backend\scripts\run_local_sqlite.py
cd frontend ; npm run dev

# Run FULL Docker stack (with Nginx on HOST_HTTP_PORT, e.g. 8088 or 8080)
docker compose up -d --build --wait
```
