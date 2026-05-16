# Refactor Proposal

Post-feature cleanup after game spec steps 1-12. Goals: reduce coupling, improve encapsulation, and make the codebase easier to navigate as it grows.

---

## 1. Extract Board Info panel from ui.py

**Problem**: `ui.py` claims to be "pure plumbing" (line 1 docstring) but contains ~200 lines of game-specific UI: assembler config, lab config, ore debug, cargo debug, tick controls, challenge display, I/O pick instructions, species palette. It directly reads orchestrator private fields (`_selected_entities`, `_ore_place_type`, `_io_pick_input`, `_io_pick_outputs`, `_active_challenge`, `_research_parent_recipe`) and board privates (`board._minos`).

**Fix**: Create `board_info_window.py` following the `viewport.py` pattern. Move `_draw_game_panels()` and `_draw_research_panels()` into it. `ui.py` goes back to being pure plumbing — callbacks, docking, frame lifecycle.

**Files**: `ui.py` (edit), `board_info_window.py` (new)

---

## 2. Expose public API on MinoBoard / SelectionBoard instead of private access

**Problem**: The renderer, orchestrator, and UI all reach into private fields:
- `renderer.py` reads `board._grid_dirty`, `board._grid`, `board._mino_data`, `board._mino_data_dirty`, `board._ore_dirty`, `board._ore_grid`, `selection._grid_dirty`, `selection._grid`
- `renderer.py` writes dirty flags back to False after upload
- `ui.py` reads `board._minos`
- `manager.py` reads `board._minos`, `board._grid`, `selection._grid`, `entity_board._entities`
- `tick.py` reads `entity_board._entities`, `entity_board._mino_to_entity`, `board._graph`

**Fix**: Add thin public accessors. These don't need to copy data — they just formalize the contract:

On **MinoBoard**:
- `grid_data() -> bytes` (returns `_grid.T.tobytes()`) — the renderer never needs the raw array
- `mino_data_bytes() -> bytes` (returns `_mino_data.tobytes()`)
- `ore_data() -> bytes` (returns `_ore_grid.T.tobytes()`)
- `consume_grid_dirty() -> bool` — returns and clears `_grid_dirty`
- `consume_mino_data_dirty() -> bool` — returns and clears `_mino_data_dirty`
- `consume_ore_dirty() -> bool` — returns and clears `_ore_dirty`
- `mino_count` property (replaces `len(board._minos)`)
- `minos` property (read-only view of `_minos`)

On **SelectionBoard**:
- `grid_data() -> bytes` and `consume_grid_dirty() -> bool`

On **EntityBoard**:
- `entities` property (read-only view of `_entities`)
- `graph` property or `get_neighbors()` — tick.py already uses `get_neighbs()` for the public path, but `_adjacent_entities()` bypasses it

This eliminates ~30 private-field accesses across the codebase. The dirty-flag consume pattern is cleaner than the current "renderer sets `board._grid_dirty = False`" approach because ownership is clear.

**Files**: `engine/board.py`, `engine/selection_board.py`, `engine/entity_board.py`, `render/renderer.py`, `ui.py`, `manager.py`, `engine/tick.py`

---

## 3. Deduplicate _sync_cargo_visual

**Problem**: Nearly identical ~10-line function exists in both `engine/tick.py:85-94` (free function) and `engine/entity_board.py:89-98` (method). Both compute cargo_hue from entity.cargo and write to `mino_board._mino_data`.

**Fix**: Keep the canonical version on `EntityBoard` as a public method `sync_cargo_visual(entity)`. Have `tick.py` call `entity_board.sync_cargo_visual(entity)` instead of its own copy. This also eliminates tick.py's direct access to `mino_board._mino_data`.

**Files**: `engine/tick.py` (remove duplicate, call EntityBoard), `engine/entity_board.py` (make method public)

---

## 4. Consolidate rotation utilities

**Problem**: Rotation math appears in three places with three different implementations:
1. `engine/transform.py` — `_ROT` numpy matrices, `apply()` method for full coordinate transforms
2. `engine/tick.py` — `_ROT_OFFSETS` lambdas for single-offset rotation, `_world_offset()`
3. `engine/selection_board.py` — inline `if direction == 1: new_dx, new_dy = -dy, dx` in `rotate()`

All three implement the same four cardinal rotations but in different forms. `manager.py` imports `_world_offset` from `tick.py`, making the tick driver an unexpected dependency for the orchestrator's port/pylon overlay computation.

**Fix**: Add a `rotate_offset(x, y, orientation)` class method or standalone function to `Transform` that handles single-point rotation (what `_ROT_OFFSETS` does). Then:
- `tick.py` calls `Transform.rotate_offset()` instead of its own lambdas
- `selection_board.py` calls `Transform.rotate_offset()` instead of inline math
- `manager.py` imports from `engine/transform.py` instead of `engine/tick.py`

