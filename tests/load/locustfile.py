"""Locust load-testing harness for DisasterFlow API (T-062).

Simulates realistic emergency burst traffic across citizens, authority dispatchers,
and monitoring scrapers.

Run interactively:
    locust -f tests/load/locustfile.py --host http://localhost:8000

Run headless (example: 200 users, ramp 20/s, 1 minute):
    locust -f tests/load/locustfile.py --host http://localhost:8000 --headless -u 200 -r 20 -t 1m
"""

from __future__ import annotations

import random
import uuid

from locust import HttpUser, between, task

SAMPLE_REPORTS = [
    ("Yamuna flood water rising", "Water reached knee level near Usmanpur bank, 4 people stranded", 28.6812, 77.2541),
    ("Mayapuri factory fire", "Thick chemical smoke and flames near solvent plant Phase II", 28.6289, 77.1126),
    ("AIIMS flyover accident", "Two cars collided on Ring Road flyover, 3 passengers injured", 28.5672, 77.2100),
    ("Chandni Chowk wall collapse", "Old masonry wall fell near market lane, 2 trapped", 28.6562, 77.2307),
    ("Rohini power wire snapped", "Live 11kV wire sparking over flooded road near Sector 14", 28.7180, 77.1320),
]


class CitizenDistressUser(HttpUser):
    """Simulates citizens submitting distress reports and checking liveness."""

    weight = 4
    wait_time = between(0.5, 2.0)

    def on_start(self) -> None:
        unique = uuid.uuid4().hex[:8]
        self.email = f"load_citizen_{unique}@disasterflow.local"
        self.password = f"LoadTest!{unique}"

        self.client.post(
            "/api/v1/auth/register",
            json={
                "name": f"Load Citizen {unique}",
                "email": self.email,
                "password": self.password,
                "role": "citizen",
            },
            name="/api/v1/auth/register",
        )
        login = self.client.post(
            "/api/v1/auth/login",
            data={"username": self.email, "password": self.password},
            name="/api/v1/auth/login",
        )
        token = login.json().get("access_token", "") if login.status_code == 200 else ""
        self.headers = {"Authorization": f"Bearer {token}"} if token else {}

    @task(3)
    def submit_distress_report(self) -> None:
        if not self.headers:
            return
        title, desc, lat, lon = random.choice(SAMPLE_REPORTS)
        headers = {**self.headers, "Idempotency-Key": str(uuid.uuid4())}
        self.client.post(
            "/api/v1/incidents/reports",
            headers=headers,
            json={
                "title": title,
                "raw_text": desc,
                "location_lat": lat + random.uniform(-0.005, 0.005),
                "location_lon": lon + random.uniform(-0.005, 0.005),
                "location_text": title,
            },
            name="/api/v1/incidents/reports",
        )

    @task(1)
    def check_health(self) -> None:
        self.client.get("/health", name="/health")


class CommandMonitorUser(HttpUser):
    """Simulates command-center dashboards polling metrics and open health."""

    weight = 1
    wait_time = between(1.0, 3.0)

    @task(2)
    def scrape_metrics(self) -> None:
        self.client.get("/metrics", name="/metrics")

    @task(1)
    def check_health(self) -> None:
        self.client.get("/health", name="/health")
