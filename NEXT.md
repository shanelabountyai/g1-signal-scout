# NEXT

## 2026-12-30 — pre-merge review of PR #2 (branch `demo-live`, not merged, not deployed)

Reviewed: the whole diff, both H5 commits included, by a fresh review agent, then fixed here.

Fixed:
- Documents that contradicted the demo: `fixtures/README.md`, `README.md`, `docs/run-log.md` and this file still said the recording was hand-made or that no live run had happened.
- Demo copy that claimed too much: "an upper bound" on cost (D-48), a scoring rubric on drafts, and no word that G0 does not verify first-person statements (D-49).
- The suite was red outside the week of 2026-11-02; the test's clock is now held (D-50, closes D-41). No expected value changed.
- Four new demo tests: the no-model-call sentence, the copy above, verdicts/checks/prices against the run, no feed excerpts. The `render.yaml` test now also refuses an `autoDeployTrigger` that is not off.

Gate (this repo has no CI, so this local run is the only evidence): `uv sync --frozen` exit 0; `uv run --frozen pytest` **70 passed**, exit 0; `uv run --frozen scout demo-site --out site` exit 0, two builds identical; Chromium, 7 pages at 390 and 1280 px, light and dark: no console messages, off-site requests or page overflow.

Open (yours; `render.yaml` was off limits to the review):
- `render.yaml` sends `interest-cohort=()`, which logs one harmless console message on every page in Chromium. Option: delete that entry.
- `autoDeploy: false` is Render's deprecated key and still works. Option: `autoDeployTrigger: "off"` (D-45).
- Whether `g0-shared-layer` is public. `README.md` says private; a private repo makes the Render build fail. `docs/DEPLOY.md` now has the check.
- `src/scout/prompts.py`, `n8n/` and the frozen hand-made sample carry the "26 marketers to 3" record line. It was already on `main` and is not on any demo page.

You:
1. Merge PR #2 if you agree (it brings H5's recording into `main`). It deploys nothing.
2. Only if you want it hosted: settle the `render.yaml` and g0 visibility items above, then follow `docs/DEPLOY.md`.

---

## 2026-12-24 — recorded-replay demo site (branch `demo-live`, draft PR, not merged, not deployed)

State: `uv run scout demo-site --out site` builds a static, recorded-replay demo of one real G1·C run (7 pages: overview with pipeline diagram and funnel, the four agent steps with every G0 check, the digest and drafts, results with cost and the duplication before/after). No model call, no network, no JavaScript, no forms; strict CSP. Branch cut from `h5-live-run` so it replays the live recording (D-36); the PR therefore also carries H5's two commits. Decisions D-36..D-47. Spec `docs/prds/PRD-demo-live.md`; deploy steps `docs/DEPLOY.md`; interview walk-through `docs/DEMO.md`; screenshots `docs/demo/`.

Gate: `uv run pytest` → **65 passed, 1 failed** (before: 53 passed, 1 failed; 12 new demo tests). The failure is pre-existing and date-bound: `test_cli_dry_run_and_fixture_run` hard-codes week `2026-11-02` (D-41; passes with the clock pinned to that week). Two builds byte-identical, including with a moved clock and from a clean clone with the host's build command. All pages opened in Chromium at 1280 px and 390 px, light and dark: no console messages, no off-site requests. An independent review (Fable) found 4 must-fix items, all fixed; see the PR.

Open:
- `fixtures/README.md` and `README.md`'s G1·C section described the pre-H5 state: fixed 2026-12-30, above.
- Render's static build image (Python 3.12, `pip`) is not verified: nothing deployed.

