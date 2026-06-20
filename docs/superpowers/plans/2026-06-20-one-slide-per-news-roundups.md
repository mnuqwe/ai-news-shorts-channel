# One Slide Per News + Roundup Carousels Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make a standalone news post render as exactly one cover image, and make a group of related posts render as one roundup carousel (themed cover + one slide per news item) via the existing `make_grouped_carousel.py`.

**Architecture:** Three changes. (1) `engine._write_config()` defaults carousel `total_slides` to 1 (drop the `recommended_slides` fallback). (2) New `engine._write_group_config()` + `engine.produce_group()` build a `make_grouped_carousel.py` manifest from a set of enriched candidates and run it. (3) Run-state grows a `GroupSpec` list and the TUI batch runner partitions the queue into grouped vs solo, routing groups through `produce_group()`. Auto-clustering after discovery already exists (`suggest_groups`); we surface it but it is fail-open.

**Tech Stack:** Python 3.14, pytest, PyYAML, existing `scripts/pipeline/engine.py`, `scripts/make_grouped_carousel.py`, `scripts/pipeline/grouping.py`, Textual TUI in `scripts/tui/`.

---

## File Structure

| File | Responsibility | Change |
|------|----------------|--------|
| `scripts/pipeline/engine.py` | config writing + production | Modify `_write_config` (default slides=1); add `_write_group_config`, `produce_group` |
| `scripts/tui/run_state.py` | TUI shared model | Add `GroupSpec` dataclass + `groups: list[GroupSpec]`; helper to look up a member's group |
| `scripts/tui/app.py` | batch runner + queue handoff | Partition queue into grouped/solo; call `produce_group` for groups; set groups from the `g` flow |
| `scripts/tui/screens/candidates.py` | grouping UI | Persist accepted group as a `GroupSpec` (members + title), not just `pending_group_title` |
| `tests/test_engine_headless.py` | engine tests | Update `test_write_config_carousel_auto_slides_from_ai`; add group-config + slides-default tests |
| `tests/test_run_state.py` | run-state tests | Add `GroupSpec` / partition tests |

---

## Task 1: Solo post defaults to one slide

**Files:**
- Modify: `scripts/pipeline/engine.py` (the `total_slides` block inside `_write_config`, currently ~lines 465-477)
- Test: `tests/test_engine_headless.py`

- [ ] **Step 1: Replace the now-wrong AI-slides test with the new default behavior**

In `tests/test_engine_headless.py`, replace the whole `test_write_config_carousel_auto_slides_from_ai` function (currently ~lines 314-330) with:

```python
def test_write_config_carousel_defaults_to_single_slide(tmp_path):
    # A solo post defaults to ONE slide even if the AI draft recommended more.
    # recommended_slides is intentionally ignored (one-slide-per-news model).
    t = _tmpl("carousel-cover", "carousel", "make_carousel.py", "cover")
    c = _candidate_with_media(tmp_path, "carousel")
    c["draft"] = {"headline": "TEST", "body_bullets": ["a", "b", "c"],
                  "recommended_slides": 4}
    cfg = engine._write_config(c, t, "carousel", tmp_path, "square")
    data = yaml.safe_load(cfg.read_text())
    assert data["total_slides"] == 1


def test_write_config_carousel_explicit_total_slides_still_wins(tmp_path):
    # An explicit Setup-screen choice (_total_slides) is still honored.
    t = _tmpl("carousel-cover", "carousel", "make_carousel.py", "cover")
    c = _candidate_with_media(tmp_path, "carousel")
    c["_total_slides"] = 5
    c["draft"] = {"headline": "TEST", "recommended_slides": 2}
    cfg = engine._write_config(c, t, "carousel", tmp_path, "square")
    data = yaml.safe_load(cfg.read_text())
    assert data["total_slides"] == 5
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_engine_headless.py::test_write_config_carousel_defaults_to_single_slide tests/test_engine_headless.py::test_write_config_carousel_explicit_total_slides_still_wins -v`
Expected: `test_..._defaults_to_single_slide` FAILS (asserts 1, current code returns 4 from `recommended_slides`); the explicit one passes already.

- [ ] **Step 3: Change the slide-count default in `_write_config`**

In `scripts/pipeline/engine.py`, find this block (inside the `make_carousel.py` branch of `_write_config`):

```python
        # Slide count priority:
        # 1. Explicit user choice from Screen 3 (_total_slides)
        # 2. AI's recommended_slides from the draft
        # 3. Fallback: 1 (cover only)
        total_slides = candidate.get("_total_slides")
        if total_slides is None:
            total_slides = draft.get("recommended_slides")
        if total_slides is None:
            total_slides = 1
        else:
            total_slides = int(total_slides)
        candidate["_total_slides"] = total_slides
        config["total_slides"] = total_slides
```

