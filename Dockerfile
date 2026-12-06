FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp \
    UV_CACHE_DIR=/tmp/uv-cache \
    DATABASE_PATH=/data/agent_inbox.sqlite3

WORKDIR /app
COPY backend/pyproject.toml ./
RUN pip install --no-cache-dir fastapi>=0.115.0 "uvicorn[standard]>=0.32.0"
COPY backend/app ./app

RUN addgroup --system --gid 10001 inbox \
    && adduser --system --uid 10001 --ingroup inbox inbox \
    && mkdir -p /data \
    && chown -R inbox:inbox /app /data

USER inbox
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
