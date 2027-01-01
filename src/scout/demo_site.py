"""`scout demo-site --out site/` — a static, recorded-replay demo of G1·C (D-36..D-47, docs/prds/PRD-demo-live.md).

What it does, in order:

1. Replays one run of the real pipeline (`pipeline.run_scout`) in-process, with no network and no model call:
   the saved feed sample (`fixtures/feed-items.json`), the recorded agent answers (`fixtures/recorded-responses.json`)
   through `RecordedCaller`, an in-memory G0 layer, an in-memory seen-items store, an in-memory sink, and the
   clock fixed at the recording's own `recorded_at`. A second in-memory replay through `agents.Runner` exposes what
   each agent received and returned; the build stops if the two replays disagree.
2. Renders seven HTML pages, one stylesheet, an icon and robots.txt. No JavaScript, no forms, no third-party request.
   Every number is computed by that replay or read from a cited file in the repo, and says which.

The output depends only on files in the repo, so two builds are byte-identical. Visitors can only view the fixed
recorded run: nothing they type can reach the pipeline, because the site has no input and no server.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import html
import json
import re
import shutil
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from scout import config
from scout import feeds as feedmod
from scout.agents import Runner
from scout.layer import Layer
from scout.llm import RecordedCaller
from scout.models import AgentUsage, Check, Digest, DigestItem, Item, PostDraft, SummarizedItem
from scout.pipeline import RunReport, run_scout
from scout.seen import SeenStore
from scout.sinks import WriteResult

GENERATOR = "scout demo-site"
REPO_URL = "https://github.com/shanelabountyai/g1-signal-scout"
CSP = "default-src 'none'; style-src 'self'; img-src 'self'; base-uri 'none'; form-action 'none'"
RECORDING_REL = "fixtures/recorded-responses.json"
FEEDS_REL = "fixtures/feed-items.json"
RUN_LOG_REL = "docs/run-log.md"
DUP_LOG_REL = "docs/duplication-log.md"
DECISIONS_REL = "docs/DECISIONS.md"
NEXT_REL = "NEXT.md"

PAGES = [  # (file, nav label, title)
    ("index.html", "Overview", "Weekly Signal Scout — recorded replay"),
    ("step-1-researcher.html", "1 Researcher", "Step 1 · Researcher"),
    ("step-2-summarizer.html", "2 Summarizer", "Step 2 · Summarizer"),
    ("step-3-editor.html", "3 Editor", "Step 3 · Editor"),
    ("step-4-writer.html", "4 Writer", "Step 4 · Writer"),
    ("digest.html", "Digest", "The finished digest"),
    ("results.html", "Results", "Results: cost and duplication"),
]


class DemoBuildError(RuntimeError):
    """The demo cannot be built honestly (a replay mismatch, a missing cited file, an unsafe output folder)."""


# ---------------------------------------------------------------- the replay


class _MemorySink:
    name = "memory"

    def __init__(self) -> None:
        self.digest: Digest | None = None

    def write(self, digest: Digest) -> WriteResult:
        self.digest = digest
        return WriteResult(sink=self.name, location="memory", details={})


@dataclass
class Replay:
    report: RunReport
    digest: Digest
    unseen: list[Item]
    verdicts: dict[int, tuple[bool, str]]
    kept: list[Item]
    summarized: list[SummarizedItem]
    dropped: int
    intro: str
    picks: list[DigestItem]
    drafts: list[PostDraft]
    recording: dict[str, Any]
    recorded_live: bool
    about: str
    recorded_at: str
    prices: dict[str, tuple[float, float]]
    file_sha: dict[str, str] = field(default_factory=dict)
    fixtures_saved: str = ""  # " on YYYY-MM-DD (fixtures/README.md)" when that file says when the sample was saved

    @property
    def usages(self) -> list[AgentUsage]:
        return self.digest.cost.usages


def _sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def replay(root: Path = config.REPO_ROOT) -> Replay:
    """Run the recorded week through the real pipeline, twice, in memory. No network, no model call."""
    recording_path = root / RECORDING_REL
    fixtures_path = root / FEEDS_REL
    for p in (recording_path, fixtures_path):
        if not p.is_file():
            raise DemoBuildError(f"missing {p}")
    recording = json.loads(recording_path.read_text(encoding="utf-8"))
    recorded_at = recording.get("recorded_at") or ""
    feed_list = config.feeds(root / "config" / "feeds.md")
    if recorded_at:
        now = datetime.fromisoformat(str(recorded_at))
    else:  # the hand-made sample has no recording time (D-30): use the newest saved feed item, as D-33 does
        newest = feedmod.newest_date(feedmod.load_fixtures(fixtures_path))
        if newest is None:
            raise DemoBuildError(f"{RECORDING_REL} has no recorded_at and the feed sample has no dates; no replay clock")
        now = newest

    # 1. the authoritative run: pipeline.run_scout exactly as the CLI calls it
    caller = RecordedCaller(recording_path)
    layer = Layer(":memory:")
    seen = SeenStore(":memory:")
    sink = _MemorySink()
    try:
        report = asyncio.run(run_scout(layer=layer, caller=caller, seen=seen, sink=sink, feed_list=feed_list,
                                       fixtures=fixtures_path, now=now, log=lambda _m: None))
    finally:
        seen.close()
        layer.close()
    if report.digest is None:
        raise DemoBuildError("the replay produced no digest")

    # 2. the same agents again, step by step, to show what each one received and returned
    layer2 = Layer(":memory:")
    try:
        runner = Runner(layer=layer2, caller=RecordedCaller(recording_path), run_id=report.run_id)
        unseen = list(report.unseen)
        kept = asyncio.run(runner.research(unseen))
        summarized, dropped = asyncio.run(runner.summarize(kept))
        intro, picks = asyncio.run(runner.edit(summarized))
        drafts = asyncio.run(runner.write(picks))
    finally:
        layer2.close()
    d = report.digest
    if ([p.model_dump() for p in picks] != [p.model_dump() for p in d.items] or [x.model_dump() for x in drafts] != [x.model_dump() for x in d.drafts]
            or intro != d.intro or len(kept) != d.counts.kept or len(summarized) != d.counts.summarized):
        raise DemoBuildError("step-by-step replay disagrees with the pipeline run; refusing to build")

    verdicts: dict[int, tuple[bool, str]] = {}
    for raw in recording.get("Researcher", {}).get("response", {}).get("items", []):
        if isinstance(raw, dict) and isinstance(raw.get("id"), int):
            verdicts.setdefault(raw["id"], (bool(raw.get("keep")), str(raw.get("reason", ""))))

    return Replay(
        report=report, digest=d, unseen=unseen, verdicts=verdicts, kept=kept, summarized=summarized, dropped=dropped,
        intro=intro, picks=picks, drafts=drafts, recording=recording, recorded_live=caller.recorded_live, about=caller.about,
        recorded_at=str(recorded_at), prices=Layer.prices_per_mtok(),
        file_sha={RECORDING_REL: _sha256(recording_path), FEEDS_REL: _sha256(fixtures_path)},
    )


# ---------------------------------------------------------------- cited files


def md_table_after(text: str, marker: str) -> tuple[list[str], list[list[str]]]:
    """The first Markdown table after the first line that starts with `marker`: (header cells, body rows)."""
    lines = text.splitlines()
    start = next((i for i, ln in enumerate(lines) if ln.startswith(marker)), None)
    if start is None:
        raise DemoBuildError(f"no line starting {marker!r}")
    rows: list[list[str]] = []
    for ln in lines[start + 1:]:
        s = ln.strip()
        if s.startswith("|"):
            rows.append([c.strip() for c in s.strip("|").split("|")])
        elif rows:
            break
    if len(rows) < 3:
        raise DemoBuildError(f"no table after {marker!r}")
    return rows[0], [r for r in rows[2:]]


def _sentence(text: str, startswith: str) -> str:
    m = re.search(re.escape(startswith) + r"[^.]*\.", text)
    if not m:
        raise DemoBuildError(f"sentence starting {startswith!r} not found")
    return m.group(0)


def _plain(md: str) -> str:
    return md.replace("**", "").replace("`", "")


# ---------------------------------------------------------------- HTML helpers


def e(s: object) -> str:
    return html.escape("" if s is None else str(s), quote=True)


def md_inline(s: str) -> str:
    """Escape, then **bold** and `code` (the only inline Markdown the cited tables use)."""
    out = e(s)
    out = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", out)
    return re.sub(r"`(.+?)`", r"<code>\1</code>", out)


def ext_link(url: str, text: str, extra: str = "") -> str:
    if not url.startswith("https://"):
        raise DemoBuildError(f"outbound link is not https: {url!r}")
    return f'<a href="{e(url)}" rel="noopener noreferrer"{extra}>{e(text)}</a>'


def money(x: float, places: int = 4) -> str:
    return f"${x:.{places}f}"


def nice_dt(iso: str) -> str:
    dt = datetime.fromisoformat(iso).astimezone(UTC)
    return f"{dt.day} {dt.strftime('%B %Y')}, {dt.strftime('%H:%M')} UTC"


def cite(path: str, note: str = "") -> str:
    return f'<span class="cite">Source: <code>{e(path)}</code>{(" " + e(note)) if note else ""}</span>'


def replay_cite() -> str:
    return cite(RECORDING_REL, "replayed through src/scout/pipeline.py")


# Verified on this recording: an angle that opens "I tested…" passes all four checks (D-49).
FIRST_PERSON_NOTE = ('<p class="small">G0 does not verify first-person statements. An angle or draft that says “I tested…” or “I see…” is the '
                     "model's wording, and passing every check does not make it true; whether it ships is the owner's decision.</p>")

RESULT_LABEL = {"kept": "Passed", "flagged": "Flagged", "dropped": "Dropped"}
RESULT_MARK = {"kept": "✓", "flagged": "⚑", "dropped": "✕"}
TOOL_LABEL = {"claims_registry": "claims registry", "brand_policy": "brand policy", "evaluation": "evaluation"}


D32 = "D-32, docs/DECISIONS.md"
KEPT_FLAGGED = ("Kept and flagged, not dropped. The digest shows the violation with its rule and fix next to the text, and the "
                "decision is the owner's: D-32 keeps a failed angle or draft because it is “a wording problem the owner can fix in a minute”.")


def owner_action(c: Check) -> tuple[str, str]:
    """What happens next for a flagged or dropped check, worded from D-32 and NEXT.md only (D-42). ('', '') when none."""
    if c.action == "dropped":
        return ("Dropped before the Editor: D-32 drops a summary that fails the claim rule against its source item. Nothing reaches the digest.", D32)
    if c.action != "flagged":
        return ("", "")
    if c.tool == "evaluation" and c.detail.startswith("post_angle_v1") and "no_banned_phrases=0" in c.detail:
        return (KEPT_FLAGGED + " Note: in G0's rubric the no_banned_phrases criterion runs the whole brand policy on the angle, so it "
                "scores 0 whenever any brand rule fails (here the same failure as the brand-policy row), not only on a banned phrase.",
                D32 + "; g0-shared-layer seeds/rubrics.json at the pinned commit")
    if c.tool == "claims_registry":
        return ("Kept and flagged. NEXT.md, “Findings for G0”: the registry holds published third-party statistics, not Shane's verified "
                "record, so a record fact that shares topic words with a seeded statistic can read unsupported; “G1·C shows the flag and "
                "leaves the decision to the owner.”", "NEXT.md")
    return (KEPT_FLAGGED, D32)


def checks_table(checks: list[Check], caption: str) -> str:
    rows = []
    actions: list[str] = []
    for c in checks:
        status = RESULT_LABEL[c.action]
        if c.action == "kept" and "needs_source" in c.detail:
            status = "Passed, with a note"
        rows.append(f'<tr class="r-{c.action}"><td>{e(TOOL_LABEL[c.tool])}</td><td>{e(c.target.replace("_", " "))}</td>'
                    f'<td class="res"><span aria-hidden="true">{RESULT_MARK[c.action]}</span> {e(status)}</td>'
                    f'<td class="detail" data-check-detail>{e(c.detail)}</td></tr>')
        act, src = owner_action(c)
        if act:
            actions.append(f'<li><strong>{e(RESULT_LABEL[c.action])}: {e(TOOL_LABEL[c.tool])} on the {e(c.target.replace("_", " "))}.</strong> '
                           f'{e(act)} {cite(src)}</li>')
    out = (f'<div class="table-wrap" role="region" tabindex="0" aria-label="{e(caption)}"><table class="checks"><caption>{e(caption)}</caption>'
           '<thead><tr><th scope="col">G0 check</th><th scope="col">On</th><th scope="col">Result</th><th scope="col">What it said</th></tr></thead>'
           f'<tbody>{"".join(rows)}</tbody></table></div>')
    if actions:
        out += f'<div class="owner"><p class="owner-h"><span aria-hidden="true">⚑</span> What happens next, and whose call it is</p><ul>{"".join(actions)}</ul></div>'
    return out


def item_cells(it: Item) -> str:
    return (f'<td>{ext_link(it.url, it.title)}</td><td>{e(it.source)}</td>'
            f'<td><time datetime="{e(it.date[:10])}">{e(it.date[:10])}</time></td>')


# ---------------------------------------------------------------- page shell


def label_text(r: Replay) -> str:
    kind = ("real model output from live Claude calls" if r.recorded_live
            else "a HAND-MADE SAMPLE written in each agent's schema, not model output (D-30)")
    return kind


def shell(r: Replay, file: str, body: str, description: str) -> str:
    title = next(t for f, _l, t in PAGES if f == file)
    nav = "".join(
        f'<li><a href="{f}"{" aria-current=\"page\"" if f == file else ""}>{e(lbl)}</a></li>' for f, lbl, _t in PAGES)
    idx = [f for f, _l, _t in PAGES].index(file)
    prev_link = f'<a class="pn prev" href="{PAGES[idx - 1][0]}"><span aria-hidden="true">←</span> {e(PAGES[idx - 1][2])}</a>' if idx > 0 else "<span></span>"
    next_link = f'<a class="pn next" href="{PAGES[idx + 1][0]}">{e(PAGES[idx + 1][2])} <span aria-hidden="true">→</span></a>' if idx < len(PAGES) - 1 else "<span></span>"
    robots = "index, follow" if file == "index.html" else "noindex, nofollow"
    fixtures_saved = r.fixtures_saved
    when = (f'were recorded on <time datetime="{e(r.recorded_at)}">{e(nice_dt(r.recorded_at))}</time>' if r.recorded_at
            else "carry no recording date (the file has none)")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="{CSP}">
<meta name="referrer" content="no-referrer">
<meta name="robots" content="{robots}">
<meta name="color-scheme" content="light dark">
<meta name="generator" content="{GENERATOR}">
<meta name="description" content="{e(description)}">
<title>{e(title)}</title>
<link rel="icon" href="assets/icon.svg" type="image/svg+xml">
<link rel="stylesheet" href="assets/site.css">
</head>
<body>
<a class="skip" href="#main">Skip to content</a>
<header class="site">
<p class="brand"><a href="index.html">Weekly Signal Scout <span class="tag">G1·C</span></a></p>
<nav aria-label="Demo pages"><ol>{nav}</ol></nav>
</header>
<aside class="replay" aria-label="About this replay" data-replay-label>
<p><strong>Recorded replay.</strong> The agents' answers {when} and are {e(label_text(r))} (<code>{RECORDING_REL}</code>). The feed items are a sample saved from {r.digest.counts.feeds} public RSS feeds{e(fixtures_saved)}. Nothing on this site calls a model, fetches a feed or accepts input.</p>
</aside>
<main id="main" tabindex="-1">
{body}
</main>
<nav class="pager" aria-label="Previous and next page">{prev_link}{next_link}</nav>
<footer class="site">
<p>Built by Shane LaBounty, Lab Intelligence · {ext_link(REPO_URL, "Source on GitHub")} · Static pages generated by <code>{GENERATOR}</code>.</p>
</footer>
</body>
</html>
"""


