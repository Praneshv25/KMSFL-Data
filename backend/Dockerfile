# syntax=docker/dockerfile:1.7

# ---------- Build dependencies ----------
FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# System deps: nothing heavy needed, but ca-certs is useful for outbound TLS.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates \
 && rm -rf /var/lib/apt/lists/*

# Install Python deps first for layer cache.
COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt \
 && pip install --no-cache-dir "uvicorn[standard]" "gunicorn"

# Copy the backend source and the baked-in SQLite DB.
COPY backend /app/backend
COPY data/espn_fantasy.db /app/data/espn_fantasy.db

# Create a non-root user.
RUN useradd --create-home --uid 10001 appuser \
 && chown -R appuser:appuser /app
USER appuser

# Cloud Run injects $PORT (default 8080).
ENV PORT=8080
EXPOSE 8080

# One uvicorn worker is plenty for a read-only SQLite API with
# Cloud Run scaling out concurrent instances. Tune if you hit CPU limits.
CMD ["sh", "-c", "exec uvicorn backend.main:app --host 0.0.0.0 --port ${PORT}"]
