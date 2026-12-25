# Five-minute interview walk-through — Weekly Signal Scout (G1·C)

For Shane, walking an interviewer through the recorded-replay demo. Open it locally with
`uv run scout demo-site --out site && python3 -m http.server --directory site 8000` → http://localhost:8000, or the deployed URL once `docs/DEPLOY.md` is done. Every number below is on the pages and cites its file, except where a line names another file.

## 0:00 — The banner first (20 seconds)

Point at the strip under the nav: "This is a recorded replay. The four agents' answers are real Claude output from 6 November; nothing here calls a model while you watch. I built the site from the scout's own pipeline code, so it can't show anything the run didn't do."

## 0:20 — Landing: the problem and the shape (60 seconds)

- Three sentences: four agents in a row (Researcher, Summarizer, Editor, Writer) produce a weekly digest and LinkedIn drafts from 15 feeds.
- The diagram: "The interesting part is the second row of every box — G0. The agents never check their own work. After each agent, plain code calls a shared capability layer: a claims registry, a brand policy, rubric evaluations, cost logging."
- The funnel: 45 saved items → 29 fresh → 10 on topic → 10 summarized, 0 dropped → 7 picked → 3 drafted.

## 1:20 — Step 1 and 2: typed hand-offs (60 seconds)

- Step 1: "The Researcher answers with item ids, never URLs. Code joins the id back to the record, so a model can't rewrite a link." (D-14.) Show a few cut items and the eight-word reasons.
- Step 2: every summary runs `claim_rule_v1` against its source item. A fail is **dropped** before the Editor sees it. Point out "Passed, with a note": the registry saw a figure it holds no record of, which is a note, not a defect.

## 2:20 — Step 3: a real flag (60 seconds)

Scroll to pick 5 (MCP Ruby SDK). "The Editor wrote a 26-word angle. The brand policy says 25 at most, so it's flagged, with G0's fix: cut to 25 words. It's kept, not dropped — a wording problem is a one-minute fix for me, not a reason to lose the item." (D-32.) Show the "What happens next, and whose call it is" box, and its note that `no_banned_phrases` fails here only because G0's rubric reruns the brand policy.

## 3:20 — Step 4 and the digest: the honest limit (50 seconds)

Draft 2 is flagged by the claims registry as `unsupported` on one of my own record facts. "That's the registry being noisy: it holds third-party statistics, so a topic match reads unsupported. I logged it as a finding for G0 rather than hiding it." Then open **Digest** to show the finished draft.

## 4:10 — Results: cost and the point of G0 (50 seconds)

- This run: $0.0510 for four calls; the Sonnet Editor and Writer are most of it.
- Side by side with the n8n version, copied from the run log: G1·B $0.0679, G1·C $0.0764 on its first live week. "Similar cost. The difference is what you get for it: in the same-week comparison G0 flagged three claims as unsupported, and the n8n version shipped at least one of the same claims — the Impact draft's HubSpot figures — with no check. The run log is candid that the flags include known registry noise." (`docs/run-log.md`, "Same-week comparison"; not on the demo pages.)
- Duplication: rules carried by more than one agent 7 → 0; copies of the shared rules 24 → 3 plus 4 built once in G0.

## If they ask

- *Could a visitor make it call the model?* No. Static pages, no input, no script, strict CSP; the build itself runs with sockets blocked in the tests.
- *Why is the SDK's cost higher than yours?* The recording keeps both. The scout prices usage with G0's table (the number the run log records); I haven't reconciled the SDK's figure (D-46).
- *Why replay the fixture run and not the live week?* Only the fixture run's responses are saved in the repo; showing the live week item by item would mean inventing output (D-38).
