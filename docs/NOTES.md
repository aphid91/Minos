# Minos -- Polyomino Engine Prototype

## Purpose

Minos is a Python prototype for an engine that renders and manipulates polyominos (tetrominos and beyond) on a grid. The engine focuses on adjacency relationships between placed pieces and will eventually support "sated/hungry" mechanics driven by species-based adjacency demands.

## Current State

**Data model**: Transform, Mino, MinoBoard, SelectionBoard, Entity, EntityBoard, Species, EntityType, Recipe, MinoTemplate, BeltExtras, SplitterExtras, BridgeExtras, CargoType, PlayerState, AssemblerState, LabState, ResearchState, Challenge classes in `engine/`. `tick()` function in `engine/tick.py`. `generate_challenge()` in `engine/generator.py`, `mint_recipe()` in `engine/minter.py`, `stats_for_tier()` in `engine/schedule.py`.
**Species**: Every Mino has a species (one of 7 tetrominos: I, O, T, S, Z, L, J). Species determines the Mino's shape and color (hue). The Mino constructor accepts either a `Species` object (shape and hue derived from it) or a raw shape array (species=None, random hue — used in tests and for future special minos like research board white-line cells). The 7 species are defined as frozen dataclasses in `engine/species.py` with lookup dicts `SPECIES_BY_NAME` and `SPECIES_BY_ID`.
**Entity layer**: Every Mino on the board belongs to an Entity (currently single-Mino entities; multi-Mino entities coming in later steps). The orchestrator operates on entities: selecting, deselecting, box-selecting, and deleting all go through the Entity/EntityBoard layer. EntityBoard wraps MinoBoard, tracking entity membership. Minos remain the unit of grid storage and rendering. Each Entity has an optional `recipe_id` linking it to the Recipe it was placed from. Entities also carry tick-related fields: `speed`, `productivity`, `entity_type`, `update_counter`, `update_count`, and `defunct`. When placed from a recipe, these are populated from the Recipe's values. Entities have a `cargo` slot (`CargoType | None`, default None) for carrying resources, and an `extras` slot (e.g. `BeltExtras`) copied from the recipe at placement.
**Tick driver**: `engine/tick.py` exports `tick(entity_board) -> (fired_count, produced_recipe_ids, research_recipe_ids)` — a two-phase simulation step. Phase 1 iterates entities in ascending ID order: increments `update_counter` by `speed`, fires when counter reaches 1.0 (excess discarded), skips intent computation for defunct entities. Power-gated entities (drill, assembler, lab) also skip intent computation if no footprint cell is within a pylon's radius. Phase 2 applies collected intents. Post-apply: assembler completion check (finds adjacent idle labs for activation or produces to inventory), then `update_count` is incremented for all fired entities and `entity_board.tick_count` advances. The Board Info panel displays the current tick count and a "Step Tick" button for manual advancement.
**Cargo + belts (Step 5)**: `CargoType` enum (8 members: RED through ELECTRON) in `engine/cargo.py`. Entities carry `cargo: CargoType | None`. Belt behavior is the first implemented tick behavior: belts with cargo push to their output neighbor; empty belts pull from their input neighbor. Intent types: `PullCargoIntent` and `PushCargoIntent`. Intents resolve via guards (source must still have cargo, target must still be empty). Belt I/O offsets are stored in `BeltExtras` (on Recipe and Entity), rotated to world coordinates at intent time. Cargo is visualized via MINO_STRUCT: a second per-mino float (`cargo_hue`) drives a centered colored dot in the fragment shader. Debug UI in Board Info lets you spawn cargo on selected logistics entities (belts, splitters, bridges).
**Splitters + bridges (Step 6)**: Splitter behavior (`SplitterExtras`): 1 input, 2 outputs. Any output belt can pull from the splitter; when both outputs compete for the same cargo, conflict resolution picks the winner via round-robin (`source.activation_count % bidder_count`). If only one output can pull (the other is full or absent), it gets the cargo without waiting. Bridge behavior (`BridgeExtras`): identical to belt pull/push, but with two disconnected mino components. Cargo "teleports" across the gap (emergent from single cargo slot + separated I/O offsets). Intent conflict resolution: Phase 2 groups intents by contested resource (source for pulls, target for pushes), resolves via `contested_entity.activation_count % bidder_count` with entity-ID-sorted determinism.
**Port visualization (Step 6)**: When exactly one entity with I/O ports is selected, colored sentinel diamonds appear at port world positions. Input ports: cyan/teal. Output ports: orange/amber. Implemented via shader uniforms (`port_count`, `ports[8]`), computed per-frame by `Orchestrator._compute_port_cells()`. No ports shown for zero or multiple selections.
**Ore patches + drills (Step 7)**: Ore is a sparse overlay on MinoBoard (`_ore` dict + `_ore_grid` uint8 array). Ore cells render as desaturated color tints on empty grid cells via a separate `ore_tex` texture in the shader. Drill behavior: if `cargo is None` and footprint covers ore cells, produce one unit (cargo = that ore type). Multiple ore colors cycle via `update_count % len(distinct)` over sorted list. Ore is infinite (never consumed). Debug UI in Board Info lets you paint ore cells by selecting a cargo type and clicking the grid.
**Pylons + power gating (Step 8)**: Pylons produce ELECTRON into their own cargo slot when empty. Power gating: drills, assemblers, and labs must have at least one footprint cell within a pylon's supply area to compute intents. Supply area = pylon footprint expanded by K orthogonal steps, where K = `int(productivity * PYLON_BASE_RADIUS)` (default 3.0). `expand_footprint()` in `engine/tick.py` implements the BFS expansion, shared by both tick power gating and the visual overlay. Powered cells are precomputed at tick start from all pylons. Pylons themselves are NOT power-gated. Pylon power overlay: when one or more pylons are selected, powered cells are written to `board._pylon_grid` and rendered via a `pylon_tex` texture in the shader (blue tint with soft edges on boundary cells). New intent type: `SelfProduceIntent` (used by both drills and pylons for self-contained cargo production).
**Assemblers (Step 9)**: Assemblers consume cargo from adjacent entities to fulfill a recipe's cost, then work for a number of ticks before completing. `AssemblerState` (mutable dataclass in `entity.py`) tracks `target_recipe_id`, `remaining_cost` (CargoType -> units still needed), `cost_template` (full cost for reset), `work_remaining` (ticks left on current craft), and `work_duration` (total work ticks per craft, pre-computed at recipe assignment from `recipe.time_cost * GLOBAL_COST_MODS` time multiplier). Intent: `ConsumeCargoIntent` — assembler scans adjacent entities for cargo matching remaining needs. Flow: (1) accumulate ingredients until all costs met, (2) reset remaining_cost and enter working state (`work_remaining = work_duration`), (3) decrement `work_remaining` each fired tick, (4) on completion: check for adjacent ready lab, activate it or produce to inventory. While working, the assembler can consume resources toward the next craft (costs reset), but cannot start a new work countdown until the current one finishes. Assembler recipe assignment via Board Info panel when 1 assembler is selected. Cloning/stamping an assembler preserves its recipe assignment.
**Labs & research (Step 10)**: Labs are activated by adjacent assembler completions and work for a number of ticks before awarding research. `LabState` (mutable dataclass in `entity.py`) tracks `target_recipe_id` and `work_remaining: int` (0 = ready, >0 = working). Any ready lab adjacent to a completing assembler is eligible for activation — labs do not need a pre-assigned recipe. On activation, the assembler sets `lab.work_remaining` to the assembler's `work_duration` and passes its `target_recipe_id`. Each fired tick the lab decrements `work_remaining`; when it reaches 0, emits `ProduceResearchIntent` and returns to ready. While working, the lab cannot accept another assembler completion. Research progress is tracked via `ResearchState` (mutable dataclass in `player_state.py`) stored on `PlayerState.research: dict[int, ResearchState]`. Threshold formula: `10 * (tier + 1)`, escalates by 1.5x after each research point earned. Recipe window shows research progress bars and point counts.
**Research engine (Step 11)**: The orchestrator has a top-level `board_mode: "game" | "research"` separate from the interaction mode (select/move/place). Game and research boards are independent `MinoBoard`/`EntityBoard`/`SelectionBoard` triples (game=64x64, research=32x32). Switching mode swaps which triple `self.board`/`self.entity_board`/`self.selection` point to, and calls `renderer.rebind()` to recreate GPU textures at the new dimensions. Camera state (center, zoom) is saved/restored per mode. Ticks only run in game mode. The `Challenge` frozen dataclass (in `engine/challenge.py`) defines adjacency-constraint puzzles: `constraints: {species_id: {neighbor_species_id: count}}`, `palette_species: frozenset[int]`. Constraint evaluation (`demand_status`, `is_challenge_solved`, `compute_all_demands`) operates on MinoBoard's adjacency graph. On the research board, each placed mino is a single-Mino Entity with `recipe_id=None`. Hand-built test challenges in `engine/test_challenges.py`. The Board Info panel switches between game-specific UI (tick controls, assembler/lab config, ore/cargo debug) and research-specific UI (challenge selector, species palette, constraint display, solved status).
**Info overlay**: Two-layer overlay system replacing the old demand indicator dots. Layer 1: shader-rendered circles via `overlay_count`/`overlays[64]` vec4 uniforms (x, y, hue, variable radius). Layer 2: imgui drawlist text labels via `text_overlay.py`, positioned using `Camera.grid_to_screen()`. Entity centroids computed via `Entity.centroid()`. Research mode: demand circles arranged in regular polygon layout (1-7 circles per entity), each colored by demanded species hue with remaining-count digit. Game mode: assembler recipe circle (1.5 cell diameter) colored by recipe species hue with tier digit. Both layers independently toggleable via Board Info debug checkboxes. Text color is adaptive: `_overlay_text_color(hue)` returns black for light circles (red, orange, yellow, green, cyan) and white for dark circles (blue, purple).
**Save/Load**: Full game state persistence via `savegames.py`. Serializes to JSON in `saves/` directory. Saves player state (recipes, inventory, research), both entity boards (game + research) with all entity/mino state (cargo, assembler assignments, lab state), ore locations, active challenge, ID provider states, and toolbar bindings. Ctrl+S saves, Ctrl+L loads quicksave. Save/Load buttons also in Board Info panel. On load: clears existing state, resets ID providers, reconstructs all objects with correct IDs, restores ID provider counters, rebinds renderer.
**Challenge generation + recipe minting (Step 12)**: The research loop is now fully functional: labs earn research points -> player spends a point via "Generate Challenge" button in the Recipe window -> `generate_challenge()` produces a `Challenge` from the parent recipe -> player solves it on the research board -> clicks "Complete & Mint" -> I/O picking for belt/splitter/bridge (player clicks adjacent cells to set input/output ports) -> `mint_recipe()` creates a new `Recipe` at tier+1 with upgraded stats from `stats_for_tier()`. Three new engine modules: `engine/schedule.py` (stats formula: speed = min(1.0, 0.25 + 0.5*tier), productivity = 1.0 + 0.5*tier), `engine/generator.py` (challenge generation with constraint heightening), `engine/minter.py` (recipe minting from solved board). Recipe has a new optional `source_constraints` field storing the challenge constraints that produced it (used by the generator to heighten for the next tier). Tier-0 recipes have `source_constraints=None`; the generator handles this by creating initial constraints from scratch. Bridge challenges place immovable white-line minos (species=None, hue=1.0) on the research board. Component validation: non-bridge challenges require exactly 1 connected component; bridge challenges require exactly 2 components, each adjacent to the white line. I/O picking is a fourth orchestrator interaction mode (`"io_pick"`) alongside select/move/place, using the existing port overlay for picked ports and overlay circles for highlighting adjacent candidate cells. The "Abandon Challenge" button forfeits without refunding the point.
**Time cost + global cost mods**: Recipes have a `time_cost: int` field representing the base ticks of work required after ingredients are gathered. `GLOBAL_COST_MODS` in `engine/schedule.py` is a per-entity-type list of `(ore_mult, electron_mult, time_mult)` tuples that scale recipe costs at assembler assignment time. Default all 1s except belts (0.25, 0.25, 1.0 — cheap to build) and labs (1.5, 2.0, 1.5 — expensive to build). Cost calculation uses swappable helper functions in `recipe.py`: `compute_surface_area(cells)` (adjacent cells to footprint), `compute_footprint_area(cells)`, `compute_mino_count(minos)`. Currently: ore = footprint area per species, electrons = mino count, time = surface area.
**Machine restrictions**: Centralized in `engine/machine_restrictions.py`. Entities store a `tier` field (from recipe at placement). Assemblers can only craft recipes up to `entity.tier + species_overlap` where species_overlap is the count of Mino species shared between machine and recipe. Labs follow the same rule for research activation. Recipes tier 3+ require ≥1 overlapping species, tier 4+ require ≥2, tier 5+ require ≥3. Illegal recipes are shown greyed out in the assembler recipe selection UI (with hover tooltip showing overlap/tier details) and labs are filtered at activation time. Drills tier 1+ run at half speed (skip every other tick) without a shared ore color; tier 3+ drills are fully blocked. Belts/bridges/splitters tier 1+ run at half speed without a shared cargo color; tier 3+ fully refuse non-matching cargo. Electrons are immune to all transport color restrictions.
**Recipe & inventory**: A `Recipe` (frozen dataclass) is the blueprint for placing an Entity: mino configuration (list of `MinoTemplate`), entity type, tier, speed, productivity, time_cost. `PlayerState` holds the recipe registry and inventory (recipe_id -> count). 7 starting recipes are created at game start via `create_starting_recipes()`, one per `EntityType`, each with a random tetromino species. The player starts with 5 copies of each recipe.
**Placement mode**: Click an inventory item to enter placement mode. A ghost entity follows the cursor (rendered via SelectionBoard with white/red conflict tinting). Left-click places (inventory decrements) and spawns a new ghost for continuous placement until inventory runs out or the player cancels. Right-click, Escape, or Q cancels. R/Shift-R rotates the ghost.
**Selection**: Click to select/deselect entities. Left-drag on empty space for box-select. Left-drag on a selected mino for drag-to-move. Right-click enters persistent move mode; right-click again deletes selection (returns to inventory) and exits. R/Shift-R to rotate selection around cursor. X to delete selection (returns recipe-based entities to inventory). Conflict-aware: entities that can't be placed back (overlapping board content) remain selected; selecting an entity that overlaps existing selection is rejected. Cloning/stamping (Q in move mode, left-click in persistent move mode) copies assembler recipe assignments to the cloned entities.
**Rendering**: GPU rendering via moderngl. The grid is uploaded as a uint32 texture, per-mino data lives in an SSBO, and a single fullscreen-quad fragment shader does cell lookup + HSV coloring in one pass. Selection overlay renders with tint (white=legal, red=conflict). Drag box rendered as a white 1-pixel frame via `selection_box` uniform. Port overlay renders colored diamond shapes at I/O positions via `port_count`/`ports[8]` uniforms (when exactly one entity with ports is selected). Camera provides pan (WASD) and scroll-wheel zoom (cursor-centered). Entities are invisible to the GPU — rendering is purely mino-level.
**Window**: glfw + imgui_bundle with docking. Viewport panel, Board Info panel (with tick counter and Step Tick button), Inventory panel, and Recipes panel.


