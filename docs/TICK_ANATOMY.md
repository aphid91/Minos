# Tick Anatomy -- What Happens Every Frame and Every Tick

This document describes the per-frame and per-tick execution of the Minos engine with an eye toward performance scaling as entity count grows. It is intended to be self-contained -- readable without the code open.

Variable conventions: **N** = total entities, **P** = pylon count, **K** = pylon expansion radius (typically 3-9), **F** = average footprint cells per entity (typically 4-12), **T** = transport entities (belt/splitter/bridge), **A** = assembler count, **D** = average mino degree in adjacency graph (~4-8).

---

## 1. Frame Loop

`Orchestrator.frame(dt)` in `manager.py:1727` runs once per rendered frame (~60 Hz target). Everything below happens every frame.

### 1.1 Tick Execution

If unpaused, calls `_step_game_tick()` (`manager.py:1643`) for `ticks_per_frame` iterations (default 1). The game board always ticks, even during research mode. Each call invokes `tick(entity_board, recipes)` (`engine/tick.py:577`) and routes output recipe IDs to inventory/research.

**Cost**: See Section 2 (tick anatomy). Multiplied by `ticks_per_frame`.

### 1.2 Camera Update

`camera.update()` polls WASD via `glfw.get_key()`, adjusts `center_x/y` by `PAN_SPEED * dt / zoom`.

**Cost**: O(1). Negligible.

### 1.3 Render Target Resize

Checks if viewport dimensions changed. If so, `renderer.resize()` recreates the framebuffer texture.

**Cost**: O(1) check per frame. Resize is rare.

### 1.4 Selection State Machine

Dispatches to `_update_drag()`, `_update_move()`, or `_update_place()` based on interaction mode.

- **Drag**: Tracks rectangle bounds. O(1).
- **Move**: Compares mouse cell to last, calls `selection.translate(dx, dy)` which loops all selected minos 3x (zero old cells, update transforms, stamp new cells). O(selected minos).
- **Place**: Moves ghost entity to cursor. O(ghost minos).

**Cost**: O(1) or O(selected minos). Usually small.

### 1.5 Port Grid Recomputation -- EVERY FRAME

`_recompute_port_grid()` (`manager.py:1112`) **unconditionally** zeros the entire `board._port_grid` array then iterates ALL entities on the entity board (plus selected entities and the ghost entity). For each entity with extras, it computes footprint cells and writes adjacency masks for output ports.

```
Zero _port_grid: O(W*H) where W,H = board dimensions (64x64 = 4096 cells)
Iterate entities: O(N * F)  -- each entity's minos' world_cells
Set _port_dirty = True
```

**Cost**: **O(N * F) per frame.** This is a significant cost that runs unconditionally -- even when no entities have changed. At 3000 entities with F=4, that's 12,000 iterations per frame with set operations, world_offset calls, and grid writes.

### 1.6 Pylon Grid Recomputation -- EVERY FRAME

`_recompute_pylon_grid()` (`manager.py:1175`) zeros `board._pylon_grid` and iterates **selected** entities (not all entities). For each selected pylon, it collects footprint cells and runs BFS expansion by K steps via `expand_footprint()`.

**Cost**: O(W*H) for the zero + O(S_pylon * K^2) where S_pylon = selected pylons. Usually 0-2 pylons selected, so this is cheap in practice.

### 1.7 Overlay Computation -- EVERY FRAME

`_compute_overlays()` (`manager.py:1538`) dispatches to game or research mode:

- **Game mode**: Iterates ALL entities in `_game_entity_board._entities` to find assemblers with assigned recipes, computes centroid position for each. Caps at 64 overlay circles.
- **Research mode**: Calls `compute_all_demands()` which iterates ALL minos on the research board, aggregating adjacency demands by entity. Arranges circles in polygon layout per entity.

**Cost**: **O(N) per frame** (game mode). Always runs, even when no assemblers changed. Research board is smaller (32x32) so less impactful.

### 1.8 GPU Uploads (Dirty-Flag Gated)

`renderer.render()` (`render/renderer.py:114`) checks 6 dirty flags and uploads only changed data:

