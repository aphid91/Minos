# Minos Architecture

Polyomino engine prototype: grid-based piece placement, tick-driven simulation, and adjacency-constraint research puzzles. Built with Python, moderngl, glfw, and imgui.

## Module Map

```
main.py              Entry point (glfw window, moderngl context, main loop)
manager.py           Orchestrator: state machine for select/move/place/io_pick modes,
                     wires engine + renderer + UI, drives the per-frame loop
ui.py                ImGui plumbing (callbacks, frame lifecycle, event routing)
viewport.py          Viewport panel: render target display, mouse/scroll -> orchestrator
inventory_window.py  Inventory panel: click a recipe to enter placement mode
recipe_window.py     Recipe browser: stats, research progress, challenge generation
engine/              Pure data model + simulation (zero graphics imports)
render/              GridRenderer + Camera + shaders (depends on engine/, never reverse)
```

`ui.py` owns no app state — it's pure imgui/glfw wiring. Each UI window is a separate module that owns its own panel, hovered/focused state, and event routing. The orchestrator reads viewport state from `self.viewport`, not from `self.ui`. New windows should follow the `viewport.py` pattern.

The orchestrator (`manager.py`) is the central hub. It owns the entity-aware state machine (select/move/place/io_pick modes), manages the board triples, drives `frame()`, and wires together engine, renderer, and all UI windows.

## Core Data Flow

`engine/` is fully standalone — importable and testable without a GPU. `render/` reads engine state through dirty flags and uploads only what changed.

**Entity -> Mino -> Grid -> GPU**: Entities own Minos. Minos occupy cells on a MinoBoard grid (`uint32[w,h]`, cell value = mino ID). The grid is uploaded as a texture; per-mino data (hue, cargo_hue) lives in an SSBO indexed directly by mino ID (no indirection). A single fullscreen-quad fragment shader does all rendering in one draw call.

Mino IDs are permanent (survive add/remove) and come from an `IdProvider` with a free-list, capped at `MAX_MINOS`. Because IDs directly index the SSBO, there is no mapping table — this is the core design choice. Entity IDs use a separate `IdProvider` in a parallel namespace.

The grid uses `_grid[x, y]` convention (x is first axis). GPU upload transposes it (`_grid.T.tobytes()`) so GLSL `texelFetch(x, y)` works correctly. `_grid_dirty` and `_mino_data_dirty` flags gate uploads — the renderer only pushes data that changed.

## Key Abstractions

- **Mino** — A shaped piece on the grid. Has a unique ID (= SSBO index), species, transform, and hue.
- **Entity** — Groups one or more Minos. Carries tick state (speed, counter), cargo slot, type-specific extras and runtime state.
- **MinoBoard** — The grid: collision, adjacency graph, ore overlay, dirty flags for GPU sync.
- **EntityBoard** — Wraps MinoBoard, adds entity membership tracking and tick counter.
- **SelectionBoard** — Overlay grid for selected/ghost minos. No collision, supports overlap.
- **Recipe** — Frozen blueprint for placing an Entity (shape, type, tier, stats, cost, I/O offsets).
- **PlayerState** — Recipe registry, inventory counts, research progress.
- **Species** — One of 7 tetromino shapes (I, O, T, S, Z, L, J) with associated hue.
- **Challenge** — Adjacency-constraint puzzle for the research board.

**Mino** has a dual-path constructor: `Mino(species, transform)` derives shape+hue from the species; `Mino(shape_array, transform)` uses a raw shape with random hue (for tests and special minos like white-line cells). The adjacency graph (`_graph: dict[int, set[int]]`) tracks edge-sharing neighbors, always kept symmetric, updated incrementally on add/remove.

**Entity** carries: `recipe_id` (links back to the Recipe it was placed from), `entity_type` (belt/splitter/bridge/drill/pylon/assembler/lab), `speed`/`productivity` (from recipe), `update_counter`/`update_count` (tick mechanics), `cargo` (single-unit `CargoType | None`), `extras` (I/O offsets: `BeltExtras`/`SplitterExtras`/`BridgeExtras`), and `state` (mutable runtime: `AssemblerState`/`LabState`). Entity has no transform — its minos hold their own.

**EntityBoard** wraps MinoBoard (accessible via `.mino_board`). `add(entity)` is rollback-safe: if any mino collides, all already-placed minos are rolled back. Selected entities live in the orchestrator's `_selected_entities` dict while their minos are on the SelectionBoard; they move between `entity_board._entities` and `_selected_entities` on select/deselect.

**Recipe** is a frozen dataclass. 7 tier-0 starting recipes (one per entity type) are created by `create_starting_recipes()`. Higher-tier recipes are minted from solved challenges. `PlayerState` tracks inventory (recipe_id -> count) and research progress per recipe.

## Tick Simulation

