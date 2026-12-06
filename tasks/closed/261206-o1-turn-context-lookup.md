Filed as: 261206-o1-turn-context-lookup
FKA:
AKA:
Legacy index:

keywords: next-window, performance, load_node, context, ledger

Parent:
Depends on:
Blocks:
Blocked by:
Related: 261206-toas-logical-turns-and-context

# Use O(1) turn-node lookup in next_windows

Replace the full `ledger.load_nodes("turn")` directory scan in `next_windows` with direct O(1) `ledger.load_node("turn", f"turn:{sid}:{idx}")` lookups for the preceding `context_size` turns, eliminating the `~0.85s` per-call scan even when only 1 session has pending turns.

## Transformations
- Add `InventoryLedger.load_node(resolution, node_id)` in `src/transcript_tree/ledger.py`.
- Use `ledger.load_node` for `turn` context in `next_windows` (`src/transcript_tree/refinement.py`).
- Add a unit test in `tests/test_transcript_tree.py`.

## Evidence
- `ruff format --check src tests` passed (12 files left unchanged).
- `ruff check src tests` passed.
- `PYTHONPATH=src pytest tests` passed (29 passed).

## Decisions
- Look up `turn:{sid}:{prev_idx}` directly by hashed filename via `InventoryLedger.load_node` instead of scanning all `nodes/turn/*.json` files.
