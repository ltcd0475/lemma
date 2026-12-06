# Public web demo image (Hugging Face Spaces & Railway compatible).
# Runs as non-root UID 1000 on port 7860 by default (or $PORT when injected).
# Writes go to the container's ephemeral disk, so every restart resets cleanly to demo_seed/.

FROM node:22-slim AS frontend
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
ENV VITE_API_BASE_URL=/ \
    VITE_DEMO_MODE=true
RUN npm run build

FROM python:3.13-slim
WORKDIR /app

# onnxruntime (used by fastembed) needs libgomp1 on Debian slim; HF Spaces runs as UID 1000.
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd -m -u 1000 user

ENV HOME=/home/user \
    PATH=/home/user/.local/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    FASTEMBED_CACHE_PATH=/app/.cache/fastembed \
    FASTEMBED_THREADS=2 \
    OMP_NUM_THREADS=2 \
    HF_HUB_DISABLE_XET=1 \
    DEMO_MODE=true

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Bake the embedding model into the image so cold starts do not download it.
RUN python -c "from fastembed import TextEmbedding; TextEmbedding('sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2')"

COPY . .
COPY --from=frontend /frontend/dist ./frontend/dist
# Pre-ingested demo courses (data/ and storage/) live in demo_seed/.
RUN mkdir -p data storage runtime_traces \
    && cp -r demo_seed/data/. data/ 2>/dev/null || true \
    && cp -r demo_seed/storage/. storage/ 2>/dev/null || true \
    && rm -f data/llm_settings.json \
    && chown -R 1000:1000 /app /home/user

USER 1000
EXPOSE 8000

# A single worker is required: embedded Qdrant locks its files and the graph lives in memory.
CMD ["sh", "-c", "uvicorn api.app:app --host 0.0.0.0 --port ${PORT:-8000}"]
