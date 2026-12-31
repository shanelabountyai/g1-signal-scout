# Deploying the G1·C recorded-replay demo

**Status: not deployed.** No Render service, account, domain, environment value or secret was created by the build run (D-40). These are Shane's hand steps, in order. Each takes a few minutes.

What gets deployed: a static folder (`site/`) of 7 HTML pages, one stylesheet, an icon and `robots.txt`, generated on the host by `uv run scout demo-site --out site` from the recording in this repo. No server code runs; no model is called; no API key is needed.

## 0. Before you start

- The demo replays the real recording only once `fixtures/recorded-responses.json` on the deployed branch is the live recording. That is true on `demo-live` (cut from `h5-live-run`, D-36). On `main` it is true only after the `demo-live` PR is merged. If you deploy `main` before that, every page will say "HAND-MADE SAMPLE" — honest, but not the demo you want.
- Check it locally first: `uv run scout demo-site --out site && python3 -m http.server --directory site 8000`, then open http://localhost:8000.

## 1. Create the static site from `render.yaml`

1. Render dashboard → **New** → **Blueprint** → connect `shanelabountyai/g1-signal-scout`.
2. Pick the branch to deploy (`main` after the merge; `render.yaml` names `main`).
3. In the Blueprint preview, confirm: one service, type **Static Site**, name `g1-signal-scout-demo`, no paid plan, publish directory `site`, build command `pip install uv && uv sync --frozen --no-dev && uv run scout demo-site --out site`, **auto-deploy off**, and the seven response headers. (`render.yaml` uses `autoDeploy: false`; Render's newer key is `autoDeployTrigger: off`. If the preview shows auto-deploy on, change the key and re-sync — D-45.)
4. **No environment values are needed.** Do not add `ANTHROPIC_API_KEY` or anything else.
5. Apply. Render runs the first build. The build downloads Python packages (the Agent SDK wheel is about 150 MB) and `g0-shared-layer` from GitHub. **Check first that `https://github.com/shanelabountyai/g0-shared-layer` opens in a private browser window.** Render has no credentials for it, so if that repo is private the build fails; use the fallback below.

**Not verified on Render:** that its static-site build image has Python 3.12 and `pip`. If the build fails there, use the fallback below.

### Fallback: build locally, publish the folder

`uv run scout demo-site --out site`, then publish `site/` with any static host's upload or CLI, with the same headers as `render.yaml`. (Netlify and Cloudflare Pages read headers from a `_headers` file placed in the folder; Render reads them from `render.yaml`.) Or commit `site/` on a branch, remove it from `.gitignore`, and set Render's build command to empty (D-40).

## 2. Smoke test (five minutes)

On the `onrender.com` URL Render gives you:

1. The landing page loads; the banner says **Recorded replay … real model output**; the funnel reads 45 → 29 → 29 → 10 → 10 → 7 → 3.
2. Click **Step through the run** and follow **next** to Results. Step 3 shows pick 5 with **2 flagged**; Step 4 shows draft 2 with **1 flagged**; Results shows **$0.0510** for the run, and $0.0679 / $0.0764 in the copied run-log table.
3. Headers: `curl -sI https://<your-site>.onrender.com/ | grep -iE "content-security|x-frame|referrer|nosniff|permissions"` shows all five.
4. `https://<your-site>.onrender.com/robots.txt` shows `Disallow: /` after the landing-page allows.
5. Open the browser console on any page. Expect one message, `Unrecognized feature: 'interest-cohort'`, caused by the `Permissions-Policy` header in `render.yaml` (Chromium no longer knows that name). It is harmless; removing `interest-cohort=()` from `render.yaml` clears it. Anything else is a problem.

## 3. Optional: custom domain

Render → the static site → **Settings → Custom Domains** → add the domain, then add the CNAME record it shows at your DNS provider. HTTPS is issued by Render. Nothing in the repo changes.

## Rollback

- **Bad deploy:** Render → the static site → **Events** → pick the previous successful deploy → **Rollback**. Auto-deploy is off, so nothing redeploys on its own afterwards.
- **Take it down:** Render → the static site → **Settings → Suspend** (or Delete). The repo is unaffected.
- **Bad content in the repo:** revert the commit on `main`, then start a manual deploy.

## Updating the demo later

Record a new run with your key (`uv run scout --fixtures --record`), commit the new `fixtures/recorded-responses.json`, merge, then **Manual Deploy** in Render. The pages, counts, costs and labels follow the new recording with no code change.
