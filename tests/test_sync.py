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
        "2": ("file-2", "h2-old", "completed"),  # content changed
        "3": ("file-3", "h3", "completed"),      # unchanged
        "4": ("file-4", "h4", "failed"),         # unchanged but failed to index: retry
    }
    assert vs.plan(local, remote) == (["1"], ["2", "4"], ["3"])


def test_chunk_estimate_follows_static_window(monkeypatch):
    # One token per character makes the window arithmetic easy to check (1600 size, 200 overlap).
    monkeypatch.setattr(vs, "_encoding", lambda: type("OneCharTokens", (), {"encode": staticmethod(list)}))
    assert vs.estimate_chunks("x" * 1600) == 1
    assert vs.estimate_chunks("x" * 1601) == 2
    assert vs.estimate_chunks("x" * 3000) == 2  # windows [0, 1600) and [1400, 3000)
    assert vs.estimate_chunks("x" * 3001) == 3
