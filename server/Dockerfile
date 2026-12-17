FROM python:3.12-slim

WORKDIR /app

# Build context is the REPO ROOT for both Railway (per railway.toml) and
# Fly.io (per fly.toml at repo root).
COPY server/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY server/ .

EXPOSE 8000

CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000}"]
