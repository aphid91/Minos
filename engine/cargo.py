"""Cargo type enumeration (Section 3.3 of the game spec).

Cargo is carried by logistics entities (belts, splitters, bridges),
produced by drills and pylons, and consumed by assemblers.
"""

from enum import IntEnum


class CargoType(IntEnum):
    RED = 0
    ORANGE = 1
    YELLOW = 2
    GREEN = 3
    SKY_BLUE = 4
    BLUE = 5
    PURPLE = 6
    ELECTRON = 7


# Cargo hue values for rendering.  Maps CargoType -> float hue in [0, 1).
# Matches species hues from species.py where applicable.
# ELECTRON maps to None (achromatic — rendered as white).
CARGO_HUES: dict[CargoType, float | None] = {
    CargoType.RED:      0.0,
    CargoType.ORANGE:   0.083,
    CargoType.YELLOW:   0.167,
    CargoType.GREEN:    0.333,
    CargoType.SKY_BLUE: 0.50,
    CargoType.BLUE:     0.667,
    CargoType.PURPLE:   0.833,
    CargoType.ELECTRON: None,
}
