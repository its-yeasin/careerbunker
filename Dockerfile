# syntax=docker/dockerfile:1
# CareerBunker — single image used for the API, the worker and the scheduler.
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    FRONTEND_DIR=/app/frontend \
    STORAGE_LOCAL_PATH=/data/storage \
    DATABASE_URL=sqlite:////data/careerbunker.db

RUN groupadd --system careerbunker && useradd --system --gid careerbunker --home /app careerbunker \
 && mkdir -p /data/storage && chown -R careerbunker:careerbunker /data

WORKDIR /app/backend
COPY backend/requirements.txt ./requirements.txt
RUN pip install -r requirements.txt

COPY backend/ /app/backend/
COPY frontend/ /app/frontend/
RUN python -m compileall -q app && chown -R careerbunker:careerbunker /app

USER careerbunker
VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4).status == 200 else 1)"

# Default: API server. Override the command for workers: `python -m app.cli worker`
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*", "--workers", "2"]
