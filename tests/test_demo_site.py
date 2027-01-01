"""The recorded-replay demo site (D-36..D-47, docs/prds/PRD-demo-live.md acceptance A1–A10)."""

from __future__ import annotations

import html
import json
import re
import socket
from html.parser import HTMLParser
from pathlib import Path

import pytest

from scout import config
from scout.demo_site import CSP, DemoBuildError, build, md_table_after, replay

REPO = Path(__file__).resolve().parents[1]
PAGES = ["index.html", "step-1-researcher.html", "step-2-summarizer.html", "step-3-editor.html", "step-4-writer.html", "digest.html", "results.html"]


class Page(HTMLParser):
    """Collects what the tests need from one page: links, ids, marked elements and their text."""

    VOID = {"meta", "link", "br", "img", "input", "hr", "rect", "path", "source", "wbr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tags: list[tuple[str, dict[str, str | None]]] = []
        self.ids: set[str] = set()
        self.stack: list[list] = []  # [tag, attrs, text parts]
        self.marked: list[tuple[dict[str, str | None], str]] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        self.tags.append((tag, a))
        if a.get("id"):
            self.ids.add(a["id"])
        if tag not in self.VOID:
            self.stack.append([tag, a, []])

    def handle_startendtag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))

    def handle_endtag(self, tag):
        while self.stack:
            t, a, parts = self.stack.pop()
            text = "".join(parts)
            if any(k in a for k in ("data-agent-output", "data-count", "data-cite", "data-usage", "data-replay-label", "data-sdk", "data-tag", "data-running")):
                self.marked.append((a, text))
            if self.stack:
                self.stack[-1][2].append(text)
            if t == tag:
                break

    def handle_data(self, data):
        if self.stack:
            self.stack[-1][2].append(data)


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


