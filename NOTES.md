# Minos -- Polyomino Engine Prototype

## Purpose

Minos is a Python prototype for an engine that renders and manipulates polyominos (tetrominos and beyond) on a grid. The engine focuses on adjacency relationships between placed pieces and will eventually support "sated/hungry" mechanics driven by species-based adjacency demands.

## Current State

**Data model**: Transform, Mino, MinoBoard classes in `engine/`.
**Rendering**: GPU rendering via moderngl. The grid is uploaded as a uint32 texture, per-mino data lives in an SSBO, and a single fullscreen-quad fragment shader does cell lookup + HSV coloring in one pass. Camera provides pan (WASD), zoom (E/Q), and aspect-correction.
**Window**: glfw + imgui_bundle with docking. Two panels: a Viewport (displays the rendered grid) and Board Info (mino stats).


## Architecture

```
main.py          Entry point (glfw window, moderngl context, main loop)
ui.py            ImGui integration (callbacks, frame lifecycle, viewport + info panels)
manager.py       Orchestrator (wires UI + engine + renderer, drives frame loop)
engine/
    transform.py Transform: x, y, orientation (0-3 = cardinal rotations)
    mino.py      Mino: shape + transform + id + hue. IdProvider singleton. MAX_MINOS constant.
    board.py     MinoBoard: grid + mino dict + adjacency graph + _mino_data + dirty flags
render/
    __init__.py  Exports GridRenderer
    renderer.py  GridRenderer: grid texture, mino SSBO, camera orchestration
    camera.py    Camera: pan/zoom/aspect, render target framebuffer, shader management
    gl_utils.py  read_shader(), tryset() helpers
    shaders/
        fullscreen_quad.vert   Standard fullscreen quad
        camera.frag            Pan/zoom/aspect + grid cell lookup + SSBO color via hsv2rgb
```

`engine/` has zero graphics dependencies and is importable standalone. `render/` depends on `engine/` (for `MAX_MINOS`, `MinoBoard`), never the reverse.

## Data Model

### IDs
- Minos get a unique uint ID from `IdProvider` at construction (starts at 1, 0 = "empty").
- IDs are permanent -- they survive add/remove from the board.
- `IdProvider` is a module-level singleton in `engine/mino.py`.
- IDs are capped at `MAX_MINOS` (10000). `IdProvider.next_id()` raises `RuntimeError` if exceeded.
- IDs directly index the SSBO -- no indirection table. This is the core design choice.

### Mino Fields
- `_id`: unique uint from IdProvider
- `shape`: Nx2 int32 array of local cell coordinates
- `transform`: Transform (x, y, orientation)
- `hue`: random float in [0, 1), assigned at construction. Used for rendering color.
- `species`: None (placeholder)
- `sated`: bool (True by default)
- `placed`: bool (set by board on add/remove)

### Grid
- `MinoBoard._grid` is a numpy uint32 array, shape `(width, height)`, indexed as `_grid[x, y]`.
- 0 means empty. Non-zero values are mino IDs.
- **Display convention**: `print(board._grid.T)` gives rows=y, cols=x (visually intuitive).
- **GPU upload**: `_grid.T.tobytes()` is written to the grid texture (transposed so the texture's row-major layout matches GLSL's `texelFetch(x, y)` convention).

### Mino Data (GPU Mirror)
- `MinoBoard._mino_data`: flat `np.float32` array of size `MAX_MINOS`. Allocated once, never reallocated.
- Index 0 is unused (ID 0 = empty). `_mino_data[mino.id]` holds that mino's hue.
- `_mino_data_dirty` / `_grid_dirty` flags gate GPU uploads. Set `True` on add/remove, cleared by the renderer after upload.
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
1. Camera input: `camera.update()` polls WASD/EQ keys for pan/zoom.
2. Resize: if the ImGui viewport changed size, `renderer.resize()` recreates the render target.
3. Render: `renderer.render()` uploads dirty grid/SSBO data, then renders via camera.
4. Restore default framebuffer (`ctx.screen.use()`) for ImGui.
5. UI: `ui.frame()` draws the Viewport panel (displays `camera.render_target` via `imgui.image()`) and Board Info panel.

