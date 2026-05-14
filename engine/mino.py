import random

import numpy as np
from .transform import Transform
from .species import Species

MAX_MINOS = 12000


class IdProvider:
    """Hands out unique Mino IDs. 0 is reserved for "empty"."""

    def __init__(self):
        self._next: int = 1
        self._free: list[int] = []

    def next_id(self) -> int:
        if self._free:
            return self._free.pop()
        if self._next >= MAX_MINOS:
            raise RuntimeError(
                "MAX_MINOS pool exhausted; no IDs available to assign"
            )
        id_ = self._next
        self._next += 1
        return id_

    def release(self, id: int) -> None:
        self._free.append(id)

    def reset(self):
        self._next = 1
        self._free.clear()


# Module-level singleton — every Mino draws from the same pool.
id_provider = IdProvider()


class Mino:
    """A polyomino piece: a set of occupied cells with a transform."""

    __slots__ = ('_id', 'shape', 'transform', 'species', 'sated', 'placed', 'hue')

    def __init__(self, species_or_shape, transform: Transform | None = None):
        self._id: int = id_provider.next_id()
        self.transform: Transform = transform or Transform()
        self.sated: bool = True
        self.placed: bool = False

        if isinstance(species_or_shape, Species):
            self.species: Species | None = species_or_shape
            self.shape: np.ndarray = species_or_shape.shape
            self.hue: float = species_or_shape.hue
        else:
            self.species = None
            self.shape = np.asarray(species_or_shape, dtype=np.int32).reshape(-1, 2)
            self.hue = random.random()

    @property
    def id(self) -> int:
        return self._id

    def release(self) -> None:
        """Return this mino's ID to the pool. The object is dead after this call."""
        id_provider.release(self._id)

    def world_cells(self) -> np.ndarray:
        """Return Nx2 array of this mino's cells in world coordinates."""
        return self.transform.apply(self.shape)

    def __repr__(self) -> str:
        return f"Mino(id={self._id}, cells={len(self.shape)}, placed={self.placed})"
