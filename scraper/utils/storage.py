import os
from datetime import datetime, timezone


def upload_raw_html(url_hash: str, source: str, html: str) -> str:
    """
    Upload raw HTML to Supabase Storage bucket 'raw-html'.
    Returns the storage path, which is written to raw_html_location in the Bronze row.

    Upload happens before parsing so the raw HTML is preserved even if the parser fails.
    Supabase is imported lazily so this module can be patched in local/test mode.
    """
    from supabase import create_client  # lazy import - not needed in local mode
    client = create_client(
        os.environ["SUPABASE_URL"],
        os.environ["SUPABASE_WRITER_KEY"],
    )
    now = datetime.now(timezone.utc)
    path = f"{source}/{now:%Y}/{now:%m}/{now:%d}/{url_hash}.html"
    client.storage.from_("raw-html").upload(
        path=path,
        file=html.encode("utf-8"),
        file_options={"content-type": "text/html; charset=utf-8"},
        upsert=True,
    )
    return path