### GPU Resources (owned by `GridRenderer`)
- **Grid texture**: `usampler2D`, size `(width, height)`, 1 component, `u4` dtype. NEAREST filtering.
- **Mino SSBO**: `std430` buffer, binding 0. `MAX_MINOS * 4` bytes (one float per mino for hue). `// MINO_STRUCT`
- **Camera**: owns the render target framebuffer (RGBA texture), the shader program, and the fullscreen-quad VAO.

### Fragment Shader (`render/shaders/camera.frag`)
Single-pass: pan/zoom/aspect math (from the example camera) produces a UV, which is converted to an integer cell coordinate via `texelFetch` on the grid texture. The cell's mino ID indexes into the SSBO to get the hue, which is converted to RGB via `hsv2rgb(hue, 0.8, 1.0)`. Empty cells (ID 0) render near-black. Out-of-bounds renders dark gray.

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
| MAX_MINOS cap | 10000 (RuntimeError on exceed) | Sizes the SSBO; one wasted slot at index 0 |
| Graph structure | `dict[int, set[int]]` | O(1) lookup, no dependencies, easy to serialize |
| Grid dtype | `np.uint32` | Matches ID type, direct GPU texture upload |
| Off-board handling | Ignore silently | Flexible for edge-hanging pieces |
| Rotation math | Pre-computed `_ROT` matrix array | O(1), no trig, vectorized via numpy |
| Dirty flags | `_grid_dirty`, `_mino_data_dirty` | Skip GPU uploads when nothing changed |
| Single draw call | Fullscreen quad + fragment shader | Work proportional to pixels, not mino count |
| engine/ isolation | Zero graphics imports | Importable standalone, testable without GPU |

## Future Plans

### Interaction
- Click minos to select, click+drag to box-select.
- Selected minos are removed from the board (placed=False). Possibly stored on a transient "selection board" for batch transform.
- Move selected minos with mouse, rotate with keys, try to re-place with click.

### Species & Adjacency Demands
- Each mino gets a `.species` (from a finite enum/list).
- Each species defines adjacency demands: "requires N neighbors of species X, M of species Y, etc."
- A mino is "sated" when all its adjacency demands are met by its current graph neighbors.
- The engine will focus on dynamics driven by connected graphs of sated minos.

### ImGui Menus
- Add new minos (select shape, click to place).
- Reset board. Change board dimensions.
- Settings panel. Mino inventory display.

### TELOS: GPU Port
The long-term vision is to port the core engine to GLSL compute shaders and VRAM data structures. Heavy operations -- rendering, collision/legality, transforms, adjacency, cellular automata rules -- should all happen on GPU for boards with thousands of minos.

Possible extensions:
- **Belt mechanics**: Factorio-style belts via cellular automata (purely local rules). Belts could occupy grid edges/corners rather than cells.
- **Production analogy**: (recipes) <-> (adjacency demand networks), (machines) <-> (polyominos), (functioning supply chain) <-> (connected graph of sated minos).

## For Future Claudes

When working on this project:
1. The engine (`engine/`) must stay free of graphics imports. `render/` depends on `engine/`, never the reverse. Engine should also remain free of UI coupling. It should be a standalone import that we control/visualize/interact with but that should be capable of functioning on its own.
2. IDs start at 1, never repeat, and directly index the SSBO. Don't add an indirection table.
3. Grid convention is `_grid[x, y]` -- x is the first axis. This is intentional (math convention), not a bug. The grid is uploaded transposed (`_grid.T.tobytes()`) so GLSL `texelFetch(x, y)` works correctly.
4. The adjacency graph is symmetric. Every method that modifies it must maintain symmetry.
5. Off-board cells being silently ignored is a feature, not a bug. It enables edge-hanging pieces.
6. Grep `MINO_STRUCT` to find every site that bakes in the per-mino data layout. Update all of them when adding fields.
7. The camera's pan/zoom/aspect math (from `examples/camera.frag`) is proven correct. Don't rewrite it.
8. `_mino_data` is allocated once at `MAX_MINOS` size. Never reallocate. Modify in place.
9. The renderer uses a single fullscreen-quad draw call. Don't add per-mino draw calls or instanced rendering.
