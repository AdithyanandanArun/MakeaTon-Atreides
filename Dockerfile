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
COPY backend/ ./
COPY --from=frontend /frontend/dist /app/web
COPY deploy/start.sh /app/start.sh
ENV FRONTEND_DIST=/app/web PYTHONUNBUFFERED=1
CMD ["sh", "/app/start.sh"]
