"""Ore map generation for the game board.

generate_ore() scatters patches of single-ore-type blobs across a MinoBoard.
Each patch is a noisy disk: cells within a random radius of a random center
are filled with a configurable probability, producing organic-looking deposits.

Pure engine logic -- no graphics or UI dependencies.
"""

from __future__ import annotations

import random as _random
from dataclasses import dataclass

from .board import MinoBoard
from .cargo import CargoType


@dataclass(frozen=True)
class OreGenConfig:
    """Tuning knobs for ore map generation.

    patches_per_type: how many patches to scatter per ore type.
    min_patch_radius: smallest blob radius in cells.
    max_patch_radius: largest blob radius in cells.
    fill_probability: chance each cell within the radius gets ore (0..1).
        1.0 = solid disk, lower = more ragged/organic.
    margin: minimum distance from board edge to patch center.
    """
    patches_per_type: int = 12
    min_patch_radius: int = 4
    max_patch_radius: int = 12
    fill_probability: float = 0.55
    margin: int = 20


def generate_ore(
    board: MinoBoard,
    seed: int | None = None,
    config: OreGenConfig | None = None,
) -> None:
    """Populate board with scattered ore patches.

    For each ore type (RED..PURPLE, excluding ELECTRON), scatters
    config.patches_per_type noisy-disk patches at random positions.
    Overlapping patches are resolved by last-write-wins.

    Args:
        board:  The MinoBoard to write ore into (via board.set_ore).
        seed:   RNG seed for reproducibility. None = unseeded.
        config: Generation parameters. None = OreGenConfig() defaults.
    """
    if config is None:
        config = OreGenConfig()

    rng = _random.Random(seed)

    w, h = board.width, board.height
    margin = min(config.margin, w // 4, h // 4)

    types = [CargoType(i) for i in range(7)]  # RED through PURPLE

    for cargo_type in types:
        for _ in range(config.patches_per_type):
            _place_patch(board, rng, cargo_type, w, h, margin, config)


def clear_ore(board: MinoBoard) -> None:
    """Remove all ore from the board."""
    board._ore.clear()
    board._ore_grid[:] = 0
    board._ore_dirty = True


def _place_patch(
    board: MinoBoard,
    rng: _random.Random,
    cargo_type: CargoType,
    w: int, h: int,
    margin: int,
    config: OreGenConfig,
) -> None:
    """Place a single noisy-disk ore patch."""
    cx = rng.randint(margin, w - 1 - margin)
    cy = rng.randint(margin, h - 1 - margin)
    radius = rng.randint(config.min_patch_radius, config.max_patch_radius)

    r_sq = radius * radius
    fill = config.fill_probability

    for dx in range(-radius, radius + 1):
        for dy in range(-radius, radius + 1):
            if dx * dx + dy * dy > r_sq:
                continue
            x, y = cx + dx, cy + dy
            if 0 <= x < w and 0 <= y < h:
                if rng.random() < fill:
                    board.set_ore(x, y, cargo_type)
