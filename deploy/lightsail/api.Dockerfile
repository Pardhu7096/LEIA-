FROM node:24-bookworm-slim AS agent
WORKDIR /build/agent
ENV EXPO_NO_TELEMETRY=1 EXPO_OFFLINE=1
COPY agent-app/package*.json ./
RUN npm ci --no-audit --no-fund
COPY agent-app/ ./
ARG EXPO_PUBLIC_API_URL
RUN test -n "$EXPO_PUBLIC_API_URL" && npx --no-install expo export --platform web --output-dir /agent-web

FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
# Give photo-sized buffers back to the system at once. By default glibc keeps about 100 MB per
# worker thread after a large photo, so eight uploads in a row overran the API's 512 MB limit.
ENV MALLOC_MMAP_THRESHOLD_=1048576
WORKDIR /app
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt && useradd --system --uid 10001 leia
COPY backend/ ./
COPY --from=agent /agent-web ./agent_web
USER 10001
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