Replace it with:

```python
        # Slide count: one-slide-per-news model. A solo post is ONE cover slide.
        # Only an explicit Setup-screen choice (_total_slides) raises the count;
        # the AI draft's recommended_slides no longer inflates it. Roundups of
        # multiple posts are built separately via engine.produce_group().
        explicit = candidate.get("_total_slides")
        total_slides = int(explicit) if explicit is not None else 1
        candidate["_total_slides"] = total_slides
        config["total_slides"] = total_slides
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_engine_headless.py -k "total_slides or single_slide" -v`
Expected: PASS (both new tests + the existing `test_write_config_carousel_total_slides_wired`).

- [ ] **Step 5: Commit**

```bash
git add scripts/pipeline/engine.py tests/test_engine_headless.py
git commit -m "feat(engine): solo post defaults to one carousel slide (drop recommended_slides)"
```

---

## Task 2: `_write_group_config` — build a roundup manifest

**Files:**
- Modify: `scripts/pipeline/engine.py` (add function near `_write_config`)
- Test: `tests/test_engine_headless.py`

The manifest schema consumed by `make_grouped_carousel.py` (verified in its
`main()` + `_slides_from_manifest`): top-level `title`, optional `hook`, `ratio`,
`output`, `music`, `brand`, and `slides: [{media, title, duration?}]`. Each slide's
`media` must be an existing path.

- [ ] **Step 1: Write the failing test**

Add to `tests/test_engine_headless.py`:

```python
def _member(tmp_path, name, *, headline, media=True, screenshot=False):
    cand = {"id": name, "title": f"{name} title",
            "source_handle": "r/LocalLLaMA",
            "draft": {"headline": headline}, "warnings": []}
    if media:
        m = tmp_path / f"{name}.jpg"; m.write_bytes(b"img")
        cand["media_path"] = str(m)
    if screenshot:
        s = tmp_path / f"{name}_ss.png"; s.write_bytes(b"ss")
        cand["screenshot"] = str(s)
    return cand


def test_write_group_config_one_slide_per_member(tmp_path):
    members = [
        _member(tmp_path, "a", headline="First Thing"),
        _member(tmp_path, "b", headline="Second Thing"),
        _member(tmp_path, "c", headline="Third Thing", media=False, screenshot=True),
    ]
    cfg = engine._write_group_config(
        title="Top 3 AI News Today", members=members,
        out_dir=tmp_path, ratio="square", music="",
    )
    data = yaml.safe_load(cfg.read_text())
    assert data["title"] == "Top 3 AI News Today"
    assert data["ratio"] == "square"
    assert len(data["slides"]) == 3
    # slide media: media_path preferred, screenshot fallback for member c
    assert data["slides"][0]["media"].endswith("a.jpg")
    assert data["slides"][2]["media"].endswith("c_ss.png")
    # slide title comes from each member's draft headline
    assert data["slides"][0]["title"] == "First Thing"
    assert data["slides"][2]["title"] == "Third Thing"


def test_write_group_config_drops_members_without_media(tmp_path):
    members = [
        _member(tmp_path, "a", headline="Keep Me"),
        {"id": "x", "title": "no media", "draft": {"headline": "Drop Me"}},
    ]
    cfg = engine._write_group_config(
        title="Theme", members=members, out_dir=tmp_path,
        ratio="square", music="",
    )
    data = yaml.safe_load(cfg.read_text())
    assert len(data["slides"]) == 1
    assert data["slides"][0]["title"] == "Keep Me"
```

- [ ] **Step 2: Run to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_engine_headless.py -k write_group_config -v`
Expected: FAIL with `AttributeError: module ... has no attribute '_write_group_config'`.

- [ ] **Step 3: Implement `_write_group_config`**

Add to `scripts/pipeline/engine.py` (just after `_write_config`):

```python
def _member_media(candidate: dict) -> str | None:
    """A roundup slide's media: the downloaded media, else the screenshot."""
    return candidate.get("media_path") or candidate.get("screenshot")


def _member_slide_title(candidate: dict) -> str:
    """One-line title for a roundup slide: draft headline, else post title."""
    draft = candidate.get("draft") or {}
    return (draft.get("headline") or candidate.get("title") or "").strip()


