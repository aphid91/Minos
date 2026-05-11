import numpy as np


class Transform:
    """Lightweight 2D grid transform: translation + cardinal rotation.

    Orientation k means "rotate local coords by k*90 degrees CCW":
        0: identity       +Y points up
        1: 90 CCW         +Y points left
        2: 180            +Y points down
        3: 270 CCW        +Y points right
    """

    _ROT = np.array([
        [[ 1,  0], [ 0,  1]],  # 0:   identity
        [[ 0, -1], [ 1,  0]],  # 1:   90 CCW
        [[-1,  0], [ 0, -1]],  # 2:   180
        [[ 0,  1], [-1,  0]],  # 3:   270 CCW
    ], dtype=np.int32)

    __slots__ = ('x', 'y', 'orientation')

    def __init__(self, x: int = 0, y: int = 0, orientation: int = 0):
        self.x = x
        self.y = y
        self.orientation = orientation % 4

    def apply(self, local_coords: np.ndarray) -> np.ndarray:
        """Transform Nx2 local coordinates to world coordinates.

        world = local @ R^T + [x, y]
        """
        R = self._ROT[self.orientation]
        return local_coords @ R.T + np.array([self.x, self.y], dtype=np.int32)

    def __repr__(self) -> str:
        return f"Transform(x={self.x}, y={self.y}, ori={self.orientation})"