## Architecture

```
main.py          Entry point (glfw window, moderngl context, main loop)
ui.py            ImGui plumbing (callbacks, frame lifecycle, event routing)
viewport.py      Viewport window: render target display, hovered/focused state,
                 mouse/scroll event routing to orchestrator (viewport_hovered gate)
inventory_window.py  Inventory panel: shows placeable recipes, click to enter placement mode
recipe_window.py     Recipe panel: browse all recipes and their stats
toolbar_window.py    Toolbar (hotbar): 10 slots with hotkeys, right-click to rebind
recipe_selection_window.py  Shared recipe picker (toolbar/assembler/browse modes)
recipe_filter.py     Shared species+tier filter UI (RecipeFilter class), used by inventory,
                     recipe, and recipe selection windows
text_overlay.py  Imgui drawlist text labels on viewport, positioned via grid_to_screen()
manager.py       Orchestrator (entity-aware selection state machine, move/place modes,
                 conflict logic, wires viewport + engine + renderer, drives frame loop)
savegames.py     Save/load game state to/from JSON. Serializes player state, entity boards,
                 ore, challenges, ID providers, toolbar. Ctrl+S/Ctrl+L or Board Info buttons.
engine/
    transform.py Transform: x, y, orientation (0-3 = cardinal rotations)
    species.py   Species: frozen dataclass (id, name, cells, hue). 7 tetromino constants.
                 ALL_SPECIES, SPECIES_BY_NAME, SPECIES_BY_ID lookups.
    mino.py      Mino: species + transform + id + hue. IdProvider singleton. MAX_MINOS constant.
                 Dual-path constructor: Mino(species, transform) or Mino(shape_array, transform).
    board.py     MinoBoard: grid + mino dict + adjacency graph + _mino_data + dirty flags
                 + ore layer (_ore dict, _ore_grid uint8 array, _ore_dirty flag)
    selection_board.py  SelectionBoard: floating minos, no collision, no adjacency
    entity_type.py  EntityType IntEnum: BELT, SPLITTER, BRIDGE, ASSEMBLER, DRILL, LAB, PYLON
    cargo.py     CargoType IntEnum (8 members: RED..ELECTRON). CARGO_HUES lookup dict.
    entity.py    Entity: wraps a list of Minos with entity ID + recipe_id + tick fields
                 (speed, productivity, entity_type, update_counter, update_count, defunct)
                 + cargo slot (CargoType | None) + extras slot
                 (BeltExtras | SplitterExtras | BridgeExtras | None)
                 + state slot (AssemblerState | LabState | None).
                 centroid() computes average world cell position.
                 AssemblerState: target_recipe_id, remaining_cost, cost_template.
                 LabState: target_recipe_id, idle.
                 Separate entity_id_provider.
    entity_board.py  EntityBoard: wraps MinoBoard, tracks entity membership (_entities,
                     _mino_to_entity), tick_count. Rollback-safe add() for multi-mino entities.
                     Syncs cargo visuals on add().
    tick.py      tick(entity_board) -> (int, list, list): two-phase tick driver.
                 Speed accumulation, update_counter mechanics.
                 Belt/splitter/bridge/drill/pylon/assembler/lab behaviors.
                 Intent types: PullCargoIntent, PushCargoIntent, SelfProduceIntent,
                 ConsumeCargoIntent, ProduceResearchIntent.
                 Power gating: _compute_powered_cells(), _is_powered(), PYLON_BASE_RADIUS.
                 _resolve_conflicts groups intents by contested resource (passthrough for
                 SelfProduceIntent, ProduceResearchIntent). Offset rotation via _ROT_OFFSETS.
                 Post-apply: assembler completion activates adjacent labs or produces to
                 inventory.
    recipe.py    Recipe (frozen dataclass): entity blueprint (minos, type, tier, speed,
                 productivity, cost, extras). MinoTemplate NamedTuple (species + local_transform).
                 BeltExtras (input_offset, output_offset), SplitterExtras (input_offset,
                 output_offsets tuple), BridgeExtras (input_offset, output_offset) — all frozen.
                 create_starting_recipes() builds the 7 tier-0 recipes with appropriate extras.
    player_state.py  PlayerState: recipe registry + inventory + research progress.
                     ResearchState: threshold, progress, points (mutable).
                     add_recipe(), consume(), can_place(), add_to_inventory(),
                     ensure_research(), award_research_progress().
    challenge.py     Challenge (frozen dataclass): adjacency-constraint puzzle definition.
                     make_challenge(), demand_status(), is_mino_satisfied(),
                     is_challenge_solved(), compute_all_demands().
                     Component validation: _check_single_component (non-bridge),
                     _check_bridge_components (bridge: 2 components, both touching white line).
    test_challenges.py  Hand-built test challenges for research engine validation.
                        ALL_TEST_CHALLENGES list of (name, factory) pairs.
    schedule.py      stats_for_tier(entity_type, tier) -> (speed, productivity).
                     GLOBAL_STAT_MODS: per-entity-type (speed_mult, prod_mult).
                     GLOBAL_COST_MODS: per-entity-type (ore_mult, electron_mult, time_mult).
    generator.py     generate_challenge(parent_recipe, rng) -> Challenge.
                     Tier-0: initial constraints from scratch. Tier 1+: heighten parent constraints.
    minter.py        mint_recipe(challenge, board, parent_recipe, extras) -> Recipe.
    machine_restrictions.py  Centralized tier+species restriction logic.
                     is_recipe_legal(), get_legal_recipes(), is_drill_blocked(),
                     is_drill_half_speed(), is_cargo_blocked(), is_transport_half_speed().
                     compute_footprint(board), compute_adjacent_cells(footprint, w, h).
render/
    __init__.py  Exports GridRenderer
    renderer.py  GridRenderer: grid texture, selection grid texture, ore texture, mino SSBO, camera.
                 rebind(board, selection) swaps board references and recreates textures if size changed.
    camera.py    Camera: pan/zoom/aspect, render target, shader management, zoom_at_cursor,
                 screen_to_grid, grid_to_screen (inverse transforms)
    gl_utils.py  read_shader(), tryset() helpers
    shaders/
        fullscreen_quad.vert   Standard fullscreen quad
        camera.frag            Pan/zoom/aspect + grid cell lookup + SSBO color + selection
                               overlay + selection_box frame + port overlay + ore tint + pylon power
                               + overlay circles (variable-radius, replaces old demand dots)
testing.py       Engine-level tests (no GPU required)
```

