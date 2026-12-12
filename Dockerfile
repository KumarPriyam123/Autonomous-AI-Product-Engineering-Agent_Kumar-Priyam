# Base images come from the AWS ECR mirror of Docker Official Images to avoid Docker Hub pull limits.
# ---------- 1. build the web app ----------
FROM public.ecr.aws/docker/library/node:22-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---------- 2. API + sandbox runtime ----------
FROM public.ecr.aws/docker/library/python:3.12-slim AS app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
COPY sandbox/collectx/requirements.txt sandbox/collectx/requirements.txt
RUN pip install -r backend/requirements.txt -r sandbox/collectx/requirements.txt
COPY backend/ backend/
COPY sandbox/ sandbox/
COPY --from=web /web/dist frontend/dist
RUN cd sandbox/collectx && python -m collectx.seed \
 && useradd --create-home --uid 1000 app && mkdir -p /app/data/runtime && chown -R app /app
USER app
WORKDIR /app/backend
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/api/health')"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
