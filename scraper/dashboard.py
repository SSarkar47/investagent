from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import streamlit as st


TICKER_TABS = ["CDSL", "IRCTC", "ANGELONE"]
NON_FUNDAMENTALS = ["news", "filing", "macro", "social"]


def parse_run_label(path: Path) -> str:
    stem = path.stem
    # expected: results_YYYYMMDD_HHMMSS
    parts = stem.split("_")
    if len(parts) < 3:
        return path.name
    date_part, time_part = parts[-2], parts[-1]
    if len(date_part) == 8 and len(time_part) == 6:
        return f"{date_part[0:4]}-{date_part[4:6]}-{date_part[6:8]} {time_part[0:2]}:{time_part[2:4]}:{time_part[4:6]}"
    return path.name


@st.cache_data(ttl=60)
def load_csv(path: str) -> pd.DataFrame:
    df = pd.read_csv(path, encoding="utf-8-sig")
    for col in ["published_at", "data_as_of", "scraped_at"]:
        if col in df.columns:
            df[col] = pd.to_datetime(df[col], utc=True, errors="coerce")
    if "sector_tags" in df.columns:
        df["sector_tags"] = df["sector_tags"].apply(
            lambda x: json.loads(x) if isinstance(x, str) and x.strip().startswith("[") else []
        )
    return df


def safe_unique(df: pd.DataFrame, column: str) -> list:
    if column not in df.columns:
        return []
    values = df[column].dropna().astype(str)
    return sorted(v for v in values.unique() if v.strip())


def parse_fundamentals(body_text: str | None) -> dict:
    if not body_text or not isinstance(body_text, str):
        return {}
    try:
        payload = json.loads(body_text)
        return payload if isinstance(payload, dict) else {}
    except Exception:
        return {}


def show_article_details(table_df: pd.DataFrame, key_prefix: str) -> None:
    if table_df.empty:
        st.info("No rows to inspect.")
        return
    def _safe_text(value) -> str:
        if value is None or (isinstance(value, float) and pd.isna(value)):
            return ""
        return str(value)

    display_options = [
        f"{idx} | {_safe_text(row.get('source', ''))} | {_safe_text(row.get('headline', ''))[:80]}"
        for idx, row in table_df.iterrows()
    ]
    selected = st.selectbox("Select a row to inspect", options=display_options, key=f"{key_prefix}_row_select")
    selected_idx = int(selected.split("|", 1)[0].strip())
    row = table_df.loc[selected_idx]

    status = str(row.get("status", "")).lower()
    color = "#16a34a" if status == "raw" else "#dc2626"
    st.markdown(
        f"<span style='color:{color};font-weight:700;'>Status: {status or 'unknown'}</span>",
        unsafe_allow_html=True,
    )
    with st.expander("Row details", expanded=True):
        body_text = row.get("body_text")
        st.write(_safe_text(body_text) or "(no body_text)")
        meta_cols = [
            "source",
            "source_type",
            "ticker",
            "published_at",
            "data_as_of",
            "scraped_at",
            "http_status",
            "error_reason",
            "parser_version",
            "raw_html_location",
            "url",
        ]
        meta = {c: row.get(c) for c in meta_cols if c in row.index}
        st.json(meta)


def render_overview(df: pd.DataFrame, selected_file: Path) -> None:
    st.subheader("Overview")
    total = len(df)
    raw_count = int((df["status"] == "raw").sum()) if "status" in df.columns else 0
    success_rate = (raw_count / total * 100) if total else 0.0
    active_sources = df["source"].nunique() if "source" in df.columns else 0
    tickers_covered = (
        df["ticker"].dropna().astype(str).str.strip().replace("", pd.NA).dropna().nunique()
        if "ticker" in df.columns
        else 0
    )

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Total articles scraped", total)
    m2.metric("Success rate", f"{success_rate:.1f}%")
    m3.metric("Active sources", int(active_sources))
    m4.metric("Tickers covered", int(tickers_covered))

    if {"source", "status"}.issubset(df.columns):
        source_status = df.groupby(["source", "status"]).size().reset_index(name="count")
        chart_df = source_status.pivot(index="source", columns="status", values="count").fillna(0)
        st.caption("Articles per source by status")
        st.bar_chart(chart_df)

        st.caption("Source x status breakdown")
        st.dataframe(chart_df.astype(int), use_container_width=True)

    st.caption("Run metadata")
    st.write(f"File: `{selected_file.name}`")
    if "scraped_at" in df.columns:
        min_time = df["scraped_at"].min()
        max_time = df["scraped_at"].max()
        st.write(f"Scraped range: {min_time} -> {max_time}")
    if "parser_version" in df.columns:
        versions = safe_unique(df, "parser_version")
        st.write("Parser versions seen:")
        st.write(", ".join(versions) if versions else "None")