def _write_group_config(*, title: str, members: list[dict], out_dir: Path,
                        ratio: str | None, music: str = "") -> Path:
    """Write a make_grouped_carousel.py manifest for a themed roundup: a cover
    plus one slide per member. Members with neither downloaded media nor a
    screenshot are dropped. Returns the manifest path."""
    slides: list[dict] = []
    for m in members:
        media = _member_media(m)
        if not media or not Path(media).exists():
            log.warning("group member %s has no usable media; dropping from roundup",
                        m.get("id") or m.get("title"))
            continue
        slides.append({"media": str(media), "title": _member_slide_title(m)})

    config: dict = {
        "title": title,
        "ratio": ratio or "square",
        "output": str(out_dir),
        "music": music or "",
        "brand": {
            "name": "BinaryFeed",
            "handle": "@binaryfeed",
            "accent_color": "#E91E63",
        },
        "slides": slides,
    }
    config_path = out_dir / "group_config.yaml"
    config_path.write_text(yaml.dump(config, default_flow_style=False),
                           encoding="utf-8")
    return config_path
```

- [ ] **Step 4: Run to verify it passes**

Run: `.venv/bin/python -m pytest tests/test_engine_headless.py -k write_group_config -v`
Expected: PASS (both tests).

- [ ] **Step 5: Commit**

```bash
git add scripts/pipeline/engine.py tests/test_engine_headless.py
git commit -m "feat(engine): _write_group_config builds a roundup manifest (1 slide per member)"
```

---

## Task 3: `produce_group` — run the roundup orchestrator

**Files:**
- Modify: `scripts/pipeline/engine.py` (add function after `produce`)
- Test: `tests/test_engine_headless.py`

`produce_group` mirrors `produce()`'s subprocess contract: stream stdout via
`report`, honor `cancel_event`, raise `RuntimeError` with the stdout tail on
non-zero exit. It must NOT actually render in the test — we monkeypatch
`subprocess.Popen`.

- [ ] **Step 1: Write the failing test**

Add to `tests/test_engine_headless.py` (near the other produce tests; reuse the
`_member` helper from Task 2):

```python
class _FakePopen:
    """Minimal context-manager stand-in for subprocess.Popen."""
    def __init__(self, lines, returncode=0):
        self.stdout = iter(lines)
        self.returncode = returncode
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def terminate(self): pass
    def wait(self, timeout=None): return 0
    def kill(self): pass


def test_produce_group_runs_orchestrator_and_returns_dir(tmp_path, monkeypatch):
    members = [
        _member(tmp_path, "a", headline="One"),
        _member(tmp_path, "b", headline="Two"),
    ]
    out_dir = tmp_path / "grp"; out_dir.mkdir()

    captured = {}
    def fake_popen(cmd, **kw):
        captured["cmd"] = cmd
        return _FakePopen(["[1/4] staging…\n", "DONE\n"], returncode=0)
    monkeypatch.setattr(engine.subprocess, "Popen", fake_popen)

    msgs = []
    report = lambda stage, msg, pct=None: msgs.append((stage, msg))
    result = engine.produce_group(
        title="Top 2 AI News", members=members, out_dir=out_dir,
        ratio="square", report=report,
    )
    assert result == out_dir
    # invoked make_grouped_carousel.py with our manifest
    assert any("make_grouped_carousel.py" in str(x) for x in captured["cmd"])
    assert (out_dir / "group_config.yaml").exists()


def test_produce_group_nonzero_exit_raises(tmp_path, monkeypatch):
    members = [_member(tmp_path, "a", headline="One"),
               _member(tmp_path, "b", headline="Two")]
    out_dir = tmp_path / "grp"; out_dir.mkdir()
    monkeypatch.setattr(engine.subprocess, "Popen",
                        lambda cmd, **kw: _FakePopen(["boom\n"], returncode=2))
    import pytest
    with pytest.raises(RuntimeError, match="make_grouped_carousel.py exited 2"):
        engine.produce_group(title="T", members=members, out_dir=out_dir,
                             ratio="square", report=lambda *a, **k: None)
```

- [ ] **Step 2: Run to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_engine_headless.py -k produce_group -v`
Expected: FAIL with `AttributeError: ... has no attribute 'produce_group'`.

- [ ] **Step 3: Implement `produce_group`**

Add to `scripts/pipeline/engine.py` (after `produce`):