`engine/` has zero graphics dependencies and is importable standalone. `render/` depends on `engine/` (for `MAX_MINOS`, `MinoBoard`), never the reverse.

### UI Architecture

`ui.py` is pure imgui/glfw plumbing: it creates the imgui context, wires GLFW callbacks, and routes events. It owns no app-specific state. Individual UI windows are separate modules:

- **`viewport.py`** (`ViewportWindow`): Owns `viewport_hovered`, `viewport_focused`, `viewport_size`, `viewport_mouse`. Draws the viewport imgui panel. Routes mouse button and scroll events to the orchestrator, gated behind `viewport_hovered`.
- **`inventory_window.py`** (`InventoryWindow`): Shows placeable recipes grouped by EntityType. Clicking a recipe calls `orchestrator.enter_place_mode(recipe_id)`. Entries have tier-colored background tints.
- **`recipe_window.py`** (`RecipeWindow`): Recipe browser showing name, tier, speed, productivity, species, research progress bars/point counts, and "Generate Challenge" button (when research points available). Entries have tier-colored background tints.
- **`toolbar_window.py`** (`ToolbarWindow`): 10-slot hotbar with hotkeys 1-9,0. Left-click or hotkey enters placement mode. Right-click opens recipe-selection window for rebinding. Default: 1=Belt, 2=Bridge, 3=Assembler, 4=Pylon, 5=Splitter, 6=Drill, 7=Lab, 8-0=empty.
- **`recipe_selection_window.py`** (`RecipeSelectionWindow`): Shared context-sensitive recipe picker. Opens at mouse position. Three modes: "toolbar" (binds recipe to slot), "assembler" (assigns recipe to assembler, shows machine status: current recipe, remaining materials, speed, productivity), "browse" (enters placement mode / right-click context menu with Rename, Delete, Generate Challenge). Two-column layout: Transport (belt/bridge/splitter/pylon) and Production (assembler/drill/lab). Entries show inventory count with tier-colored background tints. E key toggles browse mode; right-click assembler opens assembler mode; right-click toolbar slot opens toolbar mode. In assembler mode, illegal recipes are shown greyed out (not hidden) with a hover tooltip showing species overlap, effective tier, and requirements.
- **`recipe_filter.py`** (`RecipeFilter`): Shared two-row filter component used by inventory, recipe, and recipe-selection windows. Row 1: Reset button + 7 species toggle buttons (colored by species hue; active = bright/white-mixed, inactive = dim). Filters to recipes containing all selected species. Row 2: Tier radio buttons (0-5); hides recipes below selected tier. Replaces the old "Hide low tiers" menu bar.
- **`tier_colors.py`**: Shared tier color constants (White/Green/Blue/Purple/Orange/Red for tiers 0-5) used by inventory, recipe, and recipe-selection windows.

