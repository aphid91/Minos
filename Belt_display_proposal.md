# Belt Display Proposal: Internal Flow Paths

## Problem Statement

Output ports are about to be displayed on all entities. While this shows *where* cargo exits, it doesn't show *how* cargo flows through an entity. The user wants each entity to visually trace the route cargo takes from ingress (where a neighbor's output port overlaps the entity's footprint) to egress (the entity's own output port), using directional arrows colored by cargo type.

---

## Requirements Spec

1. **Neighbor Output Tracking**: Each entity E must know which of its neighbors have output cells that land on E's footprint.

2. **Path Rendering**: E's shader draws a path from each overlapping neighbor-output cell to E's own output cell(s). The path traverses only cells belonging to E's footprint (plus bridge span/"missing middle" cells).

3. **Direction Indication**: Paths include small arrows indicating flow direction.

4. **Cargo Coloring**: Paths are colored according to the cargo type currently in transit. Black (or dark/invisible) when empty.

5. **Replaces Cargo Indicator**: These paths replace the current centered-dot cargo indicator (`camera.frag` lines 110-126).

---

## Current Architecture (Relevant Findings)

### Rendering Pipeline
- Single fullscreen-quad GLSL fragment shader (`render/shaders/camera.frag`, v430 core)
- Per-cell data accessed via:
  - `grid_tex` (uint32): mino ID per cell
  - `MinoBuffer` SSBO: 2 floats per mino (hue, cargo_hue)
- One draw call per frame; all compositing is in-shader
- No per-entity geometry passes; no line/arrow primitives exist today

### Cargo Indicator (to be replaced)
- Located: `camera.frag` lines 110-126
- Draws a colored dot (inner 40% of cell) when `cargo_hue >= 0.0`
- Data source: `_mino_data[mino_id, 1]` (float hue or -1.0 sentinel)
- Synced by `_sync_cargo_visual()` in `engine/tick.py`

### Output Ports
- Stored in `Entity.extras` as frozen dataclass offsets (local coords)
- Rotated to world coords via `_world_offset(offset, orientation, wx, wy)` in `engine/tick.py:54-68`
- Types: `BeltExtras`, `SplitterExtras`, `BridgeExtras`, `SingleOutputExtras`

### Neighbor/Source Discovery
- `_find_pull_sources()` (`engine/tick.py:81-139`) already computes exactly which neighbors have output ports overlapping an entity's footprint
- Uses footprint scanning + adjacent-cell lookup + output-offset validation
- This is the exact data needed for the path system

### Entity Footprint
- Computed dynamically from `entity.minos[*].world_cells()`
- Bridge special case: two mino groups separated by a gap; gap cells are NOT in the footprint but are traversed by cargo

### Grid Adjacency
- `MinoBoard._graph` tracks mino-level adjacency (4-connected)
- `_adjacent_entities()` in `engine/tick.py` aggregates to entity level

---

## Technical Challenges

### 1. Per-Entity Path Data in a Per-Cell Shader

The current shader operates per-cell with no concept of "entity context" beyond a single mino's hue/cargo_hue. To draw paths, the shader needs to know *which direction cargo flows through this cell*. This is the core challenge.

**Options:**

**A. Pre-computed direction texture (recommended)**
- Add a new GPU texture (e.g., `flow_tex`, uint8 per cell) encoding flow direction for each cell.
- Encoding: 4 bits for inbound direction, 4 bits for outbound direction (N/E/S/W/none). Or simpler: a single "flow direction" (0=none, 1=N, 2=E, 3=S, 4=W) indicating which way cargo exits this cell.
- CPU computes shortest paths through each entity's footprint from each ingress cell to the egress cell(s), writes results to texture.
- Shader reads direction per-cell and draws an arrow glyph accordingly.

**B. Expanded SSBO (per-mino path data)**
- Extend `Mino` struct: add fields like `flow_dir` (uint8) and `path_cargo_hue` (float).
- CPU writes path data per-mino; shader renders directional arrows using `flow_dir`.
- Pro: no new texture. Con: increases SSBO size per-mino, requires MINO_STRUCT changes across CPU/GPU boundary.

**C. Overlay geometry pass**
- Add a second draw call that renders arrow sprites/lines at computed positions.
- Pro: cleanest separation. Con: breaks the single-draw-call architecture; needs vertex buffers for dynamic arrow geometry.

### 2. Pathfinding Within Entity Footprint

Need a short-path algorithm from ingress cell(s) to egress cell(s), constrained to footprint cells (+ bridge gap cells).

- Most entities are small (1-5 cells for belts, ~4-16 for assemblers). BFS is trivial at this scale.
- Bridge special case: must include gap cells in the traversable set.
- For splitters with multiple outputs, paths may branch.
- Recompute only when entity placement/rotation changes (not every frame).

### 3. Bridge "Missing Middle" Cells

- Bridge footprint explicitly excludes gap cells (they contain white-line minos or are empty).
- The path algorithm must treat gap cells as traversable for bridges specifically.
- Bridge recipe defines gap position: `gap_offset = max_y + 2` in `engine/recipe.py:175-193`.
- Need a way to identify gap cells: either derive from bridge geometry or store explicitly.