```python
def produce_group(*, title: str, members: list[dict], out_dir: Path,
                  ratio: str | None, report: Report,
                  cancel_event: threading.Event | None = None,
                  music: str = "") -> Path:
    """Render a themed roundup carousel (cover + one slide per member) by writing
    a make_grouped_carousel.py manifest and running it. Mirrors produce()'s
    subprocess/stdout/cancel/error contract. Returns the output dir."""
    out_dir.mkdir(parents=True, exist_ok=True)
    config_path = _write_group_config(
        title=title, members=members, out_dir=out_dir, ratio=ratio, music=music,
    )
    cmd = [PYTHON, str(SCRIPTS / "make_grouped_carousel.py"),
           "--config", str(config_path), "--output", str(out_dir)]

    report("produce", "running make_grouped_carousel.py…", None)
    tail_lines: list[str] = []
    with subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, bufsize=1, cwd=str(REPO_ROOT),
    ) as proc:
        for line in proc.stdout:
            if cancel_event is not None and cancel_event.is_set():
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                raise CancelledError("make_grouped_carousel.py cancelled")
            stripped = line.rstrip("\n")
            report("produce", stripped, None)
            tail_lines.append(stripped)
            if len(tail_lines) > 10:
                tail_lines.pop(0)
    if proc.returncode != 0:
        detail = " | ".join(ln for ln in tail_lines if ln.strip()) or "no output"
        raise RuntimeError(
            f"make_grouped_carousel.py exited {proc.returncode}: {detail}"
        )
    report("done", "produced", 1.0)
    return out_dir
```

- [ ] **Step 4: Run to verify it passes**

Run: `.venv/bin/python -m pytest tests/test_engine_headless.py -k produce_group -v`
Expected: PASS (both tests).

- [ ] **Step 5: Commit**

```bash
git add scripts/pipeline/engine.py tests/test_engine_headless.py
git commit -m "feat(engine): produce_group runs make_grouped_carousel for roundups"
```

---

## Task 4: `GroupSpec` in run-state + queue partition helper

**Files:**
- Modify: `scripts/tui/run_state.py`
- Test: `tests/test_run_state.py`

- [ ] **Step 1: Write the failing test**

Add to `tests/test_run_state.py`:

```python
from scripts.tui.run_state import RunState, GroupSpec


def _rs_with_queue(ids):
    rs = RunState()
    rs.candidates = [{"id": i, "title": i, "url": f"https://x/{i}"} for i in ids]
    rs.queue_from_candidates(list(range(len(ids))))
    return rs


def test_groupspec_holds_title_and_members():
    g = GroupSpec(title="Top 3 AI News", member_ids=["a", "b", "c"])
    assert g.title == "Top 3 AI News"
    assert g.member_ids == ["a", "b", "c"]


def test_partition_queue_groups_vs_solo():
    rs = _rs_with_queue(["a", "b", "c", "d"])
    rs.groups = [GroupSpec(title="Pair", member_ids=["a", "c"])]
    groups, solo = rs.partition_queue()
    assert len(groups) == 1
    g, members = groups[0]
    assert g.title == "Pair"
    assert [m.candidate["id"] for m in members] == ["a", "c"]
    assert [m.candidate["id"] for m in solo] == ["b", "d"]


def test_partition_queue_no_groups_all_solo():
    rs = _rs_with_queue(["a", "b"])
    groups, solo = rs.partition_queue()
    assert groups == []
    assert [m.candidate["id"] for m in solo] == ["a", "b"]
```

- [ ] **Step 2: Run to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_run_state.py -k "groupspec or partition" -v`
Expected: FAIL with `ImportError: cannot import name 'GroupSpec'`.

- [ ] **Step 3: Add `GroupSpec` + `groups` field + `partition_queue`**

In `scripts/tui/run_state.py`, add the dataclass above `RunState`:

```python
@dataclass
class GroupSpec:
    """A themed roundup: a title and the candidate ids that belong to it."""
    title: str
    member_ids: list[str] = field(default_factory=list)
```

Add a field to `RunState` (next to `pending_group_title`):

```python
    # Confirmed roundup groups; the batch runner renders each as ONE carousel.
    groups: list["GroupSpec"] = field(default_factory=list)
```

Add this method to `RunState` (after `queue_from_candidates`):

```python
    def partition_queue(self):
        """Split the queue into (grouped, solo).

        grouped: list of (GroupSpec, [ItemState, ...]) — only members that are
                 actually in the queue, in queue order.
        solo:    [ItemState, ...] — queue items not claimed by any group.

        A group with fewer than 2 present members degrades: its members fall
        back into solo (a 1-item roundup is just a solo render).
        """
        grouped_ids: set[str] = set()
        out_groups: list[tuple[GroupSpec, list]] = []
        for g in self.groups:
            members = [it for it in self.queue
                       if it.candidate.get("id") in set(g.member_ids)]
            if len(members) >= 2:
                out_groups.append((g, members))
                grouped_ids.update(m.candidate.get("id") for m in members)
        solo = [it for it in self.queue
                if it.candidate.get("id") not in grouped_ids]
        return out_groups, solo
