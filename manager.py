import glfw
import numpy as np
from ui import UIBase
from engine import MinoBoard, Mino, Transform, SelectionBoard
from render import GridRenderer

CLICK_DRAG_THRESHOLD_PX = 60


def _rect_symmetric_diff(old_rect, new_rect):
    """Compute entered/exited cell regions between two axis-aligned rectangles.

    Each rect is (x0, y0, x1, y1) half-open, or None.
    Returns (exited_rects, entered_rects) where each is a list of
    (x0, y0, x1, y1) half-open rectangles.
    """
    if old_rect is None:
        if new_rect is None:
            return [], []
        return [], [new_rect]
    if new_rect is None:
        return [old_rect], []

    ax0, ay0, ax1, ay1 = old_rect
    bx0, by0, bx1, by1 = new_rect

    # Check for disjoint rectangles
    if ax0 >= bx1 or bx0 >= ax1 or ay0 >= by1 or by0 >= ay1:
        return [old_rect], [new_rect]

    # Intersection x-range (y-range not needed; top/bottom strips use edge bounds)
    ix0 = max(ax0, bx0)
    ix1 = min(ax1, bx1)

    exited = []
    entered = []

    # Old strips not in new (parts of old rect outside intersection with new rect's bounds)
    if ax0 < bx0:
        exited.append((ax0, ay0, bx0, ay1))
    if ax1 > bx1:
        exited.append((bx1, ay0, ax1, ay1))
    if ay0 < by0:
        exited.append((ix0, ay0, ix1, by0))
    if ay1 > by1:
        exited.append((ix0, by1, ix1, ay1))

    # New strips not in old (parts of new rect outside intersection with old rect's bounds)
    if bx0 < ax0:
        entered.append((bx0, by0, ax0, by1))
    if bx1 > ax1:
        entered.append((ax1, by0, bx1, by1))
    if by0 < ay0:
        entered.append((ix0, by0, ix1, ay0))
    if by1 > ay1:
        entered.append((ix0, ay1, ix1, by1))

    return exited, entered