The orchestrator reads viewport state from `self.viewport` (a `ViewportWindow` instance), not from `self.ui`.

## Controls

| Input | Action |
|---|---|
| WASD | Pan camera |
| Scroll wheel | Zoom in/out (centered on cursor) |
| Left click on mino | Select/deselect (toggle) |
| Left click on empty | Deselect all (conflict-aware) |
| Left drag on empty/board | Box select (deselect all, then select covered) |
| Left drag on selected mino | Drag-to-move (release to drop in place) |
| Right click (with selection) | Enter persistent move mode |
| Right click (move mode) | Delete selection (return to inventory), exit move mode |
| R / Shift-R | Rotate selection/ghost CCW/CW around cursor |
| X | Delete selected entities (returns to inventory if recipe-based) |
| Q (on selected entity) | Clone selection: deselect originals, fill selection with clones from inventory |
| Q (on board entity) | Pipette: clear selection, enter place mode for that entity's recipe (game) or species (research) |
| Q (on empty space) | Clear: cancel placement, deselect/delete remaining selection |
| Q (move mode) | Stamp: clone selection onto board at current position, keep moving |
| Left click (move mode) | Stamp: clone selection onto board at current position (persistent move only) |
| 1-9, 0 | Activate toolbar slot (enter placement mode for bound recipe) |
| E | Toggle recipe-selection window (browse mode); closes any open recipe-selection |
| Right click (assembler, no selection) | Open recipe-selection window (assembler mode) |
| Right click (toolbar button) | Open recipe-selection window (toolbar rebind mode) |
| Inventory button click | Enter placement mode (ghost follows cursor) |
| Left click (place mode) | Place entity; stay in place mode with new ghost (continuous placement, preserves rotation) |
| Right click (place mode) | Cancel placement |
| Escape (place mode) | Cancel placement |

### Conflict Semantics

Selected entities' minos live on the `SelectionBoard` and may overlap board minos after a move. When this happens:
- **Deselecting** a conflicted entity tries `entity_board.add(entity)`. If it fails (any mino overlaps), the entire entity stays selected.
- **Selecting** a board entity whose minos overlap any selected mino is rejected.
- This means box-select's deselect-all phase may leave some entities selected (the conflicted ones), and new selections that overlap those stuck entities are silently rejected.

### Move Mode Variants

- **Drag-to-move**: Left-drag starting over a selected mino enters move mode. Selection follows the mouse. Releasing left mouse exits move mode. Minos stay selected (even if conflicted).
- **Persistent move mode**: Right-click enters move mode. Right-click again deletes the selection (returns to inventory) and exits — matching placement mode's "empty the hand" semantic. Left-click stamps clones onto the board. Useful for rotation (R/Shift-R uses the tracking anchor in move mode).

## Data Model

### IDs
- Minos get a unique uint ID from `IdProvider` at construction (starts at 1, 0 = "empty").
- IDs are permanent -- they survive add/remove from the board.
- `IdProvider` is a module-level singleton in `engine/mino.py`.
- IDs are capped at `MAX_MINOS`. `IdProvider.next_id()` raises `RuntimeError` if exceeded.
- `IdProvider` maintains a free-list. `Mino.release()` returns the ID to the pool.
- IDs directly index the SSBO -- no indirection table. This is the core design choice.
- **Entity IDs** use a separate `IdProvider` instance (`entity_id_provider` in `engine/entity.py`). Entity IDs are a parallel namespace — they do not index the mino SSBO.

### Mino Fields
- `_id`: unique uint from IdProvider
- `shape`: Nx2 int32 array of local cell coordinates (from species, or passed directly)
- `transform`: Transform (x, y, orientation)
- `hue`: float in [0, 1). Derived from species color when constructed with a Species; random when constructed with a raw shape.
- `species`: Species object, or None for raw-shape minos (tests, future white-line cells)
- `sated`: bool (True by default)
- `placed`: bool (set by board on add/remove)

### Grid
- `MinoBoard._grid` is a numpy uint32 array, shape `(width, height)`, indexed as `_grid[x, y]`.
- 0 means empty. Non-zero values are mino IDs.
- **Display convention**: `print(board._grid.T)` gives rows=y, cols=x (visually intuitive).
- **GPU upload**: `_grid.T.tobytes()` is written to the grid texture (transposed so the texture's row-major layout matches GLSL's `texelFetch(x, y)` convention).

### SelectionBoard
- Same grid structure as MinoBoard but no collision checking and no adjacency graph.
- Minos can overlap on the selection board (they came from legal positions and transform identically).
- `translate(dx, dy)` and `rotate(anchor_x, anchor_y, direction)` move all selected minos.

