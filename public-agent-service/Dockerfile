FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

RUN useradd --create-home --uid 10001 agent

# The embedding model and the reranker are baked in, so the server never downloads them
# at runtime. Owned by the agent in the same step, so they aren't stored twice in the image.
ENV KB_MODEL_DIR=/models
RUN python -c "from fastembed import TextEmbedding; from fastembed.rerank.cross_encoder import TextCrossEncoder; \
TextEmbedding('BAAI/bge-small-en-v1.5', cache_dir='/models'); \
TextCrossEncoder('Xenova/ms-marco-MiniLM-L-6-v2', cache_dir='/models')" \
 && chown -R agent:agent /models
ENV HF_HUB_OFFLINE=1

COPY app ./app
COPY tests ./tests

# The knowledge base index (Chroma) is built from the guide here, so the running service
# only reads it: no database, no ingest at startup.
RUN python -m app.kb build

# Never exposed publicly: only the MedRad backend reaches this on the private
# Docker network.
EXPOSE 8300

RUN chown -R agent:agent /app
USER agent

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8300/health',timeout=4).status==200 else 1)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8300"]
