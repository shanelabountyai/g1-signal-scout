# Fixtures

`feed-items.json` — 45 items (3 newest per feed in `config/feeds.md`, saved 2026-11-04) in the exact shape n8n's **RSS Read** node emits: `title`, `link`, `pubDate`, `isoDate`, `content` (truncated to 2000 chars), `contentSnippet`, `guid`, `creator`, `categories`. Regenerate with `python3 fixtures/make-fixtures.py [per_feed]`.

Used so the workflow runs end to end with no feed on the network (B2). The 7-day freshness filter in the workflow will drop old fixture items; when testing with these, regenerate them first or run the Normalize node with the freshness window widened.

How the workflow loads them is set in B3 and documented in `n8n/README.md`.

`recorded-responses.json` — what the four G1·C agents answer when no `ANTHROPIC_API_KEY` is present. **A recording of real model output**, saved on 2026-11-06 by `ANTHROPIC_API_KEY=… uv run scout --fixtures --record` over the 29 fresh items above; its `_about`, `recorded_live: true` and `recorded_at` say so. The same command replaces it with a new recording. The hand-made sample it replaced (D-30, `recorded_live: false`, usage zero so its cost reads "not measured") is frozen at `tests/data/handmade-responses.json` for the tests.