| Resource | Dirty Flag | Upload Size | Trigger |
|---|---|---|---|
| Grid texture | `_grid_dirty` | W*H*4 bytes | Entity add/remove |
| Selection grid | `selection._grid_dirty` | W*H*4 bytes | Selection change, translate, rotate |
| Mino SSBO | `_mino_data_dirty` | MAX_MINOS*12 bytes (144KB) | Cargo change, entity add/remove |
| Ore texture | `_ore_dirty` | W*H bytes | Ore placement (rare) |
| Port texture | `_port_dirty` | W*H bytes | **Every frame** (see 1.5) |
| Pylon texture | `_pylon_dirty` | W*H bytes | **Every frame** (see 1.6) |

**Note**: Port and pylon textures are uploaded **every frame** because their grids are unconditionally recomputed. The mino SSBO is uploaded as a **full buffer** (all MAX_MINOS entries) whenever any cargo changes -- there's no partial update.

### 1.9 Render Call

Single fullscreen-quad draw call. The fragment shader runs per-pixel and does:

- Grid/selection texture lookups
- SSBO fetch for mino hue/cargo
- 8-neighbor border distance field
- Ore/port/pylon texture lookups
- Loop over up to 64 overlay circles (distance calculations per fragment)

**Cost**: Proportional to pixel count (viewport resolution), not entity count. GPU-bound.

### 1.10 UI Frame

`ui.frame()` draws all imgui panels (Board Info, Inventory, Recipes, Toolbar, etc). Text overlay renders up to 64 labels via imgui drawlist.

**Cost**: Dominated by imgui rendering. Scales with number of visible UI elements, not entity count.

---

## 2. Tick Anatomy

`tick(entity_board, recipes)` in `engine/tick.py:577`. One tick = one simulation step. Default: 1 tick per frame.

### 2.1 Entity Sort

```python
entities = sorted(entity_board._entities.values(), key=lambda e: e.id)
```

Sorts all entities by ascending ID for deterministic iteration order. Required for reproducible conflict resolution.

**Cost**: **O(N log N) per tick.** At 3000 entities, this is ~35,000 comparisons per tick. Python's `sorted()` on a list of objects with lambda key extraction is not fast.

### 2.2 Power Cell Precomputation

`_compute_powered_cells()` (`engine/tick.py:454`):

1. Iterate ALL entities to find pylons: O(N)
2. For each pylon, collect footprint cells: O(minos * cells_per_mino)
3. Compute K = `int(productivity * prod_mult * PYLON_BASE_RADIUS)` (PYLON_BASE_RADIUS = 3.0)
4. Run `expand_footprint()` (`engine/tick.py:433`) -- BFS expansion for K steps: O(K^2) cells generated per pylon
5. Union all expanded cells into `powered` set
6. Freeze into `frozenset`

**Cost**: **O(N) + O(P * K^2) per tick.** With K=3 and typical pylons, each pylon generates ~37 cells. 50 pylons = ~1850 set insertions plus the O(N) scan. The frozenset conversion is O(|powered|).

### 2.3 Phase 1: Intent Computation

For each entity in sorted order (`engine/tick.py:612-631`):

1. **Speed accumulation**: `update_counter += speed * speed_mult`. O(1).
2. **Fire check**: If `update_counter < 1.0`, skip. Most entities skip here if speed < 1.0.
3. **Counter consume**: Subtract 1.0, clamp excess to 0. O(1).
4. **Defunct check**: Skip intent computation if defunct. O(1).
5. **Power gating**: For drill/assembler/lab, call `_is_powered()` (`engine/tick.py:486`) which iterates entity footprint cells and checks membership in `powered_cells` frozenset. O(F) per entity, O(1) per cell (frozenset lookup).
6. **Intent dispatch**: `_compute_intent()` switches on `entity.entity_type`:

#### Belt / Splitter / Bridge Intent

`_find_pull_sources()` (`engine/tick.py:133`):

1. Build footprint set from all minos' world_cells: O(F)
2. For each footprint cell, scan 4 orthogonal neighbors: O(F * 4)
3. For each neighbor cell, call `entity_board.entity_at(x, y)`: O(1) grid lookup
4. Check if adjacent entity's output port overlaps our footprint: O(1-2) per entity (world_offset rotation + set membership)

Then: sort sources by ID if multiple (rare), pick via `activation_count % len(sources)`, check machine restrictions.

**Cost per transport entity**: O(F * 4) = O(16-48) operations. Bounded by small footprints.

**Total for all transports**: O(T * F * 4) per tick.

#### Drill Intent

