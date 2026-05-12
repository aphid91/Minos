import glfw
import numpy as np
from ui import UIBase
from engine import MinoBoard, Mino, Transform
from render import GridRenderer


class Orchestrator:
    def __init__(self, window, ctx):
        self.window = window
        self.ctx = ctx
        self.board = MinoBoard(16, 32)

        # Renderer
        w, h = glfw.get_framebuffer_size(window)
        viewport_size = (max(w, 1), max(h, 1))
        self.renderer = GridRenderer(ctx, self.board, viewport_size)

        # UI (needs renderer for viewport display)
        self.ui = UIBase(window)
        self.ui.bind(self.board, self.renderer)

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
        self.board.add(Mino(d_shape, Transform(2, 3)))

    def frame(self, dt):
        # Camera input handling
        viewport_focused = self.ui.viewport_focused
        viewport_size = self.ui.viewport_size
        if viewport_size[0]>0 and viewport_size[1]>0:
            self.renderer.camera.update(self.window, dt, viewport_focused, viewport_size)

        # Resize render target if viewport changed size
        rt = self.renderer.camera.target_dimensions
        if viewport_size[0] > 0 and viewport_size[1] > 0 and (rt[0] != viewport_size[0] or rt[1] != viewport_size[1]):
            self.renderer.resize(viewport_size)

        # Render grid to offscreen framebuffer
        self.renderer.render()

        # Restore default framebuffer for ImGui
        self.ctx.screen.use()

        # Draw UI (includes viewport panel showing render target)
        self.ui.frame()