# ---------------------------------------------------------------- pages


def _model(r: Replay, agent: str) -> str:
    return str(r.recording.get(agent, {}).get("model", ""))


def _usage(r: Replay, agent: str) -> AgentUsage:
    return next(u for u in r.usages if u.agent == agent)


def page_index(r: Replay) -> str:
    c = r.digest.counts
    m = {a: _model(r, a) for a in ("Researcher", "Summarizer", "Editor", "Writer")}
    stages = [
        ("raw", "Fetched", f"items in the saved feed sample ({c.feeds} feeds)"),
        ("fresh", "Fresh", "inside the 7-day window, measured from the newest saved item (D-33)"),
        ("unseen", "Not seen before", "after the seen-items check (an empty store in this replay)"),
        ("kept", "Kept on topic", "by the Researcher"),
        ("summarized", "Summarized", f"and passed the claim rule ({c.dropped_by_claim_rule} dropped)"),
        ("picked", "Picked", "by the Editor, each with a post angle"),
        ("drafted", "Drafted", "as LinkedIn posts by the Writer"),
    ]
    top = max(getattr(c, k) for k, _l, _d in stages) or 1
    funnel_rows = "".join(
        f'<tr><th scope="row">{e(lbl)}</th><td class="num"><span data-count="{k}">{getattr(c, k)}</span></td>'
        f'<td class="bar"><svg viewBox="0 0 100 10" preserveAspectRatio="none" aria-hidden="true" focusable="false">'
        f'<rect class="track" x="0" y="0" width="100" height="10"></rect><rect class="fill" data-stage="{k}" x="0" y="0" width="{100 * getattr(c, k) / top:.2f}" height="10"></rect></svg></td>'
        f'<td class="desc">{e(desc)}</td></tr>'
        for k, lbl, desc in stages)
    calls = r.report.layer_calls
    flow = f"""
<ol class="flow">
<li class="stage"><p class="st">Feeds</p><p>{c.feeds} RSS feeds. This replay reads the saved sample of {c.raw} items.</p>
<ul class="g0"><li><span class="g0tag">G0</span> health, before anything runs: a degraded layer stops the run</li></ul></li>
<li class="stage"><p class="st">Filter</p><p>Clean URLs, keep the last 7 days, drop seen items; the <strong>Researcher</strong> ({e(m['Researcher'])}) screens for the topic.</p>
<ul class="g0"><li><span class="g0tag">G0</span> observability: tokens and cost logged, run total against the $10 cap</li></ul></li>
<li class="stage"><p class="st">Summarize</p><p>The <strong>Summarizer</strong> ({e(m['Summarizer'])}) writes two sentences and a tag per item.</p>
<ul class="g0"><li><span class="g0tag">G0</span> evaluation <code>claim_rule_v1</code> against the source item: a fail is dropped</li><li><span class="g0tag">G0</span> claims registry: unsupported is flagged, needs-source is a note</li></ul></li>
<li class="stage"><p class="st">Pick</p><p>The <strong>Editor</strong> ({e(m['Editor'])}) keeps the best 5–8 and writes a one-line post angle for each.</p>
<ul class="g0"><li><span class="g0tag">G0</span> brand policy (post angle)</li><li><span class="g0tag">G0</span> evaluation <code>post_angle_v1</code> and <code>claim_rule_v1</code></li><li><span class="g0tag">G0</span> claims registry — all flag, none drop</li></ul></li>
<li class="stage"><p class="st">Draft</p><p>The <strong>Writer</strong> ({e(m['Writer'])}) drafts LinkedIn posts for the three picks it judges strongest, anchored to Shane's verified record.</p>
<ul class="g0"><li><span class="g0tag">G0</span> brand policy (LinkedIn)</li><li><span class="g0tag">G0</span> evaluation <code>claim_rule_v1</code></li><li><span class="g0tag">G0</span> claims registry — all flag</li></ul></li>
</ol>
<p class="after">Then the digest is written, and only after the write succeeds are its items marked seen. <span class="g0tag">G0</span> measurement records the run. A failed write marks nothing (D-27).</p>
"""
    return f"""
<h1>Four agents write the week's digest. A shared rule layer checks every summary, angle and draft.</h1>
<div class="lede">
<p>The Weekly Signal Scout reads {c.feeds} marketing-ops and AI-agent news feeds, drops anything it has already shown, and hands the rest to four Claude agents in a row: a Researcher that screens for the topic, a Summarizer, an Editor that picks the week's best with a one-line post angle, and a Writer that drafts LinkedIn posts for the three picks it judges strongest.</p>
<p>The agents never grade themselves: after each one, the code calls a shared capability layer, G0, which tests every summary against the claim rule and a claims registry, every angle and draft against those plus a brand policy, and every angle against a scoring rubric too, then drops or flags what fails. The Researcher's reasons and the Editor's intro and reasons are shown here but are not checked.</p>
<p>This site replays {"one real run" if r.recorded_live else "one run made from a hand-made sample, which is not model output"}, so you can see what each agent received, what it returned and what every check said — and what it cost.</p>
</div>
<p class="cta"><a class="button" href="step-1-researcher.html">Step through the run <span aria-hidden="true">→</span></a></p>

<section aria-labelledby="h-flow">
<h2 id="h-flow">The pipeline, and where each G0 check sits</h2>
{flow}
<p class="small">Models per agent from <code>{RECORDING_REL}</code>; check order from <code>src/scout/agents.py</code>.</p>
</section>

<section aria-labelledby="h-funnel">
<h2 id="h-funnel">This week's funnel</h2>
<div class="table-wrap" role="region" tabindex="0" aria-label="Funnel table"><table class="funnel"><caption>Items at each stage of the replayed run</caption>
<thead><tr><th scope="col">Stage</th><th scope="col">Items</th><th scope="col"><span class="vh">Bar</span></th><th scope="col">What happened</th></tr></thead>
<tbody>{funnel_rows}</tbody></table></div>
<p class="small">Counts computed by the replay. {replay_cite()}. The same run made <span data-count="layer_calls_total">{sum(calls.values())}</span> shared-layer calls and no model call while replaying ({e(", ".join(f"{k} {v}" for k, v in sorted(calls.items())))}).</p>
</section>

<section aria-labelledby="h-what">
<h2 id="h-what">What this replay is, exactly</h2>
<ul class="plain">
<li>The feed sample, <code>{FEEDS_REL}</code>, holds real public items. This site shows each item's title, source, date and a link to the publisher; it does not reproduce article text (D-39).</li>
<li>The agent answers, <code>{RECORDING_REL}</code>, are {e(label_text(r))}, {"saved by <code>scout --fixtures --record</code>" if r.recorded_live else "written by hand (D-30)"}. File note: “{e(r.about)}”</li>
<li>Summaries, angles and drafts are the models' own words, not the publishers'.</li>
<li>Building this site re-runs the scout's own pipeline code over that recording with the clock set to the recording time. The build refuses to run if the result disagrees with itself.</li>
<li>SHA-256 of the two input files: <code>{e(r.file_sha[RECORDING_REL][:16])}…</code> (recording) and <code>{e(r.file_sha[FEEDS_REL][:16])}…</code> (feed sample); full values on the Results page.</li>
</ul>
</section>
"""


