"""Centralized machine restriction logic.

Enforces tier-based and species-overlap rules for:
- Assembler recipe selection (assemblers can only craft legal recipes)
- Lab research eligibility (labs only activated for legal recipes)
- Drill ore compatibility (color match affects speed/blocking)
- Belt/Bridge/Splitter cargo compatibility (color match affects speed/blocking)

All functions are pure engine logic with no UI/graphics dependencies.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .cargo import CargoType, CARGO_HUES
from .species import ALL_SPECIES

if TYPE_CHECKING:
    from .entity import Entity
    from .recipe import Recipe


# ── Cargo-to-species reverse lookup ──────────────────────────────

def _build_cargo_to_species_id() -> dict[CargoType, int]:
    """Map each CargoType to the species ID sharing the same hue."""
    hue_to_species_id: dict[float, int] = {}
    for sp in ALL_SPECIES:
        hue_to_species_id[sp.hue] = sp.id
    mapping: dict[CargoType, int] = {}
    for ct, hue in CARGO_HUES.items():
        if hue is not None and hue in hue_to_species_id:
            mapping[ct] = hue_to_species_id[hue]
    return mapping


CARGO_TO_SPECIES_ID: dict[CargoType, int] = _build_cargo_to_species_id()


# ── Species helpers ──────────────────────────────────────────────

def get_entity_species(entity: Entity) -> set[int]:
    """Return the set of species IDs present in an entity's minos."""
    return {m.species.id for m in entity.minos if m.species is not None}


def get_recipe_species(recipe: Recipe) -> set[int]:
    """Return the set of species IDs present in a recipe's mino templates."""
    return {mt.species.id for mt in recipe.minos}


def species_overlap_count(entity: Entity, recipe: Recipe) -> int:
    """Count overlapping species between an entity and a recipe."""
    return len(get_entity_species(entity) & get_recipe_species(recipe))


# ── Assembler/Lab recipe legality ────────────────────────────────

def is_recipe_legal(entity: Entity, recipe: Recipe) -> bool:
    """Check if an entity (assembler/lab) can craft/research the given recipe.

    Rules:
    - Base tier limit: entity.tier must reach recipe.tier, extended by
      the number of overlapping species.
    - Tier 3+ recipes require at least 1 overlapping species.
    - Tier 4+ recipes require at least 2 overlapping species.
    - Tier 5+ recipes require at least 3 overlapping species.
    """
    overlap = species_overlap_count(entity, recipe)
    effective_tier = entity.tier + overlap

    if effective_tier < recipe.tier:
        return False

    if recipe.tier >= 5 and overlap < 3:
        return False
    if recipe.tier >= 4 and overlap < 2:
        return False
    if recipe.tier >= 3 and overlap < 1:
        return False

    return True


def get_legal_recipes(entity: Entity, recipes) -> list:
    """Filter recipes to those legal for the given entity.

    *recipes* is an iterable of Recipe objects.
    """
    return [r for r in recipes if is_recipe_legal(entity, r)]


# ── Color-match helper ───────────────────────────────────────────

def _entity_has_cargo_color(entity: Entity, cargo_type: CargoType) -> bool:
    """Check if any of the entity's mino species matches the cargo's color."""
    species_id = CARGO_TO_SPECIES_ID.get(cargo_type)
    if species_id is None:
        return False
    return species_id in get_entity_species(entity)


# ── Drill restrictions ───────────────────────────────────────────

def is_drill_blocked(entity: Entity, ore_cargo_type: CargoType) -> bool:
    """Tier 3+ drills that don't share a color with the ore cannot mine it."""
    if entity.tier < 3:
        return False
    return not _entity_has_cargo_color(entity, ore_cargo_type)


def is_drill_half_speed(entity: Entity, ore_cargo_type: CargoType) -> bool:
    """Tier 1+ drills without matching color run at half speed.

    Returns True if the drill should skip every other fired tick.
    Not called for tier 3+ (those are fully blocked instead).
    """
    if entity.tier < 1:
        return False
    if entity.tier >= 3:
        return False  # fully blocked, not half speed
    return not _entity_has_cargo_color(entity, ore_cargo_type)


# ── Transport (belt/bridge/splitter) restrictions ────────────────

def is_cargo_blocked(entity: Entity, cargo_type: CargoType) -> bool:
    """Tier 3+ transports refuse cargo that doesn't match their color.

    Electrons are always accepted regardless of tier.
    """
    if cargo_type == CargoType.ELECTRON:
        return False
    if entity.tier < 3:
        return False
    return not _entity_has_cargo_color(entity, cargo_type)


def is_transport_half_speed(entity: Entity, cargo_type: CargoType) -> bool:
    """Tier 1+ transports without matching color run at half speed.

    Electrons are immune (always full speed).
    Returns True if the transport should skip every other fired tick.
    Not called for tier 3+ (those fully block instead).
    """
    if cargo_type == CargoType.ELECTRON:
        return False
    if entity.tier < 1:
        return False
    if entity.tier >= 3:
        return False  # fully blocked, not half speed
    return not _entity_has_cargo_color(entity, cargo_type)
