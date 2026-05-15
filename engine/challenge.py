"""Challenge dataclass and constraint evaluation for the research engine.

A Challenge defines adjacency-constraint demands between species. The player
must arrange minos on the research board to satisfy all demands.

Pure engine logic — no graphics or UI dependencies.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Optional

from .species import SPECIES_BY_ID

# Type aliases
SpeciesId = int
Cell = tuple[int, int]


@dataclass(frozen=True)
class Challenge:
    """An adjacency-constraint puzzle for the research board.

    constraints: {species_id: {neighbor_species_id: required_count}}
        e.g. {5: {3: 2}} means "every L-species mino needs 2 S-species neighbors"
    white_line_cells: bridge challenges only — immovable cells on the board
    parent_recipe_id: the recipe being upgraded by this challenge
    palette_species: frozenset of species IDs that may be placed (union of all
                     species mentioned in constraints, both keys and values)
    """
    constraints: dict[SpeciesId, dict[SpeciesId, int]]
    white_line_cells: Optional[tuple[Cell, ...]]
    parent_recipe_id: int
    palette_species: frozenset[SpeciesId]


def make_challenge(constraints: dict[SpeciesId, dict[SpeciesId, int]],
                   parent_recipe_id: int,
                   white_line_cells: Optional[tuple[Cell, ...]] = None) -> Challenge:
    """Construct a Challenge, auto-computing palette_species from constraints."""
    species_ids: set[int] = set()
    for src, demands in constraints.items():
        species_ids.add(src)
        for tgt in demands:
            species_ids.add(tgt)
    return Challenge(
        constraints=constraints,
        white_line_cells=white_line_cells,
        parent_recipe_id=parent_recipe_id,
        palette_species=frozenset(species_ids),
    )


def demand_status(mino, challenge: Challenge, board) -> dict[SpeciesId, int]:
    """For a mino on the research board, return {species_id: remaining_need}.

    Each value is max(0, required - actual). A mino is satisfied when all
    values are 0 (or the dict is empty — species not in constraints).
    """
    if mino.species is None:
        return {}
    demands = challenge.constraints.get(mino.species.id, {})
    if not demands:
        return {}
    neighbors = board.get_neighbs(mino)
    actual = Counter(
        n.species.id for n in neighbors if n.species is not None
    )
    return {s: max(0, need - actual.get(s, 0)) for s, need in demands.items()}


def is_mino_satisfied(mino, challenge: Challenge, board) -> bool:
    """True if all of this mino's demands are met."""
    status = demand_status(mino, challenge, board)
    return all(v == 0 for v in status.values())


def is_challenge_solved(challenge: Challenge, board) -> bool:
    """True if every placed mino is satisfied AND every palette species
    has at least one placed instance.

    Per spec section 6.3: validation requires the palette union to be
    non-empty and every species listed in constraints to be represented.
    """
    if not board._minos:
        return False
    placed_species: set[int] = set()
    for mino in board._minos.values():
        if mino.species is not None:
            placed_species.add(mino.species.id)
        if not is_mino_satisfied(mino, challenge, board):
            return False
    return challenge.palette_species.issubset(placed_species)


def compute_all_demands(challenge: Challenge, board) -> list[tuple[int, dict[SpeciesId, int]]]:
    """Compute demand_status for every placed mino.

    Returns list of (mino_id, {species_id: remaining_need}).
    Only includes minos with at least one unmet demand.
    """
    result = []
    for mino_id, mino in board._minos.items():
        status = demand_status(mino, challenge, board)
        if status and any(v > 0 for v in status.values()):
            result.append((mino_id, status))
    return result