You:
1. Review the draft PR; merge only on your say-so (it brings H5's recording into `main` too).
2. ~~Optional: fix the one-line date dependency in `tests/test_pipeline.py` (D-41).~~ Done 2026-12-30 (D-50).
3. Deploy by hand per `docs/DEPLOY.md` (Render Blueprint, free static site, auto-deploy off, no environment values), then the five-minute smoke test there.

---

State (2026-11-08): **G1·C is merged to `main` (PR #1) and H5 is done**: first live runs made, fixture recording is now real model output (`fixtures/recorded-responses.json`; the old hand-made file is frozen at `tests/data/handmade-responses.json` for the tests). **54 tests pass.** Live G1·C run on this week's feeds: 100 fresh → 33 on topic → 8 picked, 3 drafted, **$0.0764** vs G1·B's $0.0679 (`docs/run-log.md`). Spent on live calls so far ≈ $0.33 of the $10 cap (G1·B ≈ $0.20 + $0.051 + $0.076).

G1·B (n8n) is unchanged and still scheduled: first automatic run Monday 2026-11-09 06:00 CT (D-18). G0·C was read at `g0-shared-layer@kickoff` commit `1cb74df` and is pinned to it; nothing was pushed there.

## Done (C1–C7, D-23..D-34)

- **C1** `uv run scout --dry-run`: G0 `health` first, 45 fixture items → 29 fresh → 29 unseen, no model call.
- **C2** Typed hand-offs `Item → SummarizedItem → DigestItem → Digest` (+ `PostDraft`, `Check`, `AgentUsage`, `RunCost`), round-trip tested.
- **C3** Four agents through the Claude Agent SDK (one structured-output call each, no tools), **attached to G0**: `observability` per call, `claims_registry` + `evaluation(claim_rule_v1)` on every summary/angle/draft, `brand_policy` + `evaluation(post_angle_v1)` on every angle/draft, `measurement` per run. Fixture run: 29 → 16 kept → 16 summarized (0 dropped) → 7 picks → 3 drafts; 77 shared-layer calls.
- **C4** `DigestSink`: `LocalSink` (Markdown + JSON + HTML under `out/<week>/`, tested), `DriveSink` (service account, implemented, preconditions tested, **not live-tested**). Seen items marked only after the write; AC 1–3 pass against SQLite, including across CLI processes.
- **C5** Cost per agent from the response usage at **G0's** prices (no price table in G1·C, proven by test); `out/<week>/cost.json`; side-by-side table in `docs/run-log.md` with G1·C "not measured".
- **C6** `launchd/com.labintelligence.g1-signal-scout.plist`, Monday 06:00 local, never loaded.
- **C7** `README.md` G1·C section; `docs/duplication-log.md` "After attaching" section with the real G1 counts (**7 duplicated rules → 0; 24 copies → 3 + 4 in G0; 16 integrations → 4**), generated by `n8n/build.py` so a rebuild keeps it.

## Not done, and why

- **Live G1·C run: done 2026-11-06 to 2026-11-09 (H5).** `fixtures/recorded-responses.json` is now real model output; the tests run on the frozen hand-made sample.
- **Drive sink not exercised against Drive.** No service-account credentials in the environment.
- **Anthropic's pricing page could not be fetched** by the unattended run (URL permission not grantable). Secondary sources dated 2026-10-08 and 2026-10-26 confirm D-8's ids and prices (D-28); the owner confirms on the page itself before the first live call.
- **g0-shared-layer's `docs/attach.md` still shows its pre-G1·C estimate** (24 → 8 copies). The real numbers are in this repo's `docs/duplication-log.md`; G0's copy is read-only for this run and gets updated in a G0 session.

## Findings for G0 (not changed here)

- `claims_registry` on a draft marks Shane's own record fact "unified 7 data sources into one marketing performance dashboard" `unsupported`: it shares topic words with a seeded third-party stat whose numbers differ. The registry holds published statistics, not the owner's verified record or the week's items, so numbers that are legitimately from the item or the record come back `needs_source` (fine) or, on a topic collision, `unsupported` (noisy). Candidate for v1.1: registry rows for the verified record, or a `scope` input (`third_party` vs `own_record`). G1·C shows the flag and leaves the decision to the owner.

## Owner's hand steps

1. **Review the `g1c` PR**: https://github.com/shanelabountyai/g1-signal-scout/pull/1. **Done: merged.**
2. **H5 — first live run: done 2026-11-08.**
3. **Move the G0 pin to a tag** once `g0-shared-layer` `kickoff` is merged and tagged `v0.1.0`: edit `pyproject.toml`, `uv lock`, commit.
4. **H6 — Drive sink (optional).** Create a Google Cloud service account, share the "Signal Scout" Drive folder with its email, save the key JSON outside the repo, set `SCOUT_DRIVE_SERVICE_ACCOUNT_JSON` and `SCOUT_DRIVE_FOLDER_ID` in `.env`, `uv sync --extra drive`, then `uv run --env-file .env scout --fixtures --sink drive` once to prove the upload.
5. **H7 — schedule (only if you want G1·C to run on its own).** Edit the paths in `launchd/com.labintelligence.g1-signal-scout.plist`, copy it to `~/Library/LaunchAgents/`, `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.labintelligence.g1-signal-scout.plist`. Until then it is not loaded. Note that G1·B's n8n schedule is already on: two scouts would fire on Mondays and both would mark items seen in their own stores.
6. **Update `g0-shared-layer/docs/attach.md`** with the counts from this repo's `docs/duplication-log.md` in a G0 session.

## Next item

- Comparison week **done 2026-11-09** (`docs/run-log.md`, "Same-week comparison"): 6 of 7/8 picks shared, 3 claims flagged by G0, one of which (the Impact draft's HubSpot figures) G1·B shipped unchecked, no pipeline bug. G1·B's Monday schedule had not fired (n8n was not running); it needs n8n up at 06:00 or the launchd route (H7).
- **G0·M** (A2 migration) per `g0-shared-layer/NEXT.md`, and G2.

## Things to know before continuing

- `n8n/build.py` generates `docs/duplication-log.md` (both halves). Do not edit the log by hand; edit the generator. Running `build.py` also rewrites `n8n/g1-signal-scout.json`, and the Gmail credential lookup reads the owner's `~/.n8n` database — run it only on the owner's Mac.
- `tests/test_prompts.py` pins G1·C's prompts to `n8n/prompts.py`. Change an instruction in `n8n/prompts.py`, then copy it; the test tells you where.
- State files: `SCOUT_DB_PATH` (seen items, default `~/.g1-signal-scout/scout.sqlite`) and `G0_DB_PATH` (the layer, default `~/.g0-shared-layer/layer.sqlite`). Deleting the first makes the next run re-pick this week's items.
- `--judge claude` turns on G0's model judge for the evaluations: logged and capped like every other call, but it adds cost G1·B never paid, so keep it off for the comparison run.
