import numpy as np
from ui import UIBase
from engine import MinoBoard, Mino, Transform


class Orchestrator:
    def __init__(self, window):
        self.window = window
        self.ui = UIBase(window)
        self.board = MinoBoard(16, 16)
        self.ui.bind(self.board)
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
        self.ui.frame()
