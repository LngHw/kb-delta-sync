FROM python:3.13-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1 TIKTOKEN_CACHE_DIR=/app/.tiktoken

COPY requirements.txt .
# Fetch the tokenizer at build time so each run works without that download.
RUN pip install --no-cache-dir -r requirements.txt \
 && python -c "import tiktoken; tiktoken.get_encoding('cl100k_base')"

COPY main.py scrape.py vector_store.py ./

# Runs once and exits: `docker run -e OPENAI_API_KEY=... <image>` (or `<image> main.py`).
ENTRYPOINT ["python"]
CMD ["main.py"]
