# VitaGuard backend (FastAPI)
FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Database and login signing key live in /data (a volume), so they survive rebuilds
ENV DB_PATH=/data/vitaguard.db \
    SECRET_KEY_FILE=/data/.secret_key \
    PYTHONUNBUFFERED=1
RUN mkdir -p /data

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/health')"
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
