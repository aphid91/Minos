"""Player state: recipe registry and inventory.

Pure data — no UI or graphics dependencies.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .entity_type import EntityType
from .recipe import Recipe


@dataclass
class PlayerState:
    """Player's recipe registry and placeable inventory."""

    recipes: dict[int, Recipe] = field(default_factory=dict)    # recipe_id -> Recipe
    inventory: dict[int, int] = field(default_factory=dict)     # recipe_id -> count

    def add_recipe(self, recipe: Recipe, starting_count: int = 0) -> None:
        """Register a recipe and optionally set starting inventory."""
        self.recipes[recipe.id] = recipe
        self.inventory[recipe.id] = starting_count

    def recipes_of_type(self, etype: EntityType) -> list[Recipe]:
        """Return all recipes for a given entity type."""
        return [r for r in self.recipes.values() if r.entity_type == etype]

    def can_place(self, recipe_id: int) -> bool:
        """True if player has at least 1 copy in inventory."""
        return self.inventory.get(recipe_id, 0) > 0

    def consume(self, recipe_id: int) -> bool:
        """Decrement inventory by 1. Returns False if insufficient."""
        count = self.inventory.get(recipe_id, 0)
        if count <= 0:
            return False
        self.inventory[recipe_id] = count - 1
        return True

    def add_to_inventory(self, recipe_id: int, count: int = 1) -> None:
        """Add copies of a recipe to inventory."""
        self.inventory[recipe_id] = self.inventory.get(recipe_id, 0) + count