def _step_head(r: Replay, agent: str, n: int, what: str) -> str:
    u = _usage(r, agent)
    cost = money(u.cost_usd) if r.digest.cost.measured else "not measured"
    return f"""
<p class="kicker">Step {n} of 4</p>
<h1>{e(agent)}</h1>
<p class="lede1">{e(what)}</p>
<dl class="facts">
<div><dt>Model</dt><dd><code>{e(u.model)}</code></dd></div>
<div><dt>Tokens in → out</dt><dd><span data-usage="{e(agent)}-in">{u.input_tokens:,}</span> → <span data-usage="{e(agent)}-out">{u.output_tokens:,}</span></dd></div>
<div><dt>Cost at G0's prices</dt><dd data-usage="{e(agent)}-cost">{cost}</dd></div>
</dl>
<p class="small">Usage from the recording, priced with G0's table (D-28). {replay_cite()}</p>
"""


def _observability_note(r: Replay, agent: str) -> str:
    """The observability row for one agent call. The running figure is the sum of the logged per-call costs so far."""
    u = _usage(r, agent)
    if not r.digest.cost.measured:
        return (f'<p><span class="g0tag">G0</span> <strong>observability</strong> logged this call: {u.input_tokens:,} tokens in, '
                f'{u.output_tokens:,} out; cost not measured (the responses are not a live recording).</p>')
    running = 0.0
    for x in r.usages:
        running = round(running + x.cost_usd, 6)
        if x.agent == agent:
            break
    logged = "✓ logged" if u.status == "ok" and u.log_id else f"status {u.status}"
    cap = "over the cap: the next agent would not be called (D-28)" if r.digest.cost.over_cap else "under the cap"
    return (f'<p><span class="g0tag">G0</span> <strong>observability</strong> logged this call: {u.input_tokens:,} tokens in, '
            f'{u.output_tokens:,} out, {money(u.cost_usd)}; logged costs so far <span data-running="{e(agent)}">{money(running)}</span> of the '
            f'{money(r.digest.cost.cap_usd, 2)} cap. Result: {logged}, {cap}.</p>')


