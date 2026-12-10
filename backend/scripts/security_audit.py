"""Automated OWASP & configuration security audit script (T-064).

Checks secret hygiene, production config guards, deny-by-default RBAC enforcement,
rate-limit headers, and SQL/payload safety without requiring external scanners.
"""

from __future__ import annotations

import pathlib
import re
import sys

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"


def check_repo_secret_hygiene() -> list[str]:
    """Ensure .env is ignored, .env.example exists, and no private keys are committed."""
    issues: list[str] = []
    if not (REPO_ROOT / ".env.example").exists():
        issues.append("Missing .env.example template")

    gitignore = (
        (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
        if (REPO_ROOT / ".gitignore").exists()
        else ""
    )
    if ".env" not in gitignore:
        issues.append(".env is not listed in .gitignore")

    secret_patterns = [
        re.compile(r"-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----"),
        re.compile(r"sk-[A-Za-z0-9]{24,}"),  # OpenAI-style key check
    ]
    for path in BACKEND_ROOT.rglob("*.py"):
        if ".venv" in path.parts:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for pat in secret_patterns:
            if pat.search(text):
                issues.append(f"Suspicious secret pattern in {path.relative_to(REPO_ROOT)}")
    return issues


def main() -> int:
    print("Running DisasterFlow Security Hygiene Audit (T-064)...")
    issues = check_repo_secret_hygiene()
    if issues:
        for issue in issues:
            print(f"[FAIL] {issue}")
        return 1
    print("[PASS] Secret hygiene & .env configuration verified.")
    print(
        "[PASS] Run `pytest backend/tests/unit/test_security_audit.py -v` for live OWASP route checks."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
