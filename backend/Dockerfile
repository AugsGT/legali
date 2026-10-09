# The API and web page. Build from the project root (docker-compose.yml does):
#   docker build -f backend/Dockerfile -t legali .
FROM python:3.12-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1 \
    HF_HOME=/app/storage/models \
    SEARCH_DEVICE=cpu \
    CHAT_DB_PATH=/app/storage/legali.db

COPY backend/requirements.txt backend/requirements.lock backend/
RUN pip install --no-cache-dir "torch==2.11.0" \
        --index-url https://download.pytorch.org/whl/cpu \
    && pip install --no-cache-dir -c backend/requirements.lock \
        -r backend/requirements.txt

# Only what the app needs to run (see .dockerignore)
COPY backend backend
COPY frontend frontend
COPY training/data/everyday_train.json training/data/plain_questions.json training/data/

# The app writes its index, chats, downloaded models and log, and nothing else
RUN useradd --create-home legali \
    && mkdir -p storage backend/data/chroma_db backend/logs \
    && chown -R legali storage backend/data/chroma_db backend/logs
USER legali

EXPOSE 8000
# The first start downloads the search models and builds the index
CMD ["sh", "-c", "python backend/scripts/ingest.py --if-missing && exec uvicorn backend.app.api:app --host 0.0.0.0 --port 8000"]