def page_researcher(r: Replay) -> str:
    kept_ids = {i.id for i in r.kept}
    rows = []
    for it in r.unseen:
        keep, reason = r.verdicts.get(it.id, (False, ""))
        verdict = "Kept" if it.id in kept_ids else "Cut"
        rows.append(f'<tr class="{"v-keep" if it.id in kept_ids else "v-cut"}"><td class="num">{it.id}</td>{item_cells(it)}'
                    f'<td class="verdict"><span aria-hidden="true">{"●" if it.id in kept_ids else "○"}</span> {verdict}</td>'
                    f'<td data-agent-output data-agent="Researcher" data-item="{it.id}" data-field="reason">{e(reason)}</td></tr>')
    c = r.digest.counts
    return _step_head(r, "Researcher", 1, "A relevance screen: keep anything that plausibly fits the topic brief, cut the rest, say why in eight words or fewer.") + f"""
<section aria-labelledby="h-rx">
<h2 id="h-rx">What it received and what it returned</h2>
<p>It received the <span data-count="unseen">{c.unseen}</span> items that were fresh and not seen before, each as id, title, URL, source, date and an excerpt of up to 300 characters from the feed (excerpts are not reproduced here, D-39). It answered with a keep or cut and a reason for every id; the code joined each id back to the original record, so no title or URL could be rewritten by the model (D-14). It kept <span data-count="kept">{c.kept}</span>.</p>
<div class="table-wrap" role="region" tabindex="0" aria-label="Researcher verdicts table"><table class="items"><caption>The Researcher's verdict on each item. Reasons are the model's own words.</caption>
<thead><tr><th scope="col">Id</th><th scope="col">Item (publisher's title)</th><th scope="col">Source</th><th scope="col">Date</th><th scope="col">Verdict</th><th scope="col">Researcher's reason</th></tr></thead>
<tbody>{"".join(rows)}</tbody></table></div>
<p class="small">{replay_cite()}</p>
</section>
<section aria-labelledby="h-rg">
<h2 id="h-rg">G0 checks on this step</h2>
{_observability_note(r, "Researcher")}
<p>The Researcher's reasons decide only keep or cut and never reach the digest, so they are not sent to the claims registry or brand policy: the reasons in the table above are unchecked model text. Checks on text start with the Summarizer.</p>
</section>
"""


