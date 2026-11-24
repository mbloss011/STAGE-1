# ── UI build ───────────────────────────────────────────────────────────────
FROM node:22-alpine AS ui
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npx tsc -b && npx vite build --outDir /out

# ── runtime ────────────────────────────────────────────────────────────────
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends git curl tesseract-ocr poppler-utils ffmpeg \
    && rm -rf /var/lib/apt/lists/* \
    && useradd -m -u 1000 aistack
WORKDIR /app
COPY backend/pyproject.toml ./
COPY backend/aistack ./aistack
COPY --from=ui /out ./aistack/web/static
RUN pip install --no-cache-dir ".[all]"
USER aistack
ENV AISTACK_HOME=/data AISTACK_HOST=0.0.0.0 AISTACK_PORT=8770 AISTACK_LOG_JSON=1 \
    AISTACK_DEFAULT_PROJECT=/workspace AISTACK_SANDBOX=none
VOLUME ["/data", "/workspace"]
EXPOSE 8770
HEALTHCHECK --interval=30s --timeout=5s CMD curl -fs http://127.0.0.1:8770/healthz || exit 1
CMD ["aistack", "web"]
