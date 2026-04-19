"""
Extended normalizer tests: trafilatura extractor, sentence-boundary truncation,
India-specific boilerplate stripping.
"""
import pytest
from utils.normalizer import extract_with_trafilatura, truncate_body, clean_html

ARTICLE_HTML = """
<html>
<head><title>ICICI Bank Q4 Results</title></head>
<body>
  <nav>Navigation menu here</nav>
  <header>Site header</header>
  <article>
    <h1>ICICI Bank Q4 Results: Net profit up 8.5%</h1>
    <p>ICICI Bank announced a net profit of Rs 13,702 crore for the fourth quarter of FY26,
    an 8.5 percent year-on-year increase driven by stable loan growth and lower provisions.</p>
    <p>The bank's net interest income rose 8.4 percent to Rs 22,979 crore, reflecting strong
    financial performance across retail and corporate segments.</p>
    <p>Total advances grew 16 percent year-on-year, with business banking and rural portfolios
    showing robust momentum. Asset quality remained stable with gross NPA at 2.16 percent.</p>
  </article>
  <footer>Footer content here</footer>
  <script>alert('xss')</script>
</body>
</html>
"""

BOILERPLATE_HTML = """
<html><body>
  <article>
    <p>CDSL reported strong Q4 results with revenue up 22 percent year-on-year.</p>
    <p>Listen to this article in summarized format unlock premium access.</p>
    <p>Also read: 10 stocks to watch this week.</p>
    <p>Views expressed are personal and do not represent company views.</p>
    <p>The depository registered 85 lakh new demat accounts in the quarter.</p>
  </article>
</body></html>
"""


# ---------------------------------------------------------------------------
# extract_with_trafilatura
# ---------------------------------------------------------------------------

def test_trafilatura_extracts_article_body():
    result = extract_with_trafilatura(ARTICLE_HTML)
    assert result is not None
    assert len(result) > 100
    assert "ICICI Bank" in result or "net profit" in result.lower()


def test_trafilatura_strips_nav_and_footer():
    result = extract_with_trafilatura(ARTICLE_HTML)
    assert result is not None
    assert "Navigation menu" not in result
    assert "Footer content" not in result


def test_trafilatura_returns_none_for_empty_html():
    result = extract_with_trafilatura("<html><body></body></html>")
    assert result is None


def test_trafilatura_returns_none_on_exception():
    result = extract_with_trafilatura("not html at all <<<>>>")
    # Should not raise; should return None or some text
    assert result is None or isinstance(result, str)


def test_trafilatura_strips_india_boilerplate():
    result = extract_with_trafilatura(BOILERPLATE_HTML)
    if result:
        assert "listen to this article" not in result.lower()
        assert "also read" not in result.lower()


# ---------------------------------------------------------------------------
# truncate_body — sentence boundary
# ---------------------------------------------------------------------------

def test_truncate_body_short_text_unchanged():
    text = "Short article text."
    assert truncate_body(text) == text


def test_truncate_body_none_safe():
    assert truncate_body(None) is None


def test_truncate_body_cuts_at_sentence_boundary():
    # Build text where a sentence ends well before max_chars but after 70%
    sentence_a = "First sentence. " * 350      # ~5600 chars — fills past 70% of 5000
    sentence_b = "Second partial"               # would be cut mid-word at 5000
    text = sentence_a + sentence_b
    result = truncate_body(text, max_chars=5000)
    # Result should end at a sentence boundary (period + space)
    assert result.endswith(".")
    assert "Second partial" not in result


def test_truncate_body_falls_back_to_char_cut_if_no_boundary():
    # No period in first 70% of the text
    text = "a" * 6000
    result = truncate_body(text, max_chars=5000)
    assert len(result) == 5000


def test_truncate_body_exact_max():
    text = "x" * 5000
    assert truncate_body(text, max_chars=5000) == text


# ---------------------------------------------------------------------------
# clean_html — India boilerplate
# ---------------------------------------------------------------------------

def test_clean_html_strips_script():
    html = "<p>Content</p><script>alert('xss')</script>"
    result = clean_html(html)
    assert "alert" not in result
    assert "Content" in result


def test_clean_html_strips_listen_to_article():
    html = "<p>Real content here.</p><p>Listen to this article in summarized format unlock premium.</p>"
    result = clean_html(html)
    assert "listen to this article" not in result.lower()
    assert "Real content" in result