def apply_date_filter(df: pd.DataFrame, sidebar_label: str, key: str) -> pd.DataFrame:
    if "published_at" not in df.columns:
        return df
    valid = df["published_at"].dropna()
    if valid.empty:
        return df
    min_date = valid.min().date()
    max_date = valid.max().date()
    if min_date == max_date:
        return df
    date_range = st.sidebar.slider(
        sidebar_label,
        min_value=min_date,
        max_value=max_date,
        value=(min_date, max_date),
        key=key,
    )
    mask = df["published_at"].dt.date.between(date_range[0], date_range[1])
    return df[mask]


def render_news_feed(df: pd.DataFrame) -> None:
    st.subheader("News Feed")
    feed_df = df[df["source_type"].isin(NON_FUNDAMENTALS)] if "source_type" in df.columns else df.copy()

    st.sidebar.markdown("### News Feed Filters")
    sources = safe_unique(feed_df, "source")
    selected_sources = st.sidebar.multiselect("Sources", sources, default=sources, key="news_sources")
    if selected_sources:
        feed_df = feed_df[feed_df["source"].isin(selected_sources)]

    ticker_opts = ["[blank]"] + safe_unique(feed_df, "ticker")
    selected_tickers = st.sidebar.multiselect("Tickers", ticker_opts, default=ticker_opts, key="news_tickers")
    if selected_tickers:
        include_blank = "[blank]" in selected_tickers
        chosen = [t for t in selected_tickers if t != "[blank]"]
        ticker_mask = feed_df["ticker"].isin(chosen)
        if include_blank:
            ticker_mask = ticker_mask | feed_df["ticker"].isna() | (feed_df["ticker"].astype(str).str.strip() == "")
        feed_df = feed_df[ticker_mask]

    status_choice = st.sidebar.radio("Status", ["All", "Raw only", "Errors only"], key="news_status")
    if status_choice == "Raw only":
        feed_df = feed_df[feed_df["status"] == "raw"]
    elif status_choice == "Errors only":
        feed_df = feed_df[feed_df["status"] == "error"]

    feed_df = apply_date_filter(feed_df, "Published date range", "news_date_range")
    feed_df = feed_df.sort_values(by="published_at", ascending=False, na_position="last")

    table_cols = ["headline", "source", "ticker", "published_at", "status", "url"]
    table_cols = [c for c in table_cols if c in feed_df.columns]
    st.dataframe(
        feed_df[table_cols],
        use_container_width=True,
        column_config={
            "url": st.column_config.LinkColumn("Link"),
            "published_at": st.column_config.DatetimeColumn("published_at"),
        },
    )
    show_article_details(feed_df, "news")


