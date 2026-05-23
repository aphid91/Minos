import numpy as np
from .mino import Mino, MAX_MINOS


class MinoBoard:
    """Grid-based container for Minos with adjacency tracking.

    Grid convention: _grid[x, y] with shape (width, height).
    Print grid.T for a visually intuitive layout (rows=y, cols=x).
    """

    _DIRECTIONS = np.array([[1, 0], [-1, 0], [0, 1], [0, -1]], dtype=np.int32)

    def __init__(self, width: int, height: int):
        self.width = width
        self.height = height
        self._grid: np.ndarray = np.zeros((width, height), dtype=np.uint32)
        self._minos: dict[int, Mino] = {}
        self._graph: dict[int, set[int]] = {}

        # MINO_STRUCT — 4 floats per mino: [hue, cargo_hue, entity_id, status]
        # cargo_hue: -1.0 = no cargo, 0.0..1.0 = cargo hue, 1.0 = electron (white)
        # entity_id: 0.0 = no entity, >0 = entity ID (set by EntityBoard)
        # status: game: 0=working, 1=idle, 2=blocked; research: unmet demand count
        self._mino_data: np.ndarray = np.full((MAX_MINOS, 4), -1.0, dtype=np.float32)
        self._mino_data_dirty: bool = True
        self._grid_dirty: bool = True

        # Ore overlay — sparse dict mapping (x, y) -> CargoType
        self._ore: dict[tuple[int, int], object] = {}
        # Ore texture — uint8 per cell: 0 = no ore, CargoType.value + 1 = ore present
        self._ore_grid: np.ndarray = np.zeros((width, height), dtype=np.uint8)
        self._ore_dirty: bool = True

        # Port overlay — uint8 per cell: 0 = no port, 1 = output port
        self._port_grid: np.ndarray = np.zeros((width, height), dtype=np.uint8)
        self._port_dirty: bool = True

        # Pylon power overlay — uint8 per cell: 0 = unpowered, 1 = powered
        self._pylon_grid: np.ndarray = np.zeros((width, height), dtype=np.uint8)
        self._pylon_dirty: bool = True

    # ── Public API ────────────────────────────────────────────────

    def add(self, mino: Mino) -> bool:
        """Place a mino on the board.

        Off-board cells are silently ignored (minos can hang off edges).
        Rejects if: zero cells on board, or any on-board cell overlaps.
        """
        cells = mino.world_cells()

        # Which cells land on the board?
        on_board = (
            (cells[:, 0] >= 0) & (cells[:, 0] < self.width) &
            (cells[:, 1] >= 0) & (cells[:, 1] < self.height)
        )
        if not np.any(on_board):
            return False

        board_cells = cells[on_board]

        # Overlap check (vectorized)
        occupied = self._grid[board_cells[:, 0], board_cells[:, 1]]
        if np.any(occupied != 0):
            return False

        # Commit
        mino_id = mino._id
        mino.placed = True

        for x, y in board_cells:
            self._grid[x, y] = mino_id

        self._minos[mino_id] = mino
        self._graph[mino_id] = set()
        self._recompute_neighbors(mino_id)

        # MINO_STRUCT
        self._mino_data[mino_id, 0] = mino.hue
        self._mino_data[mino_id, 1] = -1.0  # no cargo
        self._mino_data[mino_id, 2] = 0.0   # entity_id (set by EntityBoard)
        self._mino_data[mino_id, 3] = 0.0   # status (set by status sync pass)
        self._mino_data_dirty = True
        self._grid_dirty = True

        return True

    def remove(self, target) -> Mino | None:
        """Remove a mino by ID (int), Mino object, or position (x, y) tuple.

        Returns the removed Mino, or None if not found.
        """
        mino_id = self._resolve_id(target)
        if mino_id is None:
            return None

        mino = self._minos.get(mino_id)
        if mino is None:
            return None

        # Clear grid cells
        cells = mino.world_cells()
        for x, y in cells:
            if 0 <= x < self.width and 0 <= y < self.height:
                if self._grid[x, y] == mino_id:
                    self._grid[x, y] = 0

        # Update graph: remove edges from neighbors, then delete entry
        for neighbor_id in self._graph.get(mino_id, set()):
            self._graph[neighbor_id].discard(mino_id)
        del self._graph[mino_id]

        del self._minos[mino_id]
        mino.placed = False
        self._grid_dirty = True
        return mino

    def get(self, x: int, y: int) -> Mino | None:
        """Return the Mino at grid position (x, y), or None."""
        if not (0 <= x < self.width and 0 <= y < self.height):
            return None
        mino_id = int(self._grid[x, y])
        if mino_id == 0:
            return None
        return self._minos.get(mino_id)

    def get_neighbs(self, target) -> list[Mino]:
        """Get neighboring Minos (sharing grid edges, not corners).

        Args:
            target: Mino object or int mino id.
        """
        if isinstance(target, Mino):
            mino_id = target._id
        elif isinstance(target, int):
            mino_id = target
        else:
            raise TypeError(f"get_neighbs() expects Mino or int, got {type(target)}")

        neighbor_ids = self._graph.get(mino_id, set())
        return [self._minos[nid] for nid in neighbor_ids if nid in self._minos]

    # ── Internal ──────────────────────────────────────────────────

    def _resolve_id(self, target) -> int | None:
        """Resolve a remove() target to a mino id."""
        if isinstance(target, int):
            return target
        if isinstance(target, Mino):
            return target._id
        if isinstance(target, tuple) and len(target) == 2:
            x, y = target
            if 0 <= x < self.width and 0 <= y < self.height:
                mid = int(self._grid[x, y])
                return mid if mid != 0 else None
            return None
        raise TypeError(f"remove() expects int, Mino, or (x,y) tuple, got {type(target)}")

    def _recompute_neighbors(self, mino_id: int):
        """Recompute adjacency edges for a single mino after placement."""
        mino = self._minos[mino_id]
        cells = mino.world_cells()

        neighbors: set[int] = set()
        for x, y in cells:
            for dx, dy in self._DIRECTIONS:
                nx, ny = x + dx, y + dy
                if 0 <= nx < self.width and 0 <= ny < self.height:
                    other_id = int(self._grid[nx, ny])
                    if other_id != 0 and other_id != mino_id:
                        neighbors.add(other_id)

        # Set edges (symmetric)
        self._graph[mino_id] = neighbors
        for nid in neighbors:
            self._graph[nid].add(mino_id)

    # ── Ore layer ──────────────────────────────────────────────────

    def set_ore(self, x: int, y: int, ore_type) -> None:
        """Place an ore cell. ore_type is a CargoType (not ELECTRON)."""
        if not (0 <= x < self.width and 0 <= y < self.height):
            return
        self._ore[(x, y)] = ore_type
        self._ore_grid[x, y] = int(ore_type) + 1  # +1 so 0 means "no ore"
        self._ore_dirty = True

    def remove_ore(self, x: int, y: int) -> None:
        """Remove ore from a cell."""
        self._ore.pop((x, y), None)
        if 0 <= x < self.width and 0 <= y < self.height:
            self._ore_grid[x, y] = 0
            self._ore_dirty = True

    def ore_at(self, x: int, y: int):
        """Return the CargoType of ore at (x, y), or None."""
        return self._ore.get((x, y))

    def __repr__(self) -> str:
        return f"MinoBoard({self.width}x{self.height}, {len(self._minos)} minos)"
