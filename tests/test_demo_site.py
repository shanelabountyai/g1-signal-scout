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
            if any(k in a for k in ("data-agent-output", "data-count", "data-cite", "data-usage", "data-replay-label")):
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


def test_two_builds_are_byte_identical(tmp_path):
    """A2."""
    a, b = tmp_path / "a", tmp_path / "b"
    build(a)
    build(b)
    fa = sorted(p.relative_to(a).as_posix() for p in a.rglob("*") if p.is_file())
    fb = sorted(p.relative_to(b).as_posix() for p in b.rglob("*") if p.is_file())
    assert fa == fb and len(fa) == 10
    for rel in fa:
        assert (a / rel).read_bytes() == (b / rel).read_bytes(), rel


def test_every_count_matches_the_recorded_run(pages, rep):
    """A3: every marked count equals the replay's own number."""
    c = rep.digest.counts
    expected = {"raw": c.raw, "fresh": c.fresh, "unseen": c.unseen, "kept": c.kept, "summarized": c.summarized,
                "dropped_by_claim_rule": c.dropped_by_claim_rule, "picked": c.picked, "drafted": c.drafted, "feeds": c.feeds,
                "layer_calls_total": sum(rep.report.layer_calls.values()), "cost": f"${rep.digest.cost.total_cost_usd:.4f}"}
    seen_keys = set()
    for name, p in pages.items():
        for a, text in p.marked:
            if "data-count" in a:
                key = a["data-count"]
                seen_keys.add(key)
                assert norm(text) == str(expected[key]), (name, key, text)
            if "data-usage" in a:
                agent, what = a["data-usage"].rsplit("-", 1)
                u = next(x for x in rep.usages if x.agent == agent)
                want = {"in": f"{u.input_tokens:,}", "out": f"{u.output_tokens:,}", "cost": f"${u.cost_usd:.4f}"}[what]
                assert norm(text) == want, (name, a["data-usage"], text)
    assert seen_keys == set(expected)
    # and the replayed run is the one the run log names: 45 → 29 → 10 → 7 picks, 3 drafts, $0.0510
    assert (c.raw, c.fresh, c.kept, c.picked, c.drafted) == (45, 29, 10, 7, 3)
    assert f"${rep.digest.cost.total_cost_usd:.4f}" in (REPO / "docs" / "run-log.md").read_text(encoding="utf-8")


def _recorded_texts() -> str:
    doc = json.loads(config.RECORDED_JSON.read_text(encoding="utf-8"))
    parts: list[str] = []

    def walk(v):
        if isinstance(v, str):
            parts.append(v)
        elif isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)

    for k, v in doc.items():
        if not k.startswith("_") and isinstance(v, dict):
            walk(v.get("response"))
    return "\n".join(norm(p) for p in parts)


def test_no_agent_output_that_is_not_in_the_recording(pages):
    """A4: every element marked as model output is found verbatim (whitespace aside) in the recorded responses."""
    corpus = _recorded_texts()
    n = 0
    for name, p in pages.items():
        for a, text in p.marked:
            if "data-agent-output" in a:
                t = norm(text)
                assert t, (name, a)
                assert t in corpus, (name, a.get("data-agent"), t[:120])
                n += 1
    assert n > 60  # 29 reasons + summaries, angles, whys, intro, draft paragraphs


def test_cited_numbers_are_in_their_files(pages):
    """A5: every cell copied from a docs file is in that file."""
    n = 0
    for name, p in pages.items():
        for a, text in p.marked:
            if "data-cite" in a:
                src = (REPO / a["data-cite"]).read_text(encoding="utf-8").replace("**", "").replace("`", "")
                assert norm(text) in norm(src), (name, a["data-cite"], text)
                n += 1
    assert n >= 40


def test_cited_tables_are_complete(rep):
    """The results page copies the run log's side-by-side table whole, including both run totals."""
    runlog = (REPO / "docs" / "run-log.md").read_text(encoding="utf-8")
    _h, rows = md_table_after(runlog, "## G1·C (code) — side by side")
    totals = [r for r in rows if "Run total" in r[0]][0]
    assert "$0.0679" in totals[3] and "$0.0764" in totals[5]


def test_every_page_has_the_replay_label(pages, rep):
    """A6: recorded replay, the recording date, and real-or-hand-made, from the file itself."""
    for name, p in pages.items():
        labels = [norm(t) for a, t in p.marked if "data-replay-label" in a]
        assert len(labels) == 1, name
        lab = labels[0]
        assert "Recorded replay." in lab and "6 November 2026, 22:23 UTC" in lab, name
        assert ("real model output" in lab) == rep.recorded_live and ("HAND-MADE" in lab) == (not rep.recorded_live), name


def test_hand_made_recording_is_labelled_as_such(tmp_path):
    """If the recording were the hand-made sample, every page would say so (D-30)."""
    import shutil

    root = tmp_path / "repo"
    for rel in ("config/feeds.md", "fixtures/feed-items.json", "fixtures/README.md", "docs/run-log.md", "docs/duplication-log.md"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / rel, root / rel)
    doc = json.loads((REPO / "tests" / "data" / "handmade-responses.json").read_text(encoding="utf-8"))
    doc["recorded_at"] = "2026-11-06T22:23:08+00:00"  # the hand-made file has none; the replay clock needs one
    (root / "fixtures" / "recorded-responses.json").write_text(json.dumps(doc), encoding="utf-8")
    build(tmp_path / "site", root=root)
    for name in PAGES:
        text = (tmp_path / "site" / name).read_text(encoding="utf-8")
        assert "HAND-MADE SAMPLE" in text and "real model output" not in text, name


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
            assert "What the owner does with this" in text, name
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
    assert "envVars" not in y  # no environment values needed (and no secrets)


def test_refuses_to_overwrite_a_folder_that_is_not_a_demo_build(tmp_path):
    (tmp_path / "keep.txt").write_text("not a demo")
    with pytest.raises(DemoBuildError):
        build(tmp_path)
    assert (tmp_path / "keep.txt").read_text() == "not a demo"
