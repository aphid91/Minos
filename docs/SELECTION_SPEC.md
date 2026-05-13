# Minos -- Selection and Move-Mode Spec
#IMPORTANT: THIS IMPLEMENTATION HAS BEEN COMPLETED. THIS DOCUMENT EXISTS ONLY AS A RECORD OF OUR GOALS AND THE PROCESS WE USED
## Goal

Add interactive selection and movement of minos. The user can left-click to toggle individual mino selection, left-click-drag to box-select, right-click to enter "move mode" where the selection follows the mouse, rotate the selection with R/Shift+R, attempt placement with another right-click, and delete the selection with X.

The selection lives in a new `SelectionBoard` that mirrors `MinoBoard`'s grid+dict structure but enforces no collision rules and tracks no adjacency. It is rendered as an overlay on top of the main board.

## Architectural Summary

- New class `SelectionBoard` in `engine/` (no graphics deps).
- New `Mino.release()` method; `IdProvider` gains a free-list.
- `Camera` gains a `screen_to_grid()` method.
- Renderer reads both grids in the camera fragment shader; selection grid wins where non-zero, with a tint indicating placement legality.
- `Manager` owns the `SelectionBoard` and all interaction state machine logic.

## Engine Changes

### `engine/mino.py`

#### `IdProvider` free-list

Currently `IdProvider` issues sequential IDs starting at 1, and raises `RuntimeError` when the next ID would exceed `MAX_MINOS`. Change to:

1. Maintain a free-list (`self._free: list[int]`, used as a stack — `append`/`pop`).
2. `next()` returns from the free-list first if non-empty, else increments the high-water mark.
3. `RuntimeError` is raised only when both the free-list is empty *and* the high-water mark equals `MAX_MINOS`. The error message should say something like "MAX_MINOS pool exhausted; no IDs available to assign".
4. Add `release(id: int)` method that pushes `id` onto the free-list. No validation that the ID was previously issued — caller is responsible.

#### `Mino.release()`

Add a method `release(self)` that calls `IdProvider.release(self.id)`. After calling `release()`, the mino object is dead — its ID is back in the pool and the object should not be used.

`release()` is called by:
- The X-key deletion handler in `Manager` (deletes all currently-selected minos).
- **Not** by `Board.remove()` -- that's also used during selection pickup, where the mino is going to be re-placed.

### `engine/selection_board.py` (new)

A new class `SelectionBoard` that holds minos in "floating" state — not constrained by collision rules, not maintaining an adjacency graph.

```python
class SelectionBoard:
    def __init__(self, width: int, height: int):
        self.width = width
        self.height = height
        self._grid = np.zeros((width, height), dtype=np.uint32)
        self._minos: dict[int, Mino] = {}
        self._grid_dirty: bool = True
```

Methods:

- `add(mino: Mino) -> None`: stamps the mino's cells into `_grid` (overwriting any existing values — no collision check), adds to `_minos`, sets `_grid_dirty = True`. **No adjacency tracking.** Off-board cells are silently ignored, same convention as `MinoBoard`.
- `remove(mino: Mino) -> None`: zeros the mino's cells in `_grid`, removes from `_minos`, sets `_grid_dirty = True`.
- `clear() -> None`: zeros the entire `_grid`, empties `_minos`, sets `_grid_dirty = True`. Used when the selection is fully placed back or fully deleted.
- `translate(dx: int, dy: int) -> None`: applies `(dx, dy)` to every mino's transform, repaints `_grid`. **Implementation**: zero the cells of all current minos, update transforms, re-stamp all cells. Set `_grid_dirty = True`. (For hundreds of minos this is a few thousand numpy index operations per call — cheap.)
- `rotate(anchor_x: int, anchor_y: int, direction: int) -> None`: rotates every selected mino's transform 90° around the given anchor cell. `direction` is `+1` for CCW or `-1` for CW (or use a clearer enum/bool — pick a convention and use it consistently). For each mino:
  - Translate position so anchor is origin: `dx, dy = mino.transform.x - anchor_x, mino.transform.y - anchor_y`.
  - Rotate: CCW 90° is `(dx, dy) -> (-dy, dx)`; CW 90° is `(dx, dy) -> (dy, -dx)`.
  - Translate back: `mino.transform.x = anchor_x + new_dx; mino.transform.y = anchor_y + new_dy`.
  - Increment `mino.transform.orientation` mod 4 (CCW: `+1`; CW: `-1`).
  - Repaint `_grid` (zero old cells, stamp new cells).

  Set `_grid_dirty = True`.

