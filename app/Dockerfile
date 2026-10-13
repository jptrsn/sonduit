FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app/backend
ENV UV_LINK_MODE=copy \
    SONDUIT_DATA_DIR=/data

COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev

COPY backend/ ./

RUN useradd --uid 1000 --create-home sonduit \
    && mkdir -p /data \
    && chown sonduit:sonduit /data
USER sonduit

EXPOSE 8099

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8099/api/health', timeout=3)"]

CMD ["uv", "run", "--frozen", "uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8099"]
