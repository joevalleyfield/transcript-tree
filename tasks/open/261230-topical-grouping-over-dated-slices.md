# Topical Grouping Over Dated Slices (Search-Crystallized Seed + Emergent Clustering)

## Context

`day` in `transcript-tree` was originally named `group` from an earlier, unlanded idea: grouping sessions topically to trace how ideas, designs, and threads emerge, stall, pivot, and settle over time.

Once `261230-multiday-session-day-slices` gives every session honest dated slices (single-day `session` nodes + multi-day `session_day` slices), `transcript-tree` can support a **Topical** projection alongside **Calendar** (`day`/`weekly`/`monthly`) and **Thread** (`session`).

## Architecture & Phased Rollout

### Phase 1 (Initial): Search-Crystallized Topics (Retroactive Seed → Living Projection)

Topics earn durable anchors at **recall time**—when the operator asks *"can we look back at the time we talked about X?"*—capturing curation work that is currently thrown away when a conversation ends.

- **Retroactive crystallization:** save a curated search/recall result set as a durable topic anchor (`topic:<slug>`), storing:
  - seed query/terms (and optional repo/claim filters),
  - explicit included/excluded dated slice IDs,
  - a chronological `topic` rollup distilled across the ordered dated slices (preserving dates and `Claim` transitions: `tentative` → `decided` / `rejected` / `superseded` / `open`).
- **Prospective maintenance:** once anchored, future `catchup` runs (or an explicit `transcript-tree topics refresh`) only check newly distilled slices against the small set of anchored topics, either folding strong matches onto `topic:<slug>` or surfacing candidate matches for inclusion.
- **Zero upfront noise:** no speculative taxonomy and no unrequested background topic bloat.

### Phase 2 (Follow-On): Emergent Clustering & Connection Discovery

Add an exploratory clustering/discovery layer over dated slices (and their claims/embeddings/lexical similarity) to **surface connections the operator hasn't noticed** across repos, chats, and months:

- Periodically (e.g., on-demand `transcript-tree topics discover` or weekly) cluster unanchored slices and propose candidate emergent themes with supporting slice provenance.
- Operator-accepted proposals promote cleanly into the same durable `topic:<slug>` representation used by Phase 1, avoiding drifting cluster boundaries while still enabling serendipitous discovery.

## Prerequisites & Boundaries

- **Prerequisite:** `261230-multiday-session-day-slices` (so sparse revisits contribute honest dated episodes to topical timelines rather than smeared multi-month blobs).
- **Read-only sources & machine-local state:** topic definitions, memberships, and topic rollups live in `~/.local/state/transcript-tree/` alongside existing ledger artifacts.

## Open Questions

- Schema for topic definitions (`topics.json` vs. per-topic files in state root) and how candidate matches are queued/approved without interrupting unattended `catchup`.
- Clustering representation for Phase 2 (local embeddings vs. claim/FTS co-occurrence vs. LLM-assisted weekly theme synthesis).
