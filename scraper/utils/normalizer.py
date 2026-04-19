import re
from bs4 import BeautifulSoup


# Common boilerplate phrases to strip from body text
_BOILERPLATE = [
    r"sign up for our newsletter.*",
    r"subscribe to.*",
    r"follow us on.*",
    r"share this article.*",
    r"all rights reserved.*",
    r"click here to.*",
    # India-specific boilerplate
    r"listen to this article.*",
    r"unlock.*premium.*",
    r"get the latest.*on your.*",
    r"also read:.*",
    r"read more:.*",
    r"disclaimer:.*sebi.*",
    r"this article is for informational.*",
    r"views expressed.*are.*personal.*",
    r"catch the latest.*on.*app.*",
    r"download.*app.*now.*",
]
_BOILERPLATE_RE = re.compile("|".join(_BOILERPLATE), re.IGNORECASE | re.DOTALL)


def clean_html(raw_html: str) -> str:
    """Strip tags, collapse whitespace, remove boilerplate. Returns plain text."""
    soup = BeautifulSoup(raw_html, "html.parser")

    for tag in soup(["script", "style", "nav", "header", "footer", "aside", "form"]):
        tag.decompose()

    text = soup.get_text(separator=" ")
    text = re.sub(r"\s+", " ", text).strip()
    text = _BOILERPLATE_RE.sub("", text).strip()
    return text


def extract_with_trafilatura(html: str) -> str | None:
    """Extract main article text using trafilatura. Returns None if extraction fails."""
    try:
        import trafilatura
        result = trafilatura.extract(
            html,
            include_comments=False,
            include_tables=False,
            no_fallback=False,
            favor_recall=True,
        )
        if not result:
            return None
        # Strip boilerplate from trafilatura output too
        result = _BOILERPLATE_RE.sub("", result).strip()
        result = re.sub(r"\s+", " ", result).strip()
        return result or None
    except Exception:
        return None


def truncate_body(text: str, max_chars: int = 5000) -> str:
    """Truncate body text at sentence boundary. Full HTML is in object storage."""
    if not text:
        return text
    if len(text) <= max_chars:
        return text
    truncated = text[:max_chars]
    # Find last sentence boundary past 70% of the limit
    last_period = truncated.rfind(". ")
    if last_period > int(max_chars * 0.7):
        return truncated[: last_period + 1]
    return truncated
