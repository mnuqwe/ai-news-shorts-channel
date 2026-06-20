# One Slide Per News + Working Roundup Carousels

**Date:** 2026-06-20
**Status:** design

## Problem

After discovery, the autopilot turns **one news post into a 5-slide carousel**: a
post's AI draft yields `body_bullets` (≈5), and `engine._generate_inner_slides()`
renders each bullet as its own slide — so a single item becomes a carousel that
just rehashes itself.

The user wants the opposite model: **one slide per news item.**
- A standalone post → **one cover image** (no self-repeating bullet slides).
- Several related posts → **one roundup carousel**, each slide a *different* news
  item (e.g. "Top 5 AI News Today"), with an AI-chosen theme title.

## Current state (what exists)

- `scripts/pipeline/grouping.py` — `suggest_groups(candidates)` (auto-cluster into
  themes) and `find_theme(candidates)` (theme for a manual selection). Fail-open.
- `scripts/make_grouped_carousel.py` — already builds a roundup: a themed
  `carousel-static` cover + **one `carousel-slide` per media item**. CLI accepts a
  YAML manifest (`title`, `hook`, `ratio`, `output`, `music`, `brand`, `slides[]`).
- TUI `g` key (`candidates.py`) — calls `suggest_groups`, lets the user cycle
  groups, and stamps `run_state.pending_group_title`. `app.queue_and_setup()`
  copies that onto each queued candidate as `_group_title`.

**The gap:** `_group_title` is used only as a *cosmetic headline override* on the
cover. Every queued post still runs through the per-item `produce()` and still gets
its 5-bullet inner slides. The roundup machinery (`make_grouped_carousel.py`) is
never invoked by the run. And the 5-bullet expansion is the default for solo posts.

## Decisions

- **Solo post = exactly 1 cover image.** Remove the `recommended_slides` /
  `body_bullets` fallback from the default slide count. `_generate_inner_slides()`
  stays (groups/manual may still call its template), but the *default*
  self-expansion is gone.
- **Grouped posts = 1 roundup carousel** via `make_grouped_carousel.py` (themed
  cover + 1 slide per news item).
- **Grouping:** AI auto-cluster after discovery (`suggest_groups`) **plus** the
  existing manual `g` cycle.
- **Fail-open:** if grouping yields nothing (no API key / CLI miss), every post is
  solo — today's safe behavior, minus the bullet expansion.

## Design

### Component 1 — Solo posts produce one image

`engine._write_config()` (carousel branch) computes:

```
total_slides = _total_slides            # explicit user choice (Setup screen), else
             ?? recommended_slides      # AI draft  ← REMOVE this fallback
             ?? 1
```

New rule:

```
total_slides = _total_slides if the user explicitly set it on the Setup screen
             else 1
```

`recommended_slides` is dropped from the chain entirely — the AI draft no longer
inflates the slide count. A solo post defaults to `1`; the only way to get inner
slides for a solo post is an explicit Setup-screen choice. With `total_slides == 1`,
the existing `produce()` guard (`> 1`) already skips `_generate_inner_slides()`.

### Component 2 — A group becomes one roundup carousel

Add a **group concept to the run** rather than treating every item independently.

1. **Run-state grouping.** When the user confirms a group (or accepts an
   auto-suggested one), record it as a `GroupSpec`:
   `{title: str, member_ids: [str], ratio, music}`. Members are queued items.
2. **Batch runner routing** (`app._produce_worker`): partition the queue into
   (a) grouped members and (b) solo items.
   - **Grouped:** enrich each member (existing `enrich()` — media/screenshot per
     post), then call a new `engine.produce_group(group, members, report)` that:
     - builds a manifest: `title` = theme title, one `slides[]` entry per member
       (`media` = the member's `media_path` or `screenshot`; `title` = the
       member's draft headline / source one-liner),
     - invokes `make_grouped_carousel.py --config <manifest>`,
     - returns the single output dir.
   - **Solo:** unchanged — `enrich()` then `produce()` with `total_slides = 1`.
3. **Dashboard:** a group shows as one row ("Top 5 AI News — 5 slides"), not five.

### Component 3 — Auto-cluster after discovery

After `discover()` returns candidates, best-effort call `suggest_groups(candidates)`
on a worker thread (never blocks, fail-open to `[]`). Surface suggested groups in
the Candidates screen alongside the manual `g` cycle. The user can accept, ignore,
or re-cluster. Accepted groups feed Component 2.

### Data flow

```
discover → [auto suggest_groups (best-effort)] → Candidates screen (g to group/cycle)
   → queue partitions into:
        group  → enrich each member → produce_group → make_grouped_carousel (1 slide/news)
        solo   → enrich → produce (carousel-static, total_slides = 1)
   → Dashboard (group = 1 row) → Results
```

## Interfaces

- `engine.produce_group(group: GroupSpec, members: list[ItemState], report, cancel_event=None) -> Path`
  — new. Writes a `group_config.yaml`, runs `make_grouped_carousel.py`, returns the
  output dir. Mirrors `produce()`'s subprocess/stdout/cancel/error contract.
- `engine._write_group_config(group, members, out_dir, ratio) -> Path` — new.
  Builds the manifest `make_grouped_carousel.py` consumes.
- `engine._write_config()` — modified: carousel `total_slides` default → 1 (drop
  `recommended_slides`).
- `run_state` — add a `groups: list[GroupSpec]` (or equivalent) so the runner can
  partition the queue. Replaces the cosmetic `pending_group_title` path.

## Error handling

- A group member whose media download failed falls back to its screenshot (same
  rule as solo today). If a member has neither, it is dropped from the roundup with
  a warning; if fewer than 2 members survive, the group degrades to solo renders.
- `produce_group` non-zero exit → `RuntimeError` with the orchestrator's stdout
  tail (same as `produce()`), so one bad group never kills the batch.
- `suggest_groups` failure → no groups (everything solo).

## Testing

- `engine._write_config()`: solo carousel config now has `total_slides == 1` even
  when the draft carries `recommended_slides > 1`.
- `engine._write_group_config()`: manifest has one slide per member, theme title,
  correct media path (media_path else screenshot), members lacking both dropped.
- `produce()` does **not** call `_generate_inner_slides` for a default solo post.
- Grouping partition: a queue of 5 (3 in a group, 2 solo) yields 1 group render +
  2 solo renders.
- Fail-open: `suggest_groups → []` ⇒ all solo, each 1 image.

## Known limitation

The degrade-to-solo rule is enforced by `partition_queue` on **queue presence**
(a group needs ≥2 members present in the queue). The later media check in
`_write_group_config` only drops members lacking both downloaded media and a
screenshot — it does not re-route survivors back to solo. So a 2-member group
where exactly one member has no usable media yields a degenerate roundup (cover +
1 slide) rather than two solo renders. This never crashes the batch
(`make_grouped_carousel.py` produces what it has and exits 0), and in practice
`enrich()` almost always supplies a screenshot fallback, so the trigger is rare.
Accepted as a known limitation rather than re-engineered.

## Out of scope

- The TAF cover redesign (reverted; separate effort).
- Changing `make_grouped_carousel.py`'s internal rendering (already does 1/slide).
- Per-slide template visual polish (covered by the prior carousel-visual-fixes spec).