def page_summarizer(r: Replay) -> str:
    c = r.digest.counts
    by_id = {s.id: s for s in r.summarized}
    tags = {t: sum(1 for s in r.summarized if s.tag == t) for t in ("marketing-ops-ai", "agent-readiness", "other")}
    cards = []
    for it in r.kept:
        s = by_id.get(it.id)
        if s is None:
            cards.append(f'<article class="card"><h3>{ext_link(it.url, it.title)}</h3><p class="meta">{e(it.source)} · {e(it.date[:10])}</p>'
                         '<p><strong>Not passed to the Editor</strong>: missing from the Summarizer\'s answer or dropped by the claim rule.</p></article>')
            continue
        cards.append(f"""<article class="card" id="item-{s.id}">
<h3>{ext_link(s.url, s.title)}</h3>
<p class="meta">{e(s.source)} · <time datetime="{e(s.date[:10])}">{e(s.date[:10])}</time> · tag <code data-agent-output data-agent="Summarizer" data-item="{s.id}" data-field="tag">{e(s.tag)}</code></p>
<blockquote class="model"><p class="who">Summarizer's summary (the model's wording, not the publisher's)</p><p data-agent-output data-agent="Summarizer" data-item="{s.id}" data-field="summary">{e(s.summary)}</p></blockquote>
{checks_table(s.checks, f"G0 checks on the summary of item {s.id}")}
</article>""")
    return _step_head(r, "Summarizer", 2, "Two sentences per kept item, using only what the item contains, and one topic tag.") + f"""
<section aria-labelledby="h-sx">
<h2 id="h-sx">What it received and what it returned</h2>
<p>It received the <span data-count="kept">{c.kept}</span> kept items (same fields as the Researcher). It returned a summary and a tag for each: <span data-tag="marketing-ops-ai">{tags["marketing-ops-ai"]}</span> <code>marketing-ops-ai</code>, <span data-tag="agent-readiness">{tags["agent-readiness"]}</span> <code>agent-readiness</code>, <span data-tag="other">{tags["other"]}</span> <code>other</code>. Every summary then went through two G0 checks. <span data-count="summarized">{c.summarized}</span> passed the claim rule; <span data-count="dropped_by_claim_rule">{c.dropped_by_claim_rule}</span> were dropped.</p>
<p class="small">“Needs source” is the claims registry saying a sentence contains a figure it holds no record of. It is a note, not a defect (D-32); “unsupported” would be a flag.</p>
</section>
<section aria-labelledby="h-sg">
<h2 id="h-sg">Each summary and its G0 checks</h2>
{"".join(cards)}
<p class="small">{replay_cite()}</p>
{_observability_note(r, "Summarizer")}
</section>
"""


