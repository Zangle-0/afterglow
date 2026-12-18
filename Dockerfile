FROM --platform=$BUILDPLATFORM node:22-alpine AS frontend

WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --no-audit --no-fund
COPY frontend ./
RUN npm run build

FROM python:3.12-slim

ARG VERSION=0.11.0
ARG SOURCE_URL=""

LABEL org.opencontainers.image.title="追忆 Afterglow" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.licenses="Apache-2.0 AND MIT" \
      org.opencontainers.image.source="${SOURCE_URL}" \
      org.opencontainers.image.description="Self-hosted QR photo collection and live wall for gatherings."

ENV PYTHONUNBUFFERED=1 \
    CONFIG_DIR=/app/config \
    UPLOAD_DIR=/app/data \
    PORT=8000

WORKDIR /app

# ffmpeg/ffprobe power the video pipeline (720p preview, poster,
# metadata strip). The slim base image ships neither.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# Dependencies first, source second: code-only changes reuse the
# dependency layer instead of reinstalling every package.
COPY pyproject.toml README.md ./
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install $(python -c "import tomllib; print(' '.join(tomllib.load(open('pyproject.toml','rb'))['project']['dependencies']))")

COPY afterglow ./afterglow
COPY --from=frontend /app/afterglow/static ./afterglow/static
COPY third-party ./third-party

RUN pip install --no-cache-dir --no-deps . \
    && mkdir -p /app/config /app/data \
    && useradd --create-home --uid 10001 appuser \
    && chown -R appuser:appuser /app

USER appuser

EXPOSE 8000
VOLUME ["/app/config", "/app/data"]

HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import json,os,urllib.request; d=json.load(urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('PORT','8000')+'/healthz', timeout=4)); raise SystemExit(0 if d.get('status')=='ok' and d.get('ffmpeg') is True and d.get('libx264') is True else 1)" || exit 1

CMD ["sh", "-c", "uvicorn afterglow.main:app --host 0.0.0.0 --port ${PORT}"]
