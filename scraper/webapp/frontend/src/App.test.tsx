import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";

describe("App", () => {
  beforeEach(() => {
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith("/api/runs")) {
          return Promise.resolve(
            new Response(
              JSON.stringify([
                {
                  run_id: "results_20260418_221500",
                  label: "2026-04-18 22:15:00",
                  filename: "results_20260418_221500.csv",
                  row_count: 2,
                  time_range: { from: null, to: null }
                }
              ])
            )
          );
        }
        if (url.includes("/overview")) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                run_id: "results_20260418_221500",
                total_articles: 2,
                success_rate: 50,
                source_counts: { google_news: 1 },
                status_counts: { raw: 1, error: 1 },
                tickers_covered: 2,
                parser_versions: []
              })
            )
          );
        }
        if (url.includes("/source-health")) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                run_id: "results_20260418_221500",
                summary: [],
                error_breakdown: [],
                http_status_distribution: []
              })
            )
          );
        }
        if (url.includes("/saved-views")) {
          return Promise.resolve(new Response(JSON.stringify({ saved_views: {} })));
        }
        if (url.includes("/articles?")) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                run_id: "results_20260418_221500",
                total: 1,
                page: 1,
                page_size: 25,
                items: [
                  {
                    url_hash: "hash-a",
                    header: {
                      headline: "CDSL quarterly update",
                      source: "google_news",
                      ticker: "CDSL",
                      published_at: "2026-04-18T10:00:00+00:00",
                      status: "raw"
                    },
                    body_blocks: ["Paragraph one."],
                    meta: {
                      url: "https://example.com/a",
                      parser_version: "v1",
                      http_status: "200",
                      raw_html_location: "x",
                      error_reason: "",
                      source_type: "news",
                      data_as_of: "",
                      scraped_at: ""
                    },
                    annotation: {}
                  }
                ],
                facets: { sources: ["google_news"], tickers: ["CDSL"], statuses: ["raw"], source_types: ["news"] }
              })
            )
          );
        }
        if (url.includes("/articles/hash-a")) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                url_hash: "hash-a",
                header: {
                  headline: "CDSL quarterly update",
                  source: "google_news",
                  ticker: "CDSL",
                  published_at: "2026-04-18T10:00:00+00:00",
                  status: "raw"
                },
                body_blocks: ["Paragraph one."],
                meta: {
                  url: "https://example.com/a",
                  parser_version: "v1",
                  http_status: "200",
                  raw_html_location: "x",
                  error_reason: "",
                  source_type: "news",
                  data_as_of: "",
                  scraped_at: ""
                },
                annotation: {}
              })
            )
          );
        }
        if (url.includes("/tickers/")) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                run_id: "results_20260418_221500",
                ticker: "CDSL",
                article_count: 1,
                raw_count: 1,
                latest_published_at: "2026-04-18T10:00:00+00:00",
                fundamentals: {},
                articles: []
              })
            )
          );
        }
        return Promise.resolve(new Response(JSON.stringify({})));
      }) as typeof fetch
    );
  });

  it("renders dashboard title and loads run", async () => {
    render(<App />);
    expect(screen.getByText("invest-agent")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText(/2026-04-18 22:15:00/)).toBeInTheDocument());
  });
});
