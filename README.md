# kb-delta-sync

Scrapes the OptiSigns help center into Markdown, loads it into a Gemini File Search store through the API, and keeps it current with a daily Docker job. The assistant (OptiBot) answers only from those documents and cites the article URL.

![OptiBot answering sample questions with article URLs](docs/optibot-youtube.png)

## Setup and run

```bash
python -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -r requirements.txt pytest
cp .env.sample .env                                  # set GEMINI_API_KEY (free key: aistudio.google.com/apikey)

python main.py                                       # scrape, then upload only new/changed articles
python assistant.py --serve                          # chat page on http://127.0.0.1:8000
pytest                                               # offline tests
docker build -t kb-delta-sync . && docker run --rm -e API_KEY=... kb-delta-sync main.py   # runs once, exits 0
```

## How it works

- **Scrape** (`scrape.py`): the Zendesk Help Center API returns article bodies without navigation or ads. HTML becomes Markdown with headings, code blocks and links kept as written; scripts are dropped and videos kept as links. 399 articles are in `articles/<id>-<slug>.md`, each with an `Article URL:` line.
- **Chunking** (`vector_store.py`): File Search allows at most 512 tokens per chunk, less than most articles, so a mid-article chunk would lose its URL. Articles are split at headings, then paragraphs, into pieces of at most 400 words; each piece repeats the title and `Article URL:` and is uploaded as one document. 399 articles → 1,231 chunks.
- **Delta**: each document stores `article_id`, a SHA-256 `hash` of the article and its part count, so the store is the job's state. New → *added*; changed or incomplete → *updated* (old parts replaced); otherwise *skipped*. Logs in `docs/`: first upload, then `skipped=399`, then `updated=1` after a chunk was deleted by hand.
- **Assistant** (`assistant.py`): the required system prompt, verbatim, with File Search on the store. AI Studio's playground has no File Search tool, so the sanity check runs through this script.

## Daily job

GitHub Actions builds the Dockerfile and runs it daily at 07:17 UTC (14:17 in Vietnam), with the key as a repository secret. **Logs:** https://github.com/LngHw/kb-delta-sync/actions/workflows/daily-sync.yml (each run also keeps a `last-run-log` artifact).

Chosen because it runs on cloud runners, its logs are public, and it is free for public repositories. The image needs only environment variables, so it can move to a DigitalOcean scheduled job unchanged.

## Not done

- Articles deleted from the help center are not yet removed from the store.
- Default model is `gemini-3.5-flash-lite`; `gemini-3.5-flash` often hit free-tier "high demand" errors. The lite model cites with a link rather than a separate `Article URL:` line.