def render_by_ticker(df: pd.DataFrame) -> None:
    st.subheader("By Ticker")
    tabs = st.tabs(TICKER_TABS)

    for ticker, tab in zip(TICKER_TABS, tabs):
        with tab:
            ticker_df = df[df["ticker"] == ticker] if "ticker" in df.columns else df.iloc[0:0]
            raw_count = int((ticker_df["status"] == "raw").sum()) if "status" in ticker_df.columns else 0
            latest_pub = ticker_df["published_at"].max() if "published_at" in ticker_df.columns and not ticker_df.empty else None

            c1, c2, c3 = st.columns(3)
            c1.metric("Article count", int(len(ticker_df)))
            c2.metric("Raw count", raw_count)
            c3.metric("Latest published_at", str(latest_pub) if latest_pub is not None else "N/A")

            fundamentals = ticker_df[ticker_df["source_type"] == "fundamentals"] if "source_type" in ticker_df.columns else ticker_df
            if not fundamentals.empty:
                st.markdown("**Fundamentals**")
                first_row = fundamentals.iloc[0]
                payload = parse_fundamentals(first_row.get("body_text"))
                if payload:
                    st.json(payload)
                else:
                    st.write(first_row.get("body_text") or "(no fundamentals body_text)")
            else:
                st.info("No fundamentals row found for this ticker.")

            article_rows = ticker_df[ticker_df["source_type"] != "fundamentals"] if "source_type" in ticker_df.columns else ticker_df
            article_rows = article_rows.sort_values(by="published_at", ascending=False, na_position="last")
            table_cols = ["headline", "source", "source_type", "published_at", "status", "url"]
            table_cols = [c for c in table_cols if c in article_rows.columns]
            st.dataframe(
                article_rows[table_cols],
                use_container_width=True,
                column_config={
                    "url": st.column_config.LinkColumn("Link"),
                    "published_at": st.column_config.DatetimeColumn("published_at"),
                },
            )
            show_article_details(article_rows, f"ticker_{ticker.lower()}")


def render_source_health(df: pd.DataFrame) -> None:
    st.subheader("Source Health")

    if "source" not in df.columns:
        st.warning("No source column found.")
        return

    grouped = df.groupby("source", dropna=False)
    summary = grouped["status"].agg(total="count")
    summary["raw"] = grouped.apply(lambda x: int((x["status"] == "raw").sum()))
    summary["error"] = grouped.apply(lambda x: int((x["status"] == "error").sum()))
    summary["success_rate_pct"] = (summary["raw"] / summary["total"] * 100).round(1)
    if "scraped_at" in df.columns:
        summary["last_scraped_at"] = grouped["scraped_at"].max()
    if "parser_version" in df.columns:
        summary["parser_version"] = grouped["parser_version"].agg(lambda s: ", ".join(sorted(set(str(v) for v in s.dropna()))))
    st.dataframe(summary.reset_index(), use_container_width=True)

    st.markdown("**Error breakdown**")
    if "error_reason" in df.columns:
        errors = df[df["status"] == "error"]
        if errors.empty:
            st.info("No errors in this run.")
        else:
            err_table = (
                errors.groupby(["source", "error_reason"])
                .size()
                .reset_index(name="count")
                .sort_values("count", ascending=False)
            )
            st.dataframe(err_table, use_container_width=True)

    st.markdown("**HTTP status distribution**")
    if "http_status" in df.columns:
        http_table = (
            df.assign(http_status=df["http_status"].fillna("NA").astype(str))
            .groupby(["source", "http_status"])
            .size()
            .reset_index(name="count")
            .sort_values(["source", "count"], ascending=[True, False])
        )
        st.dataframe(http_table, use_container_width=True)


def main() -> None:
    st.set_page_config(page_title="invest-agent Scraper Dashboard", layout="wide")
    st.title("invest-agent Scraper Dashboard")

    output_dir = Path(__file__).parent / "output"
    csv_files = sorted(output_dir.glob("results_*.csv"), reverse=True)
    if not csv_files:
        st.error(f"No run files found in `{output_dir}`.")
        return

    labels = {parse_run_label(path): path for path in csv_files}
    selected_label = st.sidebar.selectbox("Run selector", options=list(labels.keys()), index=0)
    selected_file = labels[selected_label]

    nav = st.sidebar.radio("Navigation", ["Overview", "News Feed", "By Ticker", "Source Health"])
    df = load_csv(str(selected_file))

    if nav == "Overview":
        render_overview(df, selected_file)
    elif nav == "News Feed":
        render_news_feed(df)
    elif nav == "By Ticker":
        render_by_ticker(df)
    elif nav == "Source Health":
        render_source_health(df)


if __name__ == "__main__":
    main()