```

- [ ] **Step 4: Run to verify it passes**

Run: `.venv/bin/python -m pytest tests/test_run_state.py -k "groupspec or partition" -v`
Expected: PASS (all three).

- [ ] **Step 5: Commit**

```bash
git add scripts/tui/run_state.py tests/test_run_state.py
git commit -m "feat(tui): GroupSpec + partition_queue (grouped vs solo)"
```

---

## Task 5: Batch runner routes groups through `produce_group`

**Files:**
- Modify: `scripts/tui/app.py` (`_produce_worker`, ~lines 183-221)
- Test: `tests/test_tui_dashboard.py` (or a new focused test in the same style)

- [ ] **Step 1: Write the failing test**

Add to `tests/test_tui_dashboard.py` (a headless test that drives only the
partition→produce routing by monkeypatching engine; follow the file's existing
app-construction pattern — if it builds the app via a fixture, reuse it):

```python
def test_batch_runner_calls_produce_group_for_groups(monkeypatch, tmp_path):
    from scripts.tui.app import AutopilotApp
    from scripts.tui.run_state import GroupSpec

    app = AutopilotApp()
    app.run_state.candidates = [
        {"id": x, "title": x, "url": f"https://x/{x}"} for x in ("a", "b", "c")
    ]
    app.run_state.queue_from_candidates([0, 1, 2])
    for it in app.run_state.queue:
        it.format = "carousel"; it.template = "carousel-static"
    app.run_state.groups = [GroupSpec(title="Pair", member_ids=["a", "b"])]

    calls = {"group": 0, "solo": 0}
    monkeypatch.setattr(app.engine, "enrich", lambda *a, **k: None)
    monkeypatch.setattr(app.engine, "produce_group",
                        lambda **k: (calls.__setitem__("group", calls["group"] + 1)
                                     or tmp_path))
    monkeypatch.setattr(app.engine, "produce",
                        lambda *a, **k: (calls.__setitem__("solo", calls["solo"] + 1)
                                         or tmp_path))

    app._run_batch_sync()   # synchronous core extracted from _produce_worker
    assert calls["group"] == 1   # one roundup for {a,b}
    assert calls["solo"] == 1    # c rendered solo
```

- [ ] **Step 2: Run to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_tui_dashboard.py -k produce_group -v`
Expected: FAIL with `AttributeError: 'AutopilotApp' object has no attribute '_run_batch_sync'`.

- [ ] **Step 3: Extract a synchronous batch core and add group routing**

In `scripts/tui/app.py`, refactor `_produce_worker` so the loop body lives in a
synchronous, testable `_run_batch_sync()`. Replace the current `_produce_worker`
(lines ~183-221) with:

```python
    def _produce_worker(self):
        app = self
        app.run_worker(app._run_batch_sync, thread=True, exclusive=True,
                       group="produce")

    def _run_batch_sync(self):
        app = self
        groups, solo = app.run_state.partition_queue()

        # --- roundups: one carousel per group ---
        for gi, (group, members) in enumerate(groups):
            cancel_event = threading.Event()
            app._cancel_events[f"group-{gi}"] = cancel_event
            lead = members[0]
            report = make_report(lead)
            try:
                for m in members:
                    app.engine.enrich(m.candidate, m.format or "carousel", report)
                    for w in m.candidate.get("warnings", []):
                        if w not in lead.warnings:
                            lead.warnings.append(w)
                ratio = lead.candidate.get("ratio") or "square"
                out_dir = lead.candidate.get("output_dir") or str(
                    app.engine._item_output_dir(lead.candidate))
                out = app.engine.produce_group(
                    title=group.title, members=[m.candidate for m in members],
                    out_dir=Path(out_dir), ratio=ratio, report=report,
                    cancel_event=cancel_event,
                )
                for m in members:
                    m.output_dir = str(out)
                    if m.stage != "done":
                        m.stage = "done"
            except app.engine.CancelledError:
                for m in members:
                    if m.stage != "cancelled":
                        m.stage = "cancelled"
                    m.warnings.append("cancelled by user")
            except Exception as exc:  # noqa: BLE001
                import traceback
                err_msg = str(exc) or type(exc).__name__
                report("error", err_msg)
                for m in members:
                    m.stage = "error"
                    m.warnings.append(f"error: {err_msg}")
                log.error("group produce failed for %s:\n%s",
                          group.title, traceback.format_exc())

        # --- solo items: one cover image each ---
        for idx, item in enumerate(solo):
            if item.stage == "cancelled" or item.template is None:
                continue
            cancel_event = threading.Event()
            app._cancel_events[idx] = cancel_event
            report = make_report(item)
            try:
                app.engine.enrich(item.candidate, item.format, report)
                for w in item.candidate.get("warnings", []):
                    if w not in item.warnings:
                        item.warnings.append(w)
                template = app._resolve_template(item.template)
                out = app.engine.produce(
                    item, template, item.format, report,
                    cancel_event=cancel_event,
                )
                item.output_dir = str(out)
                if item.stage != "done":
                    item.stage = "done"
            except app.engine.CancelledError:
                if item.stage != "cancelled":
                    item.stage = "cancelled"
                item.warnings.append("cancelled by user")
            except Exception as exc:  # noqa: BLE001
                import traceback
                err_msg = str(exc) or type(exc).__name__
                report("error", err_msg)
                item.stage = "error"
                item.warnings.append(f"error: {err_msg}")
                log.error("produce failed for %s:\n%s",
                          item.candidate.get("title", "?"),
                          traceback.format_exc())

        app.call_from_thread(app._on_batch_done)
```