`tick(entity_board)` in `engine/tick.py` runs a two-phase loop. Phase 1 computes intents (pull/push cargo, self-produce, consume, research) for each fired entity. Phase 2 applies intents with conflict resolution (deterministic round-robin by `update_count`). Entity types: belt, splitter, bridge, drill, pylon, assembler, lab. Drills/assemblers/labs are power-gated (must be within a pylon's radius to act).

**Speed mechanics**: Each tick, `update_counter += speed`. When >= 1.0, the entity fires (excess discarded). Even defunct or unpowered entities consume their counter — only intent computation is skipped. `update_count` increments for every fired entity and is used for deterministic tiebreaking.

**Entity behaviors** (all inline in `_compute_intent()`): Belts push cargo to output / pull from input. Splitters have 1 input, 2 outputs with round-robin (no fallthrough). Bridges work like belts but with disconnected components — cargo "teleports" emergently. Drills produce ore from covered cells. Pylons self-produce ELECTRON. Assemblers consume adjacent cargo to fulfill a recipe cost; on completion they activate an adjacent idle lab or produce to inventory. Labs emit `ProduceResearchIntent` when activated.

**Conflict resolution**: Phase 2 groups pull intents by source and push intents by target. When multiple entities contest the same resource, the winner is `contested_entity.update_count % bidder_count` with entity-ID-sorted determinism.

**Power gating**: At tick start, `_compute_powered_cells()` builds a frozenset of all cells within any pylon's Euclidean radius disk (`productivity * PYLON_BASE_RADIUS`). Only drill/assembler/lab are gated. Pylons themselves are never gated.

`tick()` returns `(fired_count, produced_recipe_ids, research_recipe_ids)`. The orchestrator routes produced recipes to inventory and research recipes to `award_research_progress()`.

## Rendering

Grid texture + mino SSBO + single fragment shader pass. The shader converts cell IDs to colors via SSBO lookup, composites selection overlay, cargo dots, port diamonds, pylon radius disk, overlay circles, and ore tints. Text labels are rendered via imgui foreground drawlist (`text_overlay.py`). All sites assuming the SSBO layout are marked `MINO_STRUCT`.

**Per-frame flow** (`Orchestrator.frame()`): camera update (WASD pan) -> resize check -> state machine update (drag/move/place) -> compute overlays (selection box, port cells, pylon disk) -> `renderer.render()` uploads dirty data and draws -> restore default framebuffer -> `ui.frame()` draws all imgui panels.

**GPU resources**: Grid texture (`usampler2D`, texture unit 0), selection grid texture (unit 1), ore texture (unit 2, `u1` dtype, 0=no ore, 1-8=CargoType+1), mino SSBO (`std430`, binding 0, two floats per mino: hue + cargo_hue). Camera owns the render target framebuffer, shader program, and fullscreen-quad VAO.

**MINO_STRUCT convention**: Every site that bakes in the per-mino data layout is marked `// MINO_STRUCT` (GLSL) or `# MINO_STRUCT` (Python). To add a field: grep `MINO_STRUCT`, update the GLSL struct, SSBO buffer size, CPU-side `_mino_data`, `Board.add()` writes, and all reads. Mind std430 alignment.

**Overlays** are uniform-based (not texture-based): port diamonds via `port_count`/`ports[8]`, pylon radius via `pylon_center`/`pylon_radius`/`pylon_active`, overlay circles via `overlay_count`/`overlays[64]` vec4 (x, y, hue, radius). All follow the same pattern: CPU pre-computes positions, uploads as uniforms, shader renders shapes. Overlay circles are used in both modes: research (demand circles in polygon layout per entity) and game (assembler recipe circles). Text labels are rendered via `text_overlay.py` using imgui foreground drawlist and `Camera.grid_to_screen()`. Both shader circles and text labels are independently toggleable via Board Info debug checkboxes.

## Dual Board Mode

The orchestrator maintains two independent board triples (MinoBoard + EntityBoard + SelectionBoard): game (64x64) and research (32x32). `board_mode` swaps which triple is active; `renderer.rebind()` recreates GPU textures for the new dimensions. Ticks only run in game mode.

`board_mode` ("game"/"research") is separate from the interaction `mode` ("select"/"move"/"place"/"io_pick"). Switching board mode swaps `self.board`, `self.entity_board`, and `self.selection`, saves/restores camera state, and calls `renderer.rebind()` to recreate textures. Both triples exist for the orchestrator's full lifetime.

**Research loop**: Labs earn research points -> player spends a point to generate a `Challenge` (adjacency-constraint puzzle) -> solves it on the research board by placing species minos to satisfy constraints -> completes and mints a new tier+1 `Recipe` with upgraded stats. Belt/splitter/bridge challenges include an I/O picking step (`io_pick` mode) where the player clicks adjacent cells to set input/output ports. Challenge generation (`engine/generator.py`) heightens parent constraints; minting (`engine/minter.py`) builds the recipe from the solved board layout; stat scaling (`engine/schedule.py`) computes speed/productivity per tier.

Research board minos are single-Mino entities with `recipe_id=None`. They reuse all existing selection/placement infrastructure — in research mode, placement skips inventory consumption and deletion skips inventory return.

## Interaction Model

Four orchestrator modes: **select** (click/box-select/deselect), **move** (drag or persistent right-click), **place** (ghost follows cursor, left-click to place), **io_pick** (post-solve port assignment for logistics recipes).

Selection is conflict-aware: deselecting a conflicted entity (overlapping board content) silently fails — the entity stays selected. Selecting a board entity that overlaps existing selection is rejected. This means some entities can get "stuck" selected after moves. The orchestrator always operates on entities, never bare minos — all flows go through `_select_entity()`, `_deselect_entity()`, and `_selected_entities`.

Placement mode renders the ghost entity via SelectionBoard (white=legal, red=conflict tinting comes for free from the existing selection overlay). Placement is continuous: after placing, a new ghost spawns automatically (preserving rotation). Placement ends when inventory runs out (game mode) or the player cancels (right-click/Escape/Q). Delete (X) returns recipe-based entities to inventory.

**Q key (pipette/clone/stamp)**: Context-sensitive tool. In select mode over a selected entity: clones the selection (deselects originals onto board, creates fresh copies from inventory in selection). Over an unselected board entity: clears selection and enters place mode for that entity's recipe. Over empty space: cancels placement and clears selection. In move mode: stamps copies of the selection onto the board at the current position (selection keeps moving). Left-click in persistent move mode also stamps. The core clone-to-board operation is `_clone_selection_to_board()`, decoupled from input handling for easy rebinding.