def page_editor(r: Replay) -> str:
    c = r.digest.counts
    cards = []
    for n, p in enumerate(r.picks, 1):
        angle_checks = [x for x in p.checks if x.target == "post_angle"]
        flagged = sum(1 for x in angle_checks if x.action == "flagged")
        cards.append(f"""<article class="card{" has-flag" if flagged else ""}" id="pick-{p.id}">
<h3><span class="n">{n}.</span> {ext_link(p.url, p.title)}</h3>
<p class="meta">{e(p.source)} · <time datetime="{e(p.date[:10])}">{e(p.date[:10])}</time> · <code>{e(p.tag)}</code>{f' · <span class="flagword"><span aria-hidden="true">⚑</span> {flagged} flagged</span>' if flagged else ""}</p>
<blockquote class="model"><p class="who">Editor's post angle (model output)</p><p class="angle" data-agent-output data-agent="Editor" data-item="{p.id}" data-field="post_angle">{e(p.post_angle)}</p>
<p class="who">Editor's reason for the pick (not checked by G0)</p><p data-agent-output data-agent="Editor" data-item="{p.id}" data-field="why">{e(p.why)}</p></blockquote>
{checks_table(angle_checks, f"G0 checks on the post angle for pick {n}")}
</article>""")
    picked_ids = {p.id for p in r.picks}
    not_picked = [s for s in r.summarized if s.id not in picked_ids]
    np = "".join(f"<li>{ext_link(s.url, s.title)} <span class=\"meta\">({e(s.source)}, tagged <code>{e(s.tag)}</code>)</span></li>" for s in not_picked)
    return _step_head(r, "Editor", 3, "Keep the 5–8 best items, cut anything tagged other, write a one-line post angle and a short why for each, and a two-sentence intro.") + f"""
<section aria-labelledby="h-ex">
<h2 id="h-ex">What it received and what it returned</h2>
<p>It received the <span data-count="summarized">{c.summarized}</span> summarized items with their tags. It returned an intro and <span data-count="picked">{c.picked}</span> picks. Not picked:</p>
<ul>{np}</ul>
<blockquote class="model"><p class="who">Editor's intro (model output, not checked by G0)</p><p data-agent-output data-agent="Editor" data-item="intro" data-field="intro">{e(r.intro)}</p></blockquote>
<p class="small">Any count inside the intro is the model's own. For comparison, the Summarizer tagged <span data-tag="on-topic">{sum(1 for s in r.summarized if s.tag != "other")}</span> of the {c.summarized} summarized items on topic and <span data-tag="other">{sum(1 for s in r.summarized if s.tag == "other")}</span> <code>other</code>. Counts on this site are computed by code, not taken from model text.</p>
</section>
<section aria-labelledby="h-eg">
<h2 id="h-eg">Each pick, its angle and its G0 checks</h2>
<p>Four checks run on every angle. A failed angle is kept and flagged, never dropped (D-32).</p>
{FIRST_PERSON_NOTE}
{"".join(cards)}
<p class="small">{replay_cite()}</p>
{_observability_note(r, "Editor")}
</section>
"""


def _paras(text: str, agent: str, item: int) -> str:
    return "".join(f'<p data-agent-output data-agent="{e(agent)}" data-item="{item}" data-field="post">{e(p.strip()).replace(chr(10), "<br>")}</p>'
                   for p in text.split("\n\n") if p.strip())


def page_writer(r: Replay) -> str:
    c = r.digest.counts
    by_id = {p.id: p for p in r.picks}
    cards = []
    for n, d in enumerate(r.drafts, 1):
        rec = by_id[d.id]
        flagged = sum(1 for x in d.checks if x.action == "flagged")
        cards.append(f"""<article class="card{" has-flag" if flagged else ""}" id="draft-{n}">
<h3>Draft {n} · <span data-agent-output data-agent="Writer" data-item="{d.id}" data-field="pillar">{e(d.pillar)}</span>{f' <span class="flagword"><span aria-hidden="true">⚑</span> {flagged} flagged</span>' if flagged else ""}</h3>
<p class="meta">From pick: {ext_link(rec.url, rec.title)} ({e(rec.source)})</p>
<p class="meta">Anchored to the record fact: “<span data-agent-output data-agent="Writer" data-item="{d.id}" data-field="anchor">{e(d.anchor)}</span>”</p>
<p><a href="digest.html#draft-{n}">Read the full draft in the digest</a></p>
{checks_table(d.checks, f"G0 checks on draft {n}")}
</article>""")
    return _step_head(r, "Writer", 4, "Choose the three picks that make the strongest posts for Shane, each anchored to a fact in his verified record, and draft one LinkedIn post for each.") + f"""
<section aria-labelledby="h-wx">
<h2 id="h-wx">What it received and what it returned</h2>
<p>It received the <span data-count="picked">{c.picked}</span> picks (id, title, source, summary, tag, angle) plus Shane's verified record and post rules in its prompt (<code>src/scout/prompts.py</code>). It returned <span data-count="drafted">{c.drafted}</span> drafts, each with a pillar, the record fact it is anchored to and the post. The drafts were not posted anywhere.</p>
</section>
<section aria-labelledby="h-wg">
<h2 id="h-wg">Each draft and its G0 checks</h2>
<p>The claim rule is checked against the pick and Shane's verified record together, because a draft may use both. A failed draft is kept and flagged (D-32).</p>
{FIRST_PERSON_NOTE}
{"".join(cards)}
<p class="small">{replay_cite()}</p>
{_observability_note(r, "Writer")}
</section>
"""


