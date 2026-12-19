# kb-delta-sync

Scrapes the OptiSigns help center into Markdown, loads it into a Gemini File Search store, and keeps the store current with a daily Docker job. The assistant (OptiBot) answers only from those documents and cites the article URL.

![OptiBot answering two sample questions with article URLs](docs/optibot-youtube.png)

## Setup and local run

```bash
python -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -r requirements.txt pytest
cp .env.sample .env                                  # set GEMINI_API_KEY (free key: aistudio.google.com/apikey)

python main.py                                       # scrape -> articles/*.md, upload only new/changed articles
python assistant.py "How do I add a YouTube video?"  # ask OptiBot in the terminal
python assistant.py --serve                          # chat page on http://127.0.0.1:8000 (used for the screenshot)
pytest                                               # offline tests, no key needed
docker build -t kb-delta-sync . && docker run --rm -e GEMINI_API_KEY=... kb-delta-sync   # runs once, exits 0
```

## How it works

- **Scrape** (`scrape.py`): the Zendesk Help Center API returns article bodies without site navigation or ads. HTML is converted with markdownify: ATX headings, fenced code blocks, links kept as written (including in-page `#anchors`), scripts and styles dropped, embedded videos kept as links, one-column TIP/NOTE tables turned into blockquotes. Each file is `<id>-<slug>.md` and starts and ends with an `Article URL:` line. All 399 published articles are in `articles/`.
- **Chunking** (`vector_store.py`): File Search accepts at most 512 tokens per chunk, less than most articles (median about 660 words), so a chunk from the middle of an article would not contain its URL. Articles are split locally at headings, then paragraphs, then lines, into pieces of at most 400 words, keeping each heading with its text. Each piece repeats the title and `Article URL:` and is uploaded as its own document, so any retrieved chunk can be cited. 399 articles give 1,231 chunks.
- **Delta detection**: each document stores `article_id`, `hash` (SHA-256 of the article Markdown) and `parts` as metadata, so the store itself is the job's state and the container needs no disk or database. A new id is *added*; a changed hash, or a missing or failed part, is *updated* (old documents deleted, then re-uploaded); otherwise *skipped*. The run logs file and chunk counts and `added / updated / skipped`, and exits non-zero if an upload failed.
- **Assistant** (`assistant.py`): the required system prompt, verbatim, with the File Search tool on the store. Google AI Studio's playground has no File Search tool (checked December 2026: it offers Search grounding, URL context, code execution and function calling), so the sanity check was run through this script's chat page.

Local run logs in `docs/`: first upload `added=394 skipped=5` (5 articles came from an earlier 5-article test), then `added=0 updated=0 skipped=399`, then `updated=1 skipped=398` after one chunk was deleted by hand to simulate an interrupted upload.

## Daily job

`.github/workflows/daily-sync.yml` builds the Dockerfile and runs the container every day at 02:00 UTC. The API key is a repository secret. **Job logs:** https://github.com/LngHw/kb-delta-sync/actions/workflows/daily-sync.yml (each run also keeps its log as the `last-run-log` artifact).

Why GitHub Actions:
- It meets the requirement as written: the Docker image is built and run once a day on GitHub-hosted cloud runners, not on a personal machine.
- Logs are public, so reviewers can open each run without an account on another platform.
- It is free for public repositories and needs no payment method. DigitalOcean App Platform has no free tier for jobs (plans start at $5/month, prorated per second).
- Limits: GitHub can start scheduled runs late under load, and it pauses schedules in public repositories after 60 days without activity. The image takes only environment variables, so moving it to a DigitalOcean scheduled job, Railway or Cloud Run is a configuration change, not a code change.

## Not done

- Articles removed from the help center stay in the store; deleting them safely needs a guard so an incomplete scrape cannot empty the store.
- The default model is `gemini-3.5-flash-lite`: on the free tier `gemini-3.5-flash` often returned "high demand" errors during testing. The lite model cites the article as a link rather than a separate `Article URL:` line.
