import scrape
import vector_store as vs

ARTICLE = {
    "title": "How to Add a Widget ",
    "html_url": "https://support.optisigns.com/hc/en-us/articles/123-How-to-Add-a-Widget",
    "body": """
        <h2 id="setup">Setup</h2>
        <p>See <a href="#setup">this section</a> or <a href="/hc/en-us/articles/456">another article</a>.</p>
        <pre><code>curl -s https://example.com | sh</code></pre>
        <script>trackVisitor()</script>
        <iframe src="//www.youtube.com/embed/abc"></iframe>
        <table><tr><td><strong>TIP</strong></td></tr><tr><td>Restart the player.</td></tr></table>
        <table><tr><th>Key</th><th>Value</th></tr><tr><td>A</td><td>1</td></tr></table>
        <p><strong>Bold</strong><strong>:</strong> text <a href="https://x.test/empty"></a></p>
    """,
}


def test_markdown_keeps_structure_and_drops_noise():
    md = scrape.article_to_markdown(ARTICLE)
    assert md.startswith("# How to Add a Widget\n\nArticle URL: https://support.optisigns.com/hc/en-us/articles/123-")
    assert md.rstrip().endswith("Article URL: " + ARTICLE["html_url"])
    assert "## Setup" in md
    assert "[this section](#setup)" in md  # in-page link kept as-is
    assert "[another article](/hc/en-us/articles/456)" in md  # relative link kept as-is
    assert "```\ncurl -s https://example.com | sh\n```" in md
    assert "trackVisitor" not in md
    assert "[Embedded video](https://www.youtube.com/embed/abc)" in md
    assert "> **TIP**" in md and "> Restart the player." in md  # one-column callout -> blockquote
    assert "| Key | Value |" in md  # real table stays a table
    assert "****" not in md and "[](" not in md


def test_slug_comes_from_article_url():
    assert scrape.slug_for(ARTICLE) == "123-how-to-add-a-widget"


def test_plan_sorts_articles_into_added_updated_skipped():
    local = {"1": "h1", "2": "h2-new", "3": "h3", "4": "h4"}
    remote = {
        "2": {"hash": "h2-old", "docs": ["d2"], "ok": True},  # content changed
        "3": {"hash": "h3", "docs": ["d3"], "ok": True},      # unchanged
        "4": {"hash": "h4", "docs": ["d4"], "ok": False},     # unchanged but a part is missing or failed: retry
    }
    assert vs.plan(local, remote) == (["1"], ["2", "4"], ["3"])


def test_every_chunk_is_small_and_citable():
    body = "\n\n".join(
        [f"## Section {i}\n\n" + "word " * 150 for i in range(5)]  # sections that must be packed
        + ["| a | b |\n| --- | --- |\n" + "\n".join("| cell text here | more |" for _ in range(200))]  # oversized table
    )
    chunks = vs.chunk_article("Title", "https://example.test/a", body)
    assert len(chunks) > 3
    for chunk in chunks:
        assert chunk.startswith("# Title\nArticle URL: https://example.test/a\n\n")
        assert len(chunk.split()) <= vs.MAX_WORDS
    assert sum(c.count("| cell text here |") for c in chunks) == 200  # table rows kept whole, none lost
    assert all(c.count("## Section") <= 2 for c in chunks)  # sections packed, not one giant chunk


def test_short_article_is_one_chunk():
    assert vs.chunk_article("T", "u", "## A\n\nshort text") == ["# T\nArticle URL: u\n\n## A\n\nshort text"]


def test_heading_without_text_stays_with_next_section():
    body = "## FAQ\n\n#### Question one\n\n" + "answer " * 300 + "\n\n#### Question two\n\n" + "answer " * 300
    chunks = vs.chunk_article("T", "u", body)
    assert len(chunks) == 2
    assert "## FAQ\n\n#### Question one" in chunks[0]
