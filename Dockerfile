FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_CACHE_DIR=/tmp/uv-cache

WORKDIR /app

RUN pip install --no-cache-dir uv

COPY pyproject.toml uv.lock README.md CHANGELOG.md ./
COPY docs ./docs
COPY src ./src

RUN uv sync --frozen --no-dev

ENTRYPOINT ["uv", "run", "ksef-mcp"]

