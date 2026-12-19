"""Daily job: re-scrape the help center and push only new or changed articles to the File Search store."""
import logging
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from google import genai

import scrape
import vector_store as vs

log = logging.getLogger("sync")


def main():
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
    for noisy in ("httpx2", "httpcore2", "google_genai"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    limit = int(os.getenv("MAX_ARTICLES") or 0) or None
    out_dir = Path(os.getenv("ARTICLES_DIR", "articles"))
    out_dir.mkdir(exist_ok=True)

    docs = {}  # article_id -> (filename, markdown, chunks)
    for article in scrape.fetch_articles(limit):
        title, url, body = article["title"].strip(), article["html_url"], scrape.html_to_markdown(article["body"])
        name, md = f"{scrape.slug_for(article)}.md", scrape.article_to_markdown(article)
        (out_dir / name).write_text(md, encoding="utf-8")
        docs[str(article["id"])] = (name, md, vs.chunk_article(title, url, body))
    log.info("Scraped %d articles into %s/", len(docs), out_dir)

    client = genai.Client(api_key=os.getenv("GEMINI_API_KEY") or os.getenv("API_KEY"))
    store_id = vs.get_or_create_store(client, os.getenv("STORE_NAME", "optibot-docs"), os.getenv("STORE_ID"))
    local = {aid: vs.content_hash(md) for aid, (_, md, _) in docs.items()}
    remote = vs.remote_state(client, store_id)
    added, updated, skipped = vs.plan(local, remote)

    for article_id in updated:
        vs.delete(client, remote[article_id]["docs"])
    changed = added + updated
    uploaded, failed = vs.upload(client, store_id, [(aid, local[aid], docs[aid][0], docs[aid][2]) for aid in changed])

    store = client.file_search_stores.get(name=store_id)
    log.info("Embedded %d files as %d chunks (one document per chunk, max %d words each)", len(changed), uploaded, vs.MAX_WORDS)
    log.info("Store %s now holds %s active chunk documents", store_id, store.active_documents_count)
    log.info("added=%d updated=%d skipped=%d failed_chunks=%d", len(added), len(updated), len(skipped), failed)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
