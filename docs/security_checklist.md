# OWASP Top-10 Security & Hardening Checklist (T-064)

| OWASP Category | Control Implemented in DisasterFlow | Verification |
| :--- | :--- | :--- |
| **A01 Broken Access Control** | Deny-by-default 4-role RBAC (`citizen`, `authority`, `rescue`, `admin`) + token blacklist on logout | `test_rbac.py`, `test_security_audit.py` |
| **A02 Cryptographic Failures** | `bcrypt` password hashing; HS256 signed JWT access/refresh tokens; production guard against placeholder secrets | `test_security.py`, `test_security_audit.py` |
| **A03 Injection** | Strictly parameterized SQLAlchemy 2 ORM queries; Pydantic schema validation; NL query maps to validated filter objects (zero raw SQL) | `test_nl_query.py`, `test_security_audit.py` |
| **A04 Insecure Design** | Non-blocking HTTP 202 ingestion; advisory-only AI/LLM/Hungarian outputs requiring human commander approval + immutable audit logs | `test_predictions_api.py`, `test_phase3_engine.py` |
| **A05 Security Misconfiguration** | Explicit CORS origin allowlist; generic `500 Internal server error` responses suppressing tracebacks; `.env` excluded in `.gitignore` | `test_health.py`, `security_audit.py` |
| **A07 Identification & Auth** | Per-role rate limiting (`HTTP 429` + `Retry-After`) protecting endpoints from brute force and spam bursts | `test_hardening.py` |
| **A09 Logging & Monitoring** | Structured JSON access/audit logging with `X-Request-ID` propagation + `/metrics` Prometheus telemetry | `test_logging.py`, `test_hardening.py` |