### Entity
- `Entity` wraps a list of `Mino` objects with a unique entity ID (from `entity_id_provider`).
- `recipe_id: int | None` — links to the Recipe this entity was placed from. `None` for legacy/test entities.
- `entity_type: EntityType | None` — the entity's type (belt, drill, etc.). `None` for legacy/test entities.
- `speed: float` — how fast the entity ticks (default 0.0 = never fires). Copied from recipe at placement.
- `productivity: float` — type-dependent stat (default 1.0). Copied from recipe at placement.
- `update_counter: float` — accumulates `speed` each tick; fires when >= 1.0. Always starts at 0.
- `update_count: int` — monotonic count of completed updates (for deterministic tiebreaks). Always starts at 0.
- `defunct: bool` — if True, entity fires (counter consumed) but skips intent computation.
- `cargo: CargoType | None` — the cargo this entity is carrying. `None` = empty. Single-unit.
- `extras` — type-specific data copied from recipe at placement. `BeltExtras` for belts, `SplitterExtras` for splitters, `BridgeExtras` for bridges, `None` for others.
- `state` — mutable runtime state. `AssemblerState` for assemblers (target recipe, remaining cost, cost template). `LabState` for labs (target recipe, idle flag). `None` for all other types.
- Currently every entity has exactly one mino (except bridge recipes which have two). Multi-mino entities arrive in later game spec steps.
- `Entity.release()` returns the entity ID to the pool but does NOT release mino IDs (those are released separately).
- Entity has no transform of its own — its minos hold their own transforms.

### EntityBoard
- Wraps a `MinoBoard` (accessible via `entity_board.mino_board`).
- Tracks entity membership: `_entities: dict[int, Entity]` and `_mino_to_entity: dict[int, int]`.
- `tick_count: int` — global tick counter, incremented by `tick()` after each complete pass.
- `add(entity)` places all entity's minos on the MinoBoard. If any mino fails collision, all already-placed minos are rolled back.
- `remove(entity_id)` removes all minos from the MinoBoard and clears mappings.
- `entity_at(x, y)` and `entity_for_mino(mino_id)` provide lookup from grid cells or mino IDs to entities.
- The orchestrator's `_selected_entities` dict holds Entity objects while their minos are in the SelectionBoard. Entities move between `entity_board._entities` and `_selected_entities` as they are selected/deselected.

### Mino Data (GPU Mirror)
- `MinoBoard._mino_data`: `np.float32` array of shape `(MAX_MINOS, 3)`. Allocated once, never reallocated.
- Index 0 is unused (ID 0 = empty). `_mino_data[mino_id, 0]` = hue, `_mino_data[mino_id, 1]` = cargo_hue, `_mino_data[mino_id, 2]` = entity_id.
- `cargo_hue`: -1.0 = no cargo (sentinel), 0.0..1.0 = cargo hue, 1.0 = electron (rendered white).
- `entity_id`: 0.0 = no entity, >0 = the entity ID that owns this mino. Written by EntityBoard on add/remove.
- `_mino_data_dirty` / `_grid_dirty` flags gate GPU uploads. Set `True` on add/remove/cargo change, cleared by the renderer after upload.
- Marked with `// MINO_STRUCT` sentinels -- grep for this to find all sites that bake in the struct layout.

### Adjacency Graph
- `MinoBoard._graph`: `dict[int, set[int]]` -- each mino ID maps to its set of neighbor IDs.
- Two minos are neighbors iff they share at least one grid **edge** (not corners).
- The graph is always symmetric: A in graph[B] iff B in graph[A].
- Updated incrementally on add/remove (not full recomputation).

### Off-Board Cells
- Minos can hang off the board edge. Off-board cells are silently ignored.
- At least one cell must be on the board or `add()` rejects.

### Transform
- 4 cardinal rotations via pre-computed 2x2 matrices.
- `apply(local_coords)` does `local @ R^T + [x, y]` (row-vector convention).
- Orientation 0 = identity, 1 = 90 CCW, 2 = 180, 3 = 270 CCW.

## Rendering Pipeline

### Per-Frame Flow (in `Orchestrator.frame()`)
1. Camera input: `camera.update()` polls WASD keys for pan.
2. Resize: if the ImGui viewport changed size, `renderer.resize()` recreates the render target.
3. State machine updates: `_update_drag()`, `_update_move()`, or `_update_place()` depending on mode.
4. Compute `selection_box` from `drag_prev_rect` (for shader box-frame overlay).
5. Compute port cells: `_compute_port_cells()` returns input/output port world positions (only for single-entity selection with I/O ports).
5b. Recompute pylon grid: `_recompute_pylon_grid()` writes powered cells for all selected pylons into `board._pylon_grid`.
6. Render: `renderer.render(...)` uploads dirty grid/SSBO/ore/pylon data, then renders via camera.
6. Restore default framebuffer (`ctx.screen.use()`) for ImGui.
7. UI: `ui.frame()` draws viewport, Board Info, Inventory, and Recipes panels.

### GPU Resources (owned by `GridRenderer`)
- **Grid texture**: `usampler2D`, size `(width, height)`, 1 component, `u4` dtype. NEAREST filtering. Texture unit 0.
- **Selection grid texture**: same format/size, for the selection overlay. Texture unit 1.
- **Ore texture**: `usampler2D`, size `(width, height)`, 1 component, `u1` dtype. 0=no ore, 1-8=CargoType+1. Texture unit 2.
- **Mino SSBO**: `std430` buffer, binding 0. `MAX_MINOS * 12` bytes (three floats per mino: hue + cargo_hue + entity_id). `// MINO_STRUCT`
- **Pylon texture**: `usampler2D`, size `(width, height)`, 1 component, `u1` dtype. 0=unpowered, 1=powered. Texture unit 4.
- **Camera**: owns the render target framebuffer (RGBA texture), the shader program, and the fullscreen-quad VAO.

### Fragment Shader (`render/shaders/camera.frag`)
Single-pass: pan/zoom/aspect math produces a UV, converted to an integer cell coordinate via `texelFetch` on the grid texture. The cell's mino ID indexes into the SSBO to get the hue, which is converted to RGB via `hsv2rgb(hue, 0.8, 1.0)`. If the mino's `cargo_hue >= 0.0`, a centered colored dot (inner 40% of cell) is drawn using the cargo hue color. Selection grid wins where non-zero, with tint indicating placement legality (white=legal, red=conflict). A `selection_box` uniform draws a 1-pixel-wide white frame when active. Port overlay: `port_count` and `ports[8]` uniforms render cyan (input) or orange (output) diamond shapes at I/O port positions when exactly one entity is selected. Empty cells (ID 0) check the ore texture — ore cells render as desaturated tinted background; non-ore empty cells render near-black. Pylon power overlay: `pylon_tex` texture lookup; powered cells get a blue tint with softer alpha on boundary cells (those with an unpowered orthogonal neighbor). Overlay circles: `overlay_count` and `overlays[64]` vec4 uniforms render variable-radius colored circles at pre-computed positions (x, y, hue, radius). Used for research demand circles and game-mode assembler status circles. Text labels rendered separately via imgui drawlist in `text_overlay.py`. Out-of-bounds renders dark gray.

### Zoom
Scroll-wheel zoom via `Camera.zoom_at_cursor()`. The math keeps the grid cell under the cursor fixed by adjusting `center_x/y` simultaneously with the zoom level: `center_new = center_old + ndc * (1/(2*zoom_old) - 1/(2*zoom_new))`.

### MINO_STRUCT Convention
Every site that assumes the per-mino data layout is marked with `// MINO_STRUCT` (GLSL) or `# MINO_STRUCT` (Python). To add fields (e.g. saturation, species):
1. Grep `MINO_STRUCT` across the codebase.
2. Update the GLSL struct, SSBO buffer size, CPU-side `_mino_data` dtype, `Board.add()` writes, and any field reads.
3. Mind std430 alignment (vec3 -> 16 bytes; prefer scalars/vec2/vec4).