- `__contains__(mino_id: int) -> bool`: convenience for `mino_id in selection_board`.
- `__len__() -> int`: number of selected minos.

#### Why not extend `MinoBoard`?

`MinoBoard.add()` rejects overlapping placements; `MinoBoard` maintains an adjacency graph. The selection board needs to allow overlaps (during rotation, minos may transiently overlap each other; we just don't care because we never test for that) and doesn't need adjacency. Making `SelectionBoard` a separate class makes the "no collision, no adjacency" property structural rather than a convention to remember.

### `engine/board.py`

No changes needed. `MinoBoard.add()` already returns `True` on success and `False` if collision prevented placement. `MinoBoard.remove()` already handles pulling a mino out of the grid and adjacency graph. The selection logic uses this directly:

- **Selection pickup**: `board.remove(mino); selection.add(mino)`.
- **Placement attempt**: try `board.add(mino)` first; if it returns `True`, `selection.remove(mino)`; if `False`, leave the mino in the selection.

## Camera Changes

### `Camera.screen_to_grid(screen_x, screen_y) -> tuple[int, int]`

Given a mouse position in viewport-pixel coordinates (relative to the viewport panel, not the OS window), return the grid cell `(cell_x, cell_y)` under the cursor. This inverts the pan/zoom/aspect transform that `camera.frag` applies in the forward direction.

The math is the inverse of what's in `camera.frag`. Implementation hint: the camera knows `camera_center`, `zoom`, `canvas_size` (grid size in cells), and `target_size` (viewport size in pixels). Given screen coords:

1. Normalize to `[-1, 1]` in viewport space.
2. Apply inverse aspect correction (the same aspect logic as the forward shader, in reverse).
3. Divide by `zoom`.
4. Add `camera_center` (in normalized `[0, 1]` grid space).
5. Multiply by `canvas_size` and floor.

The returned cell may be outside `[0, width) x [0, height)` if the mouse is over the empty area around a zoomed-out grid. Callers handle out-of-bounds (used for both clicking — out-of-bounds is "empty space" — and for the anchor — out-of-bounds anchor is allowed; rotation still works mathematically).

Test by calling it with the four viewport corners and confirming the returned cells match what's visually at those corners under various pan/zoom states.

## Renderer Changes

### `GridRenderer`

The renderer now needs to bind two grid textures and two SSBOs (one pair for the main board, one pair for the selection board). Actually — the selection board's minos are the *same minos* that were in the main board before pickup, so they're already in the same `_mino_data` array (indexed by ID). One SSBO suffices. Just two grid textures.

Changes:

1. Add a second grid texture `self.selection_grid_texture`, same format/size as the main grid texture.
2. In the per-frame upload step, also check `selection_board._grid_dirty` and upload `selection_board._grid` to the selection grid texture. Clear flag.
3. Pass the selection grid texture as an additional sampler uniform to `camera.frag`.

The mino-data SSBO upload logic doesn't change — same array, same upload, same dirty flag on the main board. Selection events (pickup/placement) don't modify mino attributes, so they don't touch `_mino_data`.

### `render/shaders/camera.frag`

Read both grid textures. The selection grid wins where non-zero. The visualization rule from your message:

> Selection is indicated by `mix(base color, (white if Board is 0 here, or red if board is occupied here), 0.2)`

In shader form, after computing the cell:

```glsl
uint board_id = texelFetch(grid_tex, cell, 0).r;
uint sel_id   = texelFetch(selection_grid_tex, cell, 0).r;

if (sel_id != 0u) {
    // MINO_STRUCT
    float hue = minos[sel_id].hue;
    vec3 base = hsv2rgb(vec3(hue, 0.8, 1.0));
    vec3 tint = (board_id != 0u) ? vec3(1.0, 0.0, 0.0) : vec3(1.0, 1.0, 1.0);
    fragColor = vec4(mix(base, tint, 0.2), 1.0);
} else if (board_id != 0u) {
    // MINO_STRUCT
    float hue = minos[board_id].hue;
    fragColor = vec4(hsv2rgb(vec3(hue, 0.8, 1.0)), 1.0);
} else {
    fragColor = vec4(0.0, 0.0, 0.0, 1.0);
}
```

Preserve the existing bounds check on `cell`; out-of-bounds is black as before.

## Manager: Interaction State Machine

The `Manager` owns:

- `self.selection: SelectionBoard` -- constructed alongside `self.board`.
- `self.mode: str` -- one of `"select"` or `"move"`. Default `"select"`.
- `self.mouse_down_pos: tuple[int, int] | None` -- viewport pixel coords at left-mouse-down; `None` when mouse is up. Used for click-vs-drag disambiguation.
- `self.anchor_cell: tuple[int, int] | None` -- the grid cell captured at move-mode entry. Used as the rotation pivot.
- `self.last_mouse_cell: tuple[int, int] | None` -- the grid cell under the mouse on the previous frame, used to compute translation deltas in move mode.
- `self.drag_covered: dict[int, int] | None` -- maps mino ID to a *coverage count*: the number of cells of that mino currently inside the drag rectangle. `None` when not dragging. A mino is "in the selection preview" iff its coverage count is positive. (See "Box Select" below for why this is a count, not a set.)
- `self.drag_prev_rect: tuple[int, int, int, int] | None` -- the previous frame's drag rectangle in grid coords `(x0, y0, x1, y1)`, half-open. Used to compute per-frame deltas.

### Click-vs-drag threshold

`CLICK_DRAG_THRESHOLD_PX = 6`. On left-mouse-up, if `|mouse_pos - mouse_down_pos|` exceeds 6 pixels in either axis (L-infinity norm is fine), it was a drag; else a click.

### Mode: `"select"`

#### Left-mouse-down
- Record `self.mouse_down_pos = current_viewport_mouse_pos`.
- Initialize `self.drag_covered = {}` and `self.drag_prev_rect = None`.

#### Mouse-move while left button held
- If `mouse_down_pos` is set and the cursor has moved past `CLICK_DRAG_THRESHOLD_PX` from `mouse_down_pos`, we're dragging. Otherwise, do nothing (still ambiguous).
- While dragging: compute the current drag rectangle in grid coords. Corners are `screen_to_grid(mouse_down_pos)` and `screen_to_grid(current_pos)`, normalized to `(x0, y0, x1, y1)` half-open with `x0 <= x1`, `y0 <= y1`.
- Maintain `self.drag_covered: dict[int, int]` (mino ID → number of its cells currently inside the rectangle). A mino is "in the selection preview" iff its coverage count is positive.
- Incremental update from `drag_prev_rect` to current rectangle: compute the *symmetric difference* of the two rectangles. Geometrically, this is up to 8 axis-aligned strips (4 from cells that left the old rectangle, 4 from cells that entered the new one). For each cell in the "entered" strips, read `board._grid[cell]`; if non-zero, increment `drag_covered[id]`. For each cell in the "exited" strips, read `board._grid[cell]`; if non-zero, decrement `drag_covered[id]` and delete the entry if it reaches zero.
- This gives "only currently-inside" semantics: a mino disappears from the preview as soon as the rectangle no longer covers any of its cells.
- Update `self.drag_prev_rect = (x0, y0, x1, y1)`.
- **Don't pick up the minos until mouse-up.** The drag rectangle is purely a preview-of-selection during the drag.

  Implementation note: the symmetric-difference-of-rectangles is a small geometric helper worth writing as its own function. Given old rect `(ax0, ay0, ax1, ay1)` and new rect `(bx0, by0, bx1, by1)`, return two lists of axis-aligned rect strips: "exited" (in old, not in new) and "entered" (in new, not in old). The straightforward approach is to enumerate the 4 edge regions of each rect against the other's bounds; up to 4 strips per side. Handle the degenerate case where the rectangles are disjoint (entire old is "exited", entire new is "entered") and where `drag_prev_rect is None` on the first dragging frame (treat as fully-disjoint with an empty old rect).

  Optional visual feedback during drag (nice-to-have, not required for first pass): render the drag rectangle as an outline overlay. Out of scope for this spec unless trivial.

#### Left-mouse-up
- If `mouse_down_pos` is `None`, ignore (shouldn't happen, defensive).
- Compute distance from `mouse_down_pos` to current pos.
- **If click (distance ≤ threshold)**:
  - Convert current pos to grid cell via `camera.screen_to_grid()`.
  - Read `board._grid[cell]`. If zero (empty space): clear the selection — for each mino in `self.selection`, remove from selection and `board.add()` it back. Since no movement happened, all placements succeed trivially.
  - If non-zero: that's a mino ID. Toggle its selection — if currently in `self.selection`, remove from selection and add back to board; if in `self.board`, remove from board and add to selection.
- **If drag (distance > threshold)**:
  - **Replace** the current selection with the minos currently covered by the drag rectangle. First, place all currently-selected minos back on the board (they didn't move). Then, for each ID in `self.drag_covered` (which contains exactly the minos whose coverage count is positive — entries are deleted on reaching zero), `board.remove(mino); selection.add(mino)`.
- Clear `self.mouse_down_pos = None`, `self.drag_covered = None`, `self.drag_prev_rect = None`.

#### Right-mouse-down
- If `len(self.selection) == 0`: no-op.
- Else: enter move mode.
  - Compute `self.anchor_cell = camera.screen_to_grid(current_pos)`.
  - Set `self.last_mouse_cell = self.anchor_cell`.
  - Set `self.mode = "move"`.

### Mode: `"move"`

#### Each frame (in update, not on event)
- Compute `current_cell = camera.screen_to_grid(current_mouse_pos)`.
- `dx, dy = current_cell[0] - self.last_mouse_cell[0], current_cell[1] - self.last_mouse_cell[1]`.
- If `(dx, dy) != (0, 0)`:
  - `self.selection.translate(dx, dy)`.
  - Update the anchor to follow: `self.anchor_cell = (anchor_x + dx, anchor_y + dy)`.
  - `self.last_mouse_cell = current_cell`.

#### R key pressed (event, not held)
- `self.selection.rotate(self.anchor_cell[0], self.anchor_cell[1], direction=+1)` (CCW).

#### Shift+R key pressed (event, not held)
- `self.selection.rotate(self.anchor_cell[0], self.anchor_cell[1], direction=-1)` (CW).

R is event-driven: one keypress = one rotation, regardless of how long the key is held. Use glfw's key callback (registered through the `UIBase` callback hooks), filtering for `action == glfw.PRESS` and checking `mods & glfw.MOD_SHIFT` to distinguish CW from CCW.

#### X key pressed
- For every mino in `self.selection._minos`: call `mino.release()`.
- `self.selection.clear()`.
- If selection is now empty: exit move mode (`self.mode = "select"`, clear `anchor_cell` and `last_mouse_cell`).

  (Per your spec, X clears *all* selected minos, which always empties the selection, so we always exit move mode here. Coding it as a conditional check anyway is robust to future changes — e.g. if you later add modifier keys for "delete only some" semantics.)

#### Right-mouse-down
- Attempt to place all selected minos back on the board.
- For each mino in a snapshot of `self.selection._minos.values()` (snapshot because we'll mutate the dict during iteration):
  - If `board.add(mino)` returns `True`:
    - `selection.remove(mino)`.
  - Else: leave in selection (the `add` already did nothing on failure).
- If `len(self.selection) == 0`: exit move mode (`self.mode = "select"`, clear `anchor_cell` and `last_mouse_cell`).
- Else: stay in move mode. The unplaced minos continue to follow the mouse on subsequent frames.

  Note: the order of iteration doesn't matter for collision detection (selected minos can't collide with each other; they came from a legal arrangement and have all transformed identically). But sequential placement *is* required for the adjacency graph — each `board.add()` must see prior placements as already on-board so adjacency edges are built correctly. The loop above does this naturally.

### Mouse Position Coordinate Space

The mouse position passed to `screen_to_grid()` must be in *viewport-image pixels* — coordinates relative to the top-left of the `imgui.image()` call that displays the camera's render target, with values ranging over `[0, target_size]`.

The pattern in imgui_bundle for getting this:

```python
imgui.image(render_target_tex_id, ...)
# Immediately after the image() call, get_item_rect_min() returns the
# screen-space top-left of the image that was just submitted.
image_min = imgui.get_item_rect_min()
image_max = imgui.get_item_rect_max()  # for hit-testing / bounds
mouse_screen = imgui.get_mouse_pos()
viewport_mouse = (mouse_screen.x - image_min.x, mouse_screen.y - image_min.y)
# viewport_mouse is now what screen_to_grid() wants.
```

This must be computed inside the UI code (where the `imgui.image()` lives) and passed to the manager — the engine and manager don't have direct access to imgui state. Cleanest path: the UI computes `viewport_mouse` each frame (along with a "is the mouse over the viewport image" boolean via `imgui.is_item_hovered()`) and stuffs both into a small struct or just sets attributes on the manager. The manager's update logic reads these.

If unclear from the existing code: add a `print(viewport_mouse)` and confirm the values range over `[0, target_size]` as the cursor moves across the viewport image. Don't proceed until that's verified, as miscalibrated coordinates will silently break selection.

### Mouse and Keyboard Event Detection

The existing camera input is polled (`glfw.get_key`) in the per-frame `update()` call. This is fine for continuous actions like WASD panning, but selection needs *event* semantics: one R press = one rotation, one mouse click = one click (not 60 clicks/sec while held).

The codebase currently has no-op callbacks in a `UIBase` class. Wire those up:

- **Mouse button callbacks** (down / up, both left and right): set transient state on the manager that its `update()` consumes the next frame. Or have the callback directly invoke the manager's handler. Either pattern works; pick whichever fits the existing structure better.
- **Key callbacks** for R and X: same pattern. Detect shift via the modifier bitmask glfw passes to the key callback (`mods & glfw.MOD_SHIFT`).

The polling-based WASD/EQ in the camera stays as-is; only the new selection actions need event semantics. The two patterns coexist fine.

If callbacks aren't registered with glfw yet, do that in the same place the window is created. The glfw API is `glfw.set_mouse_button_callback(window, cb)` and `glfw.set_key_callback(window, cb)`.

## Verification Plan

1. Left-click a placed mino. It changes appearance (white-tinted), indicating selection. Click again to deselect — it returns to normal.
2. Left-click empty space with minos selected — selection clears, all minos return to original (unchanged) positions.
3. Left-click-drag a rectangle over multiple minos. On release, those minos are selected (white-tinted).
4. With minos selected, right-click. The selection now follows the mouse. Cells that overlap existing board minos appear red-tinted; cells over empty space appear white-tinted.
5. While in move mode, press R. The selection rotates 90° CCW around the cell that was under the cursor when move mode was entered. The mouse continues to control the same relative anchor.
6. Press Shift+R. Rotates CW.
7. Right-click again. Selected minos that fit are placed. Selected minos that don't fit (red-tinted cells) remain selected and continue to follow the mouse.
8. Press X with minos selected. Those minos vanish entirely. Their IDs are now reusable — placing many minos until the pool is exhausted should reuse released IDs before exhausting `MAX_MINOS`.
9. Exhaust the ID pool: place minos until `MAX_MINOS` is hit with no released IDs available — `RuntimeError` raised.

## Anti-Goals

- Don't read `board._grid` every frame during a drag to find covered minos. Use the incremental rectangle-edge approach.
- Don't reallocate the selection grid texture per selection event. One allocation at startup, in-place updates thereafter.
- Don't track adjacency in `SelectionBoard`. It exists structurally as a sibling to `MinoBoard`, but with simpler semantics.
- Don't call `mino.release()` on selection pickup. Only on explicit X-key delete.
- Don't add modifier-key handling (shift-click, ctrl-click, shift-drag) in this pass. Plain click and plain drag only.
- Don't try to optimize the texture upload with dirty rectangles yet. Full selection-grid re-upload on dirty is fine for the current scale. If it becomes a problem, dirty-rect uploads via `texture.write(viewport=...)` are a simple follow-up.
