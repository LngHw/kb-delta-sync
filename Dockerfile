FROM python:3.13-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY main.py scrape.py vector_store.py ./

# Runs once and exits: `docker run -e GEMINI_API_KEY=... <image>` (or `<image> main.py`).
ENTRYPOINT ["python"]
CMD ["main.py"]
