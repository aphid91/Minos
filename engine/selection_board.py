import numpy as np
from .mino import Mino


class SelectionBoard:
    """Holds minos in floating state -- no collision rules, no adjacency."""

    def __init__(self, width: int, height: int):
        self.width = width
        self.height = height
        self._grid = np.zeros((width, height), dtype=np.uint32)
        self._minos: dict[int, Mino] = {}
        self._grid_dirty: bool = True

    def add(self, mino: Mino) -> None:
        """Stamp mino cells into grid. No collision check. Off-board cells ignored."""
        self._minos[mino._id] = mino
        cells = mino.world_cells()
        for x, y in cells:
            if 0 <= x < self.width and 0 <= y < self.height:
                self._grid[x, y] = mino._id
        self._grid_dirty = True

    def remove(self, mino: Mino) -> None:
        """Zero the mino's cells and remove from dict."""
        cells = mino.world_cells()
        for x, y in cells:
            if 0 <= x < self.width and 0 <= y < self.height:
                if self._grid[x, y] == mino._id:
                    self._grid[x, y] = 0
        del self._minos[mino._id]
        self._grid_dirty = True

    def clear(self) -> None:
        """Zero entire grid and empty minos dict."""
        self._grid[:] = 0
        self._minos.clear()
        self._grid_dirty = True

    def translate(self, dx: int, dy: int) -> None:
        """Translate all minos by (dx, dy) and repaint grid."""
        # Zero old cells
        for mino in self._minos.values():
            cells = mino.world_cells()
            for x, y in cells:
                if 0 <= x < self.width and 0 <= y < self.height:
                    if self._grid[x, y] == mino._id:
                        self._grid[x, y] = 0

        # Update transforms
        for mino in self._minos.values():
            mino.transform.x += dx
            mino.transform.y += dy

        # Stamp new cells
        for mino in self._minos.values():
            cells = mino.world_cells()
            for x, y in cells:
                if 0 <= x < self.width and 0 <= y < self.height:
                    self._grid[x, y] = mino._id

        self._grid_dirty = True

    def rotate(self, anchor_x: int, anchor_y: int, direction: int) -> None:
        """Rotate all minos 90 degrees around anchor cell.

        direction: +1 for CCW, -1 for CW.
        """
        # Zero old cells
        for mino in self._minos.values():
            cells = mino.world_cells()
            for x, y in cells:
                if 0 <= x < self.width and 0 <= y < self.height:
                    if self._grid[x, y] == mino._id:
                        self._grid[x, y] = 0

        # Rotate transforms
        for mino in self._minos.values():
            dx = mino.transform.x - anchor_x
            dy = mino.transform.y - anchor_y
            if direction == 1:  # CCW
                new_dx, new_dy = -dy, dx
            else:  # CW
                new_dx, new_dy = dy, -dx
            mino.transform.x = anchor_x + new_dx
            mino.transform.y = anchor_y + new_dy
            mino.transform.orientation = (mino.transform.orientation + direction) % 4

        # Stamp new cells
        for mino in self._minos.values():
            cells = mino.world_cells()
            for x, y in cells:
                if 0 <= x < self.width and 0 <= y < self.height:
                    self._grid[x, y] = mino._id

        self._grid_dirty = True

    def __contains__(self, mino_id: int) -> bool:
        return mino_id in self._minos

    def __len__(self) -> int:
        return len(self._minos)
