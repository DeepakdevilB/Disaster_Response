# PostgreSQL 16 + pgvector + PostGIS 3, in a single image.
# Uses pgvector/pgvector:pg16 (Debian bookworm with active PGDG apt repo)
# and installs PostGIS 3 for PostgreSQL 16.
FROM pgvector/pgvector:pg16

RUN apt-get update \
    && apt-get install -y --no-install-recommends postgresql-16-postgis-3 \
    && rm -rf /var/lib/apt/lists/*