Add `from pathlib import Path` to the imports at the top of `scripts/tui/app.py`
if it is not already imported.

- [ ] **Step 4: Run to verify it passes**

Run: `.venv/bin/python -m pytest tests/test_tui_dashboard.py -k produce_group -v`
Expected: PASS.

- [ ] **Step 5: Run the full TUI + engine suites to check nothing regressed**

Run: `.venv/bin/python -m pytest tests/test_tui_dashboard.py tests/test_engine_headless.py tests/test_run_state.py -v`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add scripts/tui/app.py tests/test_tui_dashboard.py
git commit -m "feat(tui): batch runner renders groups as roundups, rest solo"
```

---

## Task 6: `g` flow persists a GroupSpec (not just a title)

**Files:**
- Modify: `scripts/tui/screens/candidates.py` (the group accept path, ~lines 222-260)
- Modify: `scripts/tui/app.py` (`queue_and_setup`, ~lines 124-134)
- Test: `tests/test_tui_candidates.py`

- [ ] **Step 1: Write the failing test**

Add to `tests/test_tui_candidates.py` (match the file's existing app/screen
construction style):

```python
def test_accepting_group_records_groupspec(monkeypatch):
    from scripts.tui.app import AutopilotApp
    from scripts.tui.run_state import GroupSpec

    app = AutopilotApp()
    app.run_state.candidates = [
        {"id": "a", "title": "A"}, {"id": "b", "title": "B"}, {"id": "c", "title": "C"},
    ]
    # Simulate a confirmed group of a+b titled "Pair"
    app.confirm_group("Pair", ["a", "b"])
    assert any(isinstance(g, GroupSpec) and g.member_ids == ["a", "b"]
               and g.title == "Pair" for g in app.run_state.groups)
```

- [ ] **Step 2: Run to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_tui_candidates.py -k records_groupspec -v`
Expected: FAIL with `AttributeError: 'AutopilotApp' object has no attribute 'confirm_group'`.

- [ ] **Step 3: Add `confirm_group` to the app and call it from the screen**

In `scripts/tui/app.py`, add:

```python
    def confirm_group(self, title: str, member_ids: list[str]) -> None:
        """Record a confirmed roundup group. The batch runner renders it as ONE
        carousel (cover + one slide per member)."""
        from scripts.tui.run_state import GroupSpec
        # Replace any existing group covering the same members.
        ids = set(member_ids)
        self.run_state.groups = [
            g for g in self.run_state.groups if not (set(g.member_ids) & ids)
        ]
        self.run_state.groups.append(GroupSpec(title=title, member_ids=list(member_ids)))
```

In `scripts/tui/screens/candidates.py`, in the path that currently accepts a
suggested/selected group (where `pending_group_title` was being set — see
`_show_groups` / `_select_group` and the grouping modal accept handler), call
`self.app.confirm_group(group["title"], group["post_ids"])` with the accepted
group's title and member ids. Keep `pending_group_title` writes only if other
code still reads them; otherwise remove them (Task 7 cleans up).

- [ ] **Step 4: Run to verify it passes**

Run: `.venv/bin/python -m pytest tests/test_tui_candidates.py -k records_groupspec -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add scripts/tui/app.py scripts/tui/screens/candidates.py tests/test_tui_candidates.py
git commit -m "feat(tui): confirming a group records a GroupSpec for roundup rendering"
```

---

## Task 6b: Auto-cluster after discovery (best-effort)

**Files:**
- Modify: `scripts/tui/app.py` (`_on_candidates`, ~line 118) and/or the discovery
  worker that calls it
- Test: `tests/test_tui_candidates.py`

Component 3: after discovery returns candidates, best-effort cluster them and
record GroupSpecs so the user sees suggested roundups. Fail-open: any error ⇒ no
groups (everything solo). The manual `g` flow (Task 6) still lets the user
add/override groups.

