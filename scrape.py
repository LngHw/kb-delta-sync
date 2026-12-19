"""Fetch Help Center articles through the public Zendesk API and convert them to Markdown."""
import re

import requests
from bs4 import BeautifulSoup
from markdownify import markdownify

BASE_URL = "https://support.optisigns.com"
ARTICLES_API = f"{BASE_URL}/api/v2/help_center/en-us/articles.json?per_page=100"


def fetch_articles(limit=None):
    """Return published articles, following the API's pagination."""
    articles, url = [], ARTICLES_API
    while url and not (limit and len(articles) >= limit):
        resp = requests.get(url, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        articles += [a for a in data["articles"] if not a["draft"]]
        url = data.get("next_page")
    return articles[:limit] if limit else articles


def slug_for(article):
    # html_url ends with "<id>-<Title-Words>", which is already unique and readable.
    return re.sub(r"[^a-z0-9-]", "", article["html_url"].rsplit("/", 1)[-1].lower())


def html_to_markdown(html):
    soup = BeautifulSoup(html or "", "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    # Embedded videos carry no text; keep them as plain links so the reference is not lost.
    for frame in soup("iframe"):
        src = frame.get("src", "")
        if src.startswith("//"):
            src = "https:" + src
        frame.replace_with(soup.new_string(f"[Embedded video]({src})") if src else "")
    # The help center draws TIP/NOTE callouts as one-column tables; a blockquote reads better.
    for table in soup("table"):
        rows = table("tr")
        if rows and all(len(row(["td", "th"], recursive=False)) == 1 for row in rows):
            quote = soup.new_tag("blockquote")
            for row in rows:
                cell = soup.new_tag("p")
                cell.extend(list(row.find(["td", "th"]).contents))
                quote.append(cell)
            table.replace_with(quote)
    md = markdownify(str(soup), heading_style="ATX", bullets="-")
    md = md.replace("\xa0", " ").replace("****", "")  # "****" comes from adjacent <strong> tags
    md = re.sub(r"(?<!!)\[\]\([^)]*\)", "", md)  # links with no text
    md = re.sub(r"[ \t]+\n", "\n", md)  # trailing spaces
    md = re.sub(r"\n{3,}", "\n\n", md)  # runs of blank lines
    return md.strip()


def article_to_markdown(article):
    """Full document for one article. The URL appears at the top and bottom so that
    the first and last chunk of a long article both carry a citable source line."""
    url = article["html_url"]
    return (
        f"# {article['title'].strip()}\n\n"
        f"Article URL: {url}\n\n"
        f"{html_to_markdown(article['body'])}\n\n"
        f"---\nArticle URL: {url}\n"
    )