def page_digest(r: Replay) -> str:
    d = r.digest
    c = d.counts
    by_id = {i.id: i for i in d.items}
    drafted = d.drafted_ids()
    drafts = []
    for n, dr in enumerate(d.drafts, 1):
        rec = by_id[dr.id]
        bad = [x for x in dr.checks if x.action == "flagged"]
        flag = ("<p class=\"flagline\"><span aria-hidden=\"true\">⚑</span> <strong>Flagged:</strong> "
                + "; ".join(f"{e(TOOL_LABEL[x.tool])}: {e(x.detail)}" for x in bad)
                + f' <a href="step-4-writer.html#draft-{n}">About this flag</a></p>') if bad else f'<p class="okline"><span aria-hidden="true">✓</span> {len(dr.checks)} G0 checks passed</p>'
        drafts.append(f"""<article class="draft" id="draft-{n}">
<h3>Draft {n} · {e(dr.pillar)}</h3>
<p class="meta"><strong>From:</strong> {ext_link(rec.url, rec.title)} ({e(rec.source)})<br><strong>Anchored to:</strong> {e(dr.anchor)}</p>
<div class="post">{_paras(dr.post, "Writer", dr.id)}</div>
<p class="small"><em>Read it out loud before it ships.</em> (The scout's own reminder, from <code>src/scout/render.py</code>.)</p>
{flag}
</article>""")
    picks = []
    for n, it in enumerate(d.items, 1):
        bad = [x for x in it.checks if x.action == "flagged"]
        flag = ("<p class=\"flagline\"><span aria-hidden=\"true\">⚑</span> <strong>Flagged:</strong> "
                + "; ".join(f"{e(TOOL_LABEL[x.tool])}: {e(x.detail)}" for x in bad)
                + " " + " ".join(sorted({(f'<a href="step-2-summarizer.html#item-{it.id}">About the summary flag</a>' if x.target == "summary" else f'<a href="step-3-editor.html#pick-{it.id}">About the angle flag</a>') for x in bad})) + "</p>") if bad else f'<p class="okline"><span aria-hidden="true">✓</span> {len(it.checks)} G0 checks passed</p>'
        picks.append(f"""<article class="pick">
<h3><span class="n">{n}.</span> {ext_link(it.url, it.title)}{" <span class=\"pill\">drafted</span>" if it.id in drafted else ""}</h3>
<p class="meta">{e(it.source)} · <time datetime="{e(it.date[:10])}">{e(it.date[:10])}</time> · <code>{e(it.tag)}</code></p>
<p data-agent-output data-agent="Summarizer" data-item="{it.id}" data-field="summary">{e(it.summary)}</p>
<p><strong>Angle:</strong> <span data-agent-output data-agent="Editor" data-item="{it.id}" data-field="post_angle">{e(it.post_angle)}</span></p>
{flag}
</article>""")
    return f"""
<h1>Signal Scout — week of {e(d.week)}</h1>
<p class="lede1">The digest as the scout assembled it: links and facts from the item records, words from the models, every flag shown (each pick's reason is on Step 3, the run footer on Results). Nothing here was posted.</p>
<p class="digest-counts"><span data-count="fresh">{c.fresh}</span> new items from <span data-count="feeds">{c.feeds}</span> feeds · <span data-count="kept">{c.kept}</span> on topic · <span data-count="picked">{c.picked}</span> picked · <span data-count="drafted">{c.drafted}</span> drafted · cost <span data-count="cost">{money(d.cost.total_cost_usd) if d.cost.measured else "not measured"}</span></p>
<blockquote class="model"><p class="who">Editor's intro (model output, not checked by G0)</p><p data-agent-output data-agent="Editor" data-item="intro" data-field="intro">{e(d.intro)}</p></blockquote>
<section aria-labelledby="h-dd"><h2 id="h-dd">Post drafts</h2>
<p class="small">Written by the Writer agent in Shane's voice from his verified record. They are the model's words; the linked articles are the publishers'.</p>
{FIRST_PERSON_NOTE}
{"".join(drafts)}</section>
<section aria-labelledby="h-dp"><h2 id="h-dp">All picks this week</h2>
<p class="small">Summaries by the Summarizer, angles by the Editor (model output).</p>
{"".join(picks)}</section>
<p class="small">{replay_cite()}</p>
"""


def _cited_table(header: list[str], rows: list[list[str]], caption: str, path: str) -> str:
    th = "".join(f'<th scope="col">{md_inline(h)}</th>' for h in header)
    body = "".join("<tr>" + "".join((f'<th scope="row" data-cite="{e(path)}">{md_inline(x)}</th>' if i == 0 else f'<td data-cite="{e(path)}">{md_inline(x)}</td>')
                                    for i, x in enumerate(row)) + "</tr>" for row in rows)
    return (f'<div class="table-wrap" role="region" tabindex="0" aria-label="{e(caption)}"><table class="cited"><caption>{e(caption)}</caption><thead><tr>{th}</tr></thead>'
            f'<tbody>{body}</tbody></table></div><p class="small">{cite(path, "(table copied as written)")}</p>')


