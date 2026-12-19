"""Keep a Gemini File Search store in step with the scraped articles.

Chunking: Gemini caps a chunk at 512 tokens, shorter than most articles, so a chunk from
the middle of an article would not contain its URL and could not be cited. Articles are
therefore split here, at headings first, then paragraphs, then lines, into pieces of at
most MAX_WORDS words. Every piece starts with the article title and its "Article URL:"
line and is uploaded as its own document, small enough to stay one Gemini chunk.

State: every document carries article_id and hash (SHA-256 of the article Markdown) as
custom metadata. The store itself is the job's state, so no database is needed, which
suits a container whose disk is thrown away after every run.
"""
import hashlib
import io
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor

MAX_WORDS = 400  # below Gemini's 512-token chunk cap, with room for the header
CHUNKING = {"white_space_config": {"max_tokens_per_chunk": 512, "max_overlap_tokens": 0}}

log = logging.getLogger(__name__)


def content_hash(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _pack(pieces, budget, sep):
    """Greedily join pieces into groups of at most `budget` words (a single oversized piece stays alone)."""
    groups, current, words = [], [], 0
    for piece in pieces:
        n = len(piece.split())
        if current and words + n > budget:
            groups.append(sep.join(current))
            current, words = [], 0
        current.append(piece)
        words += n
    if current:
        groups.append(sep.join(current))
    return groups


def chunk_article(title, url, body):
    header = f"# {title}\nArticle URL: {url}\n\n"
    budget = MAX_WORDS - len(header.split())
    pieces, carry = [], ""
    for section in re.split(r"\n(?=#{1,6} )", body):  # each section starts at a heading
        section, carry = carry + section, ""
        if section.startswith("#") and "\n" not in section.strip():
            carry = section.strip() + "\n\n"  # a heading with no text of its own joins the next section
            continue
        if len(section.split()) <= budget:
            pieces.append(section)
            continue
        paras = section.split("\n\n")
        if len(paras) > 1 and paras[0].startswith("#"):
            paras[:2] = [paras[0] + "\n\n" + paras[1]]  # keep a heading with its first paragraph
        for para in paras:
            pieces += [para] if len(para.split()) <= budget else _pack(para.split("\n"), budget, "\n")
    if carry:
        pieces.append(carry.strip())
    return [header + chunk for chunk in _pack(pieces, budget, "\n\n")]


def plan(local, remote):
    """Split local {article_id: hash} into added, updated and skipped ids, given
    remote {article_id: {"hash": ..., "docs": [...], "ok": bool}}. An article whose
    documents are not all active counts as updated, so the next run retries it."""
    added, updated, skipped = [], [], []
    for article_id, digest in local.items():
        if article_id not in remote:
            added.append(article_id)
        elif remote[article_id]["hash"] != digest or not remote[article_id]["ok"]:
            updated.append(article_id)
        else:
            skipped.append(article_id)
    return added, updated, skipped


def get_or_create_store(client, name, store_id=None):
    if store_id:
        return store_id
    for store in client.file_search_stores.list():
        if store.display_name == name:
            return store.name
    store = client.file_search_stores.create(config={"display_name": name})
    log.info("Created File Search store %s (%s)", name, store.name)
    return store.name


def remote_state(client, store_id):
    """article_id -> {"hash", "docs", "ok"} built from the documents' custom metadata.
    "ok" means every part of the article is present, active and from the same version."""
    state = {}
    for doc in client.file_search_stores.documents.list(parent=store_id):
        meta = {m.key: m.string_value if m.string_value is not None else m.numeric_value for m in doc.custom_metadata or []}
        if "article_id" not in meta:
            continue
        entry = state.setdefault(meta["article_id"], {"hash": meta.get("hash"), "parts": meta.get("parts"), "docs": [], "ok": True})
        entry["docs"].append(doc.name)
        entry["ok"] &= entry["hash"] == meta.get("hash") and doc.state.name == "STATE_ACTIVE"
    for entry in state.values():
        entry["ok"] &= entry["parts"] == len(entry["docs"])
    return state


def delete(client, doc_names):
    for name in doc_names:
        client.file_search_stores.documents.delete(name=name, config={"force": True})


def _upload_one(client, store_id, article_id, digest, part, parts, display_name, text):
    for attempt in range(5):
        try:
            op = client.file_search_stores.upload_to_file_search_store(
                file_search_store_name=store_id,
                file=io.BytesIO(text.encode("utf-8")),
                config={
                    "display_name": display_name,
                    "mime_type": "text/markdown",
                    "chunking_config": CHUNKING,
                    "custom_metadata": [
                        {"key": "article_id", "string_value": article_id},
                        {"key": "hash", "string_value": digest},
                        {"key": "part", "numeric_value": part},
                        {"key": "parts", "numeric_value": parts},
                    ],
                },
            )
            while not op.done:
                time.sleep(2)
                op = client.operations.get(op)
            return op.error is None
        except Exception as exc:  # rate limits on the free tier: back off and retry
            if attempt == 4:
                log.error("Upload failed for %s part %d: %s", article_id, part, exc)
                return False
            time.sleep(2 ** attempt * 5)


def upload(client, store_id, articles):
    """Upload articles given as (article_id, digest, filename, chunks).
    Returns (documents uploaded, documents failed)."""
    jobs = [
        (article_id, digest, part, len(chunks), f"{filename[:-3]}#{part}", text)
        for article_id, digest, filename, chunks in articles
        for part, text in enumerate(chunks)
    ]
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda job: _upload_one(client, store_id, *job), jobs))
    return sum(results), results.count(False)
