# Run log — G1·B live model calls

Prices per MTok (D-8): Haiku 5.5 $0.10 in / $0.50 out; Sonnet 5.5 $2 / $10. Hard cap for the build: **$10** (D-9).
Source of truth is the `run_log` Data Table in the owner's n8n (one row per agent call, plus `status=error` rows from the error path); this file is the human copy, updated after each build session.

| Date (UTC) | Exec | Agent | Model | In | Out | Cost | Result |
|---|---|---|---|---|---|---|---|
| 2026-11-05 00:0x | 3 | Researcher | claude-haiku-5-5 | 16,619 | 8,000 | $0.0057 | **error**: hit max_tokens echoing 106 URLs; fixed by answering with ids |
| 2026-11-05 00:12 | 4 | Researcher | claude-haiku-5-5 | 17,275 | 3,414 | $0.0034 | ok, 106 → 29 kept |
| 2026-11-05 00:12 | 4 | Summarizer | claude-haiku-5-5 | 5,865 | 3,707 | $0.0024 | ok, 29 summarized |
| 2026-11-05 00:12 | 4 | Editor | claude-sonnet-5-5 | 8,525 | 765 | $0.0247 | ok, 8 picked; digest in Drive `1tewKrCX-4yEu97KbAoe81fwZ9iDsugXF` |

| 2026-11-05 00:15 | 5 | Researcher | claude-haiku-5-5 | 15,946 | 4,879 | $0.0040 | ok, 98 → 29 kept (second run, AC 2) |
| 2026-11-05 00:15 | 5 | Summarizer | claude-haiku-5-5 | 6,016 | 4,102 | $0.0027 | ok |
| 2026-11-05 00:15 | 5 | Editor | claude-sonnet-5-5 | 8,388 | 534 | $0.0221 | ok, 5 picked (only 5 on topic left); **0 URLs shared with run 4** |
| 2026-11-05 00:18 | 6 | all three | — | ~30k | ~9k | ~$0.03 | model calls ok; Drive write failed on purpose (bogus folder, AC 3); 0 rows marked seen |
| 2026-11-05 00:2x | 7 | all three | — | ~30k | ~9k | ~$0.03 | same test with the error path wired: `run_log` error row written, run stopped red, 0 rows marked seen |

| 2026-11-05 00:4x | 8 | Researcher | claude-haiku-5-5 | 15,056 | 3,060 | $0.0030 | ok, 93 → 20 kept |
| 2026-11-05 00:4x | 8 | Summarizer | claude-haiku-5-5 | 4,366 | 2,815 | $0.0018 | ok |
| 2026-11-05 00:4x | 8 | Editor | claude-sonnet-5-5 | 6,329 | 1,270 | $0.0254 | ok, 5 picked |
| 2026-11-05 00:4x | 8 | Writer | claude-sonnet-5-5 | 3,432 | 3,082 | $0.0377 | ok, 3 drafts (AI Integration, MarTech, Scale); Doc `1M5Xvp8q2xxaDUlSYEQ3y0ltmmR6ZI0f3HbF9UImMH8w`; email sent |

**Cost per run with drafts (D-20): ~$0.07** (~$3.50/year at one run a week). Running total of the build: **~$0.20** of $10.

Shape of a run (2026-11-05): 15 feeds → 2,072 RSS items → 106 from the last 7 days → 29 on-topic → 8 picked. The Editor is 80% of the cost; the two Haiku passes together are under a cent.

## G1·C (code) — side by side with G1·B for the same week of sources (AC 5)

Prices: G1·C has no price table of its own; cost is computed from the response `usage` with G0's `evaluation.PRICES_PER_MTOK` (D-28), which equals D-8. Model ids and prices re-checked 2026-11-06 against secondary sources (Anthropic's own page not fetchable unattended): Haiku 5.5 $0.10/$0.50 (≤100K prompt), Sonnet 5.5 $2/$10. Source of truth for G1·C is G0's `run_log` table (`G0_DB_PATH`), one row per agent call with `run_id = g1c-<week>-<HHMMSS>`; `out/<week>/cost.json` is the per-run copy.