## Design Decisions

| Decision | Choice | Rationale |
|---|---|---|
| ID assignment | IdProvider singleton at Mino construction | Permanent identity, survives board add/remove |
| IDs = SSBO indices | No indirection table | Simple, O(1), avoids mapping overhead |
| MAX_MINOS cap | RuntimeError on exceed | Sizes the SSBO; one wasted slot at index 0 |
| Graph structure | `dict[int, set[int]]` | O(1) lookup, no dependencies, easy to serialize |
| Grid dtype | `np.uint32` | Matches ID type, direct GPU texture upload |
| Off-board handling | Ignore silently | Flexible for edge-hanging pieces |
| Rotation math | Pre-computed `_ROT` matrix array | O(1), no trig, vectorized via numpy |
| Dirty flags | `_grid_dirty`, `_mino_data_dirty` | Skip GPU uploads when nothing changed |
| Single draw call | Fullscreen quad + fragment shader | Work proportional to pixels, not mino count |
| engine/ isolation | Zero graphics imports | Importable standalone, testable without GPU |
| Viewport extraction | `viewport.py` owns panel + event routing | Each UI window is self-contained; scales to multiple windows |
| Conflict semantics | Silent failure on deselect/select | Allows conflicted selections without crashing |
| Entity wraps MinoBoard | EntityBoard delegates grid/collision to MinoBoard | MinoBoard unchanged; entity layer is additive |
| Separate entity ID namespace | entity_id_provider is a separate IdProvider instance | Entity IDs don't conflict with mino IDs; each can be used as SSBO indices independently |
| Mino dual-path constructor | `Mino(species)` or `Mino(shape_array)` | Species provides shape+hue; raw path preserves test compat and supports future special minos |
| Species color as hue float | `Species.hue: float`, not CargoType | CargoType doesn't exist yet (Step 5); hue is what rendering needs directly |
| Recipe has full spec shape | Inert defaults for future fields (extras, research_*) | Avoids breaking refactor when later steps activate those fields |
| Entity.recipe_id not full Recipe ref | `int \| None` instead of `Recipe` object | Minimal link; Recipe looked up from PlayerState when needed |
| Ghost via SelectionBoard | Placement ghost reuses existing selection overlay | Zero shader changes; white/red conflict tinting works automatically |
| Delete returns to inventory | X key checks `recipe_id`, calls `add_to_inventory()` | Natural UX; entities are not permanently destroyed |
| Cost dict uses placeholder keys | `dict` with string keys until CargoType (Step 5) | `cost` is never checked in Step 3; field shape matches spec |
| Entity.cargo is single-unit | `CargoType \| None`, not a dict | Spec Section 3.3: each entity holds exactly one unit of cargo |
| Entity.extras copied from recipe | `extras` field on Entity, not looked up from PlayerState | Tick driver only has access to EntityBoard, not PlayerState; avoids coupling |
| Belt I/O offsets in BeltExtras | `input_offset` and `output_offset` are local coordinates | Rotated to world coords at intent time using same math as Transform |
| Intent types are dataclasses | PullCargoIntent, PushCargoIntent | Simple, distinguishable, extensible for future behaviors |
| Conflict resolution via grouping | Group by contested resource, winner = `update_count % N` | Deterministic, fair, no priority bias; backward-compatible with belt chains (group size 1) |
| Splitter round-robin discipline | Fallthrough when active output blocked | Both outputs can pull; conflict resolution handles round-robin when both compete |
| Bridge teleport is emergent | Single cargo slot + separated I/O offsets | No special teleport code needed; reuses belt pull/push pattern |
| Assembler completion in post-apply | Direct state mutation, not a separate intent phase | Follows existing post-apply pattern; simpler than a third intent phase |
| Lab activation via assembler | Assembler activates any adjacent idle lab, passes recipe ID | Labs don't need pre-assigned recipes; simplifies UX |
| Research state on PlayerState | `research: dict[int, ResearchState]` separate from frozen Recipe | Recipe is frozen; research progress is mutable player-level state |
| Research threshold escalation | `ceil(threshold * 1.5)` after each point | Increasing difficulty per spec; default `10 * (tier + 1)` |
| Lab productivity simple 1:1 | One assembler completion = one lab activation | All starting recipes have productivity 1.0; TODO for non-1.0 values |
| Port visualization via uniforms | `port_count` + `ports[8]` vec3 uniforms | Small fixed-size data (max 3 ports for splitter); no new textures needed |
| Dual board mode | `board_mode: "game" \| "research"` swaps board triple references | Game state preserved across switches; no need to serialize/restore |
| Separate board instances | Game and research are independent MinoBoard/EntityBoard/SelectionBoard triples | Clean separation; no risk of cross-contamination between game and research state |
| Shared mino ID pool | Both boards draw from global `id_provider` | IDs never collide because each board's grid texture only references its own minos |
| Research minos as entities | Single-Mino entities with `recipe_id=None` on research board | Reuses all existing selection/move/delete/place infrastructure |
| Overlay circles via uniforms | `overlay_count` + `overlays[64]` vec4 uniforms (x, y, hue, radius) | Variable-radius circles for research demands and game assembler status; replaces old fixed-radius demand dots |
| renderer.rebind() | Recreates textures on board dimension change, forces dirty flags | Clean mode switch without destroying/recreating the entire renderer |
| Single-selection port overlay | Ports only shown for exactly one selected entity | Avoids visual clutter |
| Pylon overlay via texture | `_pylon_grid` + `pylon_tex` texture, cell-based expansion | Matches footprint shape; supports multi-pylon selection |
| Cargo visual via MINO_STRUCT | Second float `cargo_hue` in SSBO, rendered as centered dot | No separate overlay pass; leverages existing single-pass shader |
| Entity speed default 0.0 | Test/legacy entities never fire | Safe default; active entities get speed from recipe at placement |
| tick() is a free function | `engine/tick.py` exports `tick(entity_board)` | Tick driver is simulation logic, not spatial bookkeeping; keeps EntityBoard focused |
| tick_count on EntityBoard | Single integer, incremented by tick() | Simplest place for global tick state; avoids a separate TickState object |
| Tick UI in Board Info panel | Step Tick button + tick counter in existing panel | Avoids a new window class for a single button |

## Future Plans

See `docs/GAME_SPEC.md` for the full game specification. Implementation follows the 13-step plan in Section 10 of that spec. Steps 1-12 are complete. Upcoming steps:

- **Step 13**: Recipe limits (max 3 per entity type), defunct handling, recipe deletion prompt.
- **Future**: Extend single-selection port overlay to work with multiple selections (pylon overlay already supports multi-selection).

### TELOS: GPU Port
The long-term vision is to port the core engine to GLSL compute shaders and VRAM data structures. Heavy operations -- rendering, collision/legality, transforms, adjacency, cellular automata rules -- should all happen on GPU for boards with thousands of minos.

## For Future Claudes

