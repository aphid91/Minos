"""Recipe and MinoTemplate definitions.

A Recipe is the blueprint for an Entity: it specifies the mino configuration,
stats, cost, and entity type.  MinoTemplate describes one mino within a recipe
(species + local transform).

create_starting_recipes() builds the 7 tier-0 recipes (one per EntityType).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import NamedTuple, Optional

from .entity_type import EntityType
from .species import Species, ALL_SPECIES, SPECIES_BY_NAME
from .cargo import CargoType, CARGO_HUES
from .transform import Transform


class MinoTemplate(NamedTuple):
    """One mino within a recipe: species + local transform."""
    species: Species
    local_transform: Transform


@dataclass(frozen=True)
class BeltExtras:
    """Belt-specific recipe extras: output cell offset.

    Offset is a local coordinate relative to the entity's placement origin.
    Rotates with the entity's orientation via the same rotation math
    as Transform.  Identifies the cell adjacent to the entity's footprint
    where the belt pushes cargo to.
    """
    output_offset: tuple[int, int]


@dataclass(frozen=True)
class SplitterExtras:
    """Splitter-specific recipe extras: multiple outputs.

    output_offsets is a tuple of (x, y) local coordinate pairs.
    Round-robin selection uses activation_count % len(output_offsets).
    """
    output_offsets: tuple[tuple[int, int], ...]


@dataclass(frozen=True)
class BridgeExtras:
    """Bridge-specific recipe extras: output offset.

    Output is adjacent to the second mino's footprint, in local
    coordinates relative to the entity's placement origin (minos[0]).
    """
    output_offset: tuple[int, int]


@dataclass(frozen=True)
class SingleOutputExtras:
    """Single output port for drills and pylons.

    Offset is a local coordinate relative to the entity's placement origin.
    The entity pushes its produced cargo to this adjacent cell.
    """
    output_offset: tuple[int, int]


@dataclass(frozen=True)
class Recipe:
    """Blueprint for placing an Entity.

    Full spec shape (Section 3.4) with inert defaults for fields that
    become active in later steps.
    """
    id: int
    name: str
    entity_type: EntityType
    tier: int
    parent_id: Optional[int]
    minos: tuple[MinoTemplate, ...]
    cost: dict                        # dict[CargoType, int] -- CargoType deferred to Step 5
    speed: float
    productivity: float
    time_cost: int = 0                # base ticks of work after ingredients gathered
    # Fields that are no-ops until later steps:
    extras: object = None             # RecipeExtras -- Step 5-6
    research_threshold: int = 0       # Step 10+
    research_progress: int = 0        # Step 10+
    research_points: int = 0          # Step 10+
    source_constraints: dict | None = None  # {species_id: {species_id: count}} from minting challenge


# ── Species-name → CargoType mapping ────────────────────────────

def _build_species_cargo_map() -> dict[str, CargoType]:
    """Build a species-name -> CargoType lookup using hue matching."""
    hue_to_cargo: dict[float, CargoType] = {}
    for ct, hue in CARGO_HUES.items():
        if hue is not None:
            hue_to_cargo[hue] = ct
    mapping: dict[str, CargoType] = {}
    for species in ALL_SPECIES:
        if species.hue in hue_to_cargo:
            mapping[species.name] = hue_to_cargo[species.hue]
    return mapping


SPECIES_NAME_TO_CARGO: dict[str, CargoType] = _build_species_cargo_map()


# ── Cost helper functions ──────────────────────────────────────
# These are swappable: to change which metric drives which cost
# component, just swap which helper is called in create_starting_recipes()
# and mint_recipe().

def compute_surface_area(cells) -> int:
    """Count cells orthogonally adjacent to footprint but not in it.

    *cells* is an iterable of (x, y) pairs (the footprint).
    """
    footprint = set((int(x), int(y)) for x, y in cells)
    adjacent: set[tuple[int, int]] = set()
    for x, y in footprint:
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nb = (x + dx, y + dy)
            if nb not in footprint:
                adjacent.add(nb)
    return len(adjacent)


def compute_footprint_area(cells) -> int:
    """Count the number of cells in the footprint."""
    return sum(1 for _ in cells)


def compute_mino_count(mino_templates) -> int:
    """Count the number of minos in the recipe."""
    return len(mino_templates)


def cost_to_cargo_types(
    cost: dict,
    productivity: float = 1.0,
    ore_mult: float = 1.0,
    electron_mult: float = 1.0,
) -> dict[int, int]:
    """Convert a recipe cost dict (string keys) to CargoType-keyed remaining cost.

    Each value is multiplied by the appropriate cost modifier, then divided
    by *productivity* and rounded up (ceil).
    Keys are int(CargoType) for efficient comparison with entity.cargo values.
    """
    result: dict[int, int] = {}
    for key, count in cost.items():
        if key == "electron":
            ct = CargoType.ELECTRON
            adjusted = count * electron_mult
        else:
            ct = SPECIES_NAME_TO_CARGO[key]
            adjusted = count * ore_mult
        result[int(ct)] = math.ceil(adjusted / productivity)
    return result


# ── Recipe ID provider ──────────────────────────────────────────

_next_recipe_id = 0


def _mint_recipe_id() -> int:
    global _next_recipe_id
    rid = _next_recipe_id
    _next_recipe_id += 1
    return rid


def reset_recipe_ids() -> None:
    """Reset recipe ID counter. For testing only."""
    global _next_recipe_id
    _next_recipe_id = 0


# ── Starting recipes ────────────────────────────────────────────

def create_starting_recipes(rng=None) -> list[Recipe]:
    """Build the 7 starting recipes, one per entity type.

    Each gets a random tetromino species (shuffled with seeded RNG).
    All are tier 0, speed 0.25, productivity 1.0.
    Bridge gets two minos of the same species separated by a 1-cell gap.

    Args:
        rng: random.Random instance for species assignment.
             Defaults to a fixed seed (42) for determinism.
    """
    import random

    if rng is None:
        rng = random.Random(42)

    species_pool = list(ALL_SPECIES)
    #rng.shuffle(species_pool)

    recipes = []

    for i, etype in enumerate(EntityType):
        species = species_pool[i % len(species_pool)]
        rid = _mint_recipe_id()

        extras = None

        if etype == EntityType.BRIDGE:
            # Bridge: two minos of the same species.
            # First mino at origin, second below a 1-cell gap.
            t1 = MinoTemplate(species, Transform(0, 0, 0))
            cells = species.cells
            min_x = min(c[0] for c in cells)
            min_y = min(c[1] for c in cells)
            max_y = max(c[1] for c in cells)
            gap_offset = max_y + 2  # +1 for gap cell, +1 for next mino start
            t2 = MinoTemplate(species, Transform(0, gap_offset+2, 2))#+2 because we rotate it upside down
            minos_t = (t1, t2)
            # Gather all footprint cells (both minos in world coords)
            all_cells = list(cells)
            t2_xf = Transform(0, gap_offset+2, 2)
            import numpy as _np
            t2_world = t2_xf.apply(_np.array(cells, dtype=_np.int32))
            all_cells.extend((int(r[0]), int(r[1])) for r in t2_world)
            cost = {species.name: compute_footprint_area(all_cells),
                    "electron": compute_mino_count(minos_t)}
            time_cost = compute_surface_area(all_cells)
            name = "Bridge"
            # Output above second mino
            max_y_2 = gap_offset + max_y  # max y of second mino in local coords
            extras = BridgeExtras(
                output_offset=(min_x, max_y_2 + 1),
            )
        else:
            minos_t = (MinoTemplate(species, Transform(0, 0, 0)),)
            all_cells = list(species.cells)
            cost = {species.name: compute_footprint_area(all_cells),
                    "electron": compute_mino_count(minos_t)}
            time_cost = compute_surface_area(all_cells)
            name = etype.name.capitalize()

        # Belt output: right of footprint
        if etype == EntityType.BELT:
            cells = species.cells
            max_x = max(c[0] for c in cells)
            min_y = min(c[1] for c in cells)
            extras = BeltExtras(
                output_offset=(max_x + 1, min_y),
            )

        # Splitter outputs: top and bottom (T-shaped flow)
        if etype == EntityType.SPLITTER:
            cells = species.cells
            min_x = min(c[0] for c in cells)
            min_y = min(c[1] for c in cells)
            max_y = max(c[1] for c in cells)
            extras = SplitterExtras(
                output_offsets=(
                    (min_x-1, min_y),   # top output
                    (max_x, min_y),   # bottom output
                ),
            )

        # Drill output: right of footprint
        if etype == EntityType.DRILL:
            cells = species.cells
            max_x = max(c[0] for c in cells)
            min_y = min(c[1] for c in cells)
            extras = SingleOutputExtras(
                output_offset=(max_x + 1, min_y),
            )

        # Pylon output: right of footprint
        if etype == EntityType.PYLON:
            cells = species.cells
            max_x = max(c[0] for c in cells)
            min_y = min(c[1] for c in cells)
            extras = SingleOutputExtras(
                output_offset=(max_x + 1, min_y),
            )
        
        recipes.append(Recipe(
            id=rid,
            name=name,
            entity_type=etype,
            tier=0,
            parent_id=None,
            minos=minos_t,
            cost=cost,
            speed=0.01,
            productivity=.50,
            time_cost=time_cost,
            extras=extras,
        ))

    return recipes