One source of truth for rotation, in the module that owns it.

**Files**: `engine/transform.py` (add method), `engine/tick.py` (remove `_ROT_OFFSETS`/`_world_offset`, use Transform), `engine/selection_board.py` (use Transform), `manager.py` (update import)

---

## 5. Split manager.py into orchestrator + controllers

**Problem**: `manager.py` is 1,046 lines with ~47 methods and ~55 instance variables. It handles: selection, movement, placement, board mode switching, research workflow, I/O picking, tick driving, overlay computation, entity assignment, and ore debug. Mode transitions are scattered across methods with no central dispatch.

This is the largest refactor and can be done incrementally. The suggested split:

**5a. Extract ResearchController** (~150 lines)
Methods: `spend_research_point()`, `complete_challenge()`, `abandon_challenge()`, `_finalize_mint()`, `_place_white_line_minos()`, `clear_research_board()`, `enter_research_place_mode()`. State: `_active_challenge`, `_research_parent_recipe`, `_research_place_species`.

**5b. Extract IOPickController** (~70 lines)
Methods: `_enter_io_pick_mode()`, `_io_pick_click()`, `_finish_io_pick()`, `_exit_io_pick_mode()`. State: `_io_pick_footprint`, `_io_pick_adjacent`, `_io_pick_input`, `_io_pick_outputs`, `_io_pick_needed_outputs`.

**5c. Extract PlacementController** (~100 lines)
Methods: `enter_place_mode()`, `_place_confirm()`, `_place_cancel()`, `_update_place()`. State: `_place_recipe_id`, `_place_entity`.

These three are the most self-contained clusters. Selection and movement are more tightly coupled to the core orchestrator state machine and can stay in `manager.py` for now.

After extraction, `manager.py` shrinks to ~700 lines: core state machine (select/move modes), event dispatch, frame loop, and overlay computation. Each controller gets a back-reference to the orchestrator for shared state (entity_board, selection, player_state, renderer).

**Files**: `manager.py` (edit), `research_controller.py` (new), `io_pick_controller.py` (new), `placement_controller.py` (new)

---

## 6. Clean up extras type hierarchy

**Problem**: `BeltExtras`, `BridgeExtras`, and `SingleOutputExtras` are structurally identical — each is a frozen dataclass with a single `output_offset: tuple[int, int]` field. `SplitterExtras` differs only by having a tuple of offsets instead of one. The tick driver and port visualization both use `isinstance` chains to dispatch on these types.

Meanwhile, all extras lack an `input_offset`. Input is implicit (the cell adjacent to the entity that isn't an output). But the I/O pick system, port overlay, and tick driver all need to know the input side, so the orchestrator reconstructs it from context.

**Fix**: Unify into a single `EntityExtras` frozen dataclass:
```python
@dataclass(frozen=True)
class EntityExtras:
    input_offsets: tuple[tuple[int, int], ...]    # usually 1 input
    output_offsets: tuple[tuple[int, int], ...]   # 1 for belt/bridge/drill/pylon, 2 for splitter
```

This eliminates 4 classes, all `isinstance` checks in tick.py and manager.py, and makes the I/O contract explicit everywhere. Belt, bridge, drill, pylon all become `EntityExtras(input_offsets=(...,), output_offsets=(...,))`. Splitter becomes `EntityExtras(input_offsets=(...,), output_offsets=(..., ...))`.

The tick driver just reads `entity.extras.output_offsets[0]` (for single-output) or iterates with round-robin (for multi-output). Port visualization just iterates both lists.

**Files**: `engine/recipe.py` (replace 4 classes with 1), `engine/tick.py` (simplify dispatch), `manager.py` (simplify `_compute_port_cells()`), `engine/minter.py` (update mint logic)

---

## Priority and ordering

| # | Refactor | Risk | Impact |
|---|----------|------|--------|
| 3 | Deduplicate `_sync_cargo_visual` | Trivial | Small — removes one copy |
| 4 | Consolidate rotation utilities | Low | Medium — one rotation source of truth, cleaner imports |
| 2 | Public API on boards | Low | Medium — formalizes contracts, stops private access creep |
| 1 | Extract Board Info panel | Low | Medium — ui.py back to pure plumbing |
| 6 | Unify extras types | Medium | Medium — simplifies dispatch, makes I/O explicit |
| 5 | Split manager.py | Medium | High — largest improvement to navigability |

Recommended order: 3 → 4 → 2 → 1 → 6 → 5. Each step is independently shippable — no refactor depends on another.