When working on this project:
1. The engine (`engine/`) must stay free of graphics imports. `render/` depends on `engine/`, never the reverse. Engine should also remain free of UI coupling. It should be a standalone import that we control/visualize/interact with but that should be capable of functioning on its own.
2. IDs start at 1, never repeat, and directly index the SSBO. Don't add an indirection table.
3. Grid convention is `_grid[x, y]` -- x is the first axis. This is intentional (math convention), not a bug. The grid is uploaded transposed (`_grid.T.tobytes()`) so GLSL `texelFetch(x, y)` works correctly.
4. The adjacency graph is symmetric. Every method that modifies it must maintain symmetry.
5. Off-board cells being silently ignored is a feature, not a bug. It enables edge-hanging pieces.
6. Grep `MINO_STRUCT` to find every site that bakes in the per-mino data layout. Update all of them when adding fields.
7. The camera's pan/zoom/aspect math is proven correct. Don't rewrite it. `zoom_at_cursor()` uses the same math.
8. `_mino_data` is allocated once at `MAX_MINOS` size. Never reallocate. Modify in place.
9. The renderer uses a single fullscreen-quad draw call. Don't add per-mino draw calls or instanced rendering.
10. New UI windows should follow the `viewport.py` pattern: own their imgui panel, own their hovered/focused state, route events to the orchestrator with their own gating logic.
11. Conflict semantics: deselection can fail (entity stays selected), selection can be rejected (entity stays on board). Both are silent. This is intentional.
12. The orchestrator operates on entities, not bare minos. All select/deselect/delete flows go through `_select_entity()`, `_deselect_entity()`, and `_selected_entities`. Don't bypass the entity layer.
13. `EntityBoard` wraps `MinoBoard` — it does not replace it. The renderer and UI access `entity_board.mino_board` directly. Don't duplicate MinoBoard state in EntityBoard.
14. Entity IDs and Mino IDs are separate namespaces with separate `IdProvider` instances. Don't mix them.
15. The Mino constructor is dual-path: `Mino(species, transform)` or `Mino(raw_shape, transform)`. Species-based minos get shape and hue from the species. Raw-shape minos have `species=None` and random hue. Species hue values are stored directly as floats; when `CargoType` arrives (Step 5), derive hue from it.
16. See `docs/GAME_SPEC.md` for the full game spec. Implementation follows its 13-step plan (Section 10). Steps 1-12 complete.
17. Recipes are frozen dataclasses. To "modify" a recipe, create a new one. Recipe IDs are sequential integers from `_mint_recipe_id()` in `engine/recipe.py`.
18. `PlayerState` lives in `engine/player_state.py` — pure data, no UI. The orchestrator owns a `PlayerState` instance and passes it to UI windows.
19. Placement mode is a third orchestrator mode (`"place"`) alongside `"select"` and `"move"`. The ghost entity's minos live on the `SelectionBoard`. Don't create a separate rendering path for ghosts.
20. When deleting entities, check `entity.recipe_id` — if non-None, return to inventory via `player_state.add_to_inventory()`. This preserves the player's resources.
21. `inventory_window.py` and `recipe_window.py` follow the `viewport.py` pattern. They are drawn by `ui.py`'s `frame()` method and wired via `UIBase.bind()`.
22. The tick driver (`engine/tick.py`) is a free function `tick(entity_board)`, not a method on EntityBoard. It iterates entities in ascending ID order for determinism. `_compute_intent()` and `_apply_intent()` are the dispatch points for future behaviors (Step 5+).
23. Entity's `update_counter` accumulates `speed` each tick, fires when >= 1.0, then subtracts 1.0 (excess clamped to 0). `update_count` increments for every fired entity, even defunct ones. This counter is used for deterministic tiebreaking (`update_count % option_count`).
24. Entities created without a recipe (tests, legacy) have `speed=0.0` and `entity_type=None`. They never fire during tick simulation. Always pass `entity_type`, `speed`, and `productivity` when creating entities from recipes.
25. Selected entities (in SelectionBoard) are not in `entity_board._entities`, so they are automatically excluded from tick processing. No special handling needed.
26. `CargoType` (IntEnum, 8 members) lives in `engine/cargo.py`. `CARGO_HUES` maps CargoType to float hue (None for ELECTRON = white). Cargo is a single-unit slot on Entity (`cargo: CargoType | None`).
27. All entity behaviors (belt, splitter, bridge, drill, pylon) are implemented inline in `engine/tick.py`. The dispatch point is `_compute_intent()` which switches on `entity.entity_type`.
28. `BeltExtras`, `SplitterExtras`, `BridgeExtras` (frozen dataclasses) store I/O offsets as `(x, y)` tuples in local coordinates. These are rotated to world coordinates at intent time using `_ROT_OFFSETS` in tick.py — the same rotation math as `Transform._ROT`. Verify rotation consistency if either changes. `SplitterExtras.output_offsets` is a tuple of tuples (multiple outputs).
29. `Entity.extras` is set from `recipe.extras` at placement time (in `manager.py`'s `enter_place_mode`). If you add a new extras type for another entity type, the pattern is: create a frozen dataclass, set it on the recipe in `create_starting_recipes()`, read it in `_compute_intent()`, and add an `isinstance` branch in `_compute_port_cells()` for port visualization.
30. Cargo visuals are driven by `_mino_data[mino_id, 1]` (cargo_hue). The shader draws a centered dot in the inner 40% of the cell when `cargo_hue >= 0.0`. Cargo hue is synced via `_sync_cargo_visual()` in tick.py (after intent application) and `EntityBoard._sync_cargo_visual()` (after add). When spawning cargo via debug UI, the sync happens automatically when the entity is deselected back to the board (via `EntityBoard.add()`).
31. Intent conflict resolution groups pull intents by `source_id` and push intents by `target_id`. For each conflict group with N > 1 bidders, bidders are sorted by entity ID (determinism) and the winner is picked via `contested_entity.update_count % N`. For belt-only chains this is a no-op (all groups have 1 bidder). The `_resolve_conflicts()` function in tick.py handles this.
32. The debug "Spawn Cargo" UI in Board Info appears when there are selected logistics entities (belt, splitter, bridge) with `cargo is None`. It sets `entity.cargo` directly on the selected entity (which is in SelectionBoard, not MinoBoard). The visual sync happens when the entity is deselected back to the board.
33. Port visualization uses uniform-based rendering: `port_count` (int) and `ports[8]` (vec3: x, y, type). Type 0.0 = input (cyan), 1.0 = output (orange). Computed per-frame by `Orchestrator._compute_port_cells()` using `isinstance` checks on entity extras. Only active for single-entity selection. Pylon power overlay uses a separate texture (`pylon_tex`, texture unit 4) written by `_recompute_pylon_grid()` for all selected pylons.
34. Splitter round-robin is handled by conflict resolution, not by `_find_pull_sources`. Any downstream belt can attempt to pull from a splitter. When both outputs compete, `_resolve_conflicts()` picks the winner via `source.activation_count % bidder_count`. When only one output can pull (the other is full or absent), it gets the cargo immediately — no blocking.
35. Bridge "teleport" is emergent: bridge has a single cargo slot and its I/O offsets span the gap between its two mino components. No special teleport code exists — the same pull/push intent application works because it operates on entity IDs, not spatial positions.
36. Ore layer is sparse: `MinoBoard._ore` dict + `_ore_grid` uint8 array (mirrored for GPU upload). Encoding: 0=no ore, `CargoType.value + 1`=ore. Ore is infinite (drill extraction never consumes it). The ore texture is uploaded transposed like all other grid textures.
37. `SelfProduceIntent` is the intent type for drill and pylon self-production. It passes through conflict resolution uncontested (no grouping). Applied in `_apply_intent` by setting `entity.cargo` directly.
38. Power gating: `_POWER_GATED_TYPES = {DRILL, ASSEMBLER, LAB}`. At tick start, `_compute_powered_cells()` builds a frozenset of powered cells by expanding each pylon's footprint by K orthogonal steps (`K = int(productivity * PYLON_BASE_RADIUS)`). Entity fires (update_count increments) even when unpowered — only intent computation is skipped. `PYLON_BASE_RADIUS = 3.0` in `engine/tick.py`. `expand_footprint()` in tick.py is the shared BFS expansion utility used by both tick power gating and the visual overlay in `manager.py`.
39. Pylon footprint expansion: `expand_footprint(footprint, k, w, h)` in `engine/tick.py` does K-step BFS from footprint cells using orthogonal neighbors. Used by both `_compute_powered_cells` (tick) and `_recompute_pylon_grid` (overlay). Keep these call sites consistent.
40. `Entity.state` is `AssemblerState | LabState | None`. Assemblers get `AssemblerState()` at placement, labs get `LabState()`. State is mutable — the tick driver modifies it in place. `AssemblerState` tracks `work_remaining` (ticks left on current craft) and `work_duration` (total work ticks, pre-computed at assignment). `LabState` tracks `work_remaining` (0 = ready, >0 = working).
41. Assembler completion logic is in post-apply via `_assembler_complete()` helper. After gathering all ingredients, the assembler resets `remaining_cost` and enters working state (`work_remaining = work_duration`). Each fired tick decrements `work_remaining`. On reaching 0: checks for any adjacent ready lab (`work_remaining == 0`), activates one via round-robin (`activation_count % len`), sets the lab's `work_remaining` and passes the assembler's `target_recipe_id`. If no ready lab, recipe goes to `produced_recipe_ids`. While working, the assembler can still consume cargo for the next craft.
42. `tick()` returns a 3-tuple: `(fired_count, produced_recipe_ids, research_recipe_ids)`. The orchestrator unpacks all three. `produced_recipe_ids` go to inventory, `research_recipe_ids` go to `award_research_progress()`.
43. Research progress is tracked on `PlayerState.research: dict[int, ResearchState]`, NOT on the frozen Recipe object. The Recipe's `research_threshold/progress/points` fields are inert defaults at 0. Use `player_state.ensure_research(recipe_id)` to get or create the mutable state.
44. Labs have no recipe assignment UI — they accept any recipe from an adjacent assembler on activation. Board Info shows ready/working status when a lab is selected. Labs count down `work_remaining` each fired tick; when it reaches 0, emit `ProduceResearchIntent` and return to ready. While working, labs cannot accept another assembler completion.
45. `ProduceResearchIntent` passes through conflict resolution uncontested (same as `SelfProduceIntent`). It's collected into `research_recipe_ids` during `_apply_intent`.
46. The orchestrator has a top-level `board_mode` ("game"/"research") that is distinct from the interaction `mode` ("select"/"move"/"place"). Switching board mode swaps `self.board`, `self.entity_board`, and `self.selection` to point at the appropriate triple, then calls `renderer.rebind()`. Both triples exist for the orchestrator's full lifetime.
47. Research board minos are single-Mino entities with `recipe_id=None` and `entity_type=None`. They reuse all existing placement/selection infrastructure. In research mode, `_place_confirm` skips inventory consumption and `_delete_selection` skips inventory return.
48. `Challenge` is a frozen dataclass in `engine/challenge.py`. Constraint evaluation functions (`demand_status`, `is_challenge_solved`, `compute_all_demands`) operate on MinoBoard's adjacency graph via `board.get_neighbs()`. They are pure engine functions with no rendering dependency.
49. `renderer.rebind(board, selection)` handles board dimension changes by releasing and recreating GPU textures. It forces all dirty flags so the next `render()` uploads everything. Called during mode switch.
50. Overlay circles use `overlay_count` + `overlays[64]` vec4 uniforms (x, y, hue, radius). CPU pre-computes positions and variable radii, shader renders circles. Research mode: demand circles in polygon layout per entity. Game mode: assembler recipe circles. Text labels rendered via `text_overlay.py` using imgui foreground drawlist and `Camera.grid_to_screen()`. Both layers toggled independently via Board Info checkboxes.
51. The research loop has four orchestrator interaction modes: `"select"`, `"move"`, `"place"`, and `"io_pick"`. The `io_pick` mode is entered after solving a belt/splitter/bridge challenge and clicking "Complete & Mint". It reuses the port overlay for picked input/output ports and the overlay circle system for highlighting unpicked adjacent cells.
52. `Recipe.source_constraints` stores the challenge constraints that produced the recipe. Tier-0 recipes have `None`. The generator uses this to heighten constraints for the next tier (+1 to a random edge, 25% chance to add a new species).
53. I/O extras offsets must be relative to `minos[0]`'s world position, not the footprint origin. The tick driver computes world coords via `_world_offset(offset, orientation, entity.minos[0].transform.x/y)`. The minter's `_adjust_extras()` subtracts `placed_minos[0].transform` to produce local offsets.
54. White-line minos (bridge challenges) are species=None entities with `hue=1.0` placed directly on the research entity board. The shader renders `hue >= 0.999` as light gray. They are immovable: `_select_entity()` rejects entities where all minos have `species is None`. `clear_research_board()` re-places them after clearing if the active challenge has white-line cells.
55. Component validation in `is_challenge_solved()`: non-bridge challenges require exactly 1 connected component among placed minos. Bridge challenges require exactly 2 components, and each component must have at least one mino adjacent to a white-line cell (prevents illegally long bridges).
56. `savegames.py` handles full game state serialization to JSON. On save: deselects all entities, cancels modes, serializes both entity boards, player state, ore, challenge, ID providers, toolbar slots. On load: clears everything, resets ID providers, recreates objects (Mino/Entity constructors consume throwaway IDs which are immediately overwritten with saved values), restores ID provider `_next`/`_free` after all objects are created, rebinds renderer. JSON int-key caveat: all dict keys with int originals must be converted back from strings during deserialization. Extras use type tags (`"belt"`, `"splitter"`, `"bridge"`, `"single_output"`) for polymorphic deserialization.
57. Overlay text color is adaptive via `_overlay_text_color(hue)` in `manager.py`. Returns black `(0,0,0)` for light circle hues (red, orange, yellow, green, cyan) and white `(1,1,1)` for dark hues (blue, purple). Threshold is hue-range-based: hues in (0.55, 0.90) get white text, everything else gets black.
58. `Entity.tier` stores the recipe tier at placement time (default 0 for test/legacy entities). Used by `engine/machine_restrictions.py` for all tier-based restriction checks. Serialized in savegames with backward-compatible default of 0 for old saves.
59. Machine restrictions are centralized in `engine/machine_restrictions.py`. All restriction logic lives there — tick.py, recipe_selection_window.py, and manager.py import and call its functions. The module is pure engine code with no UI dependencies. Key functions: `is_recipe_legal(entity, recipe)` for assembler/lab tier+species checks, `is_drill_blocked/is_drill_half_speed` for drill-ore color checks, `is_cargo_blocked/is_transport_half_speed` for belt/bridge/splitter cargo color checks. Electrons are always immune to transport restrictions. Half-speed is implemented by skipping every other fired tick (`activation_count % 2 == 0`).
60. `tick()` accepts an optional `recipes` dict parameter (from `player_state.recipes`). This is passed through to `_assembler_complete` so lab legality can be checked against the actual Recipe object at activation time.
