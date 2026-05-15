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

    For bridge challenges (white_line_cells is not None): additionally
    requires that the non-white-line minos form exactly two connected
    components in the board's adjacency graph.
    """
    if not board._minos:
        return False
    placed_species: set[int] = set()
    for mino in board._minos.values():
        if mino.species is not None:
            placed_species.add(mino.species.id)
        if not is_mino_satisfied(mino, challenge, board):
            return False
    if not challenge.palette_species.issubset(placed_species):
        return False

    # Component validation
    if challenge.white_line_cells is not None:
        # Bridge: exactly two components, each adjacent to the white line
        if not _check_bridge_components(board, challenge.white_line_cells):
            return False
    else:
        # Non-bridge: all placed minos must form exactly one component
        if not _check_single_component(board):
            return False

    return True


def _find_components(board) -> list[set[int]]:
    """Find all connected components among non-white-line minos.

    Returns a list of sets, where each set contains the mino IDs
    in one connected component.  Uses the board's adjacency graph.
    """
    real_mino_ids = {mid for mid, m in board._minos.items()
                     if m.species is not None}

    if not real_mino_ids:
        return []

    components: list[set[int]] = []
    unvisited = set(real_mino_ids)

    while unvisited:
        start = next(iter(unvisited))
        component: set[int] = set()
        queue = [start]
        component.add(start)

        while queue:
            current = queue.pop(0)
            for neighbor_id in board._graph.get(current, set()):
                if neighbor_id in unvisited and neighbor_id not in component:
                    component.add(neighbor_id)
                    queue.append(neighbor_id)

        unvisited -= component
        components.append(component)

    return components


def _check_single_component(board) -> bool:
    """Non-bridge: all placed minos must form exactly one connected component."""
    components = _find_components(board)
    return len(components) == 1


def _check_bridge_components(board, white_line_cells) -> bool:
    """Bridge: exactly two components, each with at least one mino
    adjacent to a white-line cell.

    This prevents illegally long bridges by requiring both halves to
    touch the white-line gap.
    """
    components = _find_components(board)
    if len(components) != 2:
        return False

    # Build set of white-line cell positions
    white_cells = set(white_line_cells)

    # For each component, check that at least one mino has a cell
    # adjacent to a white-line cell
    for component in components:
        if not _component_touches_white_line(board, component, white_cells):
            return False

    return True


def _component_touches_white_line(board, component: set[int],
                                  white_cells: set[tuple[int, int]]) -> bool:
    """True if any mino in the component has a cell adjacent to a white-line cell."""
    _DIRS = ((1, 0), (-1, 0), (0, 1), (0, -1))
    for mino_id in component:
        mino = board._minos.get(mino_id)
        if mino is None:
            continue
        for x, y in mino.world_cells():
            for dx, dy in _DIRS:
                if (int(x) + dx, int(y) + dy) in white_cells:
                    return True
    return False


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