@pytest.fixture(scope="module")
def site(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("demo") / "site"
    build(out)
    return out


@pytest.fixture(scope="module")
def pages(site) -> dict[str, Page]:
    out = {}
    for name in PAGES:
        p = Page()
        p.feed((site / name).read_text(encoding="utf-8"))
        out[name] = p
    return out


@pytest.fixture(scope="module")
def rep():
    return replay()


@pytest.fixture(scope="module")
def independent():
    """The recorded run computed in the test itself, straight from pipeline.run_scout, not from scout.demo_site."""
    import asyncio
    from datetime import datetime

    from scout.layer import Layer
    from scout.llm import RecordedCaller
    from scout.pipeline import run_scout
    from scout.seen import SeenStore
    from scout.sinks import WriteResult

    class Sink:
        name = "test"

        def write(self, d):
            return WriteResult(sink="test", location="", details={})

    doc = json.loads(config.RECORDED_JSON.read_text(encoding="utf-8"))
    layer, seen = Layer(":memory:"), SeenStore(":memory:")
    try:
        report = asyncio.run(run_scout(layer=layer, caller=RecordedCaller(config.RECORDED_JSON), seen=seen, sink=Sink(),
                                       feed_list=config.feeds(), fixtures=config.FIXTURES_JSON,
                                       now=datetime.fromisoformat(doc["recorded_at"]), log=lambda _m: None))
    finally:
        layer.close()
        seen.close()
    return report, doc


def test_build_needs_no_key_and_no_network(tmp_path, monkeypatch):
    """A1: a key in the environment changes nothing, and any socket use fails the build."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-fake-never-used")

    def no_network(*_a, **_k):
        raise AssertionError("the demo build tried to open a network connection")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket, "create_connection", no_network)
    from scout.cli import main

    assert main(["demo-site", "--out", str(tmp_path / "site")]) == 0
    assert (tmp_path / "site" / "index.html").is_file()


def test_two_builds_are_byte_identical(tmp_path, monkeypatch):
    """A2: two builds, the second with the wall clock moved years ahead, give the same bytes."""
    import datetime as dt

    import scout.demo_site as ds
    import scout.pipeline as pl

    a, b = tmp_path / "a", tmp_path / "b"
    build(a)

    class Later(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return dt.datetime(2031, 3, 9, 4, 5, 6, tzinfo=tz)

        @classmethod
        def today(cls):
            return dt.datetime(2031, 3, 9)

    monkeypatch.setattr(ds, "datetime", Later)
    monkeypatch.setattr(pl, "datetime", Later)
    build(b)
    fa = sorted(p.relative_to(a).as_posix() for p in a.rglob("*") if p.is_file())
    fb = sorted(p.relative_to(b).as_posix() for p in b.rglob("*") if p.is_file())
    assert fa == fb and len(fa) == 10
    for rel in fa:
        assert (a / rel).read_bytes() == (b / rel).read_bytes(), rel


def test_every_count_matches_the_recorded_run(site, pages, independent):
    """A3: every marked number equals the run computed independently in this test or read from the recording itself."""
    report, doc = independent
    d = report.digest
    c = d.counts
    expected = {"raw": c.raw, "fresh": c.fresh, "unseen": c.unseen, "kept": c.kept, "summarized": c.summarized,
                "dropped_by_claim_rule": c.dropped_by_claim_rule, "picked": c.picked, "drafted": c.drafted, "feeds": c.feeds,
                "layer_calls_total": sum(report.layer_calls.values()), "cost": f"${d.cost.total_cost_usd:.4f}"}
    usage = {}
    running, run_by = 0.0, {}
    for u in d.cost.usages:
        usage[u.agent] = {"in": f"{u.input_tokens:,}", "out": f"{u.output_tokens:,}", "cost": f"${u.cost_usd:.4f}"}
        running = round(running + u.cost_usd, 6)
        run_by[u.agent] = f"${running:.4f}"
        rec = doc[u.agent]["usage"]  # tokens straight from the file: input + cache read + cache write
        assert u.input_tokens == rec["input_tokens"] + rec["cache_read_input_tokens"] + rec["cache_creation_input_tokens"]
    sdk = {a: f"${doc[a]['sdk_cost_usd']:.4f}" for a in ("Researcher", "Summarizer", "Editor", "Writer")}
    sdk["total"] = f"${sum(doc[a]['sdk_cost_usd'] for a in ('Researcher', 'Summarizer', 'Editor', 'Writer')):.4f}"
    tags = [x["tag"] for x in doc["Summarizer"]["response"]["items"]]
    tag_n = {t: tags.count(t) for t in ("marketing-ops-ai", "agent-readiness", "other")}
    tag_n["on-topic"] = sum(1 for t in tags if t != "other")
    kinds = {"data-count": 0, "data-usage": 0, "data-sdk": 0, "data-tag": 0, "data-running": 0}
    seen_counts = set()
    for name, p in pages.items():
        for a, text in p.marked:
            t = norm(text)
            if "data-count" in a:
                seen_counts.add(a["data-count"])
                assert t == str(expected[a["data-count"]]), (name, a["data-count"], t)
                kinds["data-count"] += 1
            if "data-usage" in a:
                agent, what = a["data-usage"].rsplit("-", 1)
                assert t == usage[agent][what], (name, a["data-usage"], t)
                kinds["data-usage"] += 1
            if "data-sdk" in a:
                assert t == sdk[a["data-sdk"]], (name, a["data-sdk"], t)
                kinds["data-sdk"] += 1
            if "data-tag" in a:
                assert t == str(tag_n[a["data-tag"]]), (name, a["data-tag"], t)
                kinds["data-tag"] += 1
            if "data-running" in a:
                assert t == run_by[a["data-running"]], (name, a["data-running"], t)
                kinds["data-running"] += 1
    assert seen_counts == set(expected)
    assert kinds == {"data-count": kinds["data-count"], "data-usage": 24, "data-sdk": 5, "data-tag": 5, "data-running": 4}
    # funnel bars are drawn to scale
    idx = (site / "index.html").read_text(encoding="utf-8")
    top = max(getattr(c, k) for k in ("raw", "fresh", "unseen", "kept", "summarized", "picked", "drafted"))
    for k in ("raw", "fresh", "unseen", "kept", "summarized", "picked", "drafted"):
        assert f'data-stage="{k}" x="0" y="0" width="{100 * getattr(c, k) / top:.2f}"' in idx, k
    # and this is the run the run log names: 45 → 29 → 10 → 7 picks, 3 drafts, $0.0510
    assert (c.raw, c.fresh, c.kept, c.picked, c.drafted) == (45, 29, 10, 7, 3)
    assert f"fixture recording at ${d.cost.total_cost_usd:.4f}" in (REPO / "docs" / "run-log.md").read_text(encoding="utf-8")


def _expected_agent_text(doc) -> set[tuple[str, str, str, str]]:
    """(agent, item, field, text) for every piece of model text in the recording, derived from the JSON alone."""
    out = set()
    for x in doc["Researcher"]["response"]["items"]:
        out.add(("Researcher", str(x["id"]), "reason", norm(x["reason"])))
    for x in doc["Summarizer"]["response"]["items"]:
        out.add(("Summarizer", str(x["id"]), "summary", norm(x["summary"])))
        out.add(("Summarizer", str(x["id"]), "tag", x["tag"]))
    ed = doc["Editor"]["response"]
    out.add(("Editor", "intro", "intro", norm(ed["intro"])))
    for x in ed["picks"]:
        out.add(("Editor", str(x["id"]), "post_angle", norm(x["post_angle"])))
        out.add(("Editor", str(x["id"]), "why", norm(x["why"])))
    for x in doc["Writer"]["response"]["drafts"]:
        for f in ("pillar", "anchor", "post"):
            out.add(("Writer", str(x["id"]), f, norm(x[f])))
    return out


def test_agent_output_on_the_pages_is_exactly_the_recording(site, pages):
    """A4: the model text on the pages, attributed to agent, item and field, is exactly the set in the recording:
    nothing invented, nothing moved to another item or field, nothing left out."""
    doc = json.loads(config.RECORDED_JSON.read_text(encoding="utf-8"))
    shown: set[tuple[str, str, str, str]] = set()
    posts: dict[str, list[str]] = {}
    for name, p in pages.items():
        for a, text in p.marked:
            if "data-agent-output" not in a:
                continue
            key = (a["data-agent"], a["data-item"], a["data-field"])
            if key[2] == "post":
                if name == "digest.html":
                    posts.setdefault(key[1], []).append(norm(text))
                continue
            shown.add((*key, norm(text)))
    for item, paras in posts.items():
        shown.add(("Writer", item, "post", " ".join(paras)))
    assert shown == _expected_agent_text(doc)
    # every element that presents model text is marked, so nothing can be shown as model output unchecked
    for name in PAGES:
        raw = (site / name).read_text(encoding="utf-8")
        for block in re.findall(r'<blockquote class="model">(.*?)</blockquote>', raw, re.S) + re.findall(r'<div class="post">(.*?)</div>', raw, re.S):
            for ptag in re.findall(r"<p\b[^>]*>", block):
                assert 'class="who"' in ptag or "data-agent-output" in ptag, (name, ptag)


def _cells(html_row: str) -> list[str]:
    return [norm(html.unescape(re.sub(r"<[^>]+>", "", c))) for c in re.findall(r"<t[hd]\b[^>]*>(.*?)</t[hd]>", html_row, re.S)]


def test_cited_tables_match_their_files_row_by_row(site):
    """A5: each table copied from a docs file has the same header, rows, columns and order as the file."""
    raw = (site / "results.html").read_text(encoding="utf-8")
    tables = re.findall(r'<table class="cited"><caption>(.*?)</caption>(.*?)</table>', raw, re.S)
    sources = {
        "Cost per agent: G1·B exec 8 vs G1·C's first live-week run": ("docs/run-log.md", "## G1·C (code) — side by side"),
        "Same-week comparison, 2026-11-09: same feeds, three minutes apart": ("docs/run-log.md", "### Same-week comparison"),
        "Totals for G1": ("docs/duplication-log.md", "**Totals for G1**"),
        "Rules in prompts": ("docs/duplication-log.md", "**Rules in prompts**"),
    }
    assert sorted(html.unescape(c) for c, _ in tables) == sorted(sources)
    for caption, body in tables:
        path, marker = sources[html.unescape(caption)]
        header, rows = md_table_after((REPO / path).read_text(encoding="utf-8"), marker)
        got = [_cells(r) for r in re.findall(r"<tr>(.*?)</tr>", body, re.S)]
        want = [[norm(x.replace("**", "").replace("`", "")) for x in row] for row in [header, *rows]]
        assert got == want, caption
        assert all(len(r) == len(header) for r in got)
    # the side-by-side keeps G1·B and G1·C in their own columns
    h, rows = md_table_after((REPO / "docs/run-log.md").read_text(encoding="utf-8"), "## G1·C (code) — side by side")
    totals = [r for r in rows if "Run total" in r[0]][0]
    assert "$0.0679" in totals[3] and "$0.0764" in totals[5] and "G1·B cost" in h[3] and "G1·C cost" in h[5]


def test_every_page_has_the_replay_label(pages, rep):
    """A6: recorded replay, the recording date, and real-or-hand-made, from the file itself."""
    for name, p in pages.items():
        labels = [norm(t) for a, t in p.marked if "data-replay-label" in a]
        assert len(labels) == 1, name
        lab = labels[0]
        assert "Recorded replay." in lab and "6 November 2026, 22:23 UTC" in lab, name
        assert ("real model output" in lab) == rep.recorded_live and ("HAND-MADE" in lab) == (not rep.recorded_live), name


def test_every_page_says_it_makes_no_model_call(pages):
    """The replay banner says plainly, on every page, that nothing here calls a model."""
    for name, p in pages.items():
        lab = [norm(t) for a, t in p.marked if "data-replay-label" in a][0]
        assert "Nothing on this site calls a model, fetches a feed or accepts input." in lab, name


def test_copy_does_not_claim_more_than_the_checks_do(site, rep):
    """Pre-merge review: the scoring rubric runs on angles only (D-49); the cost is not called an upper bound, because
    the SDK reported more for this run (D-48); first-person statements are said to be unverified (D-49)."""
    text = {n: norm(html.unescape(re.sub(r"<[^>]+>", "", (site / n).read_text(encoding="utf-8")))) for n in PAGES}
    assert not any("post_angle_v1" in c.detail for d in rep.drafts for c in d.checks)
    assert any("post_angle_v1" in c.detail for i in rep.picks for c in i.checks)
    assert "and every angle against a scoring rubric too" in text["index.html"]
    assert "every angle and draft against those plus a brand policy and a scoring rubric" not in text["index.html"]
    assert sum(u.sdk_cost_usd for u in rep.usages) > rep.digest.cost.total_cost_usd
    assert not any("upper bound" in t for t in text.values())
    for n in ("step-3-editor.html", "step-4-writer.html", "digest.html"):
        assert "G0 does not verify first-person statements" in text[n], n


def test_verdicts_checks_and_prices_are_the_runs_own(site, rep, independent):
    """Each Researcher row shows the recording's keep or cut; every check of the run is on its step page, in order;
    the prices shown are G0's."""
    from scout.layer import Layer

    _report, doc = independent
    raw = (site / "step-1-researcher.html").read_text(encoding="utf-8")
    shown = {int(i): v for i, v in re.findall(r'<tr class="v-(?:keep|cut)"><td class="num">(\d+)</td>.*?</span> (Kept|Cut)</td>', raw)}
    assert shown == {x["id"]: "Kept" if x["keep"] else "Cut" for x in doc["Researcher"]["response"]["items"]}
    want = {"step-2-summarizer.html": [c for s in rep.summarized for c in s.checks],
            "step-3-editor.html": [c for i in rep.picks for c in i.checks if c.target == "post_angle"],
            "step-4-writer.html": [c for d in rep.drafts for c in d.checks]}
    for name, checks in want.items():
        got = re.findall(r"data-check-detail>(.*?)</td>", (site / name).read_text(encoding="utf-8"), re.S)
        assert checks and [html.unescape(g) for g in got] == [c.detail for c in checks], name
    results = html.unescape((site / "results.html").read_text(encoding="utf-8"))
    for model in {u.model for u in rep.usages}:
        pin, pout = Layer.prices_per_mtok()[model]
        assert f"<code>{model}</code> ${pin:.2f} in / ${pout:.2f} out per million tokens" in results


def test_no_feed_excerpt_is_reproduced(site, rep):
    """D-39: title, source, date and link only. No run of eight words from a feed excerpt appears on a page, unless a
    title or the model's own answer has the same words."""
    def runs(s: str) -> set[tuple[str, ...]]:
        w = re.findall(r"[a-z0-9]+", s.lower())
        return {tuple(w[i:i + 8]) for i in range(len(w) - 7)}

    allowed = runs(json.dumps(rep.recording, ensure_ascii=False).replace("\\n", " "))
    for it in rep.unseen:
        allowed |= runs(it.title)
    excerpts = set().union(*(runs(it.excerpt) for it in rep.unseen)) - allowed
    assert len(excerpts) > 100  # the check has something to look for
    for name in PAGES:
        text = html.unescape(re.sub(r"<[^>]+>", " ", (site / name).read_text(encoding="utf-8")))
        assert not (runs(text) & excerpts), name


def test_hand_made_recording_is_labelled_as_such(tmp_path):
    """If the recording were the hand-made sample (main today: recorded_at null), every page says so and no body text
    calls it real or prices it (D-30)."""
    import shutil

    root = tmp_path / "repo"
    for rel in ("config/feeds.md", "fixtures/feed-items.json", "fixtures/README.md", "docs/run-log.md", "docs/duplication-log.md"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / rel, root / rel)
    shutil.copy(REPO / "tests" / "data" / "handmade-responses.json", root / "fixtures" / "recorded-responses.json")
    build(tmp_path / "site", root=root)
    for name in PAGES:
        text = html.unescape((tmp_path / "site" / name).read_text(encoding="utf-8"))
        assert "HAND-MADE SAMPLE" in text and "carry no recording date" in text, name
        for bad in ("real model output", "one real run", "the real recording", "$0.0000", "--fixtures --record</code>. File"):
            assert bad not in text, (name, bad)
    assert "not measured" in (tmp_path / "site" / "results.html").read_text(encoding="utf-8")


def test_links_resolve_and_pages_are_safe(site, pages):
    """A7: internal links and anchors resolve; outbound links carry noopener noreferrer; nothing runs or posts."""
    for name, p in pages.items():
        raw = (site / name).read_text(encoding="utf-8")
        assert "<script" not in raw.lower() and "<form" not in raw.lower() and "<iframe" not in raw.lower(), name
        assert not re.search(r"\sstyle=", raw) and "<style" not in raw.lower(), name
        assert not re.search(r"\son[a-z]+=", raw), name  # no inline event handlers
        metas = [a for t, a in p.tags if t == "meta" and a.get("http-equiv") == "Content-Security-Policy"]
        assert len(metas) == 1 and metas[0]["content"] == CSP, name
        assert sum(1 for t, _a in p.tags if t == "h1") == 1, name
        assert any(t == "main" for t, _a in p.tags) and any(a.get("class") == "skip" for _t, a in p.tags), name
        for t, a in p.tags:
            for attr in ("href", "src"):
                url = a.get(attr)
                if not url:
                    continue
                if url.startswith(("http://", "https://")):
                    assert t == "a" and attr == "href", (name, url)  # never load a third-party resource
                    assert set((a.get("rel") or "").split()) >= {"noopener", "noreferrer"}, (name, url)
                    continue
                assert not url.startswith(("//", "javascript:", "data:")), (name, url)
                path, _, frag = url.partition("#")
                target = site / (path or name)
                assert target.is_file(), (name, url)
                if frag:
                    tp = pages.get(path or name)
                    assert tp is not None and frag in tp.ids, (name, url)


def test_robots_lets_only_the_landing_page_be_indexed(site, pages):
    """A8."""
    robots = (site / "robots.txt").read_text(encoding="utf-8")
    assert "Allow: /$" in robots and "Allow: /index.html" in robots and robots.rstrip().endswith("Disallow: /")
    for name, p in pages.items():
        robots_meta = [a["content"] for t, a in p.tags if t == "meta" and a.get("name") == "robots"]
        assert robots_meta == (["index, follow"] if name == "index.html" else ["noindex, nofollow"]), name


def test_flags_are_shown_with_words_and_an_owner_action(site, rep):
    """Every flagged check in the run is shown in words ('Flagged', with its detail), not colour alone, next to what
    the owner does with it."""
    from scout.demo_site import owner_action

    pages_for = [("step-3-editor.html", [c for it in rep.picks for c in it.checks if c.action == "flagged" and c.target == "post_angle"]),
                 ("step-4-writer.html", [c for d in rep.drafts for c in d.checks if c.action == "flagged"])]
    total = 0
    for name, flagged in pages_for:
        text = html.unescape((site / name).read_text(encoding="utf-8"))
        if flagged:
            assert "What happens next, and whose call it is" in text, name
        for c in flagged:
            act, src = owner_action(c)
            assert act and src and act in text, (name, c.detail)
            assert c.detail in text, (name, c.detail)
            total += 1
        assert text.count("</span> Flagged</td>") == len(flagged), name
    assert total >= 3  # the recorded run: 2 on pick 5's angle, 1 on draft 2


def test_render_yaml_is_config_only(site):
    """A10: one static site, auto-deploy off, built on the host, publishing site/, with the security headers."""
    y = (REPO / "render.yaml").read_text(encoding="utf-8")
    assert "runtime: static" in y and "autoDeploy: false" in y and "staticPublishPath: site" in y
    assert "scout demo-site --out site" in y
    for h in ("Content-Security-Policy", "X-Content-Type-Options", "Referrer-Policy", "X-Frame-Options", "Permissions-Policy"):
        assert f"name: {h}" in y, h
    assert "frame-ancestors 'none'" in y and "script-src" not in y.split("Content-Security-Policy", 1)[1].split("\n", 2)[1]
    # Render's newer key wins over autoDeploy when both are present, so if it is ever added it must be off
    assert all(v.strip().strip("\"'") == "off" for v in re.findall(r"autoDeployTrigger:([^#\n]*)", y))
    assert "envVars" not in y  # no environment values needed (and no secrets)


def test_refuses_to_overwrite_a_folder_that_is_not_a_demo_build(tmp_path):
    (tmp_path / "keep.txt").write_text("not a demo")
    with pytest.raises(DemoBuildError):
        build(tmp_path)
    assert (tmp_path / "keep.txt").read_text() == "not a demo"
