# Re-Audit: `Implementation.md` (v4)

Date: 2026-04-06
Scope: Re-audit after latest update.

## Overall Verdict

- Much stronger and close to implementation-ready.
- **Prototype GO**: Yes.
- **Production GO**: Almost, but fix the blockers below first.

## What Is Now Solid

- 429 exceptions are now explicitly detected and re-raised at task level for Prefect retries.
- Success vs error write paths are separated to reduce accidental content clobbering.
- `scraped_at` is explicitly set in payloads so updates can reflect recency.
- Writer-key security posture (`SUPABASE_WRITER_KEY`) is clear.
- ASCII cleanup is mostly complete.

## Blocking Flags (Fix Before Production)

1. **`RawArticle` schema mismatch with raw HTML plan**
   - References: `Implementation.md:118`, `Implementation.md:599`, `Implementation.md:145-157`
   - Problem: Plan says to pass `raw_html_location` into `RawArticle`, but dataclass has no `raw_html_location` field.
   - Impact: Implementation will fail once call site is added (`TypeError: unexpected keyword argument`).

2. **Error-path upsert may violate NOT NULL requirements when source metadata is absent**
   - References: `Implementation.md:95-105`, `Implementation.md:446-449`
   - Problem: Error insert assumes `source` and `source_type` always present. If a spider fails before constructing full metadata, insert can fail.
   - Impact: Error observability gap for earliest-stage failures.

## Medium Risks (Non-blocking)

1. Version labels are inconsistent (`v4` note but title says `(v2)`, schema line still says `(v3)`).
2. Retry comment in Reuters section still mentions "backoff 60s" while code uses `[2,4,8]`.

## Recommended Final Edits

1. Add `raw_html_location: str | None = None` to `RawArticle` and include it in return objects.
2. Ensure every error `RawArticle` includes safe `source`/`source_type` defaults, or make fallback insert path tolerant.
3. Clean versioning labels/comments for operator clarity.

## Go / No-Go

- **For immediate prototype build:** GO.
- **For production ingestion:** NO-GO until the 2 blocking flags are patched.
