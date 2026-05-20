"""Challenge generator for the research engine.

generate_challenge() takes a parent recipe and produces a Challenge with
heightened constraints.  First-tier challenges for tier-0 recipes generate
initial constraints from scratch.

Pure engine logic -- no graphics or UI dependencies.
"""

from __future__ import annotations

import random as _random
from typing import Optional

from .challenge import make_challenge, Challenge
from .recipe import Recipe
from .species import ALL_SPECIES
from .entity_type import EntityType

SpeciesId = int

# Center of the 32x32 research board
_BOARD_CENTER_X = 16
_BOARD_CENTER_Y = 16


def generate_challenge(parent_recipe: Recipe,
                       rng: _random.Random | None = None) -> Challenge:
    """Generate a Challenge derived from parent_recipe.

    For tier-0 recipes (source_constraints is None):
        Generate initial constraints: the recipe's own species + one random
        other species, with mutual demand {A: {B: 1}, B: {A: 1}}.
        Bridge recipes also get a single white-line cell at board center.

    For tier >= 1 recipes (source_constraints is not None):
        Heighten existing constraints:
        1. Pick a random existing constraint edge, +1 to its count.
        2. 25% chance: add a new species not yet in constraints.
        3. Bridge: white_line_cells length += 1.

    Args:
        parent_recipe: The recipe being upgraded.
        rng: Random instance for determinism.  Defaults to unseeded.

    Returns:
        A new Challenge with parent_recipe_id = parent_recipe.id.
    """
    if rng is None:
        rng = _random.Random()

    if parent_recipe.source_constraints is None:
        return _generate_initial_challenge(parent_recipe, rng)
    else:
        return _heighten_challenge(parent_recipe, rng)


def _generate_initial_challenge(recipe: Recipe,
                                rng: _random.Random) -> Challenge:
    """Generate the first challenge for a tier-0 recipe."""
    # Get the recipe's species (first mino's species)
    recipe_species_id = recipe.minos[0].species.id

    # Pick one random other species
    other_species = [s for s in ALL_SPECIES if s.id != recipe_species_id]
    chosen = rng.choice(other_species)

    constraints: dict[int, dict[int, int]] = {
        recipe_species_id: {chosen.id: 2},
        chosen.id: {recipe_species_id: 3},
    }

    white_line_cells = None
    if recipe.entity_type == EntityType.BRIDGE:
        # Span for the tier-1 bridge this challenge will mint: 2*1+1 = 3
        init_length = 3
        start_y = _BOARD_CENTER_Y - init_length // 2
        white_line_cells = tuple(
            (_BOARD_CENTER_X, start_y + i) for i in range(init_length)
        )

    return make_challenge(
        constraints=constraints,
        parent_recipe_id=recipe.id,
        white_line_cells=white_line_cells,
    )


def _heighten_challenge(recipe: Recipe,
                        rng: _random.Random) -> Challenge:
    """Heighten the constraints from the parent recipe's source_constraints."""
    # Deep-copy constraints (nested dicts of ints)
    constraints: dict[int, dict[int, int]] = {
        src: dict(demands)
        for src, demands in recipe.source_constraints.items()
    }
    # 1. 25% chance: add a new species not yet in constraints
    existing_species: set[int] = set()
    for src, demands in constraints.items():
        existing_species.add(src)
        for tgt_id in demands:
            existing_species.add(tgt_id)

    available = [s for s in ALL_SPECIES if s.id not in existing_species]
    if len(existing_species)< 4 and available and rng.random() < 0.25:
        new_sp = rng.choice(available)
        # Pick 2 random existing species A requires new and new requires B
        existing_sp_id = rng.choice(list(existing_species))
        other_sp_id = rng.choice(list(existing_species))
        constraints.setdefault(new_sp.id, {})[existing_sp_id] = 1
        constraints.setdefault(other_sp_id, {})[new_sp.id] = 1
    else:
        # 2. Else, Pick a random constraint edge and increment its count
        all_edges: list[tuple[int, int]] = []
        for src, demands in constraints.items():
            for tgt in demands:
                all_edges.append((src, tgt))

        if all_edges:
            src, tgt = rng.choice(all_edges)
            constraints[src][tgt] += 1


    # 3. Bridge: extend white line
    white_line_cells = None
    if recipe.entity_type == EntityType.BRIDGE:
        # Bridge span = 2*tier+1 for the tier being minted (recipe.tier+1).
        new_length = 2 * (recipe.tier + 1) + 1
        # Build vertical line centered at board center
        start_y = _BOARD_CENTER_Y - new_length // 2
        white_line_cells = tuple(
            (_BOARD_CENTER_X, start_y + i) for i in range(new_length)
        )

    return make_challenge(
        constraints=constraints,
        parent_recipe_id=recipe.id,
        white_line_cells=white_line_cells,
    )
