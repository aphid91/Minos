"""Tetromino species definitions.

Each Species is a frozen dataclass holding the canonical shape and color
for one of the 7 standard tetrominos.
"""

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Species:
    """A Mino's kind -- determines shape and color."""

    id: int           # 0..6
    name: str         # single-letter name: "I", "O", "T", "S", "Z", "L", "J"
    cells: tuple      # tuple of (x, y) pairs -- the local shape
    hue: float        # HSV hue in [0, 1)

    @property
    def shape(self) -> np.ndarray:
        """Return shape as Nx2 int32 ndarray (for Mino construction)."""
        return np.array(self.cells, dtype=np.int32)


# ── The 7 standard tetrominos ─────────────────────────────────────────

I_SPECIES = Species(0, "I", ((0, 0), (1, 0), (2, 0), (3, 0)), 0.50)    # cyan
O_SPECIES = Species(1, "O", ((0, 0), (1, 0), (0, 1), (1, 1)), 0.167)   # yellow
T_SPECIES = Species(2, "T", ((0, 0), (1, 0), (2, 0), (1, 1)), 0.833)   # purple
S_SPECIES = Species(3, "S", ((0, 0), (1, 0), (1, 1), (2, 1)), 0.333)   # green
Z_SPECIES = Species(4, "Z", ((1, 0), (2, 0), (0, 1), (1, 1)), 0.0)     # red
L_SPECIES = Species(5, "L", ((0, 0), (0, 1), (0, 2), (1, 0)), 0.083)   # orange
J_SPECIES = Species(6, "J", ((0, 0), (1, 0), (1, 1), (1, 2)), 0.667)   # blue

ALL_SPECIES: tuple[Species, ...] = (
    I_SPECIES, T_SPECIES, L_SPECIES, O_SPECIES, J_SPECIES, 
    S_SPECIES, Z_SPECIES,  
)

SPECIES_BY_NAME: dict[str, Species] = {s.name: s for s in ALL_SPECIES}
SPECIES_BY_ID: dict[int, Species] = {s.id: s for s in ALL_SPECIES}