class Orchestrator:
    def __init__(self, window, ctx):
        self.window = window
        self.ctx = ctx
        self.board = MinoBoard(1024, 1024)
        self.selection = SelectionBoard(1024, 1024)

        # Interaction state
        self.mode: str = "select"
        self.mouse_down_pos: tuple[float, float] | None = None
        self.anchor_cell: tuple[int, int] | None = None
        self.last_mouse_cell: tuple[int, int] | None = None
        self.drag_covered: dict[int, int] | None = None
        self.drag_prev_rect: tuple[int, int, int, int] | None = None

        # Renderer
        w, h = glfw.get_framebuffer_size(window)
        viewport_size = (max(w, 1), max(h, 1))
        self.renderer = GridRenderer(ctx, self.board, self.selection, viewport_size)

        # UI (needs renderer for viewport display)
        self.ui = UIBase(window)
        self.ui.bind(self.board, self.renderer, self)

        self._seed_demo()

    def _seed_demo(self):
        """Place a few hardcoded minos for visual verification."""
        # T-tetromino at (2, 2)
        t_shape = np.array([[0, 0], [1, 0], [2, 0], [1, 1]], dtype=np.int32)
        self.board.add(Mino(t_shape, Transform(2, 2)))

        # L-tetromino at (5, 2)
        l_shape = np.array([[0, 0], [0, 1], [0, 2], [1, 0]], dtype=np.int32)
        self.board.add(Mino(l_shape, Transform(5, 2)))

        # Domino adjacent to the T-piece
        d_shape = np.array([[0, 0], [1, 0]], dtype=np.int32)
        self.board.add(Mino(d_shape, Transform(4, 6)))
        i_shape = np.array([[0, 0], [1, 0],[2, 0], [3, 0]], dtype=np.int32)
        for i in range(100):
            for j in range(100):
                self.board.add(Mino(i_shape,Transform(10+4*i,10+j)))


    def _canvas_size(self) -> tuple[float, float]:
        return (float(self.board.width), float(self.board.height))

    def _screen_to_grid(self, screen_pos: tuple[float, float]) -> tuple[int, int]:
        return self.renderer.camera.screen_to_grid(
            screen_pos[0], screen_pos[1], self._canvas_size()
        )

    # ── Event handlers (called from UI callbacks) ─────────────────

    def on_mouse_button(self, button: int, action: int, mods: int):
        vp_mouse = self.ui.viewport_mouse

        if self.mode == "select":
            if button == glfw.MOUSE_BUTTON_LEFT:
                if action == glfw.PRESS:
                    self._select_left_down(vp_mouse)
                elif action == glfw.RELEASE:
                    self._select_left_up(vp_mouse)

            elif button == glfw.MOUSE_BUTTON_RIGHT:
                if action == glfw.PRESS:
                    self._select_right_down(vp_mouse)

        elif self.mode == "move":
            if button == glfw.MOUSE_BUTTON_RIGHT:
                if action == glfw.PRESS:
                    self._move_right_down()

    def on_key(self, key: int, action: int, mods: int):
        if action != glfw.PRESS:
            return

        if self.mode == "move":
            if key == glfw.KEY_R:
                if self.anchor_cell is not None:
                    direction = 1 if (mods & glfw.MOD_SHIFT) else -1
                    self.selection.rotate(
                        self.anchor_cell[0], self.anchor_cell[1], direction
                    )

            elif key == glfw.KEY_X:
                self._delete_selection()

    # ── Select mode handlers ──────────────────────────────────────

    def _select_left_down(self, vp_mouse: tuple[float, float]):
        self.mouse_down_pos = vp_mouse
        self.drag_covered = {}
        self.drag_prev_rect = None

    def _select_left_up(self, vp_mouse: tuple[float, float]):
        if self.mouse_down_pos is None:
            return

        dx = abs(vp_mouse[0] - self.mouse_down_pos[0])
        dy = abs(vp_mouse[1] - self.mouse_down_pos[1])
        is_drag = dx > CLICK_DRAG_THRESHOLD_PX or dy > CLICK_DRAG_THRESHOLD_PX

        if is_drag:
            self._handle_drag_release()
        else:
            self._handle_click(vp_mouse)

        self.mouse_down_pos = None
        self.drag_covered = None
        self.drag_prev_rect = None

    def _handle_click(self, vp_mouse: tuple[float, float]):
        cell = self._screen_to_grid(vp_mouse)
        cx, cy = cell

        # Out of bounds or empty space: clear selection
        if not (0 <= cx < self.board.width and 0 <= cy < self.board.height):
            self._deselect_all()
            return

        grid_id = int(self.board._grid[cx, cy])

        if grid_id == 0:
            # Clicked empty space: clear selection
            self._deselect_all()
        else:
            # Toggle selection of the clicked mino
            if grid_id in self.selection:
                # Deselect: move back to board
                mino = self.selection._minos[grid_id]
                self.selection.remove(mino)
                self.board.add(mino)
            else:
                # Select: move from board to selection
                mino = self.board.remove(grid_id)
                if mino is not None:
                    self.selection.add(mino)

    def _handle_drag_release(self):
        # Place all currently-selected minos back (they haven't moved)
        self._deselect_all()

        # Select minos covered by the drag rectangle
        if self.drag_covered:
            for mino_id in list(self.drag_covered.keys()):
                mino = self.board.remove(mino_id)
                if mino is not None:
                    self.selection.add(mino)

    def _deselect_all(self):
        """Place all selected minos back onto the board."""
        for mino in list(self.selection._minos.values()):
            self.selection.remove(mino)
            self.board.add(mino)

    def _select_right_down(self, vp_mouse: tuple[float, float]):
        if len(self.selection) == 0:
            return
        self.anchor_cell = self._screen_to_grid(vp_mouse)
        self.last_mouse_cell = self.anchor_cell
        self.mode = "move"

    # ── Move mode handlers ────────────────────────────────────────

    def _move_right_down(self):
        """Attempt to place all selected minos back on the board."""
        for mino in list(self.selection._minos.values()):
            if self.board.add(mino):
                self.selection.remove(mino)

        if len(self.selection) == 0:
            self._exit_move_mode()

    def _delete_selection(self):
        """Delete all selected minos, releasing their IDs."""
        for mino in list(self.selection._minos.values()):
            mino.release()
        self.selection.clear()
        self._exit_move_mode()

    def _exit_move_mode(self):
        self.mode = "select"
        self.anchor_cell = None
        self.last_mouse_cell = None

    # ── Per-frame update ──────────────────────────────────────────

    def _update_drag(self):
        """Update drag rectangle coverage while left mouse is held."""
        if self.mouse_down_pos is None or self.drag_covered is None:
            return

        vp_mouse = self.ui.viewport_mouse
        dx = abs(vp_mouse[0] - self.mouse_down_pos[0])
        dy = abs(vp_mouse[1] - self.mouse_down_pos[1])
        if dx <= CLICK_DRAG_THRESHOLD_PX and dy <= CLICK_DRAG_THRESHOLD_PX:
            return  # Still ambiguous click vs drag

        # Compute current drag rectangle in grid coords
        corner_a = self._screen_to_grid(self.mouse_down_pos)
        corner_b = self._screen_to_grid(vp_mouse)
        x0 = min(corner_a[0], corner_b[0])
        y0 = min(corner_a[1], corner_b[1])
        x1 = max(corner_a[0], corner_b[0]) + 1
        y1 = max(corner_a[1], corner_b[1]) + 1

        # Clamp to board bounds for grid reads
        bx0 = max(x0, 0)
        by0 = max(y0, 0)
        bx1 = min(x1, self.board.width)
        by1 = min(y1, self.board.height)
        new_rect = (bx0, by0, bx1, by1)

        if bx0 >= bx1 or by0 >= by1:
            # Entire rect is off-board
            exited, entered = _rect_symmetric_diff(self.drag_prev_rect, None)
        else:
            exited, entered = _rect_symmetric_diff(self.drag_prev_rect, new_rect)

        # Process exited cells
        for rx0, ry0, rx1, ry1 in exited:
            for cx in range(max(rx0, 0), min(rx1, self.board.width)):
                for cy in range(max(ry0, 0), min(ry1, self.board.height)):
                    mid = int(self.board._grid[cx, cy])
                    if mid != 0 and mid in self.drag_covered:
                        self.drag_covered[mid] -= 1
                        if self.drag_covered[mid] <= 0:
                            del self.drag_covered[mid]

        # Process entered cells
        for rx0, ry0, rx1, ry1 in entered:
            for cx in range(max(rx0, 0), min(rx1, self.board.width)):
                for cy in range(max(ry0, 0), min(ry1, self.board.height)):
                    mid = int(self.board._grid[cx, cy])
                    if mid != 0:
                        self.drag_covered[mid] = self.drag_covered.get(mid, 0) + 1

        self.drag_prev_rect = new_rect if (bx0 < bx1 and by0 < by1) else None

    def _update_move(self):
        """Translate selection to follow the mouse each frame."""
        if self.last_mouse_cell is None:
            return

        vp_mouse = self.ui.viewport_mouse
        current_cell = self._screen_to_grid(vp_mouse)
        dx = current_cell[0] - self.last_mouse_cell[0]
        dy = current_cell[1] - self.last_mouse_cell[1]

        if dx != 0 or dy != 0:
            self.selection.translate(dx, dy)
            self.anchor_cell = (
                self.anchor_cell[0] + dx,
                self.anchor_cell[1] + dy,
            )
            self.last_mouse_cell = current_cell

    def frame(self, dt):
        # Camera input handling
        viewport_focused = self.ui.viewport_focused
        viewport_size = self.ui.viewport_size
        if viewport_size[0] > 0 and viewport_size[1] > 0:
            self.renderer.camera.update(self.window, dt, viewport_focused, viewport_size)

        # Resize render target if viewport changed size
        rt = self.renderer.camera.target_dimensions
        if viewport_size[0] > 0 and viewport_size[1] > 0 and (rt[0] != viewport_size[0] or rt[1] != viewport_size[1]):
            self.renderer.resize(viewport_size)

        # Selection state machine updates
        if self.mode == "select":
            self._update_drag()
        elif self.mode == "move":
            self._update_move()

        # Render grid to offscreen framebuffer
        self.renderer.render()

        # Restore default framebuffer for ImGui
        self.ctx.screen.use()

        # Draw UI (includes viewport panel showing render target)
        self.ui.frame()