Scan footprint for ore types via `mino_board.ore_at()` (dict lookup). Pick via sorted + modulo. Check restrictions.

**Cost per drill**: O(F). Small.

#### Pylon Intent

O(1). If empty, produce ELECTRON.

#### Assembler Intent

`_adjacent_entities()` (`engine/tick.py:350`): Traverse the mino adjacency graph. For each mino in the entity, iterate its neighbors in `_graph`, map mino IDs to entity IDs via `_mino_to_entity`, deduplicate.

Then: for each adjacent entity with cargo matching `remaining_cost`, emit `ConsumeCargoIntent`.

**Cost per assembler**: O(minos * D) where D = average mino degree. Typically O(3 * 6) = O(18).

#### Lab Intent

O(1). Decrement `work_remaining`, emit `ProduceResearchIntent` on completion.

### 2.4 Phase 2: Conflict Resolution + Application

`_resolve_conflicts()` (`engine/tick.py:497`):

1. Group `PullCargoIntent` and `ConsumeCargoIntent` by `source_id`: O(I)
2. `SelfProduceIntent` and `ProduceResearchIntent` pass through uncontested
3. For each conflict group with >1 bidders: sort by entity ID, pick winner via `source.activation_count % N_bidders`

**Cost**: O(I + sum(B * log B)) where I = total intents, B = bidders per group. In practice bidder groups are small (1-4), so effectively O(I).

`_apply_intent()` (`engine/tick.py:697`) per resolved intent:

- **PullCargoIntent**: Transfer cargo (2 entity lookups, 2 cargo assignments, 2 `_sync_cargo_visual()` calls)
- **SelfProduceIntent**: Set cargo (1 entity lookup, 1 assignment, 1 visual sync)
- **ConsumeCargoIntent**: Remove source cargo, decrement `remaining_cost` (2 lookups, dict mutation, 1 visual sync)
- **ProduceResearchIntent**: Append to output list. O(1).

**`_sync_cargo_visual()`** (`engine/tick.py:196`): For each mino in the entity, write `cargo_hue` to `_mino_data[mino_id, 1]`, set `_mino_data_dirty = True`.

**Cost per sync**: O(minos_per_entity). Typically 1-2.

**Note**: Each visual sync sets the dirty flag, which triggers a **full SSBO upload** (all MAX_MINOS * 12 bytes = 144KB) on the next render. There is no partial SSBO update -- even one cargo movement causes a full 144KB upload.

### 2.5 Post-Apply: Assembler Completion

For each fired assembler with an assigned recipe (`engine/tick.py:651-668`):

1. If working: decrement `work_remaining`. On reaching 0: call `_assembler_complete()`.
2. If not working and all ingredients gathered: reset `remaining_cost = dict(cost_template)` (dict copy), start `work_remaining = work_duration`.

`_assembler_complete()` (`engine/tick.py:541`):

1. Call `_adjacent_entities()` to find neighbors: O(minos * D)
2. Filter to ready labs with legal recipe: O(adjacent count)
3. Sort filtered labs by ID: O(L log L) where L = adjacent labs
4. Pick via round-robin, activate chosen lab (or produce to inventory)

**Cost**: O(A_fired * (minos * D + L log L)) per tick. A_fired = assemblers that fired, L typically 0-4.

### 2.6 Tick Counter

`entity_board.tick_count += 1`. O(1).

---

## 3. Scaling Table

All operations with O(N) or worse complexity. N = total entities, F = avg footprint cells, P = pylons, K = pylon radius, T = transport entities, A = assemblers, I = intents generated.

| Operation | Complexity | Location | Frequency |
|---|---|---|---|
| Entity sort | O(N log N) | `tick.py:595` | Per tick |
| Power cell scan | O(N) | `tick.py:454` | Per tick |
| Pylon BFS expansion | O(P * K^2) | `tick.py:433` | Per tick |
| Speed accumulation loop | O(N) | `tick.py:612` | Per tick |
| Transport pull-source scan | O(T * F * 4) | `tick.py:133` | Per tick (fired only) |
| Assembler adjacency scan | O(A * minos * D) | `tick.py:350` | Per tick (fired only) |
| Conflict resolution | O(I) amortized | `tick.py:497` | Per tick |
| Intent application | O(I) | `tick.py:697` | Per tick |
| Cargo visual sync | O(cargo_moves * minos) | `tick.py:196` | Per tick |
| Mino SSBO upload | O(MAX_MINOS) = 144KB | `renderer.py:114` | Per frame if any cargo moved |
| Port grid recompute | **O(N * F)** | `manager.py:1112` | **Every frame** |
| Port texture upload | O(W * H) | `renderer.py:114` | **Every frame** |
| Overlay computation | O(N) | `manager.py:1538` | **Every frame** |
| Pylon grid zero | O(W * H) | `manager.py:1175` | Every frame |

