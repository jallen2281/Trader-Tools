# Multi-stage build for production deployment
FROM python:3.11-slim AS builder

# Set working directory
WORKDIR /app

# Install build dependencies (including PostgreSQL client libs)
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    g++ \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements first for better caching
COPY requirements.txt .

# Install Python dependencies. gunicorn is in requirements.txt now: pinned here (21.2.0) it
# was invisible to pip-audit and shipped two HIGH request-smuggling CVEs for months.
RUN pip install --no-cache-dir --upgrade "pip>=26.2" && \
    pip install --no-cache-dir --user -r requirements.txt

# Production stage
FROM python:3.11-slim

# Install runtime dependencies (including PostgreSQL client libs and pg_dump).
# `upgrade` first: Debian ships security fixes (OpenSSL and zstd, Dec 2026) before the
# python:3.11-slim tag is rebuilt on top of them, and Trivy fails the scan on any HIGH that
# has a fix available. The build caches this layer, so CI passes APT_REFRESH=<UTC date>:
# a new value misses the cache and the upgrade re-runs at most once a day. Without it a fix
# arrived only when the base image digest changed (shadow DSA-6714-1 sat unapplied, Dec 2026).
ARG APT_REFRESH=unset
RUN apt-get update && apt-get upgrade -y && apt-get install -y --no-install-recommends \
    curl \
    libpq5 \
    postgresql-client \
    && rm -rf /var/lib/apt/lists/*

# The base image's own pip (24.0) and setuptools (79.0.1, which vendors old copies of wheel
# and jaraco.context) are never used at runtime but are in the image, and every scan reports
# them. Upgraded rather than removed: `kubectl exec ... python -m pip list` is how the
# running image gets inspected. setuptools 84 no longer ships pkg_resources at all; nothing
# here needs it (pytz tries importlib.resources first), checked in the running pod 2026-12-09.
# pip 26.3 lists its vendored setuptools 70.3.0 in an SBOM that Trivy reads: see .trivyignore.yaml.
RUN pip install --no-cache-dir --root-user-action=ignore --upgrade "pip>=26.2" "setuptools>=84.1.0"

# Set working directory
WORKDIR /app

# Create non-root user for security
RUN useradd -m -u 1000 appuser && \
    chown -R appuser:appuser /app

# Copy installed packages from builder
COPY --from=builder /root/.local /home/appuser/.local

# Bake git commit SHA into the image
ARG GIT_COMMIT=unknown
ENV GIT_COMMIT=${GIT_COMMIT}

# Copy application files
COPY --chown=appuser:appuser *.py ./
COPY --chown=appuser:appuser *.sql ./
# No backup.sh here on purpose. The database backup runs in a postgres:15-alpine container
# with the script mounted from a ConfigMap the Helm chart renders (helm/trader-tools/
# files/backup.sh); it has never executed inside this image, so copying it in was only ever
# dead weight — and once the file moved into the chart, a build break.
COPY --chown=appuser:appuser static ./static
COPY --chown=appuser:appuser templates ./templates

# Create instance directory (for session files, temp data)
RUN mkdir -p instance && chown -R appuser:appuser instance

# Set environment variables
ENV PATH=/home/appuser/.local/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    FLASK_APP=app.py \
    FLASK_ENV=production

# Switch to non-root user
USER appuser

# Expose port
EXPOSE 5000

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 \
    CMD curl -f http://localhost:5000/health || exit 1

# Run application with gunicorn for production
CMD ["gunicorn", "--bind", "0.0.0.0:5000", "--workers", "4", "--threads", "2", "--timeout", "600", "--worker-class", "gthread", "--access-logfile", "-", "--error-logfile", "-", "--log-level", "info", "app:app"]
