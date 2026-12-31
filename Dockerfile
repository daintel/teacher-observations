FROM node:22-alpine AS frontend_build
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && apt-get update && apt-get install -y --no-install-recommends openjdk-21-jre-headless fonts-dejavu-core && rm -rf /var/lib/apt/lists/*
COPY *.py *.java ./
COPY frontend/src/translations.json frontend/src/translations.json
COPY --from=frontend_build /frontend/dist frontend/dist
ENV NCA_JAVA=/usr/bin/java
EXPOSE 8000
CMD ["sh", "-c", "python container_start.py && exec uvicorn main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips '*'" ]