### 4. Arrow Glyph in Fragment Shader

Drawing directional arrows per-cell in a fragment shader:
- Use signed distance fields (SDF) for arrow shapes
- Direction encoded as 0-3 (N/E/S/W); shader rotates the SDF accordingly
- Arrow occupies central band of cell (e.g., 60% width, running along flow direction)
- Small chevron/triangle at the leading edge indicates direction

### 5. Multiple Ingress Points

An assembler might have 3-4 neighbors feeding into it. Each needs its own path to the output.
- Paths may share cells (merging near the output).
- If paths cross, need a visual strategy (layering, or accept overlap with blending).
- Consider: for multi-input entities, a simpler "all cells point toward output" flow-field might be cleaner than distinct traced paths.

### 6. Cargo Color When Empty

- Requirement: black when no cargo is flowing.
- Current `cargo_hue = -1.0` sentinel already means "no cargo."
- Path geometry should still be visible (faintly?) or invisible when empty?
  - Invisible (black = background) means paths only appear when cargo is present.
  - Faint outline would show the route even when idle.

---

## Recommended Approach: Direction Texture + Per-Cell Arrow SDF

### Data Pipeline

1. **CPU: Compute flow field** (on entity place/remove/rotate, not per-frame)
   - For each entity E with an output port:
     - Compute E's footprint cells (+ bridge gap cells if bridge)
     - Find all ingress cells (cells in E's footprint that are targeted by a neighbor's output port) -- reuse `_find_pull_sources` logic
     - BFS/flood-fill from output cell backward through footprint, assigning each cell a "flow direction" (which cardinal neighbor is next-hop toward output)
     - Write direction to `flow_grid[x, y]`
   - For entities without output ports (assembler, lab): paths lead to centroid or are omitted

2. **CPU: Compute path cargo color** (per-tick, when cargo changes)
   - For each entity with active cargo: write cargo hue to a `flow_cargo_grid[x, y]` (or reuse existing `cargo_hue` SSBO field).
   - For entities without cargo: write -1.0 (renders as black/invisible).

3. **GPU: New texture uniform**
   - `flow_tex` (uint8, per-cell): encodes flow direction (0=none, 1-4=N/E/S/W, or richer encoding with in+out direction)
   - Uploaded like other dirty-flagged textures

4. **GPU: Arrow rendering in fragment shader**
   - Replace cargo-dot code (lines 110-126) with:
     ```glsl
     uint flow_dir = texelFetch(flow_tex, cell, 0).r;
     if (flow_dir != 0u) {
         // Rotate cell_frac based on flow_dir
         // Draw arrow SDF (band + chevron)
         // Color: cargo_hue if >= 0, else dark/invisible
     }
     ```

### GPU Data Cost

| Resource | Current | Proposed Addition |
|----------|---------|-------------------|
| Textures | 3 (grid, selection, ore) | +1 (flow_tex, uint8) |
| SSBO | 2 floats/mino | unchanged (reuse cargo_hue) |
| Uniforms | ~20 | unchanged |
| Texture memory | ~board_w * board_h * (4+4+1) bytes | +board_w * board_h * 1 byte |

### CPU Cost

- Path computation: BFS over small footprints (typically 1-16 cells). Only on placement changes. Negligible.
- Flow texture upload: same dirty-flag pattern as ore_tex. Only when entities are placed/moved.

---

## Key Files to Modify (Eventually)

| File | Change |
|------|--------|
| `render/shaders/camera.frag` | Replace cargo-dot with arrow SDF; add `flow_tex` sampler |
| `render/renderer.py` | Create `flow_texture`; upload on dirty flag |
| `render/camera.py` | Bind `flow_tex` to shader; add uniform location |
| `engine/board.py` | Add `_flow_grid` (uint8 numpy array) + `_flow_dirty` flag |
| `engine/tick.py` or new `engine/flow.py` | Compute flow directions (BFS per-entity) |
| `engine/entity_board.py` | Trigger flow recomputation on place/remove/rotate |
| `manager.py` | Pass flow_tex through render pipeline (minimal) |

---

## Open Questions

1. **Entities without output ports** (assembler, lab): Should they show inbound paths converging to center? Or no paths at all?

2. **Splitter fan-out**: A splitter has multiple outputs. Should it show paths to all outputs, or only the currently-active one (based on `activation_count`)?

3. **Arrow visibility when empty**: Should the path shape be faintly visible even with no cargo (dim outline), or completely invisible (black = background)?

4. **Multi-ingress overlap**: When multiple input paths share cells, blend colors? Show only the most recent? Alternate?

5. **Bridge gap rendering**: The gap cells currently show as empty (dark background) or may have white-line minos. The arrow path needs to cross these cells -- should the gap cells get a special background treatment to show they're part of the bridge's traversable area?

---

## Summary

The feature is architecturally feasible within the existing single-pass shader framework. The key addition is a **flow direction texture** (uint8 per cell) computed on the CPU via BFS through entity footprints, uploaded like existing textures. The shader replaces the cargo dot with a directional arrow SDF colored by cargo type. The main complexity lies in handling multi-input entities and bridge gap cells, but both are tractable given the small footprint sizes involved.