### Key Observations

1. **Port grid recompute is the only O(N) per-frame cost outside of tick.** It runs unconditionally even when no entities changed. This is likely a significant fraction of frame time at high entity counts.

2. **Entity sort is O(N log N) per tick** using Python's `sorted()` with a lambda key. This is the highest-complexity per-tick operation and involves Python object attribute access for each comparison.

3. **No O(N^2) operations exist.** All adjacency lookups are bounded by small neighborhoods (footprint size, mino degree). There are no nested entity-over-entity loops.

4. **Mino SSBO upload is all-or-nothing.** Even a single cargo movement triggers a full 144KB upload. With many cargo movements per tick, the dirty flag prevents redundant uploads within the same frame, but the single upload is still the full buffer.

5. **Power gating scales with pylon count, not entity count.** The O(N) scan to find pylons is unavoidable, but the BFS expansion is O(P * K^2) which is independent of total entity count.

6. **Most per-tick costs are proportional to fired entities, not total entities.** Entities with `speed < 1.0` or `update_counter < 1.0` skip intent computation entirely.

---

## 4. Data Flow

```
                                    PER TICK
                                    ========

  All Entities ──sort by ID──> Sorted List ──iterate──> Speed Check
       │                                                    │
       │                                              fire? ─┬─ no: skip
       │                                                     │
       ▼                                                     ▼
  _compute_powered_cells()                              Fired Entity
       │                                                     │
       ├─ scan all entities for pylons                       │
       ├─ BFS expand each pylon footprint          ┌────────┤
       └─> frozenset(powered)                      │        │
                │                            power gate   intent dispatch
                │                            check        (by entity_type)
                ▼                                │           │
          _is_powered()                          │           ▼
          (footprint ∩ powered)                  │      Intent Objects
                                                 │     (Pull/SelfProduce/
                                                 │      Consume/Research)
                                                 │           │
                                                 │           ▼
                                                 │    _resolve_conflicts()
                                                 │     group by source_id
                                                 │     sort bidders, pick winner
                                                 │           │
                                                 │           ▼
                                                 │    _apply_intent()
                                                 │     transfer cargo
                                                 │     update state
                                                 │           │
                                                 │           ├──> _sync_cargo_visual()
                                                 │           │     write _mino_data
                                                 │           │     set _mino_data_dirty
                                                 │           │
                                                 │           ▼
                                                 │    Post-Apply
                                                 │     assembler work countdown
                                                 │     lab activation
                                                 │     recipe production
                                                 │           │
                                                 ▼           ▼
                                              tick_count++
                                              return (fired, produced, researched)


                                    PER FRAME
                                    =========

  tick() ──> dirty flags set on _mino_data, _grid
       │
       ▼
  _recompute_port_grid()          ◄── O(N*F), runs EVERY frame
       │  zeros _port_grid
       │  iterates ALL entities
       │  sets _port_dirty
       │
       ▼
  _recompute_pylon_grid()         ◄── O(selected_pylons * K^2)
       │
       ▼
  _compute_overlays()             ◄── O(N), runs EVERY frame
       │
       ▼
  renderer.render()
       │  check 6 dirty flags
       │  upload changed textures/SSBOs
       │  single fullscreen-quad draw call
       │
       ▼
  ui.frame()
       │  imgui panels + text overlay
       ▼
  frame complete
```

---

## 5. Profiling

Both `engine/tick.py` and `manager.py` have built-in profiling gated behind `PROFILING_ENABLED` and `FRAME_PROFILING_ENABLED` flags (both default `False`). Set either to `True` to get per-second summary output to console:

```python
# In engine/tick.py:
from engine.tick import PROFILING_ENABLED
# or just edit the flag directly in tick.py

# In manager.py:
# edit FRAME_PROFILING_ENABLED at module level
```

The profiling accumulates over 60 samples, prints a summary, then resets. Zero overhead when disabled.
