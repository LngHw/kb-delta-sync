"""Keep an OpenAI vector store in step with the scraped articles.

Each file in the store carries two attributes, article_id and hash (SHA-256 of the
Markdown). The store itself is therefore the job's state: no local database is needed,
which suits a container whose disk is thrown away after every run.
"""
import functools
import hashlib
import logging
from concurrent.futures import ThreadPoolExecutor

import tiktoken

CHUNK_SIZE, CHUNK_OVERLAP = 1600, 200
CHUNKING = {
    "type": "static",
    "static": {"max_chunk_size_tokens": CHUNK_SIZE, "chunk_overlap_tokens": CHUNK_OVERLAP},
}
BATCH_SIZE = 100

log = logging.getLogger(__name__)


def content_hash(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@functools.cache
def _encoding():
    return tiktoken.get_encoding("cl100k_base")


def estimate_chunks(text):
    """Chunks the static strategy above produces for this text. The API does not report
    chunk counts, so this re-applies the same window and step to a tiktoken count."""
    tokens = len(_encoding().encode(text))
    if tokens <= CHUNK_SIZE:
        return 1
    step = CHUNK_SIZE - CHUNK_OVERLAP
    return 1 + -(-(tokens - CHUNK_SIZE) // step)  # ceiling division


def get_or_create_store(client, name, store_id=None):
    if store_id:
        return store_id
    for store in client.vector_stores.list(limit=100):
        if store.name == name:
            return store.id
    store = client.vector_stores.create(name=name)
    log.info("Created vector store %s (%s)", name, store.id)
    return store.id


def remote_state(client, store_id):
    """article_id -> (file_id, hash, status) for every article file in the store."""
    state = {}
    for f in client.vector_stores.files.list(vector_store_id=store_id, limit=100):
        attrs = f.attributes or {}
        if "article_id" in attrs:
            state[str(attrs["article_id"])] = (f.id, attrs.get("hash"), f.status)
    return state


def plan(local, remote):
    """Split local {article_id: hash} into added, updated and skipped ids.
    A file that failed to index counts as updated, so the next run retries it."""
    added, updated, skipped = [], [], []
    for article_id, digest in local.items():
        if article_id not in remote:
            added.append(article_id)
        elif remote[article_id][1] != digest or remote[article_id][2] != "completed":
            updated.append(article_id)
        else:
            skipped.append(article_id)
    return added, updated, skipped


def delete(client, store_id, file_id):
    client.vector_stores.files.delete(file_id, vector_store_id=store_id)
    client.files.delete(file_id)


def upload(client, store_id, docs):
    """Upload (article_id, filename, markdown) docs and index them. Returns the number
    of files that failed to index."""
    with ThreadPoolExecutor(max_workers=8) as pool:
        file_ids = list(pool.map(
            lambda doc: client.files.create(file=(doc[1], doc[2].encode("utf-8")), purpose="assistants").id,
            docs,
        ))
    entries = [
        {"file_id": file_id, "attributes": {"article_id": article_id, "hash": content_hash(md)}, "chunking_strategy": CHUNKING}
        for file_id, (article_id, _, md) in zip(file_ids, docs)
    ]
    failed = 0
    for start in range(0, len(entries), BATCH_SIZE):
        batch = client.vector_stores.file_batches.create_and_poll(
            vector_store_id=store_id, files=entries[start:start + BATCH_SIZE]
        )
        failed += batch.file_counts.failed
    return failed