- [ ] **Step 1: Write the failing test**

Add to `tests/test_tui_candidates.py`:

```python
def test_auto_cluster_records_suggested_groups(monkeypatch):
    from scripts.tui.app import AutopilotApp
    from scripts.tui.run_state import GroupSpec
    from scripts.pipeline import grouping

    monkeypatch.setattr(grouping, "suggest_groups",
        lambda cands, **k: [{"theme": "models", "title": "3 New Models",
                             "post_ids": ["a", "b", "c"]}])
    app = AutopilotApp()
    cands = [{"id": x, "title": x} for x in ("a", "b", "c", "d")]
    app.auto_cluster(cands)
    assert any(isinstance(g, GroupSpec) and g.title == "3 New Models"
               and g.member_ids == ["a", "b", "c"] for g in app.run_state.groups)


def test_auto_cluster_failopen(monkeypatch):
    from scripts.tui.app import AutopilotApp
    from scripts.pipeline import grouping
    def boom(*a, **k): raise RuntimeError("no api key")
    monkeypatch.setattr(grouping, "suggest_groups", boom)
    app = AutopilotApp()
    app.auto_cluster([{"id": "a", "title": "a"}])
    assert app.run_state.groups == []   # failed cleanly, no groups
```

- [ ] **Step 2: Run to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_tui_candidates.py -k auto_cluster -v`
Expected: FAIL with `AttributeError: 'AutopilotApp' object has no attribute 'auto_cluster'`.

- [ ] **Step 3: Add `auto_cluster` and call it when candidates arrive**

In `scripts/tui/app.py`, add:

```python
    def auto_cluster(self, candidates: list[dict]) -> None:
        """Best-effort: suggest themed roundups from the discovered pool. Records
        GroupSpecs the user can keep, ignore, or override via 'g'. Fail-open: any
        error leaves groups empty (everything renders solo)."""
        try:
            from scripts.pipeline.grouping import suggest_groups
            from scripts.tui.run_state import GroupSpec
            suggested = suggest_groups(candidates) or []
            self.run_state.groups = [
                GroupSpec(title=g.get("title", "Top News"),
                          member_ids=list(g.get("post_ids", [])))
                for g in suggested if len(g.get("post_ids", [])) >= 2
            ]
        except Exception as e:  # noqa: BLE001 — clustering is never fatal
            log.warning("auto-cluster failed (fail-open to solo): %s", e)
            self.run_state.groups = []
```

In `_on_candidates` (currently ~lines 118-121), call it after storing candidates:

```python
    def _on_candidates(self, candidates: list[dict]) -> None:
        self.run_state.candidates = candidates
        self.auto_cluster(candidates)
        if isinstance(self.screen, CandidatesScreen):
            self.screen.load_candidates(candidates)
```

- [ ] **Step 4: Run to verify it passes**

Run: `.venv/bin/python -m pytest tests/test_tui_candidates.py -k auto_cluster -v`
Expected: PASS (both).

- [ ] **Step 5: Commit**

```bash
git add scripts/tui/app.py tests/test_tui_candidates.py
git commit -m "feat(tui): auto-cluster discovered posts into suggested roundups (fail-open)"
```

---

## Task 7: Retire the cosmetic `pending_group_title` path

**Files:**
- Modify: `scripts/tui/app.py` (`queue_and_setup`, ~lines 124-134)
- Modify: `scripts/tui/run_state.py` (remove `pending_group_title` if unused)
- Modify: `scripts/pipeline/engine.py` (`_write_config` cover branch — `_group_title` override)
- Test: existing suites

The old behavior stamped `_group_title` on each candidate to override the cover
headline. With real roundups, the group title belongs to the roundup cover (set by
`produce_group`), not to individual solo covers. Keep `_group_title` honored for a
solo cover ONLY if it is still set (harmless), but stop force-propagating it.

- [ ] **Step 1: Remove the title force-propagation in `queue_and_setup`**

In `scripts/tui/app.py`, replace:

```python
    def queue_and_setup(self, indices: list[int]) -> None:
        self.run_state.queue_from_candidates(indices)
        # Propagate group title to all queued candidates
        group_title = self.run_state.pending_group_title
        if group_title:
            for item in self.run_state.queue:
                item.candidate["_group_title"] = group_title
            self.run_state.pending_group_title = None
        self._setup_index = 0
        self._cancel_events = {}
        self._advance_setup()
```

with:

```python
    def queue_and_setup(self, indices: list[int]) -> None:
        self.run_state.queue_from_candidates(indices)
        self._setup_index = 0
        self._cancel_events = {}
        self._advance_setup()
