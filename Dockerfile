FROM node:22-bookworm-slim AS frontend
WORKDIR /frontend
COPY frontend/package*.json ./
RUN npm ci --include=dev
COPY frontend/ ./
RUN VITE_API_BASE_URL=/ npm run build

FROM python:3.12-slim
WORKDIR /app/backend
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY --chown=10001:0 backend/ ./
COPY --from=frontend /frontend/dist /app/web
COPY deploy/start.sh /app/start.sh
ENV FRONTEND_DIST=/app/web PYTHONUNBUFFERED=1
RUN useradd --system --uid 10001 --no-create-home firstgear && mkdir /app/uploads /app/backend/private_uploads && chown firstgear /app/uploads /app/backend/private_uploads
USER firstgear
CMD ["sh", "/app/start.sh"]
