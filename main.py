"""Daily job: re-scrape the help center and push only new or changed articles to the vector store."""
import logging
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

import scrape
import vector_store as vs

log = logging.getLogger("sync")


def main():
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
    logging.getLogger("httpx").setLevel(logging.WARNING)

    limit = int(os.getenv("MAX_ARTICLES") or 0) or None
    out_dir = Path(os.getenv("ARTICLES_DIR", "articles"))
    out_dir.mkdir(exist_ok=True)

    docs = {}  # article_id -> (filename, markdown)
    for article in scrape.fetch_articles(limit):
        name, md = f"{scrape.slug_for(article)}.md", scrape.article_to_markdown(article)
        (out_dir / name).write_text(md, encoding="utf-8")
        docs[str(article["id"])] = (name, md)
    log.info("Scraped %d articles into %s/", len(docs), out_dir)

    client = OpenAI(api_key=os.getenv("OPENAI_API_KEY") or os.getenv("API_KEY"))
    store_id = vs.get_or_create_store(client, os.getenv("VECTOR_STORE_NAME", "optibot-docs"), os.getenv("VECTOR_STORE_ID"))
    remote = vs.remote_state(client, store_id)
    added, updated, skipped = vs.plan({aid: vs.content_hash(md) for aid, (_, md) in docs.items()}, remote)

    for article_id in updated:
        vs.delete(client, store_id, remote[article_id][0])
    changed = added + updated
    failed = vs.upload(client, store_id, [(aid, *docs[aid]) for aid in changed]) if changed else 0
    chunks = sum(vs.estimate_chunks(docs[aid][1]) for aid in changed)

    total = client.vector_stores.retrieve(store_id).file_counts
    log.info("Embedded %d files, ~%d chunks (static %d tokens, %d overlap)", len(changed), chunks, vs.CHUNK_SIZE, vs.CHUNK_OVERLAP)
    log.info("Vector store %s now holds %d indexed files", store_id, total.completed)
    log.info("added=%d updated=%d skipped=%d failed=%d", len(added), len(updated), len(skipped), failed)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