def page_results(r: Replay, root: Path) -> str:
    d = r.digest
    runlog = (root / RUN_LOG_REL).read_text(encoding="utf-8")
    duplog = (root / DUP_LOG_REL).read_text(encoding="utf-8")
    rows = []
    measured = d.cost.measured

    def cost_s(x: float) -> str:
        return money(x) if measured else "not measured"

    for u in r.usages:
        sdk = money(u.sdk_cost_usd) if u.sdk_cost_usd is not None else "—"
        rows.append(f'<tr><th scope="row">{e(u.agent)}</th><td><code>{e(u.model)}</code></td><td class="num" data-usage="{e(u.agent)}-in">{u.input_tokens:,}</td>'
                    f'<td class="num" data-usage="{e(u.agent)}-out">{u.output_tokens:,}</td><td class="num" data-usage="{e(u.agent)}-cost">{cost_s(u.cost_usd)}</td>'
                    f'<td class="num" data-sdk="{e(u.agent)}">{sdk}</td></tr>')
    total = d.cost.total_cost_usd
    sdk_total = sum(u.sdk_cost_usd or 0.0 for u in r.usages)
    quote = f"fixture recording at {money(total)}"
    in_runlog = measured and quote in runlog
    models = sorted({u.model for u in r.usages})
    prices = "; ".join(f"<code>{e(mdl)}</code> ${r.prices[mdl][0]:.2f} in / ${r.prices[mdl][1]:.2f} out per million tokens" for mdl in models)
    sbs_h, sbs_rows = md_table_after(runlog, "## G1·C (code) — side by side")
    wk_h, wk_rows = md_table_after(runlog, "### Same-week comparison")
    tot_h, tot_rows = md_table_after(duplog, "**Totals for G1**")
    rules_h, rules_rows = md_table_after(duplog, "**Rules in prompts**")
    caveat = _sentence(runlog, "The two runs read different weeks of items")
    calls = r.report.layer_calls
    sdk_note = "The SDK's own figure is kept in the recording for comparison and is not reconciled here."
    if measured and sdk_total > total:
        sdk_note += " It is higher for this run, so read the G0 figure as an estimate, not a ceiling (D-48)."
    return f"""
<h1>Results: what it cost, and what attaching to G0 removed</h1>

<section aria-labelledby="h-cost">
<h2 id="h-cost">Cost of the replayed run, per agent</h2>
<div class="table-wrap" role="region" tabindex="0" aria-label="Cost per agent table"><table class="cost"><caption>Tokens and cost of the four recorded calls</caption>
<thead><tr><th scope="col">Agent</th><th scope="col">Model</th><th scope="col">Tokens in</th><th scope="col">Tokens out</th><th scope="col">Cost at G0's prices</th><th scope="col">Cost the SDK reported</th></tr></thead>
<tbody>{"".join(rows)}</tbody>
<tfoot><tr><th scope="row">Run total</th><td></td><td></td><td></td><td class="num"><strong data-count="cost">{cost_s(total)}</strong></td><td class="num" data-sdk="total">{money(sdk_total) if any(u.sdk_cost_usd is not None for u in r.usages) else "—"}</td></tr></tfoot></table></div>
<p class="small">Computed by the replay: the recorded token usage (input includes cache reads and writes, all counted at the plain input price) times G0's price table, {prices} (D-28; G1·C carries no price table of its own). {sdk_note} {replay_cite()}</p>
<p>{"<code>docs/run-log.md</code> records this fixture recording at the same total: “… " + e(quote) + "”." if in_runlog else "This total is not recorded in <code>docs/run-log.md</code>."} It is a run over the saved sample, which is a different set of items from the live-week runs below.</p>
</section>

<section aria-labelledby="h-sbs">
<h2 id="h-sbs">G1·C (this code) next to G1·B (the n8n version)</h2>
<p>Both tables are copied from <code>{RUN_LOG_REL}</code> as written. In its words: “{e(caveat)}”</p>
{_cited_table(sbs_h, sbs_rows, "Cost per agent: G1·B exec 8 vs G1·C's first live-week run", RUN_LOG_REL)}
{_cited_table(wk_h, wk_rows, "Same-week comparison, 2026-11-09: same feeds, three minutes apart", RUN_LOG_REL)}
</section>

<section aria-labelledby="h-dup">
<h2 id="h-dup">Duplication before and after attaching to G0</h2>
<p>G1·B carries every shared rule inside every agent's prompt on purpose, and logs each copy. G1·C moves those rules into G0 and calls them. Both tables are copied from <code>{DUP_LOG_REL}</code>, which <code>n8n/build.py</code> generates from the source.</p>
{_cited_table(tot_h, tot_rows, "Totals for G1", DUP_LOG_REL)}
{_cited_table(rules_h, rules_rows, "Rules in prompts", DUP_LOG_REL)}
<p class="small">The duplication log's shared-layer call count is for the hand-made fixture run. The replay on this site, over {"the real recording" if r.recorded_live else "the hand-made sample"}, made <span data-count="layer_calls_total">{sum(calls.values())}</span>: {e(", ".join(f"{k} {v}" for k, v in sorted(calls.items())))}. {replay_cite()}</p>
</section>

<section aria-labelledby="h-how">
<h2 id="h-how">How this site was built</h2>
<ul class="plain">
<li><code>uv run scout demo-site --out site</code> replays the pipeline in memory and writes these pages. Two builds are byte-identical (tested in <code>tests/test_demo_site.py</code>).</li>
<li>Inputs, SHA-256: <code>{RECORDING_REL}</code> <code class="hash">{e(r.file_sha[RECORDING_REL])}</code>; <code>{FEEDS_REL}</code> <code class="hash">{e(r.file_sha[FEEDS_REL])}</code>.</li>
<li>Shared layer: <code>g0-shared-layer</code> {e(r.report.health.get("server_version", ""))}, pinned by git commit in <code>pyproject.toml</code>, called in-process (D-31).</li>
<li>No JavaScript, no forms, no cookies, no third-party requests. Decisions behind this demo: D-36 to D-50 in <code>{DECISIONS_REL}</code>.</li>
</ul>
</section>
"""


# ---------------------------------------------------------------- build


ROBOTS = "User-agent: *\nAllow: /$\nAllow: /index.html\nAllow: /assets/\nDisallow: /\n"
ICON = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="6" fill="#1f5c46"/>'
        '<path d="M7 22 L13 10 L19 18 L25 8" fill="none" stroke="#f6f2e8" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/></svg>\n')


def render(r: Replay, root: Path = config.REPO_ROOT) -> dict[str, str]:
    """Every output file, path → text. Pure: same repo files in, same bytes out."""
    readme = (root / "fixtures" / "README.md").read_text(encoding="utf-8") if (root / "fixtures" / "README.md").is_file() else ""
    m = re.search(r"saved (\d{4}-\d{2}-\d{2})", readme)
    r.fixtures_saved = f" on {m.group(1)} (fixtures/README.md)" if m else ""
    desc = "A recorded replay of a four-agent Claude pipeline that writes a weekly marketing-ops digest, with every shared-layer check shown."
    bodies = {
        "index.html": page_index(r),
        "step-1-researcher.html": page_researcher(r),
        "step-2-summarizer.html": page_summarizer(r),
        "step-3-editor.html": page_editor(r),
        "step-4-writer.html": page_writer(r),
        "digest.html": page_digest(r),
        "results.html": page_results(r, root),
    }
    out = {f: shell(r, f, body, desc) for f, body in bodies.items()}
    out["assets/site.css"] = (Path(__file__).parent / "demo_site.css").read_text(encoding="utf-8")
    out["assets/icon.svg"] = ICON
    out["robots.txt"] = ROBOTS
    return out


def _safe_to_replace(out: Path) -> bool:
    if not out.exists():
        return True
    if not out.is_dir():
        return False
    if not any(out.iterdir()):
        return True
    idx = out / "index.html"
    return idx.is_file() and f'<meta name="generator" content="{GENERATOR}">' in idx.read_text(encoding="utf-8", errors="replace")


def build(out: Path, root: Path = config.REPO_ROOT) -> list[Path]:
    out = Path(out)
    if not _safe_to_replace(out):
        raise DemoBuildError(f"{out} exists and is not an earlier demo build; refusing to overwrite it")
    files = render(replay(root), root)
    if out.exists():
        shutil.rmtree(out)
    written = []
    for rel in sorted(files):
        p = out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(files[rel].encode("utf-8"))
        written.append(p)
    return written


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="scout demo-site", description="Build the static recorded-replay demo (no model call, no network).")
    p.add_argument("--out", default="site", help="output folder (default: site). Replaced only if it holds an earlier demo build.")
    args = p.parse_args(argv)
    try:
        written = build(Path(args.out))
    except DemoBuildError as ex:
        print(f"demo-site: {ex}", file=sys.stderr)
        return 2
    print(f"demo-site: wrote {len(written)} files to {args.out}/ — open {args.out}/index.html, or serve it: python3 -m http.server --directory {args.out} 8000")
    return 0