**Status 2026-11-08: G1·C measured live (H5 done).** One live run on this week's feeds (2,082 raw → 100 fresh → 33 on topic → 8 picked, 3 drafted), fresh seen-items database; also a fixture recording at $0.0510. The two runs read different weeks of items, so the columns compare shape and rough cost, not identical input. The G1·B column is exec 8 of 2026-11-05 (the run with the Writer, the same shape as G1·C). The G1·C column was filled in at hand step H5 from the rows `scout` prints.

| Agent | Model | G1·B (n8n, exec 8) in → out | G1·B cost | G1·C (code) in → out | G1·C cost |
|---|---|---|---|---|---|
| Researcher | claude-haiku-5-5 | 15,056 → 3,060 | $0.0030 | 20,510 → 5,693 | $0.0049 |
| Summarizer | claude-haiku-5-5 | 4,366 → 2,815 | $0.0018 | 7,960 → 5,409 | $0.0035 |
| Editor | claude-sonnet-5-5 | 6,329 → 1,270 | $0.0254 | 11,219 → 746 | $0.0299 |
| Writer | claude-sonnet-5-5 | 3,432 → 3,082 | $0.0377 | 4,382 → 2,930 | $0.0381 |
| **Run total** | | | **$0.0679** | | **$0.0764** |

What was expected to differ, written before G1·C was measured:
- **Prompts are shorter.** G1·C's system prompts drop the verbatim `claim_rule`, `brand_voice` and `run_logging` blocks (D-24) for one-line pointers: measured on the prompts themselves, 35 fewer words for the Researcher and the Summarizer (272 → 237, 267 → 232) and 111 fewer for the Editor and the Writer (439 → 328, 941 → 830), so input tokens should fall a little; the Editor's per-call cost (80% of the run) is dominated by the item payload, not the rules.
- **Cache tokens are counted at the input price.** The SDK reports `cache_read_input_tokens` and `cache_creation_input_tokens`; G1·C counts them at the plain input price (an estimate, not an upper bound: the SDK reported more for the fixture recording, D-48) and keeps the SDK's own `total_cost_usd` in the note for comparison. G1·B saw no cache usage (one HTTP request per agent).
- **The shared-layer checks cost nothing.** `claims_registry`, `brand_policy`, `observability`, `measurement` and the deterministic `evaluation` judge make no model call. `--judge claude` would add judged evaluations as logged, capped calls under the same `run_id`.

### Same-week comparison, 2026-11-09 (H5 comparison, AC 5)

G1·B exec 9 (manual, 17:37 UTC, $0.070) vs G1·C `g1c-2026-11-09-174014` (17:40 UTC, $0.0732, fresh seen-items DB, `--judge` off). Same feeds, three minutes apart.

| | G1·B (n8n) | G1·C (code) |
|---|---|---|
| New items (7 days) | 95 | 102 |
| On topic | 23 | 32 |
| Picked | 7 | 8 (6 shared) |
| Drafted | 3: Impact, AI Integration, MarTech | 3: Scale, AI Integration, Impact |
| Cost | $0.070 | $0.0732 |

Differences, item by item:
- **Only G1·B picked** Stripe "analyze your Stripe data with your agent". **Only G1·C picked** HubSpot "AI maturity" and "benchmark your AI search performance". Both extra C picks come from its wider on-topic set (32 vs 23): the Researcher is a model call, so the cut differs run to run, not because of a code difference. 95 vs 102 fresh is the 7-day window sliding in the three minutes between runs plus G1·B's own dedupe; not investigated further.
- **Drafts overlap on two of three sources** (HubSpot "Obstacles in marketing automation", MarTech roundup); B drafted the Zapier/Claude post as MarTech-pillar, C as a different pillar. Pillar choice is the Writer's judgment in both.
- **Caught violations (the point of G0).** G1·C's `claims_registry` flagged 3 as `unsupported`: the "AI maturity" angle (98% / 10%), the "Obstacles" summary (HubSpot's 2026 State of Marketing citation), and the Impact draft (same HubSpot figures). G1·B shipped its Impact draft with the same HubSpot "86.4% / 33%" claim and no check at all. Same known G0 noise as in NEXT.md (registry holds third-party stats, so topic collisions read `unsupported`); G1·C shows the flag and leaves the call to the owner.
- **No code bug found**; no difference traced to a pipeline defect.

Running total of live calls: G1·C **$0.0764 + $0.0732** (this comparison run) and G1·B $0.070 for the comparison; build total ≈ **$0.48** of the $10 cap.