```

- [ ] **Step 2: Remove the now-unused `pending_group_title` field**

In `scripts/tui/run_state.py`, delete the field and its comment:

```python
    # Group title suggested by AI clustering (used as carousel headline override)
    pending_group_title: str | None = None
```

Then grep to confirm nothing else references it:

Run: `grep -rn "pending_group_title" scripts/ tests/`
Expected: no matches. If any remain (e.g. in `candidates.py` from Task 6), remove them.

- [ ] **Step 3: Run the full suite**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: PASS (no references to the removed field; group rendering covered by Tasks 4-6).

- [ ] **Step 4: Commit**

```bash
git add scripts/tui/app.py scripts/tui/run_state.py scripts/pipeline/engine.py
git commit -m "refactor(tui): retire cosmetic pending_group_title; roundups own their cover title"
```

---

## Task 8: End-to-end smoke + docs

**Files:**
- Modify: `renderer/templates/TEMPLATES.md` (note the one-slide-per-news default + roundup path) — only if it documents slide counts
- Modify: `README.md` (autopilot behavior: solo = 1 image, group = roundup) — if it documents the run model

- [ ] **Step 1: Live smoke — solo post is one image**

Re-derive a solo config via the engine (existing on-disk configs predate this
change, so derive fresh):

```bash
.venv/bin/python - <<'PY'
from pathlib import Path
from scripts.pipeline import engine
from scripts.pipeline.registry import Template, TemplateFits, TemplateInputs
t = Template(name="carousel-static", kind="carousel",
             orchestrator="make_carousel.py", carousel_kind="static",
             ratios=["square"], fits=TemplateFits(media=["image"], text_length=["short"], best_for=""),
             inputs=TemplateInputs(needs_media=True, needs_tts=False, multi_slide=True))
out = Path("/tmp/solo_smoke"); out.mkdir(exist_ok=True)
m = out / "01.jpg"; m.write_bytes(b"img")
c = {"id":"solo","title":"X","media_path":str(m),
     "draft":{"headline":"X","body_bullets":["a","b","c"],"recommended_slides":5}}
cfg = engine._write_config(c, t, "carousel", out, "square")
import yaml; print("total_slides=", yaml.safe_load(cfg.read_text())["total_slides"])
PY
```

Expected: `total_slides= 1` (the draft's `recommended_slides: 5` is ignored).

- [ ] **Step 2: Live smoke — a group renders one roundup**

Build a 2-item group manifest by hand and run the orchestrator to confirm the
wiring end to end (uses real media already on disk):

```bash
.venv/bin/python - <<'PY'
from pathlib import Path
from scripts.pipeline import engine
members = [
  {"id":"a","title":"A","draft":{"headline":"First"},
   "media_path":"output/autopilot/13acca178520/media/01.png"},
  {"id":"b","title":"B","draft":{"headline":"Second"},
   "media_path":"output/autopilot/bd2ecfdc4988/media/01.png"},
]
out = Path("/tmp/roundup_smoke"); out.mkdir(exist_ok=True)
cfg = engine._write_group_config(title="Top 2 AI News", members=members,
                                 out_dir=out, ratio="square", music="")
print("manifest:", cfg)
print(cfg.read_text())
PY
```

Then render it:

Run: `.venv/bin/python scripts/make_grouped_carousel.py --config /tmp/roundup_smoke/group_config.yaml --output /tmp/roundup_smoke`
Expected: `cover.png` + `slide_2.*` produced in `/tmp/roundup_smoke` (one slide per member).

- [ ] **Step 3: Update docs if they describe slide counts / run model**

If `README.md` or `renderer/templates/TEMPLATES.md` states the old multi-slide
behavior, update to: "A standalone post renders as one cover image; related posts
can be grouped (auto-clustered after discovery or via `g`) into one roundup
carousel — themed cover plus one slide per news item."

- [ ] **Step 4: Commit**

```bash
git add -A
git commit -m "docs: one-slide-per-news default + roundup carousel behavior"
```

---

## Verification

1. `.venv/bin/python -m pytest tests/test_engine_headless.py tests/test_run_state.py tests/test_tui_dashboard.py tests/test_tui_candidates.py -v` — all green.
2. Solo post unit test asserts `total_slides == 1` regardless of `recommended_slides`.
3. `_write_group_config` emits one slide per member, screenshot fallback, drops media-less members.
4. `produce_group` invokes `make_grouped_carousel.py` and raises on non-zero exit.
5. `partition_queue` splits a mixed queue correctly; groups with <2 present members degrade to solo.
6. Live smoke (Task 8) produces a real roundup with one slide per news item.
