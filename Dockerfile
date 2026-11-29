# JARVIS Nexus service image.
#
# Build from the repository root (the backend package lives in backend/):
#   docker build -t jarvis-nexus .
#   docker run -p 7860:7860 -e JARVIS_API_TOKEN=... jarvis-nexus
#
# Runs as a non-root user, keeps state in mounted volumes, and defaults to port
# 7860 because that is what Hugging Face Spaces expects; Render and Railway
# inject PORT and the command below honours it.

FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=7860 \
    JARVIS_DATA_DIR=/data \
    JARVIS_WORKSPACE=/workspace \
    PYTHONPATH=/app/backend

# Only the two packages the HTTP layer needs. The JARVIS code is copied in
# place and imported from the working directory, so the build never resolves a
# local wheel or downloads build-isolation tooling.
RUN pip install "fastapi>=0.110,<1" "uvicorn>=0.29,<1"

WORKDIR /app/backend
COPY backend/jarvis /app/backend/jarvis

RUN useradd --create-home --uid 10001 jarvis \
    && mkdir -p /data /workspace \
    && chown -R jarvis:jarvis /app /data /workspace

USER jarvis

EXPOSE 7860

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ.get('PORT', '7860') + '/healthz', timeout=4)"

CMD ["sh", "-c", "exec uvicorn jarvis.service.app:app --host 0.0.0.0 --port ${PORT:-7860} --proxy-headers"]
