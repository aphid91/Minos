# Minos -- Polyomino Engine Prototype

## Purpose

Minos is a Python prototype for an engine that renders and manipulates polyominos (tetrominos and beyond) on a grid. The engine focuses on adjacency relationships between placed pieces and will eventually support "sated/hungry" mechanics driven by species-based adjacency demands.

## Current State

**Data model**: Transform, Mino, MinoBoard classes in `minos/engine/`.
**Window**: glfw + imgui_bundle with docking. No rendering yet -- just an info panel.
**No rendering pipeline**: moderngl (or similar) will be added later.

## Architecture

```
minos/
    main.py          Entry point (glfw window + main loop)
    ui.py            ImGui integration (callbacks, frame lifecycle)
    manager.py       Orchestrator (wires UI + engine)
    engine/
        transform.py Transform: x, y, orientation (0-3 = cardinal rotations)
        mino.py      Mino: shape + transform + id. IdProvider singleton.
        board.py     MinoBoard: grid + mino dict + adjacency graph
```

The `engine/` package has zero graphics dependencies and is importable standalone.

## Data Model

### IDs
- Minos get a unique uint ID from `IdProvider` at construction (starts at 1, 0 = "empty").
- IDs are permanent -- they survive add/remove from the board.
- `IdProvider` is a module-level singleton in `engine/mino.py`.

### Grid
- `MinoBoard._grid` is a numpy uint32 array, shape `(width, height)`, indexed as `_grid[x, y]`.
- 0 means empty. Non-zero values are mino IDs.
- **Display convention**: `print(board._grid.T)` gives rows=y, cols=x (visually intuitive).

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

## Design Decisions

| Decision | Choice | Rationale |
|---|---|---|
| ID assignment | IdProvider singleton at Mino construction | Permanent identity, survives board add/remove |
| Graph structure | `dict[int, set[int]]` | O(1) lookup, no dependencies, easy to serialize |
| Grid dtype | `np.uint32` | Matches ID type, future GPU compat |
| Off-board handling | Ignore silently | Flexible for edge-hanging pieces |
| Rotation math | Pre-computed `_ROT` matrix array | O(1), no trig, vectorized via numpy |

## Future Plans

### Rendering
- Add moderngl for GPU-accelerated grid rendering.
- Possible approach: write `_grid` to a texture, use a stencil shader to determine local edge conditions per pixel, render mino borders/fills.
- **Open question**: mapping mino ID -> SSBO index for per-mino data (color, species, etc.). Sequential IDs from IdProvider are a reasonable starting point; an ID->index indirection layer can be added later without changing the ID system. Alternatively, if IDs stay compact, they can directly index an SSBO.

### Interaction
- Click minos to select, click+drag to box-select.
- Selected minos are removed from the board (placed=False). Possibly stored on a transient "selection board" for batch transform.
- Move selected minos with mouse, rotate with keys, try to re-place with click.
- WASD camera pan, E/Q zoom.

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
1. The `examples/` directory is a **reference implementation** of the imgui+glfw+moderngl stack. Don't modify it.
2. The engine (`minos/engine/`) should stay free of graphics imports.
3. IDs start at 1 and never repeat. Don't change this without considering GPU SSBO implications.
4. Grid convention is `_grid[x, y]` -- x is the first axis. This is intentional (math convention), not a bug.
5. The adjacency graph is symmetric. Every method that modifies it must maintain symmetry.
6. Off-board cells being silently ignored is a feature, not a bug. It enables edge-hanging pieces.
